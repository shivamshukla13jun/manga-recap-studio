"""Watch the AI (activity.py, and the notes claude_code.Run keeps for it), without any writer's program: Claude Code's
agents streaming their steps (and the words still read out of the stream, for the report and a sign-in message),
the app's notes on a run (an agent started, next_request's answers once each, an answer taken or sent back), a
run's chapters with their steps from Claude Code's stream or from grok's own records, what each wrote, a run from
before the notes and a thumbnail redraw, and the window's two routes."""
import json
import time
from urllib.parse import quote

from helpers import App, check, data_folder, done, make_project

data = data_folder()
pid = make_project(data, "Night Ward", chapters=2, panels=2)
app = App(data, env={"GROK_HOME": str(data / "_grok-home")})
from recap import activity, claude_code, store  # noqa: E402 (after App: the app's import path)

# ---- Claude Code's stream: the words in it ----
stream = "\n".join(json.dumps(x) for x in [
    {"type": "system", "subtype": "init", "tools": ["Read"]},
    {"type": "assistant", "message": {"content": [
        {"type": "thinking", "thinking": "Read the pictures first."},
        {"type": "text", "text": "Reading the request."},
        {"type": "tool_use", "name": "Read", "input": {"file_path": "C:\\runs\\req_0001\\sheet_01.jpg"}}]}},
    {"type": "user", "message": {"content": [{"type": "tool_result", "content": [{"type": "image"}]}]}},
    {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "mcp__recap-studio__submit_answer",
                                                   "input": {"request": "r/req_0001",
                                                             "answer": {"scenes": [{"first_piece": 1}]}}}]}},
    {"type": "user", "message": {"content": [{"type": "tool_result", "is_error": True, "content": "FIX: no"}]}},
    {"type": "result", "subtype": "success", "is_error": False, "result": "All saved. My report."}])
check("a stream's words: the result's text", claude_code.stream_words(stream) == "All saved. My report.")
signed_out = "\n".join(json.dumps(x) for x in [
    {"type": "assistant", "message": {"content": [{"type": "text", "text": "Not logged in · Please run /login"}]}},
    {"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in · Please run /login"}])
words = claude_code.stream_words(signed_out)
check("a signed-out stream still reads as the sign-in trouble", claude_code.TROUBLE["login"].search(words), words)
check("no result: what it said along the way, with a line that isn't the stream's",
      claude_code.stream_words('crashed: out of memory\n{"type": "assistant", "message": {"content": '
                               '[{"type": "text", "text": "Halfway."}]}}') == "crashed: out of memory\nHalfway.")

# ---- a Claude Code run: its command, its notes ----
p = store.load(pid)
p["settings"].update(llm_provider="claude_code", claude_code_model="opus")
job = {"id": "t1", "cancel": False, "pause": False, "message": "", "project": pid}
run = claude_code.Run(job, p, launch=True)
run.cli = "claude"
cmd = run.command("go")
check("Claude Code's agents stream their steps", cmd[cmd.index("--output-format") + 1] == "stream-json"
      and "--verbose" in cmd, cmd)
ch = claude_code.Chapter({"id": "c0001", "name": "Chapter 1"})
run.chapters["Chapter 1"] = ch
log = run.dir / "agent_Chapter_1_1.log"
log.write_text(stream, encoding="utf-8")
ch.logs.append(log)
check("its report is the stream's words, not the stream", run._said(ch) == "All saved. My report.")
run.note("", "run", "Written by Claude Code (Opus)")
first = claude_code.next_request("Chapter 1", wait=0)
claude_code.next_request("Chapter 1", wait=0)
check("next_request with nothing to hand out says WAITING", first.startswith("WAITING"), first)
r = run._new_request(ch)
r.check = lambda data: None if len(data["scenes"]) == 2 else "scenes must cover pieces 1-2"
r.state = "open"
r.reading = "Read these."
said = claude_code.next_request("Chapter 1", wait=0)
back = run.submit(r, {"scenes": [{"first_piece": 1, "last_piece": 2, "narration": "One two."}], "summary": "s"})
taken = run.submit(r, json.dumps({"scenes": [{"first_piece": 1, "last_piece": 1, "narration": "Night fell."},
                                             {"first_piece": 2, "last_piece": 2, "narration": "She ran."}],
                                  "summary": "She ran at night."}))
