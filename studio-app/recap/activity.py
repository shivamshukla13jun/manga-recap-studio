"""Watch the AI: what a writer run's agents are doing and writing, for the AI activity window (the server's
/api/projects/{pid}/ai-runs and /ai-activity).

Read-only. A run is a folder in <project>\\claude_code (claude_code.Run): its activity.jsonl (what went on between
the app and the agents: requests handed out, answers taken or sent back, agents started and stopped), each agent's
log, and the requests with their answers. What an agent thinks and does along the way comes from the writer itself:
Claude Code's log is its stream (--output-format stream-json), and grok keeps a record of each agent in its own
folder (~/.grok/sessions/<the run's folder>/<session>: the reasoning's summaries, every tool call and its result).
Antigravity's log is only what it prints. Pictures are never sent: a picture an agent opened shows as [picture]."""
import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

from . import claude_code, store

RUN_ID = re.compile(r"\d{8}-\d{6}(?:-[a-z]+)?")
KINDS = {"": "Script", "names": "Suggest names", "title": "Title", "translation": "Translation",
         "redraw": "Thumbnail redraw"}
SAID_MAX, RESULT_MAX = 1500, 500   # characters kept of what an agent says, and of a tool's result
ITEMS_MAX = 250                    # the latest steps kept for each agent
CHAPTER = re.compile(r'Your (?:chapter|job): "(.+?)" of "')
PHASES = {"waiting_for_model": "Waiting for the model", "streaming_reasoning": "Thinking",
          "streaming_content": "Writing", "streaming_text": "Writing", "tool_execution": "Using a tool"}


def _folder(pid: str) -> Path:
    return store.project_dir(pid) / "claude_code"


def _when(run_id: str) -> float:
    try:
        return datetime.strptime(run_id[:15], "%Y%m%d-%H%M%S").timestamp()
    except ValueError:
        return 0.0


def _short(text, limit: int) -> str:
    text = str(text).strip()
    return text if len(text) <= limit else text[:limit].rstrip() + " …"


def _notes(d: Path) -> list[dict]:
    try:
        lines = (d / "activity.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            n = json.loads(line)
        except ValueError:
            continue
        if isinstance(n, dict) and "text" in n:
            out.append({"t": n.get("t", 0), "chapter": n.get("chapter", ""), "kind": n.get("kind", ""),
                        "text": _short(n["text"], 800)})
    return out


def _writer(d: Path, notes: list[dict]) -> str:
    said = next((n["text"] for n in notes if n["kind"] == "run"), "")
    if said:
        return said.removeprefix("Written by ")
    if (d / "agy_settings.json").exists() or (d / ".agents").is_dir():
        return "Antigravity"
    if (d / "recap-writer.md").exists() or (d / "recap-painter.md").exists():
        return "Grok"
    if (d / "brief.md").exists():
        return "Claude Code"
    return ""


def _live(run_id: str) -> "claude_code.Run | None":
    run = claude_code.RUNS.get(run_id)
    return run if run is not None and not run.finished else None


def runs(pid: str) -> list[dict]:
    """The project's writer runs, newest first: id, what it was for, when, who wrote it, whether it's going on."""
    root = _folder(pid)
    if not root.is_dir():
        return []
    found = sorted((x for x in root.iterdir() if x.is_dir() and RUN_ID.fullmatch(x.name)), key=lambda x: x.name,
                   reverse=True)[:40]
    return [{"id": d.name, "kind": KINDS.get(d.name[16:], d.name[16:]), "when": _when(d.name),
             "writer": _writer(d, _notes(d)), "live": _live(d.name) is not None} for d in found]


# ---- reading a growing file -------------------------------------------------------------------------------------
# An agent's log and grok's records grow while it works and are asked for every few seconds, so each is read from
# where the last read stopped: (size read, its rows so far) by path.

_cache: dict[str, tuple[int, list]] = {}
_cache_lock = threading.Lock()


def _rows(path: Path) -> list:
    """A JSON-lines file's rows (a line that isn't JSON comes as its text), read on from where the last read
    stopped; read again from the start if it shrank."""
    key = str(path)
    try:
        size = path.stat().st_size
    except OSError:
        return []
    with _cache_lock:
        done, rows = _cache.get(key, (0, []))
    if size < done:
        done, rows = 0, []
    if size > done:
        with open(path, "rb") as f:
            f.seek(done)
            chunk = f.read(size - done)
        end = chunk.rfind(b"\n") + 1  # only whole lines: the last one may still be being written
        rows = list(rows)
        for line in chunk[:end].decode("utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                rows.append(line)
        done += end
        with _cache_lock:
            if len(_cache) > 200:
                _cache.clear()
            _cache[key] = (done, rows)
    return rows


def _tail(path: Path, size: int = 65536) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - size))
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


