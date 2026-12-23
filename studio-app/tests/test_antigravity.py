"""Antigravity as the script writer (claude_code.py with Google's agy command line), without agy itself: each run's
folder holds what an agent works from (the app's MCP server, an agent allowed only to read files with the brief as
its instructions, and settings for that run alone that deny commands, writing files and the web), the command that
starts it, a run pausing when agy is missing, agy's words for a sign-in or a usage limit, its usage and model lists
read, and the script, names and title going to the agents when it's the writer."""
import json

from helpers import App, check, data_folder, done, make_project, until

data = data_folder()
pid = make_project(data, "Night Ward", chapters=2, panels=2)
app = App(data)
from recap import claude_code, naming, pipeline, store  # noqa: E402 (after App: the app's import path)

# ---- agy's usage and model lists ----
usage = claude_code.parse_agy_usage("Gemini Models\tWeekly Limit Remaining\t99%\t2026-12-13T02:13:20Z\n"
                                    "Gemini Models\tFive Hour Limit Remaining\t98%\t2026-12-06T07:13:20Z\n"
                                    "Claude and GPT models\tFive Hour Limit Remaining\t99%\t2026-12-06T07:15:15Z\n")
check("agy usage is read, a limit a line", len(usage) == 3 and usage[1] == {
    "models": "Gemini Models", "limit": "Five Hour Limit Remaining", "left": "98%", "resets": "2026-12-06T07:13:20Z"},
      usage)
models = claude_code.parse_agy_models("Fetching available models...\ngemini-4-neon-high\tGemini 4 Neon (High)\n"
                                      "claude-opus-5-5-high\tClaude Opus 5.5 (High)\n")
check("agy models is read, its 'Fetching' line left out",
      [m["id"] for m in models] == ["gemini-4-neon-high", "claude-opus-5-5-high"], models)

# ---- what a run's folder holds ----
folder = store.project_dir(pid) / "agy-files-test"
claude_code.write_agy_files(folder, "## Brief\nNarrate the chapter.\n", "http://127.0.0.1:1234/mcp", {})
server = json.loads((folder / ".agents" / "mcp_config.json").read_text(encoding="utf-8"))
check("the app's MCP server, by its address", server == {"mcpServers": {"recap-studio": {
    "serverUrl": "http://127.0.0.1:1234/mcp"}}}, server)
agent = (folder / ".agents" / "agents" / "recap-writer.md").read_text(encoding="utf-8")
check("an agent allowed only to read files, the brief as its instructions",
      agent.startswith("---\nname: recap-writer\n") and "\ntools: [view_file]\n" in agent
      and "\nsubagent: false\n" in agent and agent.endswith("---\n\n## Brief\nNarrate the chapter.\n"), agent)
settings = json.loads((folder / "agy_settings.json").read_text(encoding="utf-8"))
check("the run's settings: only the app's tools allowed, commands, writing and the web denied, Auto mode off",
      settings["permissions"]["allow"] == ["mcp(recap-studio/*)"]
      and set(settings["permissions"]["deny"]) == {"command(*)", "write_file(*)", "read_url(*)", "execute_url(*)"}
      and settings["agentMode"] == "" and settings["toolPermission"] == "request-review", settings)
claude_code.write_agy_files(folder, "x", "http://srv:8780/mcp", {"X-Api-Key": "k"})
server = json.loads((folder / ".agents" / "mcp_config.json").read_text(encoding="utf-8"))
check("on a server, the MCP address carries its key", server["mcpServers"]["recap-studio"]["headers"] == {"X-Api-Key": "k"})

# ---- the command that starts an agent ----
p = store.load(pid)
p["settings"].update(llm_provider="antigravity", antigravity_model="gemini-4-neon-high")
job = {"id": "t1", "cancel": False, "pause": False, "message": "", "project": pid}
run = claude_code.Run(job, p, launch=True)
run.cli = "agy"
cmd = run.command("Your chapter: go")
check("agy starts as the run's recap-writer agent, on the run's settings and the chosen model",
      cmd[:3] == ["agy", "-p", "Your chapter: go"] and cmd[cmd.index("--agent") + 1] == "recap-writer"
      and cmd[cmd.index("--settings") + 1] == str(run.dir / "agy_settings.json")
      and cmd[cmd.index("--model") + 1] == "gemini-4-neon-high" and "--disable-slash-commands" in cmd, cmd)
check("never with every permission approved", not any("dangerously" in c for c in cmd), cmd)
check("its label and its own reading words", run.label.startswith("Antigravity (") and run.read_with == "your view_file tool",
      (run.label, run.read_with))
p["settings"]["antigravity_model"] = ""
run2 = claude_code.Run(job, p, launch=True)
run2.cli = "agy"
check("agy's own default model: no --model", "--model" not in run2.command("x") and run2.label == "Antigravity (agy's default)",
      (run2.command("x"), run2.label))
