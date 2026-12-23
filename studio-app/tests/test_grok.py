"""Grok as the script writer (claude_code.py with xAI's grok command line), without grok itself: the agent file a
run's folder holds (only the file reader and the MCP tools' search and use, the app's MCP server, the brief as its
instructions), the command that starts it (only read_file and the app's two writer tools allowed, nothing approved
wholesale), its environment (no API key, nothing of the member's Claude Code or Cursor setup), a run pausing when
grok is missing, grok's words for a sign-in or a usage limit, its model list read, the script going to the agents
when it's the writer, and the redraw taking only the picture grok made."""
import json
import os
import subprocess
import time

from helpers import App, check, data_folder, done, make_project, until

data = data_folder()
pid = make_project(data, "Night Ward", chapters=2, panels=2)
app = App(data)
from recap import claude_code, naming, pipeline, store  # noqa: E402 (after App: the app's import path)

# ---- grok's model list, and whether it's signed in ----
signed_in, models = claude_code.parse_grok_models(
    "You are logged in with grok.com.\n\nDefault model: grok-4.7\n\nAvailable models:\n  * grok-4.7 (default)\n"
    "  - grok-4.7-build-fast\n  - grok-4.6\n")
check("grok models is read: signed in, its models, the default marked",
      signed_in and [m["id"] for m in models] == ["grok-4.7", "grok-4.7-build-fast", "grok-4.6"]
      and models[0]["default"] and not models[1]["default"], models)
check("a model's id as a name", models[1]["name"] == "Grok 4.7 Build Fast", models[1])
signed_in, _ = claude_code.parse_grok_models("You are not authenticated.\n\nAvailable models:\n  * grok-4.6 (default)\n")
check("signed out is read as signed out", signed_in is False)

# ---- what a run's folder holds ----
folder = store.project_dir(pid) / "grok-files-test"
folder.mkdir(parents=True, exist_ok=True)
claude_code.write_grok_files(folder, "## Brief\nNarrate the chapter.\n", "http://127.0.0.1:1234/mcp", {})
agent = (folder / "recap-writer.md").read_text(encoding="utf-8")
check("an agent with only the file reader and the MCP tools' search and use, the app's server, the brief",
      agent.startswith("---\nname: recap-writer\n") and "\ntools: read_file, search_tool, use_tool\n" in agent
      and '\nmcpServers:\n  - recap-studio: {type: http, url: "http://127.0.0.1:1234/mcp"}\n---\n' in agent
      and agent.endswith("---\n\n## Brief\nNarrate the chapter.\n"), agent)
claude_code.write_grok_files(folder, "x", "http://srv:8780/mcp", {"X-Api-Key": 'k"1'})
agent = (folder / "recap-writer.md").read_text(encoding="utf-8")
check("on a server, the MCP address carries its key (quoted)",
      '{type: http, url: "http://srv:8780/mcp", headers: {X-Api-Key: "k\\"1"}}' in agent, agent)

# ---- the command that starts an agent ----
p = store.load(pid)
p["settings"].update(llm_provider="grok", grok_model="grok-4.7")
job = {"id": "t1", "cancel": False, "pause": False, "message": "", "project": pid}
run = claude_code.Run(job, p, launch=True)
run.cli = "grok"
cmd = run.command("Your chapter: go")
allowed = [cmd[i + 1] for i, c in enumerate(cmd) if c == "--allow"]
check("grok starts as the run's recap-writer agent, in the run's folder, on the chosen model",
      cmd[:3] == ["grok", "-p", "Your chapter: go"] and cmd[cmd.index("--cwd") + 1] == str(run.dir)
      and cmd[cmd.index("--agent") + 1] == str(run.dir / "recap-writer.md")
      and cmd[cmd.index("--model") + 1] == "grok-4.7", cmd)
check("only read_file, and only the app's two writer tools allowed",
      cmd[cmd.index("--tools") + 1] == "read_file"
      and allowed == ["MCPTool(recap-studio__next_request)", "MCPTool(recap-studio__submit_answer)"], (cmd, allowed))