check("an answer sent back, then taken", back.startswith("FIX") and taken.startswith("SAVED"), (back, taken))
notes = [json.loads(x) for x in (run.dir / "activity.jsonl").read_text(encoding="utf-8").splitlines()]
told = [n["text"] for n in notes if n["kind"] == "told"]
check("next_request's answers noted once each, without the run's id",
      told == ["next_request: WAITING: nothing new yet (the chapter before yours may still be being written). "
               "Call next_request again.", "next_request: NEXT req_0001"], told)
check("the answers noted: sent back with why, then taken, with their size",
      [n["kind"] for n in notes if n["kind"] in ("sent back", "taken")] == ["sent back", "taken"]
      and "scenes must cover pieces 1-2" in next(n["text"] for n in notes if n["kind"] == "sent back")
      and "2 scenes, 4 words" in next(n["text"] for n in notes if n["kind"] == "taken"), notes)
check("the writer noted first", notes[0] == {**notes[0], "chapter": "", "kind": "run",
                                             "text": "Written by Claude Code (Opus)"}, notes[0])

# ---- the run as the window shows it ----
v = activity.view(pid, run.id)
c1 = next(c for c in v["chapters"] if c["name"] == "Chapter 1")
kinds = [s["kind"] for s in c1["steps"]]
check("a live run, by its writer, its steps from Claude Code's stream",
      v["live"] and v["writer"] == "Claude Code (Opus)" and v["steps_from"] == "Claude Code's stream", v)
check("Claude Code's steps: thinking, what it said, the tools (a file by its name), what came back",
      kinds == ["thinking", "said", "tool", "result", "tool", "error"]
      and c1["steps"][2]["text"] == "Read sheet_01.jpg" and c1["steps"][3]["text"] == "[picture]"
      and c1["steps"][4]["text"] == "submit_answer (r/req_0001, 1 scenes)", c1["steps"])
check("what it wrote: the request taken, its scenes and summary, sent back once before",
      c1["answers"] == [{"request": "req_0001", "state": "taken", "sent_back": 1, "other": "",
                         "summary": "She ran at night.", "scenes": [{"pieces": "1", "text": "Night fell."},
                                                                     {"pieces": "2", "text": "She ran."}]}],
      c1["answers"])
check("the chapter's own notes", [n["kind"] for n in c1["notes"]] == ["told", "told", "sent back", "taken"],
      c1["notes"])
check("the chapters in the project's order", [c["name"] for c in v["chapters"]][:1] == ["Chapter 1"], v["chapters"])

# ---- a Grok run: its steps from grok's records ----
time.sleep(1.1)  # (a run's id is the second it started)
p["settings"].update(llm_provider="grok", grok_model="")
run2 = claude_code.Run(job, p, launch=True)
run2.note("", "run", "Written by Grok (grok's default)")
ch2 = claude_code.Chapter({"id": "c0002", "name": "Chapter 2"})
ch2.state = "writing"
ch2.proc = type("Alive", (), {"poll": lambda self: None, "terminate": lambda self: None})()
run2.chapters["Chapter 2"] = ch2
session = data / "_grok-home" / "sessions" / quote(str(run2.dir), safe="") / "01a2-sess"
session.mkdir(parents=True)
started = time.time() - 90
(session / "summary.json").write_text(json.dumps({"session_summary": "Night Ward Chapter 2",
                                                  "created_at": "2026-12-10T22:46:38Z"}), encoding="utf-8")