# ---- what an agent did: steps of {kind, text} -----------------------------------------------------------------
# kind: thinking (its reasoning, or grok's summary of it), said (what it wrote out), tool (a call), result (what came
# back), error (a call that failed), try (a new agent for the same chapter)

def _tool_text(name: str, args) -> str:
    """A tool call in a few words: the app's tools by their short names, a file by its name."""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return _short(f"{name} {args}", 300)
    args = args if isinstance(args, dict) else {}
    if name == "use_tool":  # grok's way to call an MCP tool
        name, args = str(args.get("tool_name", "use_tool")), args.get("tool_input") or {}
    name = re.sub(r"^(?:mcp__)?recap-studio(?:__)?", "", name) or name
    if name in ("next_request",):
        return f"next_request ({args.get('chapter', '')})"
    if name == "submit_answer":
        answer = args.get("answer")
        if isinstance(answer, str):
            try:
                answer = json.loads(answer)
            except ValueError:
                pass
        scenes = answer.get("scenes") if isinstance(answer, dict) else None
        return f"submit_answer ({args.get('request', '')}" + (f", {len(scenes)} scenes)" if isinstance(scenes, list)
                                                              else ")")
    path = args.get("target_file") or args.get("file_path") or args.get("path") or args.get("AbsolutePath")
    if path:
        return f"{name} {Path(str(path)).name}"
    if name == "search_tool":
        return f"search_tool ({args.get('query', '')})"
    if not args:
        return name
    return _short(f"{name} {json.dumps(args, ensure_ascii=False)}", 300)


def _result_text(content) -> str:
    if isinstance(content, list):
        parts = []
        for b in content:
            if isinstance(b, dict) and b.get("type") in ("image", "image_url", "input_image"):
                parts.append("[picture]")
            elif isinstance(b, dict):
                parts.append(str(b.get("text", "")))
            else:
                parts.append(str(b))
        content = " ".join(p for p in parts if p)
    return _short(content, RESULT_MAX)


def _grok_steps(rows: list) -> list[dict]:
    steps = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        kind = r.get("type")
        if kind == "reasoning":
            text = " ".join(str(s.get("text", "")) for s in r.get("summary") or [] if isinstance(s, dict)).strip()
            if text:
                steps.append({"kind": "thinking", "text": _short(text, SAID_MAX)})
        elif kind == "assistant":
            if str(r.get("content") or "").strip():
                steps.append({"kind": "said", "text": _short(r["content"], SAID_MAX)})
            for call in r.get("tool_calls") or []:
                if isinstance(call, dict):
                    steps.append({"kind": "tool", "text": _tool_text(str(call.get("name", "")), call.get("arguments"))})
        elif kind == "tool_result":
            text = _result_text(r.get("content"))
            if r.get("images"):
                text = (text + " [picture]").strip()
            bad = re.search(r"(?i)permission required|denied|not allowed|error:", text[:200])
            steps.append({"kind": "error" if bad else "result", "text": text})
    return steps