check("no subagents, web or memory", {"--no-subagents", "--disable-web-search", "--no-memory"} <= set(cmd), cmd)
check("never with everything approved",
      not {"--always-approve", "--yolo", "*"} & set(cmd) and not any("bypass" in c for c in cmd), cmd)
check("its label and its own reading words", run.label == "Grok (Grok 4.7)" and run.read_with == "your read_file tool",
      (run.label, run.read_with))
p["settings"]["grok_model"] = ""
run2 = claude_code.Run(job, p, launch=True)
run2.cli = "grok"
check("grok's own default model: no --model", "--model" not in run2.command("x") and run2.label == "Grok (grok's default)",
      (run2.command("x"), run2.label))
session = claude_code.Run(job, p, launch=False)
check("a Claude Code session's own agents stay Claude Code's", not session.grok and session.label.startswith("Claude Code"))

# ---- the agent's environment and its first words ----
os.environ["XAI_API_KEY"] = "xai-test"
env = claude_code._grok_env()
del os.environ["XAI_API_KEY"]
check("no xAI API key (it runs on the grok.com sign-in), nothing of Claude Code's or Cursor's setup, no memory",
      "XAI_API_KEY" not in env and env["GROK_CLAUDE_MCPS_ENABLED"] == "0" and env["GROK_CLAUDE_HOOKS_ENABLED"] == "0"
      and env["GROK_CURSOR_SKILLS_ENABLED"] == "0" and env["GROK_MEMORY"] == "0", {k: v for k, v in env.items()
                                                                                    if k.startswith(("GROK", "XAI"))})
started = []


class FakePopen:
    def __init__(self, cmd, **kw):
        started.append((cmd, kw))

    def poll(self):
        return 0


real_popen = claude_code.subprocess.Popen
claude_code.subprocess.Popen = FakePopen
try:
    run2._launch(claude_code.Chapter({"name": "Chapter 1", "id": "c1"}))
finally:
    claude_code.subprocess.Popen = real_popen
prompt = started[0][0][2] if started else ""
check("its first words name the app's tools as grok calls them",
      "recap-studio__next_request" in prompt and "use_tool" in prompt
      and started[0][1]["env"].get("GROK_MEMORY") == "0", started[:1])

# ---- grok missing: the run pauses, saying so (here the job is cancelled, so it ends at once) ----
real_status, real_grok = claude_code.grok_status, claude_code._grok
claude_code.grok_status = lambda refresh=False: {"found": False, "logged_in": False, "path": "", "models": []}
cancelled = {"id": "t2", "cancel": True, "pause": False, "message": "", "project": pid}
try:
    claude_code.Run(cancelled, {**p, "settings": {**p["settings"]}}, launch=True).ready("brief")
    raised = False
except pipeline.Cancelled:
    raised = True
check("grok missing: paused with how to get it", raised and "grok, xAI's Grok Build) wasn't found"
      in (cancelled.get("pause_reason") or ""), cancelled.get("pause_reason"))

# ---- grok's words when the user has something to fix ----
said = lambda text: next((k for k, rx in claude_code.GROK_TROUBLE.items() if rx.search(text)), None)  # noqa: E731
check("signed out: a sign-in to fix", said("Error: Not signed in. To authenticate without a browser, run:\n"
                                           "  grok login --device-code") == "login")
check("the plan's limit: wait for it", said("Error: 429 Too Many Requests: rate limit exceeded") == "limit")
check("an ordinary report: nothing to fix", said("- Chapter done, 47 scenes, saved on the first submission.") is None)
check("a refused tool: not the member's to fix (the agent is started again)",
      said("permission required: recap-studio__run_steps was not run, as a headless run cannot ask for approval") is None)

# ---- the writer: Script, Suggest names and the title go to the agents ----
check("Grok is one of the agent writers", claude_code.agent_writer({"llm_provider": "grok"})
      and not claude_code.agent_writer({"llm_provider": "groq"}))
check("its name in the app's words", naming.writer_label({"llm_provider": "grok", "grok_model": ""}) == "Grok (grok's default)"
      and naming.writer_label({"llm_provider": "grok", "grok_model": "grok-4.6"}) == "Grok (Grok 4.6)")
