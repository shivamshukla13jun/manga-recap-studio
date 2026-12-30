"""Devin as the script writer (claude_code.py with Cognition's devin command line), without devin itself: what a
run's folder holds (AGENTS.md with the brief, the app's MCP server and the run's permissions in .devin), the command
that starts an agent (the workspace trust check off, the chosen model), its environment (nothing DEVIN_*), a run
pausing when devin is missing, devin's words for a sign-in or a credits limit, its model list read, and the script
going to the agents when it's the writer."""
import json
import os
import subprocess

from helpers import App, check, data_folder, done, make_project, until

data = data_folder()
pid = make_project(data, "Night Ward", chapters=2, panels=2)
app = App(data)
from recap import claude_code, naming, pipeline, store  # noqa: E402 (after App: the app's import path)

# ---- devin's model list ----
models = claude_code.parse_devin_models(
    "Available models (3 families)\n\nSWE (swe)\n  aliases: swe\n"
    "  swe-1-6-fast  SWE 1.6 Fast  [$0.5 / 1M Input \u00b7 $0.05 / 1M Cached input \u00b7 $2.5 / 1M Output]\n"
    "  swe-1-6  SWE 1.6  [200K context, $0.5 / 1M Input \u00b7 $2.5 / 1M Output]\n\n"
    "Open (open)\n  glm-5.1  GLM 5.1  [$0.1 / 1M Input \u00b7 $0.5 / 1M Output]\n\n"
    "Fusion (fusion)\n  fusion-swe-1-6-sidekick-glm-5-1  Fusion (SWE 1.6 + GLM 5.1)  [$4 / 1M Input]\n")
check("devin's models are read with their prices and families, the fusion combinations left out",
      [m["id"] for m in models] == ["swe-1-6-fast", "swe-1-6", "glm-5.1"]
      and models[0]["tier"] == "$0.5/1M" and models[0]["family"] == "SWE" and models[2]["family"] == "Open", models[:2])
# the json format devin really answers (verified against devin 3000.18), where the cost tier is the plan's own
jmodels = claude_code.parse_devin_models(json.dumps({"families": [
    {"family_label": "SWE-2", "slug": "swe-2", "variants": [
        {"model_uid": "swe-2-medium", "label": "SWE-2 Medium", "cost_tier": "Free",
         "cost_summary": "$0.5 / 1M Input"},
        {"model_uid": "swe-2-flash-medium", "label": "SWE-2 Flash Medium", "cost_tier": "Free"}]},
    {"family_label": "Claude Haiku 5.5", "slug": "claude-haiku-5.5", "variants": [
        {"model_uid": "claude-haiku-5-5-medium", "label": "Claude Haiku 5.5 Medium", "cost_tier": "Low cost"}]},
    {"family_label": "Fusion", "slug": "fusion", "variants": [
        {"model_uid": "fusion-a-sidekick-b", "label": "Fusion (A + B)", "cost_tier": "High cost"}]}]}))
check("the json format keeps the plan's own cost tiers, fusion left out",
      [m["id"] for m in jmodels] == ["swe-2-medium", "swe-2-flash-medium", "claude-haiku-5-5-medium"]
      and jmodels[0]["name"] == "SWE-2 Medium (Free)" and jmodels[2]["name"] == "Claude Haiku 5.5 Medium (Low cost)"
      and jmodels[0]["family"] == "SWE-2", [m["name"] for m in jmodels])
check("a model keeps the list's own name, with its input price", models[0]["name"] == "SWE 1.6 Fast ($0.5/1M)"
      and models[2]["name"] == "GLM 5.1 ($0.1/1M)", [m["name"] for m in models])
check("the fallback list before signing in has the cheap ones first",
      claude_code.DEVIN_MODELS[0][0] == "swe" and any(m == "adaptive" for m, _ in claude_code.DEVIN_MODELS), claude_code.DEVIN_MODELS)
check("devin's default when none is set", claude_code.devin_model_name("") == "devin's default"
      and claude_code.devin_model_name("swe") == "SWE", claude_code.devin_model_name(""))

# ---- what a run's folder holds ----
folder = store.project_dir(pid) / "devin-files-test"
folder.mkdir(parents=True, exist_ok=True)
claude_code.write_devin_files(folder, "## Brief\nNarrate the chapter.\n", "http://127.0.0.1:1234/mcp", {})
check("the brief is the folder's AGENTS.md, which devin reads at every session's start",
      (folder / "AGENTS.md").read_text(encoding="utf-8") == "## Brief\nNarrate the chapter.\n")