def _claude_steps(rows: list) -> list[dict]:
    """Claude Code's stream (--output-format stream-json --verbose); a line that isn't the stream's comes as it is."""
    steps = []
    for r in rows:
        if isinstance(r, str):
            steps.append({"kind": "said", "text": _short(r, SAID_MAX)})
            continue
        if not isinstance(r, dict):
            continue
        kind, content = r.get("type"), (r.get("message") or {}).get("content")
        if kind == "assistant" and isinstance(content, list):
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "thinking" and str(b.get("thinking", "")).strip():
                    steps.append({"kind": "thinking", "text": _short(b["thinking"], SAID_MAX)})
                elif b.get("type") == "text" and str(b.get("text", "")).strip():
                    steps.append({"kind": "said", "text": _short(b["text"], SAID_MAX)})
                elif b.get("type") == "tool_use":
                    steps.append({"kind": "tool", "text": _tool_text(str(b.get("name", "")), b.get("input"))})
        elif kind == "user" and isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    steps.append({"kind": "error" if b.get("is_error") else "result",
                                  "text": _result_text(b.get("content"))})
        elif kind == "result" and r.get("is_error") and r.get("result"):
            steps.append({"kind": "error", "text": _short(r["result"], SAID_MAX)})
    return steps


def _devin_steps(rows: list) -> list[dict]:
    """devin's export (--export, the ATIF conversation: system, user and agent steps, each agent step with its
    reasoning, its tool calls and what came back). devin calls the app's tools through mcp_call_tool, by name."""
    steps = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        if str(r.get("reasoning_content") or "").strip():
            steps.append({"kind": "thinking", "text": _short(r["reasoning_content"], SAID_MAX)})
        if r.get("source") == "agent" and str(r.get("message") or "").strip():
            steps.append({"kind": "said", "text": _short(r["message"], SAID_MAX)})
        for call in r.get("tool_calls") or []:
            if not isinstance(call, dict):
                continue
            name, args = str(call.get("function_name", "")), call.get("arguments")
            if name == "mcp_call_tool" and isinstance(args, dict):  # (by server and tool name, as grok's use_tool)
                name, args = str(args.get("tool_name", "mcp_call_tool")), args.get("arguments") or {}
            elif name == "mcp_list_tools":
                name, args = "list tools", {}
            steps.append({"kind": "tool", "text": _tool_text(name, args)})
        obs = r.get("observation")
        if isinstance(obs, dict):
            for res in obs.get("results") or []:
                if not isinstance(res, dict):
                    continue
                text = _result_text(res.get("content"))
                if not text or text == "[]":
                    continue
                bad = re.search(r"(?i)permission required|denied|not allowed|error:|failed", text[:200])
                steps.append({"kind": "error" if bad else "result", "text": text})
    return steps


def _atif(log: Path) -> list[dict]:
    """The agent step rows of the devin export beside this log (agent_X_1.atif.json); empty while it's mid-write."""
    f = log.parent / (log.stem + ".atif.json")
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data.get("steps") if isinstance(data, dict) and isinstance(data.get("steps"), list) else []


