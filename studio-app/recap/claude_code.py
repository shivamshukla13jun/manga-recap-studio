"""Claude Code as the script writer (Settings → Script writer → Claude Code): chapters are narrated, and the
character scan's groups named, by Claude Code agents on the user's Claude plan instead of through the API.

The app's own writer code (pipeline._api_chapter with claude.narrate, and naming.suggest) builds every request
exactly as it would for Claude, with a stand-in for the API client. Each request is saved as a folder (prompt.md
and the pictures on labelled sheets) under the project's claude_code\\<run> folder, and an agent gets it through
the app's MCP tools (mcp.py): next_request hands it over, and submit_answer checks the answer at once and gives
it to the app's code, which saves it as it would an API answer. All of it runs inside the app, which stays open.

The app starts one fresh agent per chapter (`claude -p`, the Claude Code command line, logged in to the user's
Claude account), a few chapters at a time, with the narration skill's brief as its instructions
(recap-studio-narration in .claude\\skills next to the app folder: a series' saved brief when there is one, else the
template). A Claude Code session can answer with its own agents instead (mcp.py's write_script, agents
"session"), as the skill describes.

Antigravity (Settings → Script writer → Antigravity) works the same way with Google's command line, `agy -p`, on
the user's Google AI plan (Gemini, or Claude where the plan has it). agy takes no per-run flags for its tools, so each
run's folder holds them: .agents\\mcp_config.json (the app's MCP server), .agents\\agents\\recap-writer.md (an agent
allowed only to read files, with the brief as its instructions) and agy_settings.json (for this run only: the app's
tools allowed; commands, writing files and the web denied; agy's Auto mode off). Nothing of the user's own agy
settings is changed, and the app never touches agy's sign-in.

Grok (Settings → Script writer → Grok) works the same way with xAI's Grok Build command line, `grok -p`, on the
user's SuperGrok or X Premium+ plan. Its flags hold the lockdown for the run: only the read_file tool, the app's two
writer tools allowed (anything else ends the run, as nobody is there to approve it), no subagents, web or memory.
The app's MCP server comes from the run folder's recap-writer.md (an agent file, which needs no folder trust), and
the environment turns off what grok would borrow from the user's Claude Code and Cursor setups (their MCP servers,
hooks, skills and rules). Nothing of the user's own grok settings is changed, and the app never touches its sign-in.

Devin (Settings → Script writer → Devin Desktop) works the same way with Cognition's Devin command line, `devin -p`,
on the user's Devin plan — its credits, with free and paid models to pick from. The run's folder holds what its
agents work from: AGENTS.md (the brief, which devin reads at every session's start), and in its .devin folder the
app's MCP server (mcp_config.local.json) and the run's permissions (config.local.json: reading files and the app's
tools allowed without asking; commands and writing files denied). Nothing of the user's own devin settings is
changed, and the app never touches its sign-in.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

from . import auth, claude, panels, pipeline, scenes, script, store, system

SERVER = "recap-studio"   # the MCP server's name: its tools are mcp__recap-studio__<tool> in Claude Code
MODEL_ID = "claude-code"  # what claude.ask is told the model is (the agents' model is the setting below)
MODELS = [("opus", "Opus"), ("sonnet", "Sonnet")]  # Claude Code's names for the latest of each
NAMES = "character names"  # the "chapter" the naming agent asks for
TITLE = "youtube title"  # and the title's
TRANSLATION = "translation"  # and the translating agent's (a raw comic's text, chapter by chapter)
HOOK = "opening hook"  # and the hook's (the video's spoken opening tease, hook.py)
# the narration skill: inside the app's folder when installed or cloned from GitHub, next to it in the dev setup
SKILL = next((d for d in (store.ROOT / ".claude" / "skills" / "recap-studio-narration",
                          store.ROOT.parent / ".claude" / "skills" / "recap-studio-narration") if d.is_dir()),
             store.ROOT / ".claude" / "skills" / "recap-studio-narration")
NO_WINDOW = system.NO_WINDOW  # the app runs without a console: no flashing windows
WAIT_LIMIT = 120          # longest a next_request call waits for something new, in seconds
HELPER_WAIT = 30 * 60     # longest a helper ask (names, title, translation, hook) waits for an answer
COL_W, SHEET_H, COLS, GAP, BAND = 380, 1500, 4, 14, 28  # picture sheets: column width, height, columns, gaps
DRAFT_HEAD = ("The story so far isn't here yet: the chapter before this one is still being written. Read the pictures "
              "and draft your scenes now. When it's here, next_request says READY with it, and it's added here.")
# what an agent's last words say when it stopped for something the user has to fix
TROUBLE = {
    # (an expired sign-in that can't be renewed says "Failed to authenticate: this login reached its time limit
    # and cannot be renewed. Run `claude auth login`...")
    "login": re.compile(r"(?i)not logged in|please run /login|/login|invalid api key|authentication_error|"
                        r"oauth token has expired|failed to authenticate|claude auth login"),
    "limit": re.compile(r"(?i)usage limit|limit reached|hit your limit|out of extra usage|credit balance|"
                        r"rate_limit_error"),
}
PAUSE = {
    "missing": ("Paused: Claude Code wasn't found on this computer. Install it (claude.com/code) or the Claude "
                "desktop app, then press Resume."),
    "login": ("Paused: Claude Code isn't logged in. In Settings → Script writer, press Log in to Claude Code and "
              "finish in the browser, then press Resume."),
    "limit": ("Paused: your Claude plan's usage limit was reached ({detail}). Press Resume once it resets, or switch "
              "writers in Settings → Script writer."),
}

# the writers whose agents work through this module: Claude Code, Antigravity (Google's agy command line), Grok
# (xAI's grok command line) and Devin (Cognition's devin command line)
WRITERS = ("claude_code", "antigravity", "grok", "devin")
AGY_AGENT = "recap-writer"
AGY_TOOLS = ["view_file"]  # the request's files (list_dir is a name agy no longer uses); the app's MCP tools come from .agents\mcp_config.json
# for one run only (--settings): the app's tools allowed without asking; commands, writing and the web denied (deny
# rules hold in every mode); Auto mode off, so nothing else is approved on its own. The agent's tool list leaves out
# web search, the browser, subagents and images, which no permission covers.
AGY_SETTINGS = {"agentMode": "", "toolPermission": "request-review",
                "permissions": {"allow": [f"mcp({SERVER}/*)"],
                                "deny": ["command(*)", "write_file(*)", "read_url(*)", "execute_url(*)"]}}
AGY_TROUBLE = {
    "login": re.compile(r"(?i)authentication required|not signed in|unauthenticated|sign in again|please sign in|"
                        r"login required|reauthenticate|invalid_grant"),
    "limit": re.compile(r"(?i)resource_exhausted|quota exceeded|exceeded your|rate limit|usage limit|limit reached|"
                        r"out of credits"),
}
AGY_PAUSE = {
    "missing": ("Paused: Antigravity's command line (agy) wasn't found on this computer. Install it "
                "(antigravity.google/download), sign in once by running agy, then press Resume."),
    "login": ("Paused: Antigravity isn't signed in. In Settings → Script writer, press Sign in to Antigravity and "
              "finish in the browser, then press Resume."),
    "limit": ("Paused: your Google AI plan's usage limit was reached ({detail}). Press Resume once it resets, or "
              "switch writers in Settings → Script writer."),
}
GROK_AGENT = "recap-writer"
GROK_TOOLS = ["read_file"]  # the request's files; the app's tools come from the agent file's mcpServers
# the app's tools an agent may call: a headless grok can't ask, so any other tool ends its run
GROK_ALLOW = [f"MCPTool({SERVER}__next_request)", f"MCPTool({SERVER}__submit_answer)"]
# what grok would otherwise take from the member's Claude Code and Cursor setups (MCP servers, hooks, skills, rules),
# its memory across sessions, its managed MCP servers and its own update check: off for the app's runs
GROK_RUN_ENV = {"GROK_MEMORY": "0", "GROK_MANAGED_MCPS_ENABLED": "0", "GROK_DISABLE_AUTOUPDATER": "1",
                **{f"GROK_{v}_{c}_ENABLED": "0" for v in ("CLAUDE", "CURSOR")
                   for c in ("AGENTS", "HOOKS", "MCPS", "RULES", "SKILLS")}}
GROK_TROUBLE = {
    # (signed out: "Not signed in. To authenticate without a browser, run: grok login --device-code")
    "login": re.compile(r"(?i)not signed in|not authenticated|grok login|authentication failed|sign in again|"
                        r"session expired|unauthorized"),
    "limit": re.compile(r"(?i)rate limit|usage limit|limit reached|too many requests|quota|out of credits|"
                        r"insufficient credits|resource.exhausted"),
}
GROK_PAUSE = {
    "missing": ("Paused: Grok's command line (grok, xAI's Grok Build) wasn't found on this computer. Install it "
                "(x.ai/cli), sign in once with grok login, then press Resume."),
    "login": ("Paused: Grok isn't signed in. In Settings → Script writer, press Sign in to Grok and finish in the "
              "browser, then press Resume."),
    "limit": ("Paused: your Grok plan's usage limit was reached ({detail}). Press Resume once it resets, or switch "
              "writers in Settings → Script writer."),
}
DEVIN_TROUBLE = {
    "login": re.compile(r"(?i)not logged in|auth login|authentication required|invalid (token|api key)|"
                        r"session expired|unauthorized"),
    "limit": re.compile(r"(?i)out of credits|insufficient credits|credit balance|rate limit|usage limit|"
                        r"limit reached|quota exceeded|out of acu"),
    # verified against devin 3000.18: claude-haiku answered "Error: Upgrade to Pro to access this model", and
    # swe-2-flash read a picture sheet as "Images not shown since the current model does not support them"
    "pro": re.compile(r"(?i)upgrade to pro"),
    "vision": re.compile(r"(?i)images not shown|does not support (them|images)|cannot (see|read|view) images"),
}
DEVIN_PAUSE = {
    "missing": ("Paused: Devin's command line wasn't found on this computer. It comes with Devin Desktop "
                "(devin.ai); install or open that once, then press Resume."),
    "login": ("Paused: Devin isn't signed in. In Settings → Script writer, press Sign in to Devin and finish in "
              "the browser, then press Resume."),
    "limit": ("Paused: your Devin plan's credits ran out or its limit was reached ({detail}). Press Resume once it "
              "resets, or switch writers in Settings → Script writer."),
    "pro": ("Paused: this model isn't in your Devin plan (devin says: upgrade to Pro). Pick one of the free SWE "
            "models in Settings → Script writer, then press Resume."),
    "vision": ("Paused: this model can't see the chapter's pictures — SWE Flash and the cheap open models are "
               "text-only. Pick a model that sees (the free SWE-2 and SWE-2.1 models do) in Settings → "
               "Script writer, then press Resume."),
}
# the models offered when `devin models` can't be read (not signed in): its families, the cheap ones first
DEVIN_MODELS = [("swe", "SWE — fast, the cheapest"), ("adaptive", "Adaptive — picks a model itself"),
                ("sonnet", "Claude Sonnet"), ("opus", "Claude Opus — the dearest"), ("gpt", "GPT — the dearest"),
                ("gemini", "Gemini"), ("deepseek", "DeepSeek — cheap"), ("kimi", "Kimi — cheap"), ("glm", "GLM — cheap")]

RUNS: dict[str, "Run"] = {}  # run id -> run, the latest few kept so late agents still hear how it ended
_status = {"at": 0.0, "value": None}
_agy_status = {"at": 0.0, "value": None}
_grok_status = {"at": 0.0, "value": None}
_devin_status = {"at": 0.0, "value": None}


def agent_writer(settings: dict) -> bool:
    """Whether the project's script writer is one whose agents work through this module."""
    return settings.get("llm_provider") in WRITERS


class AgentGone(Exception):
    """A chapter's agent stopped before its chapter was saved, twice."""


class ToolError(Exception):
    """An MCP tool call that can't be done: the message is shown to the agent."""


# ---- the claude command ----------------------------------------------------------

def _newest(paths) -> str | None:
    def version(p):
        return tuple(int(x) for x in re.findall(r"\d+", str(p))[-3:])
    found = sorted((p for p in paths if p.is_file()), key=version)
    return str(found[-1]) if found else None