session = claude_code.Run(job, p, launch=False)
check("a Claude Code session's own agents stay Claude Code's", not session.agy and session.label.startswith("Claude Code"))

# ---- agy missing: the run pauses, saying so (here the job is cancelled, so it ends at once) ----
claude_code.agy_status = lambda refresh=False: {"found": False, "logged_in": False, "path": "", "models": [], "usage": []}
cancelled = {"id": "t2", "cancel": True, "pause": False, "message": "", "project": pid}
try:
    claude_code.Run(cancelled, {**p, "settings": {**p["settings"]}}, launch=True).ready("brief")
    raised = False
except pipeline.Cancelled:
    raised = True
check("agy missing: paused with how to get it", raised and "agy) wasn't found" in (cancelled.get("pause_reason") or ""),
      cancelled.get("pause_reason"))

# ---- agy's words when the user has something to fix ----
said = lambda text: next((k for k, rx in claude_code.AGY_TROUBLE.items() if rx.search(text)), None)  # noqa: E731
check("signed out: a sign-in to fix", said("Error: authentication required. Run agy to sign in.") == "login")
check("the plan's limit: wait for it", said('AGY_ERROR: {"status":"RESOURCE_EXHAUSTED"}') == "limit")
check("an ordinary report: nothing to fix", said("- Chapter done, 47 scenes, saved on the first submission.") is None)

# ---- the writer: Script, Suggest names and the title go to the agents ----
check("Antigravity is one of the agent writers", claude_code.agent_writer({"llm_provider": "antigravity"})
      and not claude_code.agent_writer({"llm_provider": "gemini"}))
check("its name in the app's words", naming.writer_label({"llm_provider": "antigravity", "antigravity_model": ""})
      == "Antigravity (agy's default)")
r = app.put("/api/settings", json={"llm_provider": "antigravity", "antigravity_model": "", "antigravity_workers": 2})
check("its settings are kept app-wide", r.status_code == 200 and r.json().get("llm_provider") == "antigravity"
      and r.json().get("antigravity_workers") == 2, r.text[:200])
wrote = []


def fake_write(job, proj):
    wrote.append(proj["settings"]["llm_provider"])
    job["note"] = "written by a stand-in"


claude_code.write_script = fake_write
app.post(f"/api/projects/{pid}/run", json={"steps": ["script"], "mode": "redo"})
check("Write script goes to the agents", until(lambda: (pipeline.latest_for(pid) or {}).get("status") == "done", 30)
      and wrote == ["antigravity"], (wrote, pipeline.public(pipeline.latest_for(pid))))
st = app.get("/api/antigravity").json()  # (agy_status is still the stand-in above: agy missing)
check("Settings asks whether agy is here", st["found"] is False and st["logged_in"] is False, st)

# ---- Redraw with AI through Antigravity: agy's image tool, and only the picture it made is taken ----
from recap import youtube  # noqa: E402
check("Antigravity is a redraw service, with no key or model to pick",
      youtube.redraw_setup({"redraw_provider": "antigravity"}) == ("antigravity", "Nano Banana")
      and youtube.image_models("antigravity") == [])
try:
    claude_code.agy_redraw(p, "Redraw it.", [b"jpeg"])
    why = ""
except RuntimeError as e:
    why = str(e)
check("agy missing: the redraw says so", "wasn't found" in why, why)

import os  # noqa: E402
import time  # noqa: E402
home = data / "_home"
brain = home / ".gemini" / "antigravity-cli" / "brain" / "conv-1"
brain.mkdir(parents=True, exist_ok=True)
saved = {k: os.environ.get(k) for k in ("USERPROFILE", "HOME")}
os.environ["USERPROFILE"] = os.environ["HOME"] = str(home)  # (Path.home() for this check)
try:
    since = time.time()
    old = brain / "old.jpg"
    old.write_bytes(b"old")
    os.utime(old, (since - 3600, since - 3600))
    made = brain / "thumbnail_redraw_1.jpg"
    made.write_bytes(b"new")
    elsewhere = data / "_elsewhere.jpg"
    elsewhere.write_bytes(b"x")
    note = brain / "notes.txt"
    note.write_text("x")
    check("the path agy answers with, when it's a new picture of agy's",
          claude_code._agy_picture(f"Made it:\n{made}\n", "", since) == made.resolve())
    check("as a file:/// link too", claude_code._agy_picture(f"[pic](file:///{made.as_posix()})", "", since)
          == made.resolve())
    check("never a file elsewhere, or not a picture: then the conversation's newest picture",
          claude_code._agy_picture(f"{elsewhere}\n{note}", "conv-1", since) == made.resolve())
    made.unlink()
    check("an older picture isn't this run's", claude_code._agy_picture(str(old), "conv-1", since) is None)
    check("a conversation id that isn't one is ignored", claude_code._agy_picture("", "../..", since) is None)
finally:
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
done()