def _grok_sessions(d: Path) -> list[dict]:
    """grok's records of the agents that worked in run folder d, oldest first: {chapter, title, created, steps,
    now (what it's doing, from its latest event), last (when it last did anything)}."""
    root = claude_code.grok_home() / "sessions"
    want = str(d).lower()
    try:
        folders = [x for x in root.iterdir() if x.is_dir() and unquote(x.name).lower() == want]
    except OSError:
        return []
    out = []
    for f in folders:
        for s in f.iterdir():
            if not (s / "chat_history.jsonl").exists():
                continue
            try:
                summary = json.loads((s / "summary.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                summary = {}
            rows = _rows(s / "chat_history.jsonl")
            chapter = ""
            for r in rows[:8]:
                if isinstance(r, dict) and r.get("type") == "user":
                    m = CHAPTER.search(json.dumps(r.get("content"), ensure_ascii=False).replace('\\"', '"'))
                    if m:
                        chapter = m.group(1)
                        break
            phase, since, last, waiting = "", 0.0, 0.0, None
            for line in _tail(s / "events.jsonl").splitlines()[1:]:  # (the first line may be cut)
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                ts = _ts(e.get("ts"))
                last = max(last, ts)
                if e.get("type") == "phase_changed" and e.get("phase") != phase:  # (said again and again)
                    phase, since = e.get("phase") or "", ts
                elif e.get("type") == "mcp_tool_call_started":
                    waiting = (e.get("tool_name"), ts)
                elif e.get("type") == "mcp_tool_call_completed":
                    waiting = None
            now = PHASES.get(phase, phase.replace("_", " ").capitalize())
            if waiting:
                now, since = f"Waiting on {waiting[0]}", waiting[1]
            out.append({"chapter": chapter, "title": summary.get("session_summary") or "",
                        "created": _ts(summary.get("created_at")), "steps": _grok_steps(rows),
                        "now": now, "since": since, "last": last})
    return sorted(out, key=lambda x: x["created"])


def _ts(value) -> float:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


# ---- what it wrote --------------------------------------------------------------------------------------------

def _answers(d: Path) -> dict[str, list[dict]]:
    """Each chapter's requests in order, with the answer that came back: {request, state (taken, sent back, early or
    waiting), scenes [{pieces, text}] or other (JSON text, for names, titles and translations), summary}."""
    out: dict[str, list[dict]] = {}
    for req in sorted(d.glob("req_*")):
        try:
            chapter = (req / "chapter.txt").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        bad = sorted(req.glob("answer.bad_*.json"))
        f, state = ((req / "answer.json", "taken") if (req / "answer.json").exists()
                    else (bad[-1], "sent back") if bad
                    else (req / "answer.early.json", "early") if (req / "answer.early.json").exists()
                    else (None, "waiting"))
        part = {"request": req.name, "state": state, "scenes": [], "summary": "", "other": "",
                "sent_back": len(bad)}
        if f is not None:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
            if isinstance(data, dict) and isinstance(data.get("scenes"), list):
                for s in data["scenes"]:
                    if isinstance(s, dict):
                        a, b = s.get("first_piece"), s.get("last_piece")
                        part["scenes"].append({"pieces": f"{a}" if a == b else f"{a}-{b}",
                                               "text": str(s.get("narration", ""))})
                part["summary"] = str(data.get("summary") or "")
            elif data is not None:
                part["other"] = _short(json.dumps(data, ensure_ascii=False, indent=1), 6000)
        out.setdefault(chapter, []).append(part)
    return out


# ---- the whole run --------------------------------------------------------------------------------------------

def view(pid: str, run_id: str) -> dict:
    """Everything the AI activity window shows of one run: who writes it, the run's own notes, and each chapter
    (or job) with its state, what it's doing now, the app's notes, the agent's steps and what it wrote."""
    if not RUN_ID.fullmatch(run_id or ""):
        raise FileNotFoundError(run_id)
    d = _folder(pid) / run_id
    if not d.is_dir():
        raise FileNotFoundError(run_id)
    notes = _notes(d)
    run = _live(run_id)
    answers = _answers(d)
    names: list[str] = list(run.chapters) if run else []
    for n in notes:
        if n["chapter"] and n["chapter"] not in names:
            names.append(n["chapter"])
    for n in answers:
        if n not in names:
            names.append(n)
    logs: dict[str, list[Path]] = {}
    for log in sorted(d.glob("agent_*.log"), key=lambda p: (p.stem.rsplit("_", 1)[0], _try(p))):
        logs.setdefault(log.stem.rsplit("_", 1)[0].removeprefix("agent_"), []).append(log)
    if not names and not logs and (d / "agent.log").exists():  # a thumbnail redraw: one agent, one log
        names = [KINDS["redraw"]]
        logs[claude_code.slug(names[0])] = [d / "agent.log"]
    by_slug = {claude_code.slug(n): n for n in names}
    for s in logs:  # an agent whose chapter isn't named anywhere else (an older run): by its log's name
        if s not in by_slug:
            by_slug[s] = s.replace("_", " ")
            names.append(by_slug[s])
    try:  # in the project's chapter order (requests are made as chapters start, not in order)
        order = {c["name"]: i for i, c in enumerate(store.load(pid)["chapters"])}
        names.sort(key=lambda n: order.get(n, len(order)))
    except (KeyError, OSError, ValueError):
        pass
    writer = _writer(d, notes)
    grok = writer.startswith("Grok")
    sessions = _grok_sessions(d) if grok else []
    reports = _reports(d)
    now = time.time()
    chapters = []
    for name in names:
        mine = [n for n in notes if n["chapter"] == name]
        ch = run.chapters.get(name) if run else None
        state = ch.state if ch else next((n["kind"] for n in reversed(mine) if n["kind"] in ("done", "failed")),
                                         reports.get(name, "ended" if mine else ""))
        steps, doing, since, last = [], "", 0.0, 0.0
        agent_logs = logs.get(claude_code.slug(name), [])
        mine_sessions = [s for s in sessions if s["chapter"] == name] or (
            sessions if len(names) == 1 else [])
        if mine_sessions:
            for i, s in enumerate(mine_sessions, 1):
                if len(mine_sessions) > 1:
                    steps.append({"kind": "try", "text": f"Agent {i}"})
                steps += s["steps"]
            latest = mine_sessions[-1]
            last = latest["last"]
            if run and ch is not None and ch.proc is not None and ch.proc.poll() is None:
                doing, since = latest["now"], latest["since"]
        elif agent_logs:
            for i, log in enumerate(agent_logs, 1):
                if len(agent_logs) > 1:
                    steps.append({"kind": "try", "text": f"Agent {i}"})
                rows = _rows(log)
                if writer.startswith("Devin") and _atif(log):
                    steps += _devin_steps(_atif(log))
                elif writer.startswith("Claude Code") and any(isinstance(r, dict) for r in rows):
                    steps += _claude_steps(rows)
                else:  # what it printed (Antigravity, grok without its records, an older Claude Code run)
                    text = _tail(log, 20000).strip()
                    if text:
                        steps.append({"kind": "said", "text": _short(text[-6000:], 6000)})
            try:
                last = agent_logs[-1].stat().st_mtime
            except OSError:
                pass
        if not doing and run and ch is not None and ch.state == "writing" and last:
            doing, since = "Last step", last
        if not state and steps and not (run and ch is not None):  # (an older run that says nothing of how it ended)
            state = "ended"
        chapters.append({"name": name, "state": state, "detail": ch.detail if ch else "", "tries": max(
            len(agent_logs), len(mine_sessions)), "now": doing, "since": since, "last": last,
            "notes": mine, "steps": steps[-ITEMS_MAX:], "dropped": max(0, len(steps) - ITEMS_MAX),
            "answers": answers.get(name, [])})
    return {"run": run_id, "kind": KINDS.get(run_id[16:], run_id[16:]), "when": _when(run_id), "writer": writer,
            "live": run is not None, "now": now, "folder": str(d),
            "notes": [n for n in notes if not n["chapter"]], "chapters": chapters,
            "steps_from": ("grok's records of each agent" if grok and sessions
                           else "devin's export of each agent" if writer.startswith("Devin")
                           else "Claude Code's stream" if writer.startswith("Claude Code")
                           else "what the agent printed")}


def _try(log: Path) -> int:
    try:
        return int(log.stem.rsplit("_", 1)[1])
    except (IndexError, ValueError):
        return 0


def _reports(d: Path) -> dict[str, str]:
    """How each chapter ended, as reports.md heads it ("## Chapter 1 (done)"), for a run from before activity.jsonl."""
    try:
        text = (d / "reports.md").read_text(encoding="utf-8")
    except OSError:
        return {}
    return {m.group(1): m.group(2) for m in re.finditer(r"(?m)^## (.+) \((\w+)\)$", text)}