r = app.put("/api/settings", json={"llm_provider": "grok", "grok_model": "", "grok_workers": 3})
check("its settings are kept app-wide", r.status_code == 200 and r.json().get("llm_provider") == "grok"
      and r.json().get("grok_workers") == 3, r.text[:200])
wrote = []


def fake_write(job, proj):
    wrote.append(proj["settings"]["llm_provider"])
    job["note"] = "written by a stand-in"


# ---- Grok's agents get the fuller wording for willing adult scenes, after the brief's own sex-scene section ----
import shutil  # noqa: E402
skill = data / "_skill"
shutil.copytree(claude_code.SKILL / "references", skill / "references")
(skill / "series").mkdir()
real_skill, claude_code.SKILL = claude_code.SKILL, skill
try:
    plain = {**p, "settings": {**p["settings"], "youtube_safe": False}}
    brief = claude_code.chapter_brief(plain, fuller=True)
    sex, fuller = brief.find("## Sex scenes and wording"), brief.find("## Fuller wording for this writer")
    after = brief.find("\n## ", sex + 5)
    check("Grok's brief: the fuller wording right after the sex-scene section, which keeps its rules",
          sex >= 0 and fuller == after + 1 and "under eighteen" in brief[sex:fuller]
          and "Forced or pressured sex stays non-graphic" in brief[sex:fuller]
          and "Anatomy in plain words" in brief[fuller:] and "<!--" not in brief, brief[sex:sex + 200])
    check("the other writers' brief: without it", "Fuller wording" not in claude_code.chapter_brief(plain))
    youtube = {**p, "settings": {**p["settings"], "youtube_safe": True}}
    check("a YouTube-safe project: never", "Fuller wording" not in claude_code.chapter_brief(youtube, fuller=True))
    (skill / "series" / f"{pid}-night-ward.md").write_text(
        "# Night Ward\n\n## How you get your chapter\nold\n\n## Sex scenes and wording\nThe nurses are adults (the "
        "youngest is 22). The patient's son is 15: nothing sexual near him.\n\n## Don't\nold\n", encoding="utf-8")
    brief = claude_code.chapter_brief(plain, fuller=True)
    check("a series' saved brief: its own section kept (its age line, its exception), the fuller wording after it",
          brief.index("The patient's son is 15") < brief.index("## Fuller wording for this writer")
          < brief.index("## Don't"), brief[:400])
    (skill / "series" / f"{pid}-night-ward.md").write_text(
        "# Night Ward\n\n## Sex scenes and wording\nR-rated.\n\n## Black boxes\nBoxes.\n", encoding="utf-8")
    check("a series brief tuned for YouTube keeps its wording", "Fuller wording" not in
          claude_code.chapter_brief(plain, fuller=True))
    (skill / "series" / f"{pid}-night-ward.md").unlink()
    (skill / "references" / "grok_wording.md").unlink()
    check("without the skill's file, the brief as it was", "Fuller wording" not in
          claude_code.chapter_brief(plain, fuller=True))
finally:
    claude_code.SKILL = real_skill


class Briefed(Exception):
    pass


got = {}


def take_brief(self, brief):
    got["brief"], got["grok"] = brief, self.grok
    raise Briefed


real_plan, real_ready = claude_code.plan, claude_code.Run.ready
claude_code.plan = lambda job, proj: [(proj["chapters"][0], None)]
claude_code.Run.ready = take_brief
try:
    claude_code.write_script({"id": "t3", "cancel": False, "pause": False, "message": "", "project": pid,
                              "options": {}}, {**p, "settings": {**p["settings"], "youtube_safe": False}})
except Briefed:
    pass
finally:
    claude_code.plan, claude_code.Run.ready = real_plan, real_ready
check("Write script with Grok hands its agents the fuller brief", got.get("grok") is True
      and "## Fuller wording for this writer" in got.get("brief", ""), {k: str(v)[:80] for k, v in got.items()})

claude_code.write_script = fake_write
app.post(f"/api/projects/{pid}/run", json={"steps": ["script"], "mode": "redo"})
check("Write script goes to the agents", until(lambda: (pipeline.latest_for(pid) or {}).get("status") == "done", 30)
      and wrote == ["grok"], (wrote, pipeline.public(pipeline.latest_for(pid))))