rows = [{"type": "system", "content": "You are Grok."},
        {"type": "user", "content": [{"type": "text", "text": "<user_info>OS</user_info>"}]},
        {"type": "user", "content": [{"type": "text", "text": 'Your chapter: "Chapter 2" of "Night Ward". Start.'}]},
        {"type": "reasoning", "summary": [{"type": "summary_text", "text": "Fetch the request first."}],
         "encrypted_content": "zzz"},
        {"type": "assistant", "content": "Fetching it.", "tool_calls": [{"id": "c1", "name": "use_tool", "arguments":
         json.dumps({"tool_name": "recap-studio__next_request", "tool_input": {"chapter": "Chapter 2"}})}]},
        {"type": "tool_result", "tool_call_id": "c1", "content": "NEXT r/req_0001\nRead these."},
        {"type": "assistant", "content": "", "tool_calls": [{"id": "c2", "name": "read_file", "arguments":
         json.dumps({"target_file": "E:\\x\\req_0001\\sheet_01.jpg"})}]},
        {"type": "tool_result", "tool_call_id": "c2", "content": "Read image file: sheet_01.jpg",
         "images": ["AAAA"]}]
(session / "chat_history.jsonl").write_text("\n".join(json.dumps(x) for x in rows) + "\n", encoding="utf-8")
stamp = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000Z"  # noqa: E731
events = [{"ts": stamp(started - 5), "type": "mcp_init_completed"},
          {"ts": stamp(started - 3), "type": "mcp_tool_call_started", "tool_name": "next_request"},
          {"ts": stamp(started - 2), "type": "mcp_tool_call_completed", "tool_name": "next_request"},
          {"ts": stamp(started), "type": "phase_changed", "phase": "streaming_reasoning"},
          {"ts": stamp(started + 30), "type": "phase_changed", "phase": "streaming_reasoning"}]
(session / "events.jsonl").write_text("\n".join(json.dumps(x) for x in events) + "\n", encoding="utf-8")
v2 = activity.view(pid, run2.id)
c2 = next(c for c in v2["chapters"] if c["name"] == "Chapter 2")
check("a Grok run's steps come from grok's records", v2["steps_from"] == "grok's records of each agent"
      and v2["writer"] == "Grok (grok's default)", v2)
check("grok's steps: its reasoning's summary, what it said, the app's tool by its short name, a picture",
      [s["kind"] for s in c2["steps"]] == ["thinking", "said", "tool", "result", "tool", "result"]
      and c2["steps"][2]["text"] == "next_request (Chapter 2)" and c2["steps"][4]["text"] == "read_file sheet_01.jpg"
      and c2["steps"][5]["text"].endswith("[picture]") and "AAAA" not in json.dumps(c2), c2["steps"])
check("what it's doing now: thinking, since the phase began (not since it was said again)",
      c2["now"] == "Thinking" and abs(c2["since"] - started) < 2, (c2["now"], c2["since"], started))
with open(session / "chat_history.jsonl", "a", encoding="utf-8") as f:  # it goes on: read on from where it was
    f.write(json.dumps({"type": "assistant", "content": "Drafting now.", "tool_calls": []}) + "\n")
later = next(c for c in activity.view(pid, run2.id)["chapters"] if c["name"] == "Chapter 2")
check("a step added later shows on the next look", later["steps"][-1] == {"kind": "said", "text": "Drafting now."},
      later["steps"][-2:])

# ---- a Devin run: its steps from the agents' exports ----
time.sleep(1.1)
p["settings"].update(llm_provider="devin", devin_model="swe-2-1-medium")
run3 = claude_code.Run(job, p, launch=True)
run3.note("", "run", "Written by Devin (SWE 2.1 Medium)")
ch3 = claude_code.Chapter({"id": "c0003", "name": "Chapter 1"})
ch3.state = "writing"
ch3.proc = type("Alive", (), {"poll": lambda self: None, "terminate": lambda self: None})()
run3.chapters["Chapter 1"] = ch3
log3 = run3.dir / "agent_Chapter_1_1.log"
log3.write_text("All saved.\n", encoding="utf-8")
atif = {"schema_version": "1", "steps": [
    {"step_id": 1, "source": "system", "message": "You are Devin."},
    {"step_id": 2, "source": "agent", "message": "", "reasoning_content": "First the request.",
     "tool_calls": [{"tool_call_id": "c1", "function_name": "mcp_call_tool",
                     "arguments": {"server_name": "recap-studio", "tool_name": "next_request",
                                   "arguments": {"chapter": "Chapter 1"}}}],
     "observation": {"results": [{"source_call_id": "c1", "content": "NEXT r/req_0001"}]}},
    {"step_id": 3, "source": "agent", "message": "Reading the sheets.", "reasoning_content": "",
     "tool_calls": [{"tool_call_id": "c2", "function_name": "read", "arguments": {"file_path": "E:\\x\\sheet_01.jpg"}}],
     "observation": {"results": [{"source_call_id": "c2", "content": "[image]"}]}}]}