mcp = json.loads((folder / ".devin" / "mcp_config.local.json").read_text(encoding="utf-8"))
check("the app's MCP server over http", mcp == {"mcpServers": {"recap-studio": {"url": "http://127.0.0.1:1234/mcp",
                                                                                "transport": "http"}}}, mcp)
claude_code.write_devin_files(folder, "x", "http://srv:8780/mcp", {"X-Api-Key": "k1"})
mcp = json.loads((folder / ".devin" / "mcp_config.local.json").read_text(encoding="utf-8"))
check("on a server, the MCP address carries its key", mcp["mcpServers"]["recap-studio"]["headers"] == {"X-Api-Key": "k1"}, mcp)
config = json.loads((folder / "devin-config.json").read_text(encoding="utf-8"))
allow, deny = config["permissions"]["allow"], config["permissions"]["deny"]
check("reading and the app's tools allowed without asking, commands and writing denied",
      "read" in allow and "mcp__recap-studio__*" in allow and "exec" in deny and "edit" in deny, config)
check("no subagents, and the permissions travel with --config (a project's own file isn't enforced)",
      config.get("subagents_enabled") is False, config)

# ---- the command that starts an agent ----
p = store.load(pid)
p["settings"].update(llm_provider="devin", devin_model="swe")
job = {"id": "t1", "cancel": False, "pause": False, "message": "", "project": pid}
run = claude_code.Run(job, p, launch=True)
run.cli = "devin"
cmd = run.command("Your chapter: go")
check("devin starts headless, the workspace trust check off, on the chosen model, its permissions with it",
      cmd[:3] == ["devin", "-p", "Your chapter: go"] and cmd[cmd.index("--model") + 1] == "swe"
      and cmd[cmd.index("--respect-workspace-trust") + 1] == "false"
      and cmd[cmd.index("--config") + 1].endswith("devin-config.json"), cmd)
check("never with everything approved",
      not any("bypass" in c or "dangerous" in c or "yolo" in c for c in cmd), cmd)
check("its label and its own reading words", run.label == "Devin (SWE)" and run.read_with == "your read tool",
      (run.label, run.read_with))
p["settings"]["devin_model"] = ""
run2 = claude_code.Run(job, p, launch=True)
run2.cli = "devin"
check("devin's own default model: no --model", "--model" not in run2.command("x") and run2.label == "Devin (devin's default)",
      (run2.command("x"), run2.label))
session = claude_code.Run(job, p, launch=False)
check("a Claude Code session's own agents stay Claude Code's", not session.devin and session.label.startswith("Claude Code"))

# ---- the agent's environment and its first words ----
os.environ["DEVIN_MODEL"] = "opus"
os.environ["DEVIN_PERMISSION_MODE"] = "dangerous"
env = claude_code._devin_env()
del os.environ["DEVIN_MODEL"], os.environ["DEVIN_PERMISSION_MODE"]
check("nothing DEVIN_*: a run's flags are its own", not any(k.startswith("DEVIN_") for k in env),
      {k: v for k, v in env.items() if k.startswith("DEVIN")})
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
check("its first words name the app's tools as devin calls them, and the run's rules",
      'server_name "recap-studio"' in prompt and "next_request" in prompt and "submit_answer" in prompt
      and "never write or edit files" in prompt.lower(), prompt)
started_cmd = started[0][0]
check("each agent's steps export to its own file (print mode's output is only the last answer)",
      "--export" in started_cmd and started_cmd[started_cmd.index("--export") + 1].endswith("agent_Chapter_1_1.atif.json"), started_cmd)
check("started in the run's folder", str(started[0][1].get("cwd") or "") == str(run2.dir)
      or started[0][1].get("cwd") == run2.dir, started[:1])

# ---- devin missing: the run pauses, saying so (here the job is cancelled, so it ends at once) ----
real_status, real_devin = claude_code.devin_status, claude_code._devin
claude_code.devin_status = lambda refresh=False: {"found": False, "logged_in": False, "path": "", "models": []}
cancelled = {"id": "t2", "cancel": True, "pause": False, "message": "", "project": pid}
try:
    claude_code.Run(cancelled, {**p, "settings": {**p["settings"]}}, launch=True).ready("brief")
    raised = False
except pipeline.Cancelled:
    raised = True
check("devin missing: paused with how to get it", raised and "Devin Desktop" in (cancelled.get("pause_reason") or ""),
      cancelled.get("pause_reason"))