st = app.get("/api/grok").json()  # (grok_status is still the stand-in above: grok missing)
check("Settings asks whether grok is here", st["found"] is False and st["logged_in"] is False, st)

# ---- Redraw with AI through Grok: grok's image tool, and only the picture it made is taken ----
from recap import youtube  # noqa: E402
check("Grok is a redraw service, with no key or model to pick",
      youtube.redraw_setup({"redraw_provider": "grok"}) == ("grok", "Grok Imagine") and youtube.image_models("grok") == [])
try:
    claude_code.grok_redraw(p, "Redraw it.", [b"jpeg"])
    why = ""
except RuntimeError as e:
    why = str(e)
check("grok missing: the redraw says so", "wasn't found" in why, why)

home = data / "_grok-home"
images = home / "sessions" / "C%3A%5Cproj" / "sess-1" / "images"
images.mkdir(parents=True, exist_ok=True)
saved = os.environ.get("GROK_HOME")
os.environ["GROK_HOME"] = str(home)
try:
    since = time.time()
    old = images / "0.jpg"
    old.write_bytes(b"old")
    os.utime(old, (since - 3600, since - 3600))
    made = images / "1.jpg"
    made.write_bytes(b"new")
    elsewhere = data / "_elsewhere.jpg"
    elsewhere.write_bytes(b"x")

    def event(path):
        return json.dumps({"type": "tool_call_update", "status": "completed", "content": [
            {"type": "content", "content": {"type": "text", "text": json.dumps({"path": str(path), "filename": "1.jpg"})}}]})
    check("the path image_edit's result gives, when it's a new picture of grok's",
          claude_code._grok_picture(event(made), "", since) == made.resolve())
    check("never a file elsewhere: then the session's newest picture",
          claude_code._grok_picture(event(elsewhere), "sess-1", since) == made.resolve())
    made.unlink()
    check("an older picture isn't this run's", claude_code._grok_picture(event(old), "sess-1", since) is None)
    check("a session id that isn't one is ignored", claude_code._grok_picture("", "../..", since) is None)
    said_, session_, failed_ = claude_code._grok_result(
        '{"type":"text","data":"hi"}\n{"type":"error","message":"Not signed in."}\n'
        '{"type":"result","result":"images/1.jpg","sessionId":"sess-1"}\n')
    check("a streaming run's answer, session and error are read", (said_, session_, failed_)
          == ("images/1.jpg", "sess-1", "Not signed in."), (said_, session_, failed_))
    # ---- the installer's grok comes first, and a grok that isn't Grok Build isn't taken for it ----
    exe = home / "bin" / ("grok.exe" if os.name == "nt" else "grok")
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"")
    check("grok from its installer's folder, before PATH", claude_code.find_grok() == str(exe), claude_code.find_grok())
    claude_code.grok_status = real_status  # (the stand-in above out: the module's own, with grok itself stood in for)
    cc = claude_code
    cc._grok = lambda cli, *a, timeout=60: subprocess.CompletedProcess([cli, *a], 0, "Usage: grok [OPTIONS] PATTERN\n", "")
    other = cc.grok_status(refresh=True)
    check("another program called grok isn't taken for Grok Build", other["found"] is False and other["path"] == str(exe),
          other)
    cc._grok = lambda cli, *a, timeout=60: subprocess.CompletedProcess(
        [cli, *a], 0, "grok 1.0.104 (c886b8920efa)\n" if a == ("--version",) else
        "You are logged in with grok.com.\n\nAvailable models:\n  * grok-4.7 (default)\n", "")
    ok = cc.grok_status(refresh=True)
    check("Grok Build, signed in, with its models", ok["found"] and ok["version"] == "1.0.104" and ok["logged_in"]
          and [m["id"] for m in ok["models"]] == ["grok-4.7"], ok)
finally:
    claude_code._grok = real_grok
    if saved is None:
        os.environ.pop("GROK_HOME", None)
    else:
        os.environ["GROK_HOME"] = saved
done()