def find_cli() -> str | None:
    """The claude command: on PATH, from Claude Code's own installer, or the copy inside the Claude desktop app
    (the newest version there). On Linux, a menu-started app may not have ~/.local/bin or npm's folders on PATH, so
    those are looked in too."""
    found = shutil.which("claude")
    if found:
        return found
    home = Path.home()
    if not system.WINDOWS:
        for p in (home / ".local/bin/claude", home / ".claude/local/claude", home / ".npm-global/bin/claude",
                  home / ".bun/bin/claude", home / ".volta/bin/claude", Path("/usr/local/bin/claude"),
                  Path("/usr/bin/claude")):
            if p.is_file() and os.access(p, os.X_OK):
                return str(p)
        return _newest(home.glob(".nvm/versions/node/*/bin/claude"))
    native = home / ".local" / "bin" / "claude.exe"
    if native.exists():
        return str(native)
    bundled = Path(os.environ.get("APPDATA", "")) / "Claude" / "claude-code"

    def version(exe):
        try:
            return tuple(int(x) for x in exe.parent.parent.name.split("."))
        except ValueError:
            return ()
    exes = sorted(bundled.glob("*/*/claude.exe"), key=version) if bundled.is_dir() else []
    return str(exes[-1]) if exes else None


def _env() -> dict:
    """The agents' environment: no API key or address from the environment (they run on the Claude plan, with
    Claude Code's own login), and nothing from a Claude Code session the app may have been started from."""
    return {k: v for k, v in os.environ.items()
            if not k.startswith("ANTHROPIC_") and not (k.startswith("CLAUDE") and k != "CLAUDE_CONFIG_DIR")}