# ---- devin's words when the user has something to fix ----
said = lambda text: next((k for k, rx in claude_code.DEVIN_TROUBLE.items() if rx.search(text)), None)  # noqa: E731
check("signed out: a sign-in to fix", said("Error: Not logged in. Run `devin auth login` to authenticate.") == "login")
check("out of credits: wait for it", said("Error: you are out of credits on your Devin plan") == "limit")
check("a model the plan hasn't: pick a free one",
      said("Error: Upgrade to Pro to access this model (https://devin.ai/pricing)") == "pro")
check("a text-only model reading the sheets: pick one that sees",
      said('the read came back with "Images not shown since the current model does not support them"') == "vision")
check("an ordinary report: nothing to fix", said("- Chapter done, 47 scenes, saved on the first submission.") is None)
check("the default model is the verified free one that sees the pages",
      store.DEFAULT_SETTINGS["devin_model"] == "swe-2-1-medium", store.DEFAULT_SETTINGS["devin_model"])

# ---- the writer: Script and the settings go to the agents ----
check("Devin is one of the agent writers", claude_code.agent_writer({"llm_provider": "devin"})
      and not claude_code.agent_writer({"llm_provider": "deepseek"}))
check("its name in the app's words", naming.writer_label({"llm_provider": "devin", "devin_model": ""}) == "Devin (devin's default)"
      and naming.writer_label({"llm_provider": "devin", "devin_model": "swe"}) == "Devin (SWE)")
r = app.put("/api/settings", json={"llm_provider": "devin", "devin_model": "swe", "devin_workers": 2})
check("its settings are kept app-wide", r.status_code == 200 and r.json().get("llm_provider") == "devin"
      and r.json().get("devin_workers") == 2, r.text[:200])
wrote = []


def fake_write(job, proj):
    wrote.append(proj["settings"]["llm_provider"])
    job["note"] = "written by a stand-in"


real_write = claude_code.write_script
claude_code.write_script = fake_write
try:
    app.post(f"/api/projects/{pid}/run", json={"steps": ["script"], "mode": "redo"})
    check("Write script goes to the agents", until(lambda: (pipeline.latest_for(pid) or {}).get("status") == "done", 30)
          and wrote == ["devin"], (wrote, pipeline.public(pipeline.latest_for(pid))))
finally:
    claude_code.write_script = real_write
st = app.get("/api/devin").json()  # (devin_status is still the stand-in above: devin missing)
check("Settings asks whether devin is here", st["found"] is False and st["logged_in"] is False, st)

# ---- devin itself stood in for: not Cognition's, then signed in with its models ----
claude_code.devin_status = real_status  # (the module's own again, with the command itself stood in for)
try:
    claude_code._devin = lambda cli, *a, timeout=60: subprocess.CompletedProcess([cli, *a], 0, "Usage: devin\n", "")
    other = claude_code.devin_status(refresh=True)
    check("another program called devin isn't taken for Cognition's", other["found"] is False, other)
    claude_code._devin = lambda cli, *a, timeout=60: subprocess.CompletedProcess(
        [cli, *a], 0,
        "devin 3000.18.2 (b22fc24837bd)\n" if a == ("--version",) else
        "Logged in as member@example.com.\n" if a[:2] == ("auth", "status") else
        "SWE (swe)\n  swe-1-6-fast  SWE 1.6 Fast  [$0.5 / 1M Input]\n\nOpen (open)\n  glm-5.1  GLM 5.1  [$0.1 / 1M Input]\n", "")
    ok = claude_code.devin_status(refresh=True)
    check("Cognition's devin, signed in, with the account's models", ok["found"] and ok["version"] == "3000.18.2"
          and ok["logged_in"] and [m["id"] for m in ok["models"]] == ["swe-1-6-fast", "glm-5.1"], ok)
    claude_code._devin = lambda cli, *a, timeout=60: subprocess.CompletedProcess(
        [cli, *a], 1 if a[:2] == ("auth", "status") else 0,
        "devin 3000.18.2 (b22fc24837bd)\n" if a == ("--version",) else "Not logged in.\n", "")
    out = claude_code.devin_status(refresh=True)
    check("signed out is read as signed out, and the fallback models stay",
          out["found"] and not out["logged_in"] and out["models"][0]["id"] == "swe", out)
    # signing out drops the credentials: devin's own logout runs, and the next status asks again
    claude_code._devin = lambda cli, *a, timeout=60: subprocess.CompletedProcess([cli, *a], 0, "Logged out.\n", "")
    out = claude_code.devin_logout()
    check("signing out runs devin's own logout", out["logged_out"] and not out["error"], out)
finally:
    claude_code._devin = real_devin
done()