(run3.dir / "agent_Chapter_1_1.atif.json").write_text(json.dumps(atif), encoding="utf-8")
v3 = activity.view(pid, run3.id)
c3 = next(c for c in v3["chapters"] if c["name"] == "Chapter 1")
check("a Devin run's steps come from the agents' exports", v3["steps_from"] == "devin's export of each agent"
      and v3["writer"] == "Devin (SWE 2.1 Medium)", v3)
check("devin's steps: its reasoning, the app's tool by its short name, a file by its name, what came back",
      [s["kind"] for s in c3["steps"]] == ["thinking", "tool", "result", "said", "tool", "result"]
      and c3["steps"][0]["text"] == "First the request." and c3["steps"][1]["text"] == "next_request (Chapter 1)"
      and c3["steps"][4]["text"] == "read sheet_01.jpg", c3["steps"])

# ---- a run from before the notes, and a thumbnail redraw ----
old = store.project_dir(pid) / "claude_code" / "20200101-000000"
old.mkdir(parents=True)
(old / "brief.md").write_text("brief", encoding="utf-8")
(old / "agent_Chapter_1_1.log").write_text("Wrote the chapter. All fine.\n", encoding="utf-8")
(old / "reports.md").write_text("## Chapter 1 (done)\n\nWrote the chapter. All fine.\n\n", encoding="utf-8")
vo = activity.view(pid, "20200101-000000")
check("an older run: its writer guessed, its chapter from its log, how it ended from the reports",
      vo["writer"] == "Claude Code" and not vo["live"] and [(c["name"], c["state"]) for c in vo["chapters"]]
      == [("Chapter 1", "done")] and vo["chapters"][0]["steps"] == [{"kind": "said", "text":
                                                                    "Wrote the chapter. All fine."}], vo)
redraw = store.project_dir(pid) / "claude_code" / "20200101-000001-redraw"
redraw.mkdir(parents=True)
(redraw / "recap-painter.md").write_text("painter", encoding="utf-8")
(redraw / "agent.log").write_text("Made the picture.\n", encoding="utf-8")
vr = activity.view(pid, "20200101-000001-redraw")
check("a redraw: one agent, what it printed", vr["kind"] == "Thumbnail redraw" and vr["writer"] == "Grok"
      and [c["name"] for c in vr["chapters"]] == ["Thumbnail redraw"]
      and vr["chapters"][0]["steps"][0]["text"] == "Made the picture.", vr)

# ---- the routes ----
runs = app.get(f"/api/projects/{pid}/ai-runs").json()
check("the runs, newest first, with what each was and who wrote it",
      [r["id"] for r in runs] == [run3.id, run2.id, run.id, "20200101-000001-redraw", "20200101-000000"]
      and runs[0]["writer"] == "Devin (SWE 2.1 Medium)" and runs[0]["live"] and runs[1]["kind"] == "Script"
      and runs[3]["kind"] == "Thumbnail redraw" and not runs[4]["live"], runs)
r = app.get(f"/api/projects/{pid}/ai-activity")
check("with no run named: the newest", r.status_code == 200 and r.json()["run"] == run3.id, r.text[:300])
check("a run by its id", app.get(f"/api/projects/{pid}/ai-activity", params={"run": run.id}).json()["run"] == run.id)
for bad in ("../../settings", "20990101-000000", "x"):
    r = app.get(f"/api/projects/{pid}/ai-activity", params={"run": bad})
    check(f"no such run ({bad}): 404", r.status_code == 404, r.text[:200])
empty = make_project(data, "Empty", chapters=1, panels=1)
r = app.get(f"/api/projects/{empty}/ai-activity")
check("a project nothing has written for: 404 that says so", r.status_code == 404
      and "No AI has written" in r.json()["detail"], r.text[:200])
check("its runs: none", app.get(f"/api/projects/{empty}/ai-runs").json() == [])

run.close()
run2.close()
done()