def status(refresh: bool = False) -> dict:
    """Whether Claude Code is on this computer and logged in (asked at most once a minute unless refresh)."""
    if not refresh and _status["value"] and time.time() - _status["at"] < 60:
        return _status["value"]
    cli = find_cli()
    out = {"found": bool(cli), "path": cli or "", "version": "", "logged_in": False, "method": "",
           "models": [{"id": m, "name": n} for m, n in MODELS], "skill": SKILL.is_dir()}
    if cli:
        try:
            r = subprocess.run([cli, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=30, env=_env(), creationflags=NO_WINDOW)
            out["version"] = (r.stdout.strip().split() or [""])[0]
            r = subprocess.run([cli, "auth", "status"], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=30, env=_env(), creationflags=NO_WINDOW)
            info = json.loads(r.stdout)
            out["logged_in"] = bool(info.get("loggedIn"))
            out["method"] = info.get("authMethod") or ""
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            out["error"] = str(e)[:200]
    _status.update(at=time.time(), value=out)
    return out


def login() -> dict:
    """Open a console window (a terminal on Linux) running `claude auth login`, which opens the browser to sign in
    to the Claude account. Without a terminal to open, "command" is what to run."""
    cli = find_cli()
    if not cli:
        raise RuntimeError("Claude Code wasn't found on this computer.")
    cmd = [cli, "auth", "login"]
    started = not system.SERVER and system.in_terminal(cmd, env=_env())  # (a server's screen is nobody's)
    _status["value"] = None
    return {"started": started, "command": " ".join(f'"{c}"' if " " in c else c for c in cmd)}


def app_url() -> str:
    """The running app's address, from data\\app.json (written when the app starts)."""
    try:
        info = json.loads((store.DATA_ROOT / "app.json").read_text(encoding="utf-8"))
        return f"http://{info.get('host') or '127.0.0.1'}:{int(info['port'])}"
    except (OSError, ValueError, KeyError) as e:
        raise RuntimeError("The app's address isn't known (data\\app.json): start Recap Studio first.") from e


# ---- the agy command (Antigravity) -------------------------------------------------------

def find_agy() -> str | None:
    """agy: on PATH, or where Google's installer puts it (Windows: %LOCALAPPDATA%\\agy\\bin)."""
    found = shutil.which("agy")
    if found:
        return found
    home = Path.home()
    if system.WINDOWS:
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        places = [local / "agy" / "bin" / "agy.exe"]
    else:
        places = [home / ".local/bin/agy", home / ".agy/bin/agy", Path("/usr/local/bin/agy")]
    return next((str(p) for p in places if p.is_file()), None)


def _agy_env() -> dict:
    """agy's environment: the member's own (on Linux without what the AppImage's Python set for itself)."""
    return dict(os.environ) if system.WINDOWS else system.outside_env()


def _agy(cli, *args, timeout=60) -> subprocess.CompletedProcess:
    return subprocess.run([cli, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=_agy_env(), stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def parse_agy_usage(text: str) -> list[dict]:
    """`agy usage`: one line per limit, tab-separated: who (Gemini Models), which limit, how much is left, when it
    resets."""
    out = []
    for line in text.splitlines():
        parts = [x.strip() for x in line.split("\t")]
        if len(parts) >= 3 and parts[2].endswith("%"):
            out.append({"models": parts[0], "limit": parts[1], "left": parts[2],
                        "resets": parts[3] if len(parts) > 3 else ""})
    return out


def parse_agy_models(text: str) -> list[dict]:
    """`agy models`: one model a line, its id and its name, tab-separated."""
    out = []
    for line in text.splitlines():
        parts = [x.strip() for x in line.split("\t")]
        if len(parts) >= 2 and parts[0] and " " not in parts[0]:
            out.append({"id": parts[0], "name": parts[1]})
    return out


def agy_status(refresh: bool = False) -> dict:
    """Whether agy is on this computer and signed in, its models and what's left of the plan's limits (asked at
    most once a minute unless refresh). Signed in is when `agy usage` answers: it needs the account."""
    if not refresh and _agy_status["value"] and time.time() - _agy_status["at"] < 60:
        return _agy_status["value"]
    cli = find_agy()
    out = {"found": bool(cli), "path": cli or "", "version": "", "logged_in": False, "models": [], "usage": [],
           "skill": SKILL.is_dir()}
    if cli:
        try:
            r = _agy(cli, "--version", timeout=30)
            out["version"] = (r.stdout.strip().split() or [""])[-1]
            r = _agy(cli, "usage")
            out["usage"] = parse_agy_usage(r.stdout)
            out["logged_in"] = r.returncode == 0 and bool(out["usage"])
            if out["logged_in"]:
                out["models"] = parse_agy_models(_agy(cli, "models").stdout)
            else:
                out["error"] = (r.stderr or r.stdout).strip()[-300:]
        except (OSError, subprocess.SubprocessError) as e:
            out["error"] = str(e)[:200]
    _agy_status.update(at=time.time(), value=out)
    return out


def agy_login() -> dict:
    """Open a console window (a terminal on Linux) running agy, which asks how to sign in (Google OAuth opens the
    browser). It starts in an empty folder of the app's, so it asks to trust nothing of the member's."""
    cli = find_agy()
    if not cli:
        raise RuntimeError("Antigravity's command line (agy) wasn't found on this computer.")
    folder = store.DATA_ROOT / "antigravity"
    folder.mkdir(parents=True, exist_ok=True)
    started = not system.SERVER and system.in_terminal([cli], env=_agy_env(), cwd=folder)
    _agy_status["value"] = None
    return {"started": started, "command": f'"{cli}"' if " " in cli else cli}


def write_agy_files(folder: Path, brief: str, url: str, headers: dict):
    """What an agy agent works from, in its run's folder (its workspace): the app's MCP server, the recap-writer
    agent (only reading files; the brief as its instructions) and the run's own settings (AGY_SETTINGS)."""
    agents = folder / ".agents" / "agents"
    agents.mkdir(parents=True, exist_ok=True)
    server = {"serverUrl": url, **({"headers": headers} if headers else {})}
    (folder / ".agents" / "mcp_config.json").write_text(json.dumps({"mcpServers": {SERVER: server}}, indent=1),
                                                         encoding="utf-8")
    head = ["---", f"name: {AGY_AGENT}",
            'description: "Answers Recap Studio\'s requests through its MCP tools, reading the files they name."',
            f"tools: [{', '.join(AGY_TOOLS)}]", "subagent: false", "---", ""]
    (agents / f"{AGY_AGENT}.md").write_text("\n".join(head) + "\n" + brief, encoding="utf-8")
    (folder / "agy_settings.json").write_text(json.dumps(AGY_SETTINGS, indent=1), encoding="utf-8")


AGY_PAINTER = "recap-painter"
PAINTER_BRIEF = """You redraw YouTube thumbnails for Recap Studio, the user's app that turns comics into narrated recap \
videos.

1. Open every picture the request names with view_file: the thumbnail first, then the comic's pictures it was made from.
2. Make one picture with your image tool (generate_image), as the request asks, with those pictures as its references.
3. Reply with the full path of the picture you made, alone on the last line.

Make exactly one picture. Don't do anything else.
"""
AGY_IMAGES = (".jpg", ".jpeg", ".png", ".webp")


def agy_redraw(project: dict, prompt: str, images: list[bytes]) -> bytes:
    """Redraw with AI through Antigravity (youtube.redraw): one agy agent, allowed only to open files and use its
    image tool (Google's Nano Banana, on the user's Google AI plan), opens the thumbnail and its pictures in a folder of
    the project's and makes one picture, which agy keeps with the conversation (~\\.gemini\\antigravity-cli\\brain\\<id>).
    Returns its file's bytes; raises RuntimeError saying why there's none."""
    st = agy_status(refresh=True)
    if not st["found"]:
        raise RuntimeError("Antigravity's command line (agy) wasn't found on this computer")
    if not st["logged_in"]:
        raise RuntimeError("Antigravity isn't signed in: Settings → Script writer → Antigravity → Sign in to Antigravity")
    folder = store.project_dir(project["id"]) / "claude_code" / (time.strftime("%Y%m%d-%H%M%S") + "-redraw")
    agents = folder / ".agents" / "agents"
    agents.mkdir(parents=True, exist_ok=True)
    names = []
    for i, data in enumerate(images):
        names.append("thumbnail.jpg" if i == 0 else f"picture_{i}.jpg")
        (folder / names[-1]).write_bytes(data)
    head = ["---", f"name: {AGY_PAINTER}", 'description: "Redraws Recap Studio\'s YouTube thumbnail with the image tool."',
            "tools: [view_file, generate_image]", "subagent: false", "---", ""]
    (agents / f"{AGY_PAINTER}.md").write_text("\n".join(head) + "\n" + PAINTER_BRIEF, encoding="utf-8")
    (folder / "agy_settings.json").write_text(json.dumps(AGY_SETTINGS, indent=1), encoding="utf-8")
    request = (f"{prompt}\n\nIn this folder: the thumbnail, {names[0]}"
               + (f", and the comic's pictures it was made from, {', '.join(names[1:])}" if names[1:] else "")
               + ". Open each with view_file first, then make the picture with generate_image.")
    started = time.time()
    try:
        r = subprocess.run([st["path"], "-p", request, "--agent", AGY_PAINTER, "--settings",
                            str(folder / "agy_settings.json"), "--disable-slash-commands", "--output-format", "json",
                            "--print-timeout", "6m"], cwd=folder, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=420, env=_agy_env(), stdin=subprocess.DEVNULL,
                           creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("Antigravity took over 7 minutes to draw it") from e
    (folder / "agent.log").write_text(f"{r.stdout}\n--- stderr\n{r.stderr}", encoding="utf-8")
    try:
        data = json.loads(r.stdout)
    except ValueError:
        data = {}
    said = str(data.get("response") or "")
    trouble = next((k for k, rx in AGY_TROUBLE.items() if rx.search(f"{said}\n{r.stderr}"[-3000:])), None)
    if trouble == "login":
        raise RuntimeError("Antigravity isn't signed in: Settings → Script writer → Antigravity → Sign in to Antigravity")
    if trouble == "limit":
        raise RuntimeError(f"your Google AI plan's usage limit was reached ({(r.stderr or said)[-160:].strip()})")
    picture = _agy_picture(said, str(data.get("conversation_id") or ""), started)
    if picture is None:
        why = (data.get("error") or said or r.stderr or "no answer").strip()
        raise RuntimeError(f"Antigravity answered without a picture: {str(why)[-300:]}")
    return picture.read_bytes()


def _agy_picture(said: str, conversation: str, since: float) -> "Path | None":
    """The picture an agy run made: the path its answer gives, or the newest picture in its conversation's folder;
    only a picture under ~\\.gemini made since the run started (never any other file an answer might name)."""
    home = (Path.home() / ".gemini").resolve()

    def ok(p: Path) -> bool:
        try:
            p = p.resolve()
            return (p.is_file() and p.suffix.lower() in AGY_IMAGES and p.is_relative_to(home)
                    and p.stat().st_mtime >= since - 5)
        except (OSError, ValueError):
            return False
    path = r"[A-Za-z]:[\\/][^\s`'\"<>|*?]+" if system.WINDOWS else r"/[^\s`'\"<>|*?]+"
    for m in re.findall(path, re.sub(r"file://(?=/)", "", said)):  # (a file:/// link's "file:" isn't a drive)
        p = Path(m.rstrip(").,;"))
        if ok(p):
            return p
    if conversation and re.fullmatch(r"[\w-]+", conversation):
        found = [p for p in (home / "antigravity-cli" / "brain" / conversation).glob("*") if ok(p)]
        if found:
            return max(found, key=lambda p: p.stat().st_mtime)
    return None


def agy_model_name(model: str) -> str:
    """A model's name as agy lists it ("Gemini 4 Neon (High)"); its id when the list isn't known yet."""
    if not model:
        return "agy's default"
    known = {m["id"]: m["name"] for m in (_agy_status["value"] or {}).get("models", [])}
    return known.get(model, model)


# ---- the grok command (Grok Build, xAI's) ------------------------------------------------------

def grok_home() -> Path:
    """grok's own folder: its sign-in, settings and sessions (GROK_HOME, else ~/.grok)."""
    return Path(os.environ.get("GROK_HOME") or Path.home() / ".grok")


def find_grok() -> str | None:
    """grok: where xAI's installer puts it (~/.grok/bin), first, as another program called grok (a log tool on
    Linux) may come first on PATH; else on PATH, if it's Grok Build's (asked when its status is)."""
    exe = "grok.exe" if system.WINDOWS else "grok"
    for p in (grok_home() / "bin" / exe, Path.home() / ".grok" / "bin" / exe):
        if p.is_file():
            return str(p)
    return shutil.which("grok")


def _grok_env() -> dict:
    """grok's environment: the member's own (on Linux without what the AppImage's Python set for itself), with no
    xAI API key (it runs on the member's grok.com sign-in, like Claude Code on the Claude plan) and GROK_RUN_ENV."""
    env = dict(os.environ) if system.WINDOWS else system.outside_env()
    env.pop("XAI_API_KEY", None)
    return {**env, **GROK_RUN_ENV}


def _grok(cli, *args, timeout=60) -> subprocess.CompletedProcess:
    return subprocess.run([cli, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=_grok_env(), stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def grok_model_label(model: str) -> str:
    """A model's id as a name: grok-4.7-build-fast is Grok 4.7 Build Fast."""
    return " ".join(w if any(c.isdigit() for c in w) else w.capitalize() for w in model.split("-")) or model


def parse_grok_models(text: str) -> tuple[bool, list[dict]]:
    """`grok models`: whether it's signed in ("You are logged in with grok.com." against "You are not
    authenticated.") and the models, one a line ("  * grok-4.7 (default)", "  - grok-4.6")."""
    signed_in = bool(re.search(r"(?im)^you are logged in\b", text))
    models = []
    for m in re.finditer(r"(?m)^\s*[*-]\s+([\w.:-]+)(\s+\(default\))?\s*$", text):
        models.append({"id": m.group(1), "name": grok_model_label(m.group(1)), "default": bool(m.group(2))})
    return signed_in, models


def grok_status(refresh: bool = False) -> dict:
    """Whether grok is on this computer and signed in, and its models (asked at most once a minute unless refresh).
    `grok models` says which account it's signed in with, and lists that account's models."""
    if not refresh and _grok_status["value"] and time.time() - _grok_status["at"] < 60:
        return _grok_status["value"]
    cli = find_grok()
    out = {"found": False, "path": cli or "", "version": "", "logged_in": False, "models": [], "skill": SKILL.is_dir()}
    if cli:
        try:
            r = _grok(cli, "--version", timeout=30)
            m = re.match(r"\s*grok (\d[\w.-]*)", r.stdout)  # ("grok 1.0.104 (c886b8920efa)"; not another grok)
            out["found"] = bool(m)
            out["version"] = m.group(1) if m else ""
            if m:
                r = _grok(cli, "models")
                signed_in, models = parse_grok_models(r.stdout)
                out["logged_in"] = r.returncode == 0 and signed_in
                if out["logged_in"]:
                    out["models"] = models
                else:
                    out["error"] = (r.stderr or r.stdout).strip()[-300:]
            else:
                out["error"] = "The grok found isn't xAI's Grok Build: " + (r.stdout or r.stderr).strip()[:120]
        except (OSError, subprocess.SubprocessError) as e:
            out["error"] = str(e)[:200]
    _grok_status.update(at=time.time(), value=out)
    return out


def grok_login() -> dict:
    """Open a console window (a terminal on Linux) running `grok login`, which signs in to grok.com in the browser
    (or shows a code to confirm there). It starts in an empty folder of the app's."""
    cli = find_grok()
    if not cli:
        raise RuntimeError("Grok's command line (grok) wasn't found on this computer.")
    folder = store.DATA_ROOT / "grok"
    folder.mkdir(parents=True, exist_ok=True)
    started = not system.SERVER and system.in_terminal([cli, "login"], env=_grok_env(), cwd=folder)
    _grok_status["value"] = None
    return {"started": started, "command": (f'"{cli}"' if " " in cli else cli) + " login"}


def _grok_agent_file(path: Path, name: str, description: str, tools: list[str], brief: str,
                     url: str = "", headers: dict | None = None):
    """A grok agent definition: its name, its tools and (for a writer) the app's MCP server, the brief as its
    instructions. (Strings go in as JSON, which YAML reads as double-quoted strings.)"""
    head = ["---", f"name: {name}", f"description: {json.dumps(description)}", f"tools: {', '.join(tools)}"]
    if url:
        server = f"type: http, url: {json.dumps(url)}"
        if headers:
            server += ", headers: {" + ", ".join(f"{k}: {json.dumps(v)}" for k, v in headers.items()) + "}"
        head += ["mcpServers:", f"  - {SERVER}: {{{server}}}"]
    path.write_text("\n".join(head + ["---", ""]) + "\n" + brief, encoding="utf-8")


def write_grok_files(folder: Path, brief: str, url: str, headers: dict):
    """What a grok agent works from, in its run's folder: the recap-writer agent, with only the file reader and the
    MCP tools' search and use (the app's tools, its MCP server named here), the brief as its instructions."""
    _grok_agent_file(folder / f"{GROK_AGENT}.md", GROK_AGENT,
                     "Answers Recap Studio's requests through its MCP tools, reading the files they name.",
                     [*GROK_TOOLS, "search_tool", "use_tool"], brief, url, headers)


GROK_PAINTER = "recap-painter"
GROK_PAINTER_BRIEF = """You redraw YouTube thumbnails for Recap Studio, the user's app that turns comics into \
narrated recap videos.

1. Open every picture the request names with read_file: the thumbnail first, then the comic's pictures it was made from.
2. Make one picture with image_edit, as the request asks, with those pictures as its references (their full paths).
3. Reply with the full path of the picture image_edit saved, alone on the last line.

Make exactly one picture. Don't do anything else.
"""


def grok_redraw(project: dict, prompt: str, images: list[bytes]) -> bytes:
    """Redraw with AI through Grok (youtube.redraw): one grok agent with only read_file and image_edit (Grok
    Imagine, on the member's Grok plan) opens the thumbnail and its pictures in a folder of the project's and makes
    one picture, which grok keeps with its session (~\\.grok\\sessions\\<folder>\\<session>\\images). image_edit has
    no permission rule of its own, so everything is allowed but the toolset is those two, with the shell, the web and
    MCP tools denied besides. (Denying Edit or Write would deny image_edit too: it saves a file.) Returns the
    picture's bytes; raises RuntimeError saying why there's none."""
    st = grok_status(refresh=True)
    if not st["found"]:
        raise RuntimeError("Grok's command line (grok) wasn't found on this computer")
    if not st["logged_in"]:
        raise RuntimeError("Grok isn't signed in: Settings → Script writer → Grok → Sign in to Grok")
    folder = store.project_dir(project["id"]) / "claude_code" / (time.strftime("%Y%m%d-%H%M%S") + "-redraw")
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for i, data in enumerate(images):
        names.append("thumbnail.jpg" if i == 0 else f"picture_{i}.jpg")
        (folder / names[-1]).write_bytes(data)
    _grok_agent_file(folder / f"{GROK_PAINTER}.md", GROK_PAINTER,
                     "Redraws Recap Studio's YouTube thumbnail with the image tool.",
                     ["read_file", "image_edit"], GROK_PAINTER_BRIEF)
    request = (f"{prompt}\n\nIn this folder ({folder}): the thumbnail, {names[0]}"
               + (f", and the comic's pictures it was made from, {', '.join(names[1:])}" if names[1:] else "")
               + ". Open each with read_file first, then make the picture with image_edit (16:9), giving it their "
                 "full paths.")
    started = time.time()
    cmd = [st["path"], "-p", request, "--cwd", str(folder), "--agent", str(folder / f"{GROK_PAINTER}.md"),
           "--tools", "read_file,image_edit", "--allow", "*", "--deny", "Bash", "--deny", "WebFetch",
           "--deny", "WebSearch", "--deny", "MCPTool(*)", "--no-subagents", "--disable-web-search", "--no-memory",
           "--no-plan", "--max-turns", "10", "--output-format", "streaming-json"]
    try:
        r = subprocess.run(cmd, cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=420, env=_grok_env(), stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("Grok took over 7 minutes to draw it") from e
    # (the events carry every picture it opened, as data: the log keeps the rest)
    events = "\n".join(line if len(line) < 20000 else f"{line[:300]}… ({len(line)} characters: a picture's data, left out)"
                       for line in r.stdout.splitlines())
    (folder / "agent.log").write_text(f"{events}\n--- stderr\n{r.stderr}", encoding="utf-8")
    said, session, failed = _grok_result(r.stdout)
    trouble = next((k for k, rx in GROK_TROUBLE.items() if rx.search(f"{failed}\n{r.stderr}"[-3000:])), None)
    if trouble == "login":
        raise RuntimeError("Grok isn't signed in: Settings → Script writer → Grok → Sign in to Grok")
    if trouble == "limit":
        raise RuntimeError(f"your Grok plan's usage limit was reached ({(failed or r.stderr)[-160:].strip()})")
    picture = _grok_picture(r.stdout, session, started)
    if picture is None:
        why = (failed or said or r.stderr or "no answer").strip()
        raise RuntimeError(f"Grok answered without a picture: {why[-300:]}")
    return picture.read_bytes()


def _grok_events(stdout: str) -> list[dict]:
    out = []
    for line in stdout.splitlines():
        if line.lstrip().startswith("{"):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def _grok_result(stdout: str) -> tuple[str, str, str]:
    """From a streaming-json run: its answer, its session id, and what it said went wrong (an error event's
    message, or a refused tool's)."""
    said, session, failed = "", "", ""
    for e in _grok_events(stdout):
        if e.get("type") == "result":
            said = str(e.get("result") or "")
            session = str(e.get("sessionId") or e.get("session_id") or "")
        elif e.get("type") == "error":
            failed = str(e.get("message") or "")
    return said, session, failed


GROK_IMAGES = (".jpg", ".jpeg", ".png", ".webp")


def _grok_picture(stdout: str, session: str, since: float) -> "Path | None":
    """The picture a grok run made: the path image_edit's result gives (in the run's events), or the newest picture
    in its session's images folder; only a picture under grok's own folder made since the run started (never any other
    file an answer might name)."""
    home = grok_home().resolve()

    def ok(p: Path) -> bool:
        try:
            p = p.resolve()
            return (p.is_file() and p.suffix.lower() in GROK_IMAGES and p.is_relative_to(home)
                    and p.stat().st_mtime >= since - 5)
        except (OSError, ValueError):
            return False
    for e in _grok_events(stdout):
        if e.get("type") != "tool_call_update":
            continue
        for c in e.get("content") or []:
            text = ((c or {}).get("content") or {}).get("text") if isinstance(c, dict) else None
            try:
                path = json.loads(text).get("path") if text else None
            except (ValueError, AttributeError):
                path = None
            if path and ok(Path(path)):
                return Path(path)
    if session and re.fullmatch(r"[\w-]+", session):
        found = [p for p in (home / "sessions").glob(f"*/{session}/images/*") if ok(p)]
        if found:
            return max(found, key=lambda p: p.stat().st_mtime)
    return None


def grok_model_name(model: str) -> str:
    """A model's name for labels ("Grok 4.7"); "grok's default" when none is set."""
    return grok_model_label(model) if model else "grok's default"


# ---- the devin command (Devin Desktop) ------------------------------------------------------

def find_devin() -> str | None:
    """devin: on PATH, or inside Devin Desktop's install (Windows: %LOCALAPPDATA%\\Programs\\Devin)."""
    found = shutil.which("devin")
    if found:
        return found
    home = Path.home()
    if system.WINDOWS:
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        places = [local / "Programs" / "Devin" / "resources" / "app" / "extensions" / "windsurf" / "devin" / "bin"
                  / "devin.exe"]
    else:
        places = [home / ".local/bin/devin", Path("/usr/local/bin/devin")]
    return next((str(p) for p in places if p.is_file()), None)


def _devin_env() -> dict:
    """devin's environment: the member's own (on Linux without what the AppImage's Python set for itself), with
    nothing DEVIN_* — a run's flags are its own, not borrowed from a devin session the app may have started in."""
    env = dict(os.environ) if system.WINDOWS else system.outside_env()
    return {k: v for k, v in env.items() if not k.startswith("DEVIN_")}


def _devin(cli, *args, timeout=60) -> subprocess.CompletedProcess:
    return subprocess.run([cli, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=_devin_env(), stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def parse_devin_models(text: str) -> list[dict]:
    """`devin models list --format json`: the families and their variants, each with the cost tier on this plan
    (Free / Low cost / Med cost / High cost — the SWE models are the free ones) and its price as the list shows
    it. Fusion variants (a writing model paired with a sidekick, a thousand combinations) are skipped: a writing
    job has no use for a sidekick. Falls back to the text format's rows when given that instead."""
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict) and isinstance(data.get("families"), list):
        models = []
        for fam in data["families"]:
            if fam.get("slug") == "fusion":
                continue
            for v in fam.get("variants") or []:
                if not v.get("model_uid") or str(v["model_uid"]).startswith("fusion"):
                    continue
                tier = v.get("cost_tier") or ""
                name = v.get("label") or v["model_uid"]
                models.append({"id": v["model_uid"], "name": f"{name} ({tier})" if tier else name,
                               "tier": tier, "family": fam.get("family_label") or "",
                               "price": v.get("cost_summary") or ""})
        return models
    models, family, fusion = [], "", False
    for line in text.splitlines():
        head = re.match(r"^([A-Z].*?)\s*\(([\w.-]+)\)\s*$", line)
        if head:
            family, fusion = head.group(1), head.group(2) == "fusion"
            continue
        m = re.match(r"^  (\S+)\s{2,}(.+?)\s{2,}\[(.*?)\]\s*$", line)
        if not m or fusion:
            continue
        price = re.search(r"\$([0-9.]+) / 1M Input", m.group(3))
        tier = f"${price.group(1)}/1M" if price else ""
        models.append({"id": m.group(1), "name": m.group(2).strip() + (f" ({tier})" if tier else ""),
                       "tier": tier, "family": family})
    return models


def devin_model_label(model: str, tier: str = "") -> str:
    """A model's id as a name: swe-1-6-fast is SWE 1.6 Fast (digits either side of a hyphen are a version's dot),
    with its cost tier when known."""
    model = re.sub(r"(?<=\d)-(?=\d)", ".", model)
    words = [w.upper() if w.lower() in ("swe", "gpt", "glm") else w for w in model.split("-")]
    name = " ".join(w if any(c.isdigit() for c in w) or w.isupper() else w.capitalize() for w in words) or model
    return f"{name} ({tier})" if tier else name


def devin_model_name(model: str) -> str:
    """A model's name for labels; "devin's default" when none is set."""
    return devin_model_label(model) if model else "devin's default"


def devin_status(refresh: bool = False) -> dict:
    """Whether devin is on this computer and signed in, and the account's models (asked at most once a minute
    unless refresh). `devin auth status` answers in words ("Not logged in."); `devin models list` needs the
    sign-in, so before it the documented families are offered instead."""
    if not refresh and _devin_status["value"] and time.time() - _devin_status["at"] < 60:
        return _devin_status["value"]
    cli = find_devin()
    out = {"found": False, "path": cli or "", "version": "", "logged_in": False,
           "models": [{"id": m, "name": n} for m, n in DEVIN_MODELS], "skill": SKILL.is_dir()}
    if cli:
        try:
            r = _devin(cli, "--version", timeout=30)
            m = re.search(r"devin\s+(\d[\w.-]*)", r.stdout)  # ("devin 3000.18.2 (b22fc24837bd)")
            out["found"] = bool(m)
            out["version"] = m.group(1) if m else ""
            if m:
                r = _devin(cli, "auth", "status", timeout=30)
                words = (r.stdout + r.stderr).strip()
                out["logged_in"] = r.returncode == 0 and "not logged in" not in words.lower()
                if not out["logged_in"]:
                    out["error"] = words[-300:]
                else:
                    r = _devin(cli, "models", "list", "--format", "json", timeout=60)
                    if r.returncode == 0:
                        models = parse_devin_models(r.stdout)
                        if models:
                            out["models"] = models
            else:
                out["error"] = "The devin found isn't Cognition's: " + (r.stdout or r.stderr).strip()[:120]
        except (OSError, subprocess.SubprocessError) as e:
            out["error"] = str(e)[:200]
    _devin_status.update(at=time.time(), value=out)
    return out


def devin_login() -> dict:
    """Open a console window (a terminal on Linux) running `devin auth login`, which asks how (pick "Log in with
    browser") and opens the browser to sign in. It starts in an empty folder of the app's."""
    cli = find_devin()
    if not cli:
        raise RuntimeError("Devin's command line wasn't found on this computer.")
    folder = store.DATA_ROOT / "devin"
    folder.mkdir(parents=True, exist_ok=True)
    started = not system.SERVER and system.in_terminal([cli, "auth", "login"], env=_devin_env(), cwd=folder)
    _devin_status["value"] = None
    return {"started": started, "command": (f'"{cli}"' if " " in cli else cli) + " auth login"}


def devin_logout() -> dict:
    """`devin auth logout`: drop the stored credentials. Nothing is signed out anywhere else — Devin Desktop's
    own sign-in, and the browser's, are theirs."""
    cli = find_devin()
    if not cli:
        raise RuntimeError("Devin's command line wasn't found on this computer.")
    r = _devin(cli, "auth", "logout", timeout=30)
    _devin_status["value"] = None
    done = r.returncode == 0
    return {"logged_out": done, "error": "" if done else (r.stdout + r.stderr).strip()[:200]}


def write_devin_files(folder: Path, brief: str, url: str, headers: dict):
    """What a devin agent works from, in its run's folder: AGENTS.md with the brief (read at every session's
    start), the app's MCP server in .devin (a project MCP file loads even with the trust check off) and the run's
    permissions in devin-config.json — passed to devin with --config, since a project's own permissions file is
    not enforced then. Reading files and the app's tools are allowed without asking; commands and writing files
    are denied. No subagents: one agent writes the chapter."""
    (folder / "AGENTS.md").write_text(brief, encoding="utf-8")
    devin = folder / ".devin"
    devin.mkdir(exist_ok=True)
    server = {"url": url, "transport": "http", **({"headers": headers} if headers else {})}
    (devin / "mcp_config.local.json").write_text(json.dumps({"mcpServers": {SERVER: server}}, indent=1),
                                                 encoding="utf-8")
    config = {"permissions": {"allow": ["read", "grep", "glob", f"mcp__{SERVER}__*"], "deny": ["exec", "edit"]},
              "subagents_enabled": False}
    (folder / "devin-config.json").write_text(json.dumps(config, indent=1), encoding="utf-8")


# ---- requests ----------------------------------------------------------------------

def stream_words(text: str) -> str:
    """The words in Claude Code's stream-json output (--output-format stream-json): the result's text when it
    ended, else what it said along the way. Lines that aren't the stream's (an error printed as it is) are kept."""
    said, result, other = [], "", []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except ValueError:
            other.append(line)
            continue
        if not isinstance(e, dict):
            other.append(line)
        elif e.get("type") == "result" and isinstance(e.get("result"), str):
            result = e["result"].strip()
        elif e.get("type") == "assistant":
            for b in (e.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "text" and str(b.get("text", "")).strip():
                    said.append(b["text"].strip())
    words = result or "\n\n".join(said)
    return "\n".join(other + ([words] if words else [])).strip()


def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9.-]+", "_", name)


def _tiles(n, img):
    """A piece scaled to the column width, cut to fit a sheet, each part under a label band."""
    img = cv2.resize(img, (COL_W, max(1, round(img.shape[0] * COL_W / img.shape[1]))), interpolation=cv2.INTER_AREA)
    step = SHEET_H - BAND
    parts = [img[y:y + step] for y in range(0, img.shape[0], step)]
    out = []
    for k, part in enumerate(parts):
        band = np.full((BAND, COL_W, 3), 255, np.uint8)
        label = f"P{n}" + (f" ({k + 1}/{len(parts)})" if len(parts) > 1 else "")
        cv2.putText(band, label, (4, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 200), 2, cv2.LINE_AA)
        cv2.line(band, (0, 0), (COL_W, 0), (0, 0, 200), 2)
        out.append((n, np.vstack([band, part])))
    return out


def _sheets(pieces):
    """Pack the pieces' tiles top to bottom into columns, COLS columns per sheet: [(image, [piece numbers])]."""
    columns, col, h = [], [], 0
    for n, img in pieces:
        for t in _tiles(n, img):
            if col and h + t[1].shape[0] > SHEET_H:
                columns.append(col)
                col, h = [], 0
            col.append(t)
            h += t[1].shape[0]
    if col:
        columns.append(col)
    out = []
    for i in range(0, len(columns), COLS):
        group = columns[i:i + COLS]
        height = max(sum(t[1].shape[0] for t in c) for c in group)
        canvas = np.full((height, len(group) * (COL_W + GAP) - GAP, 3), 90, np.uint8)
        nums = []
        for j, c in enumerate(group):
            y = 0
            for n, t in c:
                canvas[y:y + t.shape[0], j * (COL_W + GAP):j * (COL_W + GAP) + COL_W] = t
                y += t.shape[0]
                if n not in nums:
                    nums.append(n)
        out.append((canvas, nums))
    return out


class Request:
    """One request for an agent. state: "draft" (handed out to read before the story so far is here), "open"
    (to answer) or "done"."""

    def __init__(self, run, chapter, folder):
        self.id = f"{run.id}/{folder.name}"
        self.chapter, self.folder = chapter, folder
        self.state = "open"
        self.drafted = False   # handed out as a draft; READY once the story so far is here
        self.story = ""        # the story so far, for READY
        self.problem = None    # what was wrong with the last answer (FIX)
        self.answer = None     # the answer taken (JSON text)
        self.check = None      # data -> problem or None
        self.reading = ""      # what to read, for the agent
        self.event = threading.Event()


class Chapter:
    """A chapter (or the naming) as one agent works on it."""

    def __init__(self, chapter):
        self.name, self.id = chapter["name"], chapter["id"]
        self.state = "waiting"   # waiting, writing, done or failed
        self.detail = ""
        self.before = None       # the chapter before's ended event, when this one waits for it (in order)
        self.ended = threading.Event()
        self.project = None      # as loaded when it started (the strip's layout, for the silence check)
        self.ids, self.fixed = [], False  # the request being made: its pieces, and whether the grouping is kept
        self.kept = set()        # and its scenes kept as they are (their first pieces), when the grouping is kept
        self.proc, self.logs, self.launches = None, [], 0


def _pieces(blocks: list[dict]) -> dict:
    """A narration request's pieces (claude._content's blocks between its first and last): number -> {"imgs": its
    pictures, a tall piece's slices top to bottom; "lines": its text blocks}. A piece starts at its header ("Piece 3:"
    or "Piece 3 (tall, ..."), not at a translated comic's "Piece 3's text, translated into English"."""
    pieces, cur = {}, None
    for b in blocks:
        if b["type"] == "image":
            data = np.frombuffer(base64.b64decode(b["source"]["data"]), np.uint8)
            pieces[cur]["imgs"].append(cv2.imdecode(data, cv2.IMREAD_COLOR))
            continue
        m = re.match(r"Piece (\d+)(?::| \(tall)", b["text"])
        if m:
            cur = int(m.group(1))
            pieces[cur] = {"imgs": [], "lines": []}
        else:
            pieces[cur]["lines"].append(b["text"])
    return pieces


def _span(scene) -> str:
    """A scene's pieces as the agent sees them: P3, or P3-P7."""
    a, b = int(scene["first_piece"]), int(scene["last_piece"])
    return f"P{a}" + (f"-P{b}" if b > a else "")


class _Stream:
    """What claude.ask gets from the stand-in client: the answer comes from an agent."""

    def __init__(self, ask, params):
        self.ask, self.params = ask, params

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        text = self.ask(self.params)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn",
                               model=MODEL_ID, usage=None)


def _stand_in(ask):
    """An API client whose messages.stream hands the request to ask(params) -> the answer's JSON text."""
    return SimpleNamespace(messages=SimpleNamespace(stream=lambda **params: _Stream(ask, params)))


class Run:
    """One job's requests and agents, in <project>\\claude_code\\<run id>."""

    def __init__(self, job, project, launch, kind="script"):
        self.job, self.pid, self.launch, self.kind = job, project["id"], launch, kind
        self.series = project["name"].strip()
        s = project["settings"]
        # (a Claude Code session's own agents, launch False, are Claude Code's whatever the project's writer)
        self.agy = launch and s.get("llm_provider") == "antigravity"
        self.grok = launch and s.get("llm_provider") == "grok"
        self.devin = launch and s.get("llm_provider") == "devin"
        if self.devin:
            self.model = s.get("devin_model") or ""  # "": devin's own default
            self.label = f"Devin ({devin_model_name(self.model)})"
            self.trouble, self.pause, self.read_with = DEVIN_TROUBLE, DEVIN_PAUSE, "your read tool"
        elif self.agy:
            self.model = s.get("antigravity_model") or ""  # "": agy's own default
            self.label = f"Antigravity ({agy_model_name(self.model)})"
            self.trouble, self.pause, self.read_with = AGY_TROUBLE, AGY_PAUSE, "your view_file tool"
        elif self.grok:
            self.model = s.get("grok_model") or ""  # "": grok's own default
            self.label = f"Grok ({grok_model_name(self.model)})"
            self.trouble, self.pause, self.read_with = GROK_TROUBLE, GROK_PAUSE, "your read_file tool"
        else:
            self.model = s.get("claude_code_model") or "opus"
            self.label = f"Claude Code ({dict(MODELS).get(self.model, self.model)})"
            self.trouble, self.pause, self.read_with = TROUBLE, PAUSE, "the Read tool"
        self.id = time.strftime("%Y%m%d-%H%M%S") + ("" if kind == "script" else "-" + kind)
        self.dir = store.project_dir(self.pid) / "claude_code" / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.requests: list[Request] = []
        self.chapters: dict[str, Chapter] = {}
        self.lock = threading.Lock()
        self.stopped = False
        self.finished = 0.0  # when it ended: an agent asking afterwards still hears how its chapter ended
        self.cli = None
        self.collectors = []
        self.handed = {}  # chapter -> what next_request last said to its agent (noted once, not each time)
        self._notes = threading.Lock()
        RUNS[self.id] = self
        for old in list(RUNS)[:-6]:  # keep the latest few
            RUNS.pop(old, None)

    # -- agents ----------------------------------------------------------------------

    def _status(self) -> dict:
        """The writer's command line: where it is and whether it's signed in (asked afresh)."""
        return (devin_status if self.devin else agy_status if self.agy
                else grok_status if self.grok else status)(refresh=True)

    def note(self, chapter: str, kind: str, text: str):
        """One line of what went on between the app and the agents, in the run's activity.jsonl (Watch the AI:
        activity.py): the agent started or stopped, a request handed out, an answer taken or sent back."""
        line = json.dumps({"t": round(time.time(), 1), "chapter": chapter, "kind": kind, "text": text},
                          ensure_ascii=False)
        with self._notes:
            try:
                with open(self.dir / "activity.jsonl", "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError:
                pass

    def ready(self, brief: str):
        """Find the writer's command and check it's signed in (pausing the job until it is), then write the agents'
        brief and MCP settings into the run's folder."""
        while True:
            st = self._status()
            if not st["found"]:
                pipeline.pause_for(self.job, self.pause["missing"])
            elif not st["logged_in"]:
                pipeline.pause_for(self.job, self.pause["login"])
            else:
                break
        self.cli = st["path"]
        if self.agy:
            self.label = f"Antigravity ({agy_model_name(self.model)})"  # (the model list is known now)
        self.note("", "run", f"Written by {self.label}")
        # (a server's /mcp needs its API key, like any other program's request)
        headers = {"X-Api-Key": auth.api_key()} if system.SERVER else {}
        if self.agy:
            write_agy_files(self.dir, brief, app_url() + "/mcp", headers)
            return
        if self.grok:
            write_grok_files(self.dir, brief, app_url() + "/mcp", headers)
            return
        if self.devin:
            write_devin_files(self.dir, brief, app_url() + "/mcp", headers)
            return
        (self.dir / "brief.md").write_text(brief, encoding="utf-8")
        mcp_server = {"type": "http", "url": app_url() + "/mcp", **({"headers": headers} if headers else {})}
        (self.dir / "mcp.json").write_text(json.dumps({"mcpServers": {SERVER: mcp_server}}, indent=1), encoding="utf-8")

    def command(self, prompt: str) -> list[str]:
        """The command line that starts an agent: Claude Code with only the Read tool and this app's MCP tools, agy
        as the run folder's recap-writer agent (only reading files, and the app's tools) on this run's settings,
        grok as its recap-writer agent with only read_file and the app's two writer tools allowed, or devin in the
        run's folder (its AGENTS.md, MCP server and permissions) with the workspace trust check off for the
        headless run."""
        if self.devin:
            return [self.cli, "-p", prompt, *(["--model", self.model] if self.model else []),
                    "--respect-workspace-trust", "false", "--config", str(self.dir / "devin-config.json")]
        if self.agy:
            return [self.cli, "-p", prompt, "--agent", AGY_AGENT, "--settings", str(self.dir / "agy_settings.json"),
                    *(["--model", self.model] if self.model else []),
                    "--disable-slash-commands", "--output-format", "text", "--print-timeout", "0"]
        if self.grok:
            return [self.cli, "-p", prompt, "--cwd", str(self.dir), "--agent", str(self.dir / f"{GROK_AGENT}.md"),
                    "--tools", ",".join(GROK_TOOLS), *(x for rule in GROK_ALLOW for x in ("--allow", rule)),
                    *(["--model", self.model] if self.model else []),
                    "--no-subagents", "--disable-web-search", "--no-memory", "--no-plan", "--output-format", "plain"]
        return [self.cli, "-p", prompt, "--model", self.model, "--tools", "Read",
                "--allowedTools", f"Read,mcp__{SERVER}", "--permission-mode", "dontAsk",
                "--mcp-config", str(self.dir / "mcp.json"), "--strict-mcp-config",
                "--append-system-prompt-file", str(self.dir / "brief.md"),
                "--disable-slash-commands", "--no-session-persistence",
                # (each step as it happens, for Watch the AI; _said takes the words back out)
                "--output-format", "stream-json", "--verbose"]

    def _launch(self, ch: Chapter):
        """Start a fresh agent for this chapter (or job), in the run's folder."""
        ch.launches += 1
        log = self.dir / f"agent_{slug(ch.name)}_{ch.launches}.log"
        what = "Your chapter" if self.kind == "script" else "Your job"
        prompt = (f'{what}: "{ch.name}" of "{self.series}". Your instructions say how to work: start by calling '
                  f'the {SERVER} tool next_request with chapter "{ch.name}".')
        if self.grok:  # (grok calls MCP tools through use_tool, by their full names)
            prompt += (f" Call the app's tools with use_tool: {SERVER}__next_request and {SERVER}__submit_answer "
                       "(no other tools of the app's).")
        if self.devin:  # (devin calls MCP tools through its mcp_call_tool, by server and tool name)
            prompt += (f' The {SERVER} server\'s tools are next_request and submit_answer: call them with '
                       f'mcp_call_tool (server_name "{SERVER}"). Never run commands, never write or edit files: '
                       "everything you need is reading files and those two tools.")
        env = _devin_env() if self.devin else _agy_env() if self.agy else _grok_env() if self.grok else _env()
        cmd = self.command(prompt)
        if self.devin:  # (its steps, written after each turn — print mode's own output is only the last answer)
            cmd += ["--export", str(self.dir / f"agent_{slug(ch.name)}_{ch.launches}.atif.json")]
        with open(log, "wb") as f:
            ch.proc = subprocess.Popen(cmd, cwd=self.dir, stdout=f, stderr=subprocess.STDOUT,
                                       stdin=subprocess.DEVNULL, env=env, creationflags=NO_WINDOW)
        ch.logs.append(log)
        self.note(ch.name, "start", f"Agent started (try {ch.launches})" + (f", {self.label}" if ch.launches == 1 else ""))

    def _said(self, ch: Chapter) -> str:
        """What the chapter's latest agent said: its log, or the words in Claude Code's stream (its answer, or
        what it said along the way when it stopped early, such as a sign-in message)."""
        try:
            text = ch.logs[-1].read_text(encoding="utf-8", errors="replace").strip()
        except (OSError, IndexError):
            return ""
        return text if self.agy or self.grok or self.devin else stream_words(text)

    def _watch(self, ch: Chapter):
        """While a chapter waits for its agent: if the agent stopped, find out why, and start another (pausing
        first when the user has something to fix: logging in, the plan's usage limit)."""
        if not self.launch or ch.proc is None or ch.proc.poll() is None:
            return
        said = self._said(ch)
        trouble = next((k for k, rx in self.trouble.items() if rx.search(said[-2000:])), None)
        self.note(ch.name, "stopped", f"The agent stopped before finishing (exit code {ch.proc.returncode})"
                  + {"login": ": it isn't signed in, so the job waits for that",
                     "limit": ": the plan's limit, so the job waits for it"}.get(trouble or "", "")
                  + (f". Its last words: {said[-300:].strip()}" if said else ". It said nothing."))
        if trouble:
            pipeline.pause_for(self.job, self.pause[trouble].format(detail=said[-160:].strip()))
            ch.launches = 0  # not the agent's fault
            if trouble == "login":
                self.cli = self._status()["path"] or self.cli
        elif ch.launches >= 2:
            raise AgentGone(f"its agent stopped before finishing, twice: {said[-300:] or 'no output'}")
        with self.lock:  # the new agent gets what the old one had, from the start
            for r in self.requests:
                if r.chapter == ch.name and r.state != "done":
                    r.drafted = False
        self._launch(ch)

    def _collect(self, ch: Chapter):
        """After a chapter: give its agent time to write its report, then keep the report."""
        if ch.proc is None:
            return
        try:
            ch.proc.wait(timeout=180)
        except subprocess.TimeoutExpired:
            ch.proc.terminate()
        with self.lock, open(self.dir / "reports.md", "a", encoding="utf-8") as out:
            out.write(f"## {ch.name} ({ch.state})\n\n{self._said(ch) or '(no report)'}\n\n")

    def close(self):
        """End the run: wait a little for the last reports, then stop any agent still running."""
        for t in self.collectors:
            t.join(timeout=200 if not self.job["cancel"] else 0)
        for ch in self.chapters.values():
            if ch.proc is not None and ch.proc.poll() is None:
                ch.proc.terminate()
        self.stopped = self.stopped or bool(self.job["cancel"])
        self.finished = time.time()

    # -- handing requests over -----------------------------------------------------

    def _new_request(self, ch: Chapter) -> Request:
        with self.lock:
            folder = self.dir / f"req_{len(self.requests) + 1:04d}"
            folder.mkdir()
            r = Request(self, ch.name, folder)
            r.state = "pending"  # not handed out until its files are written
            self.requests.append(r)
        (folder / "chapter.txt").write_text(ch.name, encoding="utf-8")
        return r

    def _wait(self, ch: Chapter, r: Request, deadline: float | None = None) -> str:
        while not r.event.wait(0.5):
            pipeline._check(self.job)
            self._watch(ch)
            if deadline and time.time() > deadline:
                raise AgentGone(f"its agent never answered {r.folder.name} ({HELPER_WAIT // 60} minutes waited)")
        return r.answer

    def ask_chapter(self, ch: Chapter, params) -> str:
        """claude.narrate's request for part of a chapter, answered by its agent (the answer's JSON text)."""
        blocks = params["messages"][0]["content"]
        head, tail = blocks[0]["text"], blocks[-1]["text"]
        pieces = _pieces(blocks[1:-1])
        n = len(pieces)
        r = self._new_request(ch)
        system = self.dir / "system.md"
        with self.lock:
            if not system.exists() or system.read_text(encoding="utf-8") != params["system"]:
                system.write_text(params["system"], encoding="utf-8")
        on_sheet, names = {}, []
        for i, (img, nums) in enumerate(_sheets([(i, np.vstack(p["imgs"])) for i, p in sorted(pieces.items())]), 1):
            name = f"sheet_{i:02d}.jpg"
            panels.imwrite(r.folder / name, img, [cv2.IMWRITE_JPEG_QUALITY, 85])
            names.append(f"{name} (P{nums[0]}-P{nums[-1]})")
            for x in nums:
                on_sheet.setdefault(x, i)
        where = re.search(r"pieces from (.*), in reading order\.", head)
        cover = "cover" in params["output_config"]["format"]["schema"]["properties"]  # a YouTube-safe project
        r.reading = (f"Read these with {self.read_with}, every one:\n- the request: {r.folder / 'prompt.md'}\n"
                     f"- the instructions (the system prompt): {system}\n- the pictures, in {r.folder}: "
                     + ", ".join(names) + ". Each piece is labelled P<number> in red above it; a tall piece "
                     "continues in the next column.\nThen answer with submit_answer (request " + json.dumps(r.id) + ").")

        def write_prompt(head):
            lines = [f"# Request {r.id}: {where.group(1) if where else ch.name}", "",
                     f"Instructions (the system prompt): {system}",
                     f"Pictures, in this folder: {', '.join(names)}. Each piece is labelled P<number> in red above "
                     "it; a tall piece continues in the next column.", "", "---", "", head, ""]
            for i, p in sorted(pieces.items()):
                lines.append(f"Piece {i} (sheet {on_sheet[i]}): " + " ".join(p["lines"]))
            lines += ["", tail, "", "---", "",
                      f"Answer: call submit_answer with request {json.dumps(r.id)} and your answer, in the Output "
                      f'shape the instructions give: {{"scenes": [{{"first_piece": 1, "last_piece": 2, '
                      f'"narration": "..."}}, ...], "summary": "..."'
                      + (', "cover": [{"piece": 3, "left": 0.2, "top": 0.4, "right": 0.5, "bottom": 0.6}, ...]'
                         if cover else "")
                      + ', "crops": [{"piece": 2, "left": 0, "top": 0.08, "right": 1, "bottom": 0.72}, ...]'
                      + f"}}. The scenes must cover pieces 1 to {n} in order, each piece exactly once."
                      + (' "cover" lists the black boxes (see Black boxes above); [] when nothing needs covering.'
                         if cover else "")
                      + ' "crops" lists the part to show of each piece that isn\'t all art (see Framing '
                        'above); [] when every piece is.']
            (r.folder / "prompt.md").write_text("\n".join(lines), encoding="utf-8")

        r.check = lambda data: self._check_chapter(ch, r, data, n, cover)
        what = f"{r.folder.name}: {n} pieces on {len(names)} picture sheets"
        before, ch.before = ch.before, None  # only a chapter's first request waits for the chapter before
        if before is not None:
            task = head.rsplit("\n\n", 1)[-1]  # "Narrate the following N pieces from ...", after the story so far
            if not before.is_set():
                write_prompt(f"{DRAFT_HEAD}\n\n{task}")
                r.state = "draft"
                self.note(ch.name, "request", f"{what}, to draft: the chapter before is still being written")
                what = f"{r.folder.name}: the story so far is here, from the chapter before"
                while not before.wait(0.5):
                    pipeline._check(self.job)
                    self._watch(ch)
            # the story so far as the chapter before left it
            context = pipeline._story_context(store.load(self.pid), {"id": ch.id})
            r.story = context or "This is the beginning of the story."
            (r.folder / "story_so_far.md").write_text(r.story, encoding="utf-8")
            head = (f"{context}\n\n" if context else "This is the beginning of the story.\n\n") + task  # as claude._content
        write_prompt(head)
        r.state = "open"
        self.note(ch.name, "request", what)
        return self._wait(ch, r)

    def ask(self, ch: Chapter, params, check) -> str:
        """Any other request (Suggest names): its text in prompt.md, its pictures as sheets, the answer checked
        by check(data) -> problem or None."""
        r = self._new_request(ch)
        (r.folder / "system.md").write_text(params["system"], encoding="utf-8")
        lines, names = [f"# Request {r.id}", "", f"Instructions (the system prompt): {r.folder / 'system.md'}", "",
                        "---", ""], []
        for b in params["messages"][0]["content"]:
            if b["type"] == "image":
                ext = {"image/png": ".png", "image/webp": ".webp"}.get(b["source"].get("media_type"), ".jpg")
                name = f"sheet_{len(names) + 1:02d}{ext}"
                (r.folder / name).write_bytes(base64.b64decode(b["source"]["data"]))
                names.append(name)
                lines.append(f"[Picture: {name}]")
            else:
                lines.append(b["text"])
            lines.append("")
        schema = params["output_config"]["format"]["schema"]
        lines += ["---", "", f"Answer: call submit_answer with request {json.dumps(r.id)} and your answer, a JSON "
                  f"object in this shape (JSON schema):", "", json.dumps(schema, indent=1)]
        (r.folder / "prompt.md").write_text("\n".join(lines), encoding="utf-8")
        r.reading = (f"Read these with {self.read_with}, every one:\n- the request: {r.folder / 'prompt.md'}\n"
                     f"- the instructions (the system prompt): {r.folder / 'system.md'}\n"
                     + (f"- the pictures, in {r.folder}: {', '.join(names)}\n" if names else "")
                     + f"Then answer with submit_answer (request {json.dumps(r.id)}).")
        r.check = check
        r.state = "open"
        self.note(ch.name, "request", f"{r.folder.name}: " + (f"{len(names)} pictures" if names else "text only"))
        # a helper ask (names, title, translation, hook) is one small request: an agent that's up but never
        # submits mustn't hold the job forever — a chapter's ask (ask_chapter) still waits as long as it needs
        return self._wait(ch, r, deadline=time.time() + HELPER_WAIT)

    def _check_chapter(self, ch, r, data, n, cover) -> str | None:
        """What's wrong with a chapter's answer, as fork_bridge.py checks it: every piece in one scene, in order, a
        summary, well-formed black boxes, and no long silences in a scrolling video; for a YouTube-safe project
        (cover), wording that seems to go too far. Silences and wording are asked about once each."""
        got = data.get("scenes")
        if not isinstance(got, list) or not got:
            return '"scenes" must be a non-empty list'
        if not isinstance(data.get("summary"), str) or not data["summary"].strip():
            return '"summary" must be a non-empty string'
        try:
            order = sorted(got, key=lambda s: int(s["first_piece"]))
            nxt = 1
            for s in order:
                a, b = int(s["first_piece"]), int(s["last_piece"])
                if not isinstance(s.get("narration"), str):
                    return f"scene {a}-{b}: narration must be a string"
                if a != nxt or b < a:
                    return (f"scenes must cover pieces 1-{n} in order, each once: expected a scene starting at piece "
                            f"{nxt}, got {a}-{b}")
                nxt = b + 1
        except (KeyError, TypeError, ValueError, AttributeError):
            return 'each scene needs "first_piece" and "last_piece" (numbers) and "narration"'
        if nxt != n + 1:
            return f"scenes end at piece {nxt - 1}, but there are {n} pieces"
        if cover:
            if not isinstance(data.get("cover"), list):
                return '"cover" must be a list of black boxes ([] when nothing needs covering)'
            for c in data["cover"]:
                sides = [c.get(k) if isinstance(c, dict) else None for k in ("left", "top", "right", "bottom")]
                if (not isinstance(c, dict) or not isinstance(c.get("piece"), int) or not 1 <= c["piece"] <= n
                        or not all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in sides)
                        or sides[0] >= sides[2] or sides[1] >= sides[3]):
                    return (f"cover entry {c!r}: needs piece (1-{n}) and left < right, top < bottom, each a fraction "
                            "from 0 to 1 of that piece")
        return (self._wording(ch, r, order) if cover else None) or self._silences(ch, r, order)

    def _wording(self, ch, r, order) -> str | None:
        """A FIX for a YouTube-safe answer with lines that seem to go further than it allows (wording.find). Asked
        once per request; a second answer is taken as it is, and the chapter keeps what's still flagged (Check
        wording in the chapter list)."""
        from . import wording
        found = [f for f in wording.find([s["narration"] for s in order])
                 if int(order[f["index"]]["first_piece"]) not in ch.kept]
        if not found or (r.folder / "wording_asked").exists():
            return None
        (r.folder / "wording_asked").write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
        lines = [f'- {_span(order[f["index"]])}, {f["why"]}, "{f["word"]}": {f["line"]}' for f in found]
        return ("YouTube-safe wording. A word check found lines that seem to go further than a YouTube-safe recap "
                "can (the Sex scenes and wording section of your instructions):\n" + "\n".join(lines) + "\nIn a "
                "forced or pressured scene the act is said once, plainly, and taking her clothes off belongs in that "
                "one sentence; his excitement gets a few words at most, and her body never reacts or seems to enjoy "
                "it. Give those lines what she feels, says and thinks, what he says, and the aftermath instead, and "
                "keep the scenes, pieces and black boxes as they are. Then submit the whole answer again. The check "
                "is only a word search: a line that's fine where it is (a willing scene, someone who came home) can "
                "stay as it is, since this is asked once. Say in your report which flagged lines you kept, and why.")

    def _silences(self, ch, r, order) -> str | None:
        """A FIX for an answer whose lines are too short for their pictures: the scrolling video then passes the
        rest with no voice (scroll_time.py). Asked once per request; a second answer is taken as it is, and what's
        still silent goes in silences.txt."""
        from . import scroll_time
        if ch.fixed:  # the grouping is kept: no scenes to split
            return None
        found = scroll_time.silences(ch.project, ch.id, [
            (ch.ids[int(s["first_piece"]) - 1:int(s["last_piece"])], s["narration"], None) for s in order])
        if not found:
            return None
        pages = [x for x in ch.project["pages"] if x["chapter"] == ch.id]
        scrolling = pipeline._scrolls(ch.project["settings"], pages)
        how = ("scrolls down the strip, reading each scene's line as it passes no faster than a set speed"
               if scrolling else
               "shows each scene's pieces one after another, at least a couple of seconds per piece")
        lines = []
        for f in found:
            sc = order[f["line"]]
            line = (f"- {_span(sc)}: about {f['seconds']:.0f} s with no voice. These pieces stay on screen "
                    f"for about {f['scroll']:.0f} s, and their line ({len(sc['narration'].split())} words) is "
                    f"read in about {f['read']:.0f} s.")
            if f["quiet"]:
                line += f" After it, {', '.join(_span(order[q]) for q in f['quiet'])} (left empty) pass by too."
            lines.append(line)
        if (r.folder / "silence_asked").exists():
            with self.lock, open(self.dir / "silences.txt", "a", encoding="utf-8") as out:
                out.write(f"{ch.name} ({r.folder.name}):\n" + "\n".join(lines) + "\n")
            return None
        (r.folder / "silence_asked").write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
        return (f"Long silences. The video {how}, so a line much shorter than its pictures leaves the rest "
                "playing with no voice:\n" + "\n".join(lines) + "\nSplit those pieces into more scenes, each "
                "with its own line (a line of 20 to 35 words covers about 7 to 11 seconds), or give a line more "
                "words (never over 45). Empty narration is still only for title and end cards, credits and "
                "blank pieces. In a pressured scene the extra lines carry what she thinks, says and feels, and "
                "the aftermath, never the acts. Then submit the whole answer again.")

    # -- what the MCP tools see ------------------------------------------------------

    def next_for(self, chapter: str) -> str | None:
        """What next_request says to the agent for this chapter now, or None to keep waiting."""
        with self.lock:
            if self.stopped or self.job.get("cancel"):
                return "STOPPED: the job was cancelled in the app. Stop here and report it."
            for r in self.requests:
                if r.chapter != chapter or r.state in ("done", "pending"):
                    continue
                if r.state == "draft":
                    if r.drafted:
                        continue
                    r.drafted = True
                    return (f"DRAFT {r.id}\nThe chapter before yours is still being written, so this request has no "
                            "story so far yet. Read the request and every picture sheet now and draft your scenes, "
                            "but don't submit yet. Then call next_request again: it says READY with the story so "
                            f"far.\n\n{r.reading}")
                if r.problem:
                    return f"FIX {r.id}\nYour last answer wasn't taken:\n{r.problem}\n\n{r.reading}"
                if r.drafted:
                    return (f"READY {r.id}\nThe story so far is here (below, and at the top of prompt.md). Check your "
                            f"draft against it as your brief says, then submit your answer.\n\n{r.story}")
                return f"NEXT {r.id}\n{r.reading}"
            ch = self.chapters.get(chapter)
            if ch is None:
                return None
            if ch.state == "done":
                return "CHAPTER DONE: all of it is saved. Give your report and stop."
            if ch.state == "failed":
                return f"CHAPTER FAILED: {ch.detail}\nStop and report this."
            return None

    def submit(self, r: Request, answer) -> str:
        if isinstance(answer, str):
            try:
                answer = json.loads(answer)
            except ValueError as e:
                self.note(r.chapter, "answer", f"{r.folder.name}: an answer that isn't JSON ({e})")
                raise ToolError(f"answer isn't JSON: {e}")
        if not isinstance(answer, dict):
            self.note(r.chapter, "answer", f"{r.folder.name}: an answer that isn't a JSON object")
            raise ToolError("answer must be a JSON object")
        got = answer.get("scenes")
        size = (f"{len(got)} scene{'' if len(got) == 1 else 's'}, "
                f"{sum(len(str(s.get('narration', '')).split()) for s in got if isinstance(s, dict))} words"
                if isinstance(got, list) else ", ".join(list(answer)[:6]) or "empty")
        with self.lock:
            if r.state == "done":
                return "Already saved. Call next_request for what's next."
            if r.state == "draft":
                (r.folder / "answer.early.json").write_text(json.dumps(answer, ensure_ascii=False, indent=1),
                                                            encoding="utf-8")
                self.note(r.chapter, "answer", f"{r.folder.name}: an answer ({size}) before the story so far was "
                          "here; not taken yet")
                return ("NOT YET: the story so far isn't here, so this answer wasn't taken. Call next_request: it "
                        "says READY with the story so far. Check your draft against it, then submit.")
        try:
            problem = r.check(answer)
        except Exception as e:  # noqa: BLE001  (the check itself failed: let the agent see why)
            traceback.print_exc()
            problem = f"{type(e).__name__}: {e}"
        text = json.dumps(answer, ensure_ascii=False, indent=1)
        with self.lock:
            if problem:
                r.problem = problem
                (r.folder / f"answer.bad_{int(time.time())}.json").write_text(text, encoding="utf-8")
                self.note(r.chapter, "sent back", f"{r.folder.name}: an answer ({size}) sent back: {problem[:600]}")
                return f"FIX: this answer wasn't taken.\n{problem}\nCorrect it and call submit_answer again."
            r.problem, r.answer, r.state = None, text, "done"
            (r.folder / "answer.json").write_text(text, encoding="utf-8")
            self.note(r.chapter, "taken", f"{r.folder.name}: an answer ({size}), taken")
            for sheet in r.folder.glob("sheet_*.*"):  # the pictures aren't needed again
                sheet.unlink(missing_ok=True)
        r.event.set()
        return ("SAVED. Call next_request again: a long chapter comes in parts, and when all of it is saved it says "
                "CHAPTER DONE.")

    def told(self, chapter: str, text: str):
        """Note what next_request said to a chapter's agent, once each time it changes (not every WAITING)."""
        head = text.split("\n", 1)[0].replace(f"{self.id}/", "")
        if self.handed.get(chapter) != head:
            self.handed[chapter] = head
            self.note(chapter, "told", f"next_request: {head}")

    def summary(self) -> dict:
        return {"run": self.id, "folder": str(self.dir), "agents": "app" if self.launch else "session",
                "stopped": self.stopped,
                "chapters": {c.name: c.state + (f": {c.detail}" if c.detail else "") for c in self.chapters.values()},
                "open requests": [r.id for r in self.requests if r.state in ("open", "draft")]}

    # -- writing chapters ------------------------------------------------------------

    def _progress(self):
        if self.kind != "script":
            return
        total = len(self.chapters)
        done = sum(c.state == "done" for c in self.chapters.values())
        writing = [c.name for c in self.chapters.values() if c.state == "writing"]
        self.job.update(progress=done / max(1, total),
                        message=f"Writing script with {self.label}: {done} of {total} chapters done"
                        + (f"; writing {', '.join(writing[:4])}" if writing else ""))

    def write(self, plan, workers: int, in_order: bool) -> list[bool]:
        """Narrate the planned chapters [(chapter, heads of the scenes to write, or None to regroup)], workers at a
        time; in order: each chapter is finished only after the one before it (when it's in the plan)."""
        for chapter, _ in plan:
            self.chapters[chapter["name"]] = Chapter(chapter)
        if in_order:
            by_id = {c.id: c for c in self.chapters.values()}
            ids = [c["id"] for c in store.load(self.pid)["chapters"]]
            for a, b in zip(ids, ids[1:]):
                if a in by_id and b in by_id:
                    by_id[b].before = by_id[a].ended
        self._progress()
        try:
            with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
                return list(ex.map(lambda item: self._chapter(*item), plan))  # started in chapter order
        finally:
            self.close()

    def _chapter(self, chapter, heads) -> bool:
        ch = self.chapters[chapter["name"]]
        try:
            pipeline._check(self.job)
            p = store.load(self.pid)  # earlier chapters' summaries and narration feed this one
            groups = [g for g in scenes.groups(p["panels"]) if g[0]["chapter"] == chapter["id"]]
            write = None if heads is None else [g for g in groups if g[0]["id"] in heads]
            ch.project = p
            s = p["settings"]
            instructions = script.system_prompt(s, p["characters"], output=claude.OUTPUT_SCENES,
                                                series=p.get("name"), synopsis=(p.get("source") or {}).get("summary"))
            api = _stand_in(lambda params: self.ask_chapter(ch, params))

            def narrate(where, flat, context, fixed, scroll):
                ch.ids, ch.fixed = [x["id"] for x in flat], fixed is not None
                ch.kept = {sc["first"] for sc in fixed or [] if not sc["write"]}
                return claude.narrate(MODEL_ID, instructions, where, flat, context, fixed=fixed, api=api,
                                      scroll=scroll, cover=bool(s.get("youtube_safe")))
            ch.state = "writing"
            self._progress()
            if self.launch:
                self._launch(ch)
            pipeline._api_chapter(self.job, p, chapter, groups, write, self.label, narrate)
            ch.state = "done"
            self.note(ch.name, "done", "The chapter is written and saved")
            return True
        except pipeline.Cancelled:
            ch.state, ch.detail = "failed", "cancelled"
            self.note(ch.name, "failed", "Cancelled")
            raise
        except Exception as e:  # noqa: BLE001  (one chapter failing doesn't stop the others)
            traceback.print_exc()
            ch.state, ch.detail = "failed", f"{type(e).__name__}: {e}"[:400]
            self.note(ch.name, "failed", f"Not written: {ch.detail}")
            return False
        finally:
            ch.ended.set()
            self._progress()
            if ch.proc is not None:
                t = threading.Thread(target=self._collect, args=(ch,), daemon=True)
                t.start()
                self.collectors.append(t)


# ---- the writer's entry points ----------------------------------------------------------

def plan(job, p) -> list[tuple[dict, set | None]]:
    """The chapters a script job writes, as pipeline._script_claude picks them: [(chapter, heads of the scenes to
    write, or None when the whole chapter is written and regrouped)]."""
    only = set(job["only"] or [])
    out = []
    for chapter in pipeline._chapters(job, p):
        groups = [g for g in scenes.groups(p["panels"]) if g[0]["chapter"] == chapter["id"]]
        if only:
            write = [g for g in groups if any(x["id"] in only for x in g)]
        elif job["mode"] == "redo" or chapter["id"] in pipeline._rewrite(job):
            write = groups
        else:
            write = [g for g in groups if not pipeline.script_done(g[0])]
        if write:
            regroup = not only and len(write) == len(groups)
            out.append((chapter, None if regroup else {g[0]["id"] for g in write}))
    return out


def write_script(job, p):
    """Write script with Claude Code (pipeline.run_script): one agent per chapter, a few at a time. A first
    narration goes in order (each chapter gets the story so far the one before it left, as the agents draft from
    the pictures meanwhile); chapters whose previous chapter already has its summary are written side by side."""
    opts = job.get("options") or {}
    s = p["settings"]
    launch = opts.get("agents", "app") != "session"
    own = ({"antigravity": "antigravity_workers", "grok": "grok_workers", "devin": "devin_workers"}.get(s.get("llm_provider"))
           if launch else None) or "claude_code_workers"
    workers = max(1, min(8, int(opts.get("workers") or s.get(own) or 4)))
    todo = plan(job, p)
    if not todo:
        return pipeline._nothing_to_do(job, "all scenes already have narration")
    chapters = {c["id"]: c for c in p["chapters"]}
    ids = [c["id"] for c in p["chapters"]]
    planned = {c["id"] for c, _ in todo}
    in_order = workers > 1 and any(
        ids.index(c["id"]) > 0 and ids[ids.index(c["id"]) - 1] in planned
        and not chapters[ids[ids.index(c["id"]) - 1]].get("summary") for c, _ in todo)
    run = Run(job, p, launch)
    job["claude_code_run"] = run.id
    if launch:
        run.ready(chapter_brief(p, fuller=run.grok))
    else:
        run.note("", "run", "Written by a Claude Code session's own agents")
    results = run.write(todo, workers, in_order)
    failed = [c for c in run.chapters.values() if c.state == "failed"]
    note = f"{run.label} wrote {sum(results)} of {len(todo)} chapters."
    if failed:
        note += " Not written: " + "; ".join(f"{c.name} ({c.detail[:160]})" for c in failed[:3]) + "."
    wording = pipeline.wording_note(p["id"], [c["id"] for c, _ in todo])
    if wording:
        note += f" {wording}."
    if launch:
        note += f" The agents' reports: {run.dir / 'reports.md'}"
    job["note"] = note
    if not any(results):
        raise RuntimeError(note)


class Asker:
    """ask(instructions, blocks) for a request that isn't a chapter's, with Claude Code: one agent answers every
    part, as its brief says (naming.suggest's Suggest names, youtube.suggest's title)."""

    def __init__(self, job, project, kind, chapter, brief, schema, check):
        self.schema = schema
        self.run = Run(job, project, launch=True, kind=kind)
        if isinstance(job, dict):  # (Watch the AI follows the job's latest run)
            job["claude_code_run"] = self.run.id
        self.ch = Chapter({"id": kind, "name": chapter})
        self.run.chapters[chapter] = self.ch
        self.run.ready(brief.format(series=project["name"].strip(), server=SERVER, chapter=chapter))
        self.api = _stand_in(lambda params: self.run.ask(self.ch, params, check))
        self.ch.state = "writing"
        self.run._launch(self.ch)

    def __call__(self, instructions, blocks) -> dict:
        return claude.ask(MODEL_ID, instructions, blocks, self.schema, api=self.api)

    def close(self, ok: bool):
        self.ch.state = "done" if ok else "failed"
        self.run.note(self.ch.name, self.ch.state, "Done" if ok else "Ended without an answer taken")
        self.ch.ended.set()
        t = threading.Thread(target=self.run._collect, args=(self.ch,), daemon=True)
        t.start()
        self.run.collectors.append(t)
        self.run.close()


def NameAsker(job, project) -> Asker:
    return Asker(job, project, "names", NAMES, NAMES_BRIEF, _names_schema(), _check_names)


def TitleAsker(job, project) -> Asker:
    from . import youtube
    return Asker(job, project, "title", TITLE, TITLE_BRIEF, youtube.SCHEMA, youtube.problem)


def TranslateAsker(job, project) -> Asker:
    from . import translate
    return Asker(job, project, "translation", TRANSLATION, TRANSLATE_BRIEF, translate.SCHEMA, translate.problem)


def HookAsker(job, project) -> Asker:
    from . import hook
    return Asker(job, project, "hook", HOOK, HOOK_BRIEF, hook.SCHEMA, hook.problem)


def _names_schema():
    from . import naming
    return naming.SCHEMA


def _check_names(data) -> str | None:
    groups = data.get("groups")
    if not isinstance(groups, list):
        return '"groups" must be a list, one entry per group'
    need = _names_schema()["properties"]["groups"]["items"]["required"]
    for g in groups:
        missing = [k for k in need if not isinstance(g, dict) or k not in g]
        if missing:
            return f"group entry {str(g)[:80]} is missing {', '.join(missing)}"
    return None


NAMES_BRIEF = """You suggest names for the characters that Recap Studio's character scan found in the comic "{series}". \
Recap Studio is the user's app that turns comics into narrated recap videos. It hands you its request through its \
MCP tools (server "{server}"):

1. Call next_request with chapter "{chapter}". It answers with one of:
   - NEXT <request>: a request to answer. It names the files to read.
   - FIX <request> and a problem: your answer wasn't taken. Correct it and submit again.
   - WAITING: nothing yet; call it again.
   - CHAPTER DONE: everything is saved. Give a one-line report and stop.
   - CHAPTER FAILED or STOPPED: stop, and report what it said.
2. Answer a request: read prompt.md and the instructions (system.md) it names, and EVERY picture sheet, several \
per message, in parallel. Each sheet has one labelled row per group. If a sheet doesn't show as a picture (for \
example "[media removed]"), don't answer from the text alone: stop and report PICTURES MISSING.
   Then call submit_answer with the request and your answer, a JSON object in the shape prompt.md gives. It's \
checked at once: SAVED, or FIX with what to correct.
3. Call next_request again: there may be another part.

Follow the instructions exactly; never invent a name the text doesn't give. Don't do anything else in the app.
"""

TRANSLATE_BRIEF = """You translate the text of the comic "{series}" into English, for Recap Studio's narrated recap of it. \
Recap Studio is the user's app that turns comics into narrated recap videos. It hands you its requests through \
its MCP tools (server "{server}"):

1. Call next_request with chapter "{chapter}". It answers with one of:
   - NEXT <request>: a request to answer: part of a chapter. It names the files to read.
   - FIX <request> and a problem: your answer wasn't taken. Correct it and submit again.
   - WAITING: nothing yet; call it again.
   - CHAPTER DONE: everything is saved. Give a one-line report and stop.
   - CHAPTER FAILED or STOPPED: stop, and report what it said.
2. Answer a request: read prompt.md and the instructions (system.md) it names, and EVERY picture, several per \
message, in parallel: each shows a piece of the comic with its text boxes outlined and numbered. If a picture \
doesn't show (for example "[media removed]"), don't answer from the text alone: stop and report PICTURES MISSING.
   Then call submit_answer with the request and your answer, a JSON object in the shape prompt.md gives, with \
every box. It's checked at once: SAVED, or FIX with what to correct.
3. Call next_request again: there are usually more parts, one chapter after another.

Follow the instructions exactly. Don't do anything else in the app.
"""

TITLE_BRIEF = """You suggest the YouTube title and thumbnail for Recap Studio's narrated recap of the comic "{series}". \
Recap Studio is the user's app that turns comics into narrated recap videos. It hands you its request through its \
MCP tools (server "{server}"):

1. Call next_request with chapter "{chapter}". It answers with one of:
   - NEXT <request>: the request to answer. It names the files to read.
   - FIX <request> and a problem: your answer wasn't taken. Correct it and submit again.
   - WAITING: nothing yet; call it again.
   - CHAPTER DONE: it's saved. Give a one-line report and stop.
   - CHAPTER FAILED or STOPPED: stop, and report what it said.
2. Answer the request: read prompt.md and the instructions (system.md) it names, and EVERY picture sheet, in \
parallel. Each sheet holds numbered pictures to choose the thumbnail from. If a sheet doesn't show as a picture \
(for example "[media removed]"), don't answer from the text alone: stop and report PICTURES MISSING.
   Then call submit_answer with the request and your answer, a JSON object in the shape prompt.md gives. It's \
checked at once: SAVED, or FIX with what to correct.
3. Call next_request again until CHAPTER DONE.

Follow the instructions exactly. Don't do anything else in the app.
"""

HOOK_BRIEF = """You write the opening hook of Recap Studio's narrated recap video of the comic "{series}" — the \
spoken seconds before the story starts that keep a viewer watching. Recap Studio is the user's app that turns \
comics into narrated recap videos. It hands you its request through its MCP tools (server "{server}"):

1. Call next_request with chapter "{chapter}". It answers with one of:
   - NEXT <request>: the request to answer. It names the files to read.
   - FIX <request> and a problem: your answer wasn't taken. Correct it and submit again.
   - WAITING: nothing yet; call it again.
   - CHAPTER DONE: it's saved. Give a one-line report and stop.
   - CHAPTER FAILED or STOPPED: stop, and report what it said.
2. Answer the request: read prompt.md and the instructions (system.md) it names — the hook's rules and what \
the series is about are in them, text only. First look the series up on the web (its name and its page's address \
are in the request) so the hook is grounded in what the series is really about — its premise, the hero, the \
genre's promise — then call submit_answer with the request and your answer, a JSON \
object in the shape prompt.md gives. It's checked at once: SAVED, or FIX with what to correct.
3. Call next_request again until CHAPTER DONE.

Follow the instructions exactly. Don't do anything else in the app.
"""


# ---- the agents' brief ------------------------------------------------------------------

def _split(text: str) -> list[tuple[str, str]]:
    """A brief's "## " sections: [(title, the section's text with its heading)], the part before them titled ""."""
    out = []
    for part in re.split(r"(?m)^(?=## )", text):
        m = re.match(r"## (.+)", part)
        out.append(((m.group(1).strip() if m else ""), part))
    return out


DEFAULT_NAMES = ("Use the names in the character list (in the instructions), in its spelling, and the other names "
                 "it gives. The text is read by OCR, which often misspells names or prints them in capitals: go by "
                 "the list. Someone not on the list gets the name the story gives them; never invent one.")


def _fuller_wording(p) -> str:
    """Grok's fuller wording for sex scenes between willing adults (the skill's references/grok_wording.md), to go
    right after the brief's own section; "" for a YouTube-safe project, or without the file."""
    f = SKILL / "references" / "grok_wording.md"
    if p["settings"].get("youtube_safe") or not f.exists():
        return ""
    part = dict(_split(re.sub(r"(?s)<!--.*?-->\s*", "", f.read_text(encoding="utf-8")))).get(
        "Fuller wording for this writer", "")
    return part.rstrip("\n") + "\n\n" if part else ""


def chapter_brief(p, fuller: bool = False) -> str:
    """The per-chapter agents' brief, from the narration skill: the series' saved brief when it has one (with the
    template's sections on getting the chapter from the app), else the template with the app's defaults, and the
    YouTube-safe wording for a YouTube-safe project. fuller (Grok's agents): the fuller wording for willing adult
    scenes after the sex-scene section, which keeps every age line and exception (_fuller_wording)."""
    template_file = SKILL / "references" / "brief_template.md"
    if not template_file.exists():
        raise RuntimeError(f"The recap-studio-narration skill wasn't found ({template_file}): Claude Code's agents "
                           "work from its brief.")
    template = re.sub(r"(?s)<!--.*?-->\s*", "", template_file.read_text(encoding="utf-8"))
    common = dict(_split(template))
    saved = sorted((SKILL / "series").glob(f"{p['id']}-*.md"))
    extra = _fuller_wording(p) if fuller else ""
    if saved:  # the series' own brief: names, story and its tuned rules
        out = []
        parts = _split(saved[0].read_text(encoding="utf-8"))
        if any(title == "Black boxes" for title, _ in parts):  # (a brief tuned for YouTube keeps its wording)
            extra = ""
        for title, part in parts:
            if title in ("How you get your chapter", "Paths"):  # (Paths and Loop: an older brief, for the file bridge)
                part = common["How you get your chapter"]
            elif title == "Loop":
                continue
            elif title in ("Don't", "Report (when CHAPTER DONE)") and title in common:
                part = common[title]
            out.append(part)
            if title == "Sex scenes and wording" and extra:
                out.append(extra)
        return "".join(out)
    youtube = {}
    if p["settings"].get("youtube_safe"):
        yt = re.sub(r"(?s)<!--.*?-->\s*", "", (SKILL / "references" / "youtube_wording.md").read_text(encoding="utf-8"))
        youtube = dict(_split(yt))
    out = []
    for title, part in _split(template):
        if title == "Names and story":
            part = f"## Names and story\n{DEFAULT_NAMES}\n\n"
        elif title == "Sex scenes and wording" and youtube:
            part = youtube["Sex scenes and wording"] + youtube.get("Black boxes", "")
        elif title == "Sex scenes and wording" and extra:
            part += extra
        out.append(part)
    text = "".join(out).replace("<SERIES>", p["name"].strip())
    return re.sub(r"(?s)\n<[^<>]*>(?=\n)", "", text)  # the template's notes to whoever fills it in


# ---- the MCP tools' side ------------------------------------------------------------------

def _run_for(chapter: str, finished: bool = False) -> "Run | None":
    """The latest run going on with this chapter (or, with finished, the latest that had it)."""
    return next((r for r in reversed(list(RUNS.values())) if chapter in r.chapters and (finished or not r.finished)),
                None)


def next_request(chapter: str, wait: float = 60) -> str:
    asked = time.time()
    end = asked + min(max(float(wait), 0.0), WAIT_LIMIT)
    while True:
        run = _run_for(chapter)
        if run is None:
            ended = _run_for(chapter, finished=True)
            if ended is not None and (ended.finished >= asked or time.time() >= end):
                # how it ended, for its agent waiting on it (a run that ended before answers only once no new one comes)
                return ended.next_for(chapter) or "WAITING: call next_request again."
            if time.time() < end:  # the job may be about to start: wait for it like for anything else
                time.sleep(0.5)
                continue
            names = sorted({n for r in RUNS.values() if not r.finished for n in r.chapters})
            return (f"NO RUN: no Claude Code run has a chapter named {json.dumps(chapter)}."
                    + (f" Chapters in runs now: {', '.join(names)}." if names else ""))
        text = run.next_for(chapter)
        if not text and time.time() >= end:
            text = ("WAITING: nothing new yet (the chapter before yours may still be being written). Call "
                    "next_request again.")
        if text:
            run.told(chapter, text)
            return text
        time.sleep(0.5)


def submit_answer(request: str, answer) -> str:
    run = RUNS.get(str(request).split("/")[0])
    r = next((x for x in run.requests if x.id == request), None) if run else None
    if r is None:
        raise ToolError(f"No request {request!r}: use the id next_request gave.")
    return run.submit(r, answer)
