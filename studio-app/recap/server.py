"""Local HTTP API and static UI. Binds to 127.0.0.1; with Phone access on, phone.py also serves it to the home
network, where only a phone with the key gets through, and only to the phone page and what it uses.

In server mode (system.SERVER: __main__ --server) it listens on the network instead, and every request needs the
login (auth.py): a session cookie from the login page, or the API key. Nothing is trusted for coming from this
computer, since a reverse proxy on it makes every visitor look local."""
import asyncio
import copy
import hashlib
import io
import json
import os
import re
import sys
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import cv2
import numpy as np
import soundfile as sf
from fastapi import Body, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

import requests

from . import (activity, anime, auth, bubbles, captions, charscan, claude, claude_code, cloud, cover, credits, editors,
               estimates, focus, hook, outpaint,
               fonts, tall,
               gpu, importer, magi, mcp, music, ocr, online_voices, package, panels, phone, pipeline, plugins, scenes,
               script, sources, store, system, translate, tts, turned, updates, video, voiceover, youtube)
from . import chatterbox

WEB_DIR = Path(__file__).resolve().parent / "web"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}

app = FastAPI(title="Recap Studio")


@app.middleware("http")
async def _fresh_page(request, call_next):
    """The page itself (index.html, app.js, style.css) is checked for a newer copy on every load, so a browser never
    mixes an old script with a new page after an update."""
    response = await call_next(request)
    if not request.url.path.startswith(("/api/", "/files/", "/mcp")):
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


REFUSED = {
    "not-home": "Recap Studio only answers phones on the same home network as the PC it runs on.",
    "no-key": "This phone hasn't been linked: on the PC, open Recap Studio's Settings → Phone and scan the QR code "
              "with this phone's camera.",
    "not-here": "That's only on the PC: the phone page shows the recaps' progress and can pause or run them.",
}


@app.middleware("http")
async def _phone_guard(request: Request, call_next):
    """A request from another device (Phone access, phone.py): through only from a linked phone on the home network,
    and only to the phone page and what it uses. The QR code's link sets the phone's cookie. (A server checks its
    login instead: _login_guard.)"""
    host = request.client.host if request.client else ""
    if system.SERVER or phone.local(host):
        return await call_next(request)
    verdict = phone.check(request.method, request.url.path, host, request.cookies.get(phone.COOKIE),
                          request.query_params.get("key"))
    if verdict == "ok":
        return await call_next(request)
    if verdict == "pair":
        response = RedirectResponse("/phone", status_code=303)
        response.set_cookie(phone.COOKIE, request.query_params["key"], max_age=phone.KEEP_DAYS * 86400,
                            httponly=True, samesite="lax")
        return response
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": REFUSED[verdict]}, status_code=403)
    return HTMLResponse(f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, '
                        f'initial-scale=1"><title>Recap Studio</title><body style="font:16px system-ui;background:'
                        f'#18181b;color:#e4e4e7;padding:24px"><h3>Recap Studio</h3><p>{REFUSED[verdict]}</p>',
                        status_code=403)


# what a server answers before its login: the login page and what it asks
OPEN = {"/login", "/icon.ico", "/api/auth", "/api/auth/login", "/api/auth/setup"}


def signed_in(request: Request) -> str | None:
    """Server mode: who the request comes from (the session's user, or "api" for the API key); None if nobody."""
    return auth.session_user(request.cookies.get(auth.COOKIE)) or (
        "api" if auth.api_key_ok(request.headers.get("x-api-key")) else None)


@app.middleware("http")
async def _login_guard(request: Request, call_next):
    """Server mode: every request needs the login, except the login page and what it asks. A page is sent to the
    login page; anything else is refused (401)."""
    if not system.SERVER or request.url.path in OPEN or signed_in(request):
        return await call_next(request)
    if request.url.path.startswith(("/api/", "/files/", "/mcp", "/plugin-web/")) or request.method != "GET":
        return JSONResponse({"detail": "Sign in to Recap Studio first."}, status_code=401)
    return RedirectResponse("/login", status_code=303)


# ---- the server's login (auth.py) ----

@app.get("/login")
def login_page():
    return FileResponse(WEB_DIR / "login.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/auth")
def auth_status(request: Request):
    """Whether this is a server, whether its login is set up yet, and who's signed in."""
    if not system.SERVER:
        return {"server": False}
    who = signed_in(request)
    if not auth.configured():
        auth.setup_code()  # (made and logged now, if it wasn't: after --reset-login while it ran)
    return {"server": True, "configured": auth.configured(), "user": who if who and who != "api" else None,
            "code_place": None if auth.configured() else os.environ.get("RECAP_CODE_PLACE")}


def _client(request: Request) -> str:
    return request.client.host if request.client else ""


def _signed_in_response(name: str, request: Request) -> JSONResponse:
    response = JSONResponse({"ok": True, "user": name})
    response.set_cookie(auth.COOKIE, auth.session(name), max_age=auth.SESSION_DAYS * 86400, httponly=True,
                        samesite="strict", secure=request.url.scheme == "https")
    return response


@app.post("/api/auth/setup")
def auth_setup(request: Request, code: str = Body(..., embed=True), user: str = Body(..., embed=True),
               password: str = Body(..., embed=True)):
    """The first visit: the setup code from the server's log, then the login."""
    if not system.SERVER:
        raise HTTPException(404, "Only a server has a login")
    host = _client(request)
    if auth.wait(host):
        raise HTTPException(429, f"Too many wrong tries: wait {auth.wait(host)} seconds.")
    try:
        auth.setup(code, user, password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except PermissionError as e:
        auth.failed(host)
        raise HTTPException(403, str(e))
    auth.succeeded(host)
    return _signed_in_response(auth.user(), request)


@app.post("/api/auth/login")
def auth_login(request: Request, user: str = Body(..., embed=True), password: str = Body(..., embed=True)):
    if not system.SERVER:
        raise HTTPException(404, "Only a server has a login")
    host = _client(request)
    if auth.wait(host):
        raise HTTPException(429, f"Too many wrong passwords: wait {auth.wait(host)} seconds.")
    if not auth.password_ok(user, password):
        auth.failed(host)
        raise HTTPException(401, "That username and password don't match.")
    auth.succeeded(host)
    return _signed_in_response(auth.user(), request)


@app.post("/api/auth/logout")
def auth_logout():
    response = JSONResponse({"ok": True})
    response.delete_cookie(auth.COOKIE)
    return response


@app.post("/api/auth/password")
def auth_password(request: Request, current: str = Body(..., embed=True), user: str = Body(..., embed=True),
                  password: str = Body(..., embed=True)):
    """A new username and password: every browser is signed out, then this one signed in again."""
    if not system.SERVER:
        raise HTTPException(404, "Only a server has a login")
    try:
        auth.change(current, user, password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    return _signed_in_response(auth.user(), request)


@app.get("/api/server")
def server_settings():
    """Settings → Server: where it listens (from the next start), the API key, and whether plugins can be added."""
    if not system.SERVER:
        raise HTTPException(404, "This copy isn't a server")
    host, port = auth.address()
    return {"user": auth.user(), "api_key": auth.api_key(), "host": host, "port": port,
            "listening": updates.LAUNCH.get("listen") or f"{host}:{port}", "allow_plugins": system.ALLOW_PLUGINS,
            # (started with --host or --port: those win over the saved address, at every start)
            "command_line": bool(updates.LAUNCH.get("port") or "--host" in updates.LAUNCH.get("extra", []))}


@app.put("/api/server")
def server_address(host: str = Body(..., embed=True), port: int = Body(..., embed=True)):
    if not system.SERVER:
        raise HTTPException(404, "This copy isn't a server")
    host = host.strip()
    if not re.fullmatch(r"[0-9a-fA-F:.]+|[A-Za-z0-9.-]+", host) or not 1 <= port <= 65535:
        raise HTTPException(400, "That isn't an address and port to listen on.")
    auth.set_address(host, port)
    return server_settings()


@app.post("/api/server/api-key")
def server_new_key():
    """A new API key: programs with the old one (Claude Code's MCP server, scripts) need the new one."""
    if not system.SERVER:
        raise HTTPException(404, "This copy isn't a server")
    auth.new_api_key()
    return server_settings()


def _may_add_code():
    """Server mode: a plugin list or source plugin (code that runs on the server) is added from the server itself,
    unless it was started with --allow-plugins: a stolen session can't add code."""
    if system.SERVER and not system.ALLOW_PLUGINS:
        raise HTTPException(403, "On a server, source plugins and plugin lists are added only when it's started with "
                                 "--allow-plugins (see the server's docs). Recap Studio's own plugins can be installed "
                                 "as usual.")


@app.on_event("startup")
def _startup():
    store.move_old_layout()  # an installed copy that kept its data beside itself (__main__ does it first)
    store.name_folders()     # folders still named by project id take their project's name
    store.move_video_settings()  # video settings were app-wide until 0.1.1: each project keeps its own
    pipeline.start_worker()
    if not system.SERVER:
        phone.restore(app)   # Phone access, when it was on (a server's browser is the interface already)
    def check_sources():
        sources.sync_lists()  # the member's plugin lists: new plugins installed, new versions got
        if store.global_settings().get("check_new_chapters"):  # each project's new chapters, from its source
            sources.check_all()
    threading.Thread(target=check_sources, daemon=True, name="new-chapters").start()


@app.on_event("shutdown")
def _shutdown():
    sources.stop_all()  # the plugins' processes


# ---- Phone access (phone.py): Settings → Phone on the PC, and the phone page ----

@app.get("/api/phone")
def phone_status():
    return phone.status()


@app.put("/api/phone")
def phone_switch(enabled: bool = Body(..., embed=True)):
    if enabled and system.SERVER:
        raise HTTPException(400, "A server has no phone page: open Recap Studio's own address in the phone's browser.")
    return phone.start(app) if enabled else phone.stop()


@app.post("/api/phone/key")
def phone_forget():
    """Forget phones: the ones linked before have to scan the QR code again."""
    return phone.new_key()


@app.get("/api/phone/qr.png")
def phone_qr():
    return Response(phone.qr_png(), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/phone")
def phone_page():
    return FileResponse(WEB_DIR / "phone.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/m/projects")
def phone_projects():
    out = []
    for x in store.list_all():
        try:
            out.append(phone.summary(store.load(x["id"])))
        except (KeyError, ValueError):
            continue
    return out


@app.get("/api/m/projects/{pid}")
def phone_project(pid: str):
    return phone.summary(_project(pid), full=True)


@app.put("/api/m/projects/{pid}/settings")
def phone_settings(pid: str, settings: dict = Body(...)):
    """The few project settings the phone can change."""
    _project(pid)
    own = {k: kind(v) for k, v in settings.items() if (kind := phone.PHONE_SETTINGS.get(k))}
    store.update(pid, lambda p: p["settings"].update(own))
    return phone.summary(_project(pid), full=True)


def _project(pid: str) -> dict:
    try:
        return store.load(pid)
    except KeyError:
        raise HTTPException(404, "Project not found")


# ---- projects --------------------------------------------------------------

@app.get("/api/projects")
def list_projects():
    """Every project, with how far it is and its latest job's state (for the library's cards and the sidebar)."""
    out = store.list_all()
    for p in out:
        j = pipeline.latest_for(p["id"])
        p["job"] = {"status": j["status"], "message": j.get("message", ""), "pause_reason": j.get("pause_reason")} if j else None
    return out


@app.post("/api/projects")
def create_project(name: str = Body("Untitled", embed=True), settings: dict | None = Body(None, embed=True)):
    """A new project, with the New project dialog's choices (the kind of comic, how its video looks)."""
    try:
        p = store.create(name, settings)
    except (TypeError, ValueError) as e:
        raise HTTPException(400, f"Those settings don't fit: {e}")
    plugins.emit("project_created", project=p)
    return p


@app.get("/api/projects/new-settings")
def new_project_settings():
    """The New project dialog's starting choices: the last project's."""
    return store.new_project_settings()


@app.get("/api/projects/{pid}")
def get_project(pid: str, request: Request):
    """The project with its latest job. The page asks for it every 1.5 s while a job runs, and a big project
    (200 chapters, 12 MB) took a second to answer, mostly in FastAPI's encoder, which starved the job of the
    interpreter lock: so it's written out directly, and with an ETag of the project (the job left out, as it changes
    every second), so a page that sends it back gets 304 and nothing to parse when nothing has changed."""
    p = _project(pid)
    eff = store.prompt_for(p["settings"])  # the prompt the writer gets (Hindi set when the language's Hindi)
    p = {**p, "effective_prompt": {k: eff.get(k) for k in ("persona", "rules", "styles")}}
    body = json.dumps(p, ensure_ascii=False, separators=(",", ":"))
    tag = '"' + hashlib.blake2b(body.encode("utf-8"), digest_size=16).hexdigest() + '"'
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers={"ETag": tag})
    job = json.dumps(pipeline.public(pipeline.latest_for(pid)), ensure_ascii=False, separators=(",", ":"))
    return Response(f'{body[:-1]},"job":{job}}}'.encode("utf-8"), media_type="application/json",
                    headers={"ETag": tag})


@app.get("/api/projects/{pid}/job")
def get_project_job(pid: str):
    """Just the project's latest job (null when it never had one): what the page polls while one runs."""
    _project(pid)
    return pipeline.public(pipeline.latest_for(pid))


@app.patch("/api/projects/{pid}")
def rename_project(pid: str, name: str = Body(..., embed=True)):
    """The project's folder takes the new name too, unless a job is using it (then on the next start)."""
    _project(pid)
    p = store.update(pid, lambda p: p.update(name=name.strip() or p["name"]))
    job = pipeline.latest_for(pid)
    if not (job and job["status"] in pipeline.ACTIVE):
        store.rename_folder(pid)
    return p


def _show(folder: Path):
    """A folder in File Explorer (Windows) or the desktop's file manager (Linux)."""
    if system.SERVER:
        raise HTTPException(400, "On a server, there's no folder to show here: download the files from the Video stage.")
    try:
        system.open_folder(folder)
    except OSError as e:
        raise HTTPException(500, f"Couldn't open {folder}: {e}")


@app.post("/api/projects/{pid}/show-folder")
def show_project_folder(pid: str):
    _project(pid)
    _show(store.project_dir(pid))
    return {"ok": True}


# ---- where projects are saved (Settings → Projects folder) ----

@app.get("/api/storage")
def storage():
    root = store.projects_root()
    return {"projects": str(root), "default": str(store.paths.DEFAULT_PROJECTS), "synced": store.paths.synced(root),
            "data": str(store.DATA_ROOT), "addons": str(store.ADDONS_DIR),
            "installed": store.paths.INSTALLED, "move": store.MOVE}


@app.post("/api/storage/show")
def storage_show():
    root = store.projects_root()
    root.mkdir(parents=True, exist_ok=True)
    _show(root)
    return {"ok": True}


@app.post("/api/storage/check")
def storage_check(folder: str = Body(..., embed=True)):
    """Whether projects can go in this folder, and whether a cloud service syncs it (before choosing it)."""
    try:
        path = store.check_folder(folder)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"folder": str(path), "synced": store.paths.synced(path)}


@app.post("/api/storage/projects")
def storage_projects(folder: str = Body(..., embed=True), move: bool = Body(True, embed=True)):
    """Use another projects folder, moving the projects there (move) or leaving them where they are."""
    if any(j["status"] in pipeline.ACTIVE for j in pipeline.jobs.values()):
        raise HTTPException(409, "A job is running. Let it finish, or cancel it, before moving the projects.")
    try:
        store.move_projects(folder, move)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return storage()


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    """Removes the project folder only; folders that chapters were imported from are not touched."""
    _project(pid)
    _no_running_job(pid)
    store.delete(pid)
    return {"ok": True}


@app.post("/api/projects/open-file")
def open_project_file(path: str = Body(..., embed=True)):
    """A new project from a project file (.recap) saved by Save as file."""
    try:
        p = package.open_file(path)
    except (FileNotFoundError, ValueError, zipfile.BadZipFile) as e:
        raise HTTPException(400, str(e) if not isinstance(e, zipfile.BadZipFile) else "That file isn't a zip archive")
    return {"id": p["id"], "name": p["name"]}


@app.post("/api/projects/open-file/upload")
async def open_project_upload(file: UploadFile):
    """A project file sent from the browser (a server's, or any browser's): saved beside the data, then opened."""
    folder = store.DATA_ROOT / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{uuid.uuid4().hex}.recap"
    try:
        with open(target, "wb") as f:
            while chunk := await file.read(1 << 20):
                f.write(chunk)
        return await run_in_threadpool(open_project_file, str(target))  # (a big project takes a minute)
    finally:
        target.unlink(missing_ok=True)


@app.get("/api/update")
def update_status():
    """This copy's version, and whether GitHub has a newer release (asked once per start, in the background)."""
    updates.check_in_background()
    return updates.status()


@app.post("/api/update/check")
def update_check():
    return updates.check(force=True)


@app.post("/api/update/install")
def update_install():
    """Download the latest release and install it; the app closes, and the update opens it again."""
    if any(j["status"] in pipeline.ACTIVE for j in pipeline.jobs.values()):
        raise HTTPException(409, "A job is running. Let it finish, or cancel it, before updating.")
    try:
        return updates.start()
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.post("/api/update/skip")
def update_skip(version: str = Body(..., embed=True)):
    updates.skip(version)
    return updates.status()


@app.post("/api/update/page")
def update_page():
    """The release's page on GitHub, in the default browser."""
    updates.open_page()
    return {"opened": True}


@app.get("/api/settings")
def get_global_settings():
    """App-wide settings (writer, voice, video) shared by every project."""
    return {**store.global_settings(), **store.video_defaults()}


@app.put("/api/settings")
def update_global_settings(settings: dict = Body(...)):
    if "theme" in settings and settings["theme"] not in ("system", "light", "dark"):
        raise HTTPException(400, "theme: system, light or dark")
    return store.update_global(settings)


@app.put("/api/projects/{pid}/settings")
def update_settings(pid: str, settings: dict = Body(...)):
    """Per-project settings; app-wide keys sent here are saved to the global settings."""
    _project(pid)
    if "tall_picks" in settings or "expand_picks" in settings:
        # sent whole by a page opened before set_pick: its list may be old, and would undo newer crops
        raise HTTPException(409, "This page is from before an update: refresh it, then set the crop again")
    clean = {k: v for k, v in settings.items() if k in store.DEFAULT_SETTINGS}
    if "backdrop_alpha" in clean:  # a typed value isn't held to the input's max: keep it in range
        try:
            clean["backdrop_alpha"] = min(1.0, max(0.05, float(clean["backdrop_alpha"])))
        except (TypeError, ValueError):
            clean.pop("backdrop_alpha")
    for key in ("rules", "styles", "skip_steps"):
        if key in clean:
            if not isinstance(clean[key], list):
                raise HTTPException(400, f"{key} must be a list")
            clean[key] = [str(x) for x in clean[key]]
    shared = {k: v for k, v in clean.items() if k in store.GLOBAL_KEYS}
    if shared:
        store.update_global(shared)
    own = {k: v for k, v in clean.items() if k not in store.GLOBAL_KEYS}
    return store.update(pid, lambda p: p["settings"].update(own))


@app.put("/api/projects/{pid}/picks")
def set_pick(pid: str, file: str = Body(..., embed=True), tall: str | float | list | None = Body(None, embed=True),
             expand: list | None = Body(None, embed=True)):
    """The part one picture shows: its pick in tall_picks (tall) or in expand_picks (expand), or neither (back to
    the project's setting). Only this picture's changes, whatever else the page asking knows of."""
    _project(pid)

    def apply(p):
        if not any(x["file"] == file for x in p["panels"]):
            raise HTTPException(404, "That picture isn't in the project any more: refresh the page")
        for key, value in (("tall_picks", tall), ("expand_picks", expand)):
            picks = p["settings"].get(key) or {}
            picks.pop(file, None)
            if value is not None and value != "auto":
                picks[file] = value
            p["settings"][key] = picks
        ai = p["settings"].get("ai_picks")  # a pick of yours settles it: off the review list
        if ai and file in ai:
            ai.remove(file)
    return store.update(pid, apply)


@app.put("/api/projects/{pid}/hook")
def set_hook(pid: str, index: int = Body(0, embed=True), text: str = Body(None, embed=True),
             panels: list | None = Body(None, embed=True)):
    """The video's opening hook, edited by hand on chapter 0's card (the writer's draft is kept as
    p["hook"]["scenes"]). text saves scene `index`'s line so the render uses it as-is — empty leaves
    it for the writer to draft again. panels is that scene's picked panel ids, in play order —
    empty goes back to its share of the automatic picks (pipeline._scene_picks)."""
    p = _project(pid)

    def apply(q):
        h = dict(q.get("hook") or {})
        scs = hook.scenes_of(h)
        if not 0 <= index <= len(scs):
            return
        while len(scs) <= index:
            scs.append({"text": "", "panels": []})
        if text is not None:
            t = text.strip()
            sc = dict(scs[index])
            if t != (sc.get("text") or "").strip():  # the kept voice no longer matches the words
                for k in ("audio", "duration", "audio_rev"):
                    sc.pop(k, None)
            sc["text"] = t
            scs[index] = sc
            h.update(lang=(q["settings"].get("narration_language") or "").strip(),
                     by="you", created=time.time())
        if panels is not None:
            known = {x["id"] for x in q["panels"]}
            scs[index]["panels"] = [str(i) for i in panels if i in known]  # in the order they were clicked
        h = {k: v for k, v in h.items() if k in ("lang", "by", "created")}
        h.update(scenes=scs, v=4)
        q["hook"] = h
    return store.update(pid, apply)


@app.post("/api/projects/{pid}/hook/scene")
def hook_scene(pid: str, op: str = Body(..., embed=True), index: int = Body(0, embed=True),
               to: int = Body(None, embed=True)):
    """Chapter 0's scenes themselves: "add" puts an empty one after index, "del" removes it, "move"
    puts it at position to."""
    p = _project(pid)

    def apply(q):
        h = dict(q.get("hook") or {})
        scs = hook.scenes_of(h)
        if op == "add":
            scs.insert(min(index + 1, len(scs)), {"text": "", "panels": []})
        elif op == "del" and 0 <= index < len(scs):
            scs.pop(index)
        elif op == "move" and 0 <= index < len(scs) and to is not None and 0 <= to < len(scs):
            scs.insert(to, scs.pop(index))
        base = {k: v for k, v in h.items() if k in ("lang", "by", "created")}
        base.update(scenes=scs, v=4)
        q["hook"] = base
    return store.update(pid, apply)


@app.get("/api/projects/{pid}/tall_panels")
def tall_panels(pid: str):
    """The scene pictures too tall for the frame (they'd pan through it): the ones "Choose for
    each panel" offers, sorted tallest first, each with the pick made for it."""
    p = _project(pid)
    d = store.project_dir(pid)
    s = p["settings"]
    W, H = video.frame_size(s)
    expand = outpaint.wanted(s)
    picks = s.get("tall_picks") or {}
    base = d.resolve()
    out, seen = [], set()
    for chapter in p["chapters"]:
        try:
            items, _ = pipeline.video_items(p, d, chapter)
        except Exception:
            continue
        for it in items:
            if it.get("type") != "scene":
                continue
            srcs = it.get("image_src") or [Path(x).name for x in it["images"]]
            for path, orig in zip(it["images"], srcs):
                if orig in seen:
                    continue
                wh = tall.dims(path)
                if not wh or not tall.tall(wh[0], wh[1], W, H, expand):
                    continue
                seen.add(orig)
                rel = Path(path).resolve()
                rel = str(rel.relative_to(base)).replace("\\", "/") if base in rel.parents else f"panels/{orig}"
                out.append({"file": orig, "img": rel, "w": wh[1], "h": wh[0],
                            "tallness": round(wh[0] / wh[1], 2), "pick": picks.get(orig, "auto"),
                            "win": min(wh[0], tall._window(wh[1], W, H)),
                            "chapter": chapter["name"]})
    out.sort(key=lambda x: -x["tallness"])
    return out


@app.get("/api/projects/{pid}/panel_dims")
def panel_dims(pid: str):
    """Every piece's picture's (width, height), read from its header — the views that work with the
    frame's shape (the Not 16:9 filter's list)."""
    p = _project(pid)
    d = store.project_dir(pid)
    out = {}
    for x in p["panels"]:
        wh = tall.dims(d / "panels" / x["file"])
        if wh:
            out[x["file"]] = [wh[1], wh[0]]
    return {"dims": out}


@app.post("/api/projects/{pid}/reset-prompt")
def reset_prompt(pid: str):
    """Put persona, rules and styles back to the built-in defaults (the run note is kept)."""
    _project(pid)
    return store.update(pid, lambda p: p["settings"].update(copy.deepcopy(store.DEFAULT_PROMPT)))


@app.put("/api/projects/{pid}/characters")
def save_characters(pid: str, characters: list[dict] = Body(..., embed=True)):
    _project(pid)
    fields = ("name", "gender", "aliases", "description",
              "source")  # where it came from, when a plugin preloaded it (Find the series: "AniList")
    folder = store.project_dir(pid) / "characters"

    def pictures(x):
        return [n for n in x.get("pictures") or [] if _picture_name(n) and (folder / n).is_file()]
    clean = [
        {"id": str(c.get("id") or uuid.uuid4().hex[:8]), **{f: str(c.get(f) or "") for f in fields},
         "unnamed": bool(c.get("unnamed")),  # the story hasn't given their name: the name is their role
         "pictures": pictures(c),
         # other looks: an alter ego, disguise, transformation, younger self... (see script.system_prompt)
         "looks": [{"id": str(lk.get("id") or uuid.uuid4().hex[:8]), "label": str(lk.get("label") or ""),
                    "note": str(lk.get("note") or ""), "pictures": pictures(lk)} for lk in c.get("looks") or []]}
        for c in characters
    ]
    p = store.update(pid, lambda p: p.update(characters=clean))
    kept = {n for c in clean for x in [c, *c["looks"]] for n in x["pictures"]}
    for f in folder.glob("*.png") if folder.is_dir() else []:  # pictures of removed characters
        if f.name not in kept:
            f.unlink(missing_ok=True)
    return p


# Pictures of each character, for Magi's speaker detection (it matches the people it finds to these).

def _picture_name(name: str) -> bool:
    return bool(re.fullmatch(r"[a-f0-9]{8}_[a-f0-9]{8}\.png", name))


def _add_picture(pid: str, cid: str, img, look: str | None = None) -> dict:
    """Save a picture of a character, or of one of its other looks."""
    if img is None or img.size == 0:
        raise HTTPException(400, "That picture couldn't be read")
    folder = store.project_dir(pid) / "characters"
    folder.mkdir(exist_ok=True)
    h, w = img.shape[:2]
    s = min(1.0, 800 / max(h, w))  # plenty for recognising a face; keeps the project small
    if s < 1:
        img = cv2.resize(img, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    name = f"{cid[:8]}_{uuid.uuid4().hex[:8]}.png"

    def apply(p):
        c = next((c for c in p["characters"] if c["id"] == cid), None)
        if c is None:
            raise HTTPException(404, "Character not found (save it first)")
        if look:
            c = next((lk for lk in c.get("looks") or [] if lk["id"] == look), None)
            if c is None:
                raise HTTPException(404, "That look was not found (save it first)")
        panels.imwrite(folder / name, img)
        c.setdefault("pictures", []).append(name)
    return store.update(pid, apply)


@app.post("/api/projects/{pid}/characters/{cid}/pictures")
async def upload_character_pictures(pid: str, cid: str, files: list[UploadFile], look: str | None = None):
    _project(pid)
    p = None
    for f in files:
        data = np.frombuffer(await f.read(), np.uint8)
        p = _add_picture(pid, cid, cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None, look)
    return p or _project(pid)


@app.post("/api/projects/{pid}/characters/{cid}/pictures/from-panel")
def character_picture_from_panel(pid: str, cid: str, panel: str = Body(..., embed=True),
                                 box: list[float] | None = Body(None, embed=True),
                                 look: str | None = Body(None, embed=True)):
    """A picture cut from a panel: box is [x0, y0, x1, y1] in the panel image's pixels (None = all of it)."""
    p = _project(pid)
    x = next((x for x in p["panels"] if x["id"] == panel), None)
    if x is None:
        raise HTTPException(404, "Panel not found")
    img = panels.imread(store.project_dir(pid) / "panels" / x["file"])
    if img is not None and box:
        h, w = img.shape[:2]
        x0, y0, x1, y1 = (int(max(0, min(v, lim))) for v, lim in zip(box, (w, h, w, h)))
        img = img[min(y0, y1):max(y0, y1), min(x0, x1):max(x0, x1)]
    return _add_picture(pid, cid, img, look)


@app.get("/api/projects/{pid}/estimate")
def estimate(pid: str, chapters: str = ""):
    """How long each step would take on these chapters (comma-separated ids; all when empty):
    doing what's left ("missing", as Run all and Continue do) or redoing everything ("redo")."""
    p = _project(pid)
    chosen = [c for c in chapters.split(",") if c] or None
    steps = ["panels", "ocr", "script", "audio", "voicecheck", "enhance", "video"] + (["scan"] if charscan.installed() else [])
    each = {mode: {s: estimates.estimate(p, chosen, [s], mode == "missing")[s] for s in steps}
            for mode in ("missing", "redo")}
    # Export for editors, either way (the dialog shows both)
    kinds = {kind: estimates.estimate({**p, "settings": {**p["settings"], "editor_export": kind}}, chosen,
                                      ["editors"])["editors"] for kind in editors.KINDS}
    # Run all: what's left, step after step (the voice and video allow for the script it writes)
    return {**each, "editors": kinds, "run_all": estimates.estimate(p, chosen, pipeline.STEPS, True)}


@app.get("/api/projects/{pid}/ai-runs")
def ai_runs(pid: str):
    """The project's writer runs, newest first, for the AI activity window (activity.py)."""
    _project(pid)
    return activity.runs(pid)


@app.get("/api/projects/{pid}/ai-activity")
def ai_activity(pid: str, run: str = ""):
    """What one writer run's agents did and wrote (the newest run when none is named), for the AI activity window:
    the app's notes, each agent's steps (its thinking, tool calls and results) and its answers."""
    _project(pid)
    run = run or next((r["id"] for r in activity.runs(pid)), "")
    if not run:
        raise HTTPException(404, "No AI has written for this project yet.")
    try:
        return activity.view(pid, run)
    except FileNotFoundError:
        raise HTTPException(404, "That run isn't in the project's folder any more.")


@app.get("/api/projects/{pid}/prompt-preview")
def prompt_preview(pid: str):
    """What the model receives first: the first batch of scenes (Ollama) or of a chapter (Claude)."""
    p = _project(pid)
    s = p["settings"]
    if s.get("llm_provider") in ("claude", "claude_code", "antigravity", "grok", "devin", *cloud.PROVIDERS):  # a whole chapter per request
        chapter = p["chapters"][0]["name"] if p["chapters"] else "the first chapter"
        pieces = [x for x in p["panels"] if x.get("enabled", True) and p["chapters"]
                  and x["chapter"] == p["chapters"][0]["id"]]
        listing = "\n".join(f"Piece {n}: [image]  Text read from piece {n}: {x.get('text', '')[:80]!r}"
                            for n, x in enumerate(pieces[:6], 1))
        more = f"\n… and {len(pieces) - 6} more pieces" if len(pieces) > 6 else ""
        return {
            "system": script.system_prompt(s, p["characters"], output=claude.OUTPUT_SCENES,
                                            series=p.get("name"), synopsis=(p.get("source") or {}).get("summary")),
            "user": (f"This is the beginning of the story.\n\nNarrate the following {len(pieces)} pieces "
                     f"from {chapter}, in reading order.\n{listing}{more}\n\n{claude.GROUPING}"),
        }
    first = scenes.groups(p["panels"])[: max(1, int(s["panels_per_batch"]))]
    marks = script.chapter_markers(p)
    sample = ([(n, "\n".join(x.get("text", "") for x in g if x.get("text")), marks.get(g[0]["id"], ""))
               for n, g in enumerate(first, 1)] or [(1, "(text read from the panel)")])
    return {
        "system": script.system_prompt(s, p["characters"],
                                       series=p.get("name"), synopsis=(p.get("source") or {}).get("summary")),
        "user": script.user_prompt(sample, "", bool(s["use_vision"])),
    }


# ---- pages -----------------------------------------------------------------

def _save_image(data: bytes, dest: Path) -> tuple[int, int] | None:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return None
    panels.imwrite(dest, img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return img.shape[1], img.shape[0]


@app.post("/api/projects/{pid}/pages")
async def upload_pages(pid: str, files: list[UploadFile], place: str = Form("number")):
    """Each dropped .zip/.cbz becomes a chapter, and so does a file of a type a plugin reads (or each part of it,
    a volume's chapters); loose images together become one chapter, or one per folder they were dropped in (a file
    named "Series/Chapter 3/001.jpg": the folders are named as Import a folder names them). They're placed as
    importer.place says (by chapter number unless told otherwise). The files a plugin's type couldn't read come back
    in skipped, with why."""
    _project(pid)
    pages_dir = store.project_dir(pid) / "pages"
    groups: list[tuple[str | None, list[tuple[str, bytes]]]] = []
    loose: dict[str, list[tuple[str, bytes]]] = {}  # by the folder they were dropped in ("" for none)
    skipped: list[dict] = []
    for f in files:
        data = await f.read()
        path = (f.filename or "page").replace("\\", "/")
        name = os.path.basename(path)
        folder = "/".join(x for x in path.split("/")[:-1] if x not in ("", ".", ".."))
        if name.lower().endswith((".zip", ".cbz")):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                imgs = [(i.filename, z.read(i)) for i in z.infolist()
                        if not i.is_dir() and Path(i.filename).suffix.lower() in IMAGE_EXT]
            groups.append((Path(name).stem, imgs))
        elif Path(name).suffix.lower() in importer.FILE_TYPES:
            parts = await asyncio.to_thread(importer.read_file, name, data, skipped)
            groups += [(title or Path(name).stem, imgs) for title, imgs in parts]
        elif Path(name).suffix.lower() in IMAGE_EXT:
            loose.setdefault(folder, []).append((name, data))
    folders = sorted((k for k in loose if k), key=store.natural_key)
    titles = dict(zip(folders, importer._names([k.split("/") for k in folders]))) if folders else {}
    groups += [(titles[k], loose[k]) for k in folders]
    if "" in loose:
        groups.append((None, loose[""]))

    def apply(p):
        added, new = 0, []
        for title, imgs in groups:
            imgs.sort(key=lambda x: store.natural_key(x[0]))
            cid = store.new_chapter_id(p)
            pages = []
            for i, (orig, data) in enumerate(imgs):
                fname = f"{cid}_{i:04d}.jpg"
                size = _save_image(data, pages_dir / fname)
                if size:
                    pages.append({"file": fname, "name": orig, "w": size[0], "h": size[1], "chapter": cid})
            if pages:
                p["chapters"].append({"id": cid, "name": title or f"Chapter {len(p['chapters']) + 1}", "source": None})
                p["pages"].extend(pages)
                new.append(cid)
                added += len(pages)
        importer.place(p, new, place)
        return {"added": added, "total": len(p["pages"]), "duplicates": importer.duplicates(p, new), "skipped": skipped}
    return store.update(pid, apply)


@app.post("/api/projects/{pid}/scan-folder")
def scan_folder(pid: str, path: str = Body(..., embed=True)):
    p = _project(pid)
    skipped = []
    try:
        return {"path": path, "chapters": importer.summary(path, p, skipped), "skipped": skipped}
    except FileNotFoundError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/import-folder")
def import_folder(pid: str, path: str = Body(..., embed=True), keys: list[str] | None = Body(None, embed=True),
                  place: str = Body("number", embed=True)):
    """Chapters can be added while a job runs: the job goes on with the chapters it started with."""
    _project(pid)
    try:
        return store.update(pid, lambda p: importer.import_into(p, path, keys, place))
    except FileNotFoundError as e:
        raise HTTPException(400, str(e))


def _remove_chapter_files(p: dict, chapter_ids: set[str]) -> None:
    d = store.project_dir(p["id"])
    for x in p["pages"]:
        if x["chapter"] in chapter_ids and x.get("file"):
            (d / "pages" / x["file"]).unlink(missing_ok=True)
    for x in p["panels"]:
        if x["chapter"] in chapter_ids:
            (d / "panels" / x["file"]).unlink(missing_ok=True)
            if x.get("audio"):
                (d / "audio" / x["audio"]).unlink(missing_ok=True)
    for cid in chapter_ids:  # the chapter's rendered video pieces, its video for editors, its recording
        for f in [*(d / "render").glob(f"{cid}-*"), *(d / "editors").glob(f"{cid}-*"), *(d / "voiceover").glob(f"{cid}.*")]:
            f.unlink(missing_ok=True)


def _no_running_job(pid: str):
    job = pipeline.latest_for(pid)
    if job and job["status"] in pipeline.ACTIVE:
        raise HTTPException(409, "Wait for the running job to finish first")


@app.delete("/api/projects/{pid}/pages")
def clear_pages(pid: str):
    _project(pid)
    _no_running_job(pid)

    def apply(p):
        _remove_chapter_files(p, {c["id"] for c in p["chapters"]})
        p["chapters"], p["pages"], p["panels"], p["output"] = [], [], [], None
    return store.update(pid, apply)


# ---- chapters --------------------------------------------------------------

@app.patch("/api/projects/{pid}/chapters/{cid}")
def edit_chapter(pid: str, cid: str, changes: dict = Body(...)):
    """Rename a chapter ({"name"}), or keep its narration as it is after the YouTube-safe wording check
    ({"wording": []}: the flagged lines aren't flagged again)."""
    _project(pid)

    def apply(p):
        for c in p["chapters"]:
            if c["id"] == cid:
                if isinstance(changes.get("name"), str):
                    c["name"] = changes["name"].strip() or c["name"]
                if changes.get("wording") == []:
                    c["wording_kept"] = list(dict.fromkeys(
                        (c.get("wording_kept") or []) + [w["line"] for w in c.pop("wording", None) or []]))
                return
        raise HTTPException(404, "Chapter not found")
    return store.update(pid, apply)


@app.delete("/api/projects/{pid}/chapters/{cid}")
def delete_chapter(pid: str, cid: str):
    _project(pid)
    _no_running_job(pid)

    def apply(p):
        _remove_chapter_files(p, {cid})
        p["chapters"] = [c for c in p["chapters"] if c["id"] != cid]
        p["pages"] = [x for x in p["pages"] if x["chapter"] != cid]
        p["panels"] = [x for x in p["panels"] if x["chapter"] != cid]
    return store.update(pid, apply)


@app.post("/api/projects/{pid}/chapters/delete")
def delete_chapters(pid: str, ids: list[str] = Body(..., embed=True)):
    """The ticked chapters removed in one go: same as each one's Remove (pages, panels, voice
    lines, rendered pieces), plus the drawn parts that kept pointing at their pictures."""
    _project(pid)
    _no_running_job(pid)

    def apply(p):
        gone = {cid for cid in ids if any(c["id"] == cid for c in p["chapters"])}
        if not gone:
            return {"deleted": 0}
        _remove_chapter_files(p, gone)
        files = {x["file"] for x in p["panels"] if x["chapter"] in gone}
        p["chapters"] = [c for c in p["chapters"] if c["id"] not in gone]
        p["pages"] = [x for x in p["pages"] if x["chapter"] not in gone]
        p["panels"] = [x for x in p["panels"] if x["chapter"] not in gone]
        for key in ("tall_picks", "expand_picks"):  # the deleted pictures' drawn parts
            picks = p["settings"].get(key) or {}
            for f in files:
                picks.pop(f, None)
        p["panels_rev"] = int(time.time())
        return {"deleted": len(gone)}

    return store.update(pid, apply)


# ---- your own recorded voice-over, per chapter (see voiceover.py) ----

@app.post("/api/projects/{pid}/chapters/{cid}/voiceover")
async def upload_voiceover(pid: str, cid: str, file: UploadFile):
    """Keep the chapter's recording (replacing one sent before) and split it into its lines."""
    p = _project(pid)
    _no_running_job(pid)
    if not any(c["id"] == cid for c in p["chapters"]):
        raise HTTPException(404, "Chapter not found")
    name = os.path.basename(file.filename or "recording")
    ext = Path(name).suffix.lower()
    if ext not in voiceover.FORMATS:
        raise HTTPException(400, f"That isn't an audio file this can read ({', '.join(voiceover.FORMATS)})")
    if not voiceover.installed():
        raise HTTPException(409, "Download the speech recognizer first")
    folder = store.project_dir(pid) / "voiceover"
    folder.mkdir(exist_ok=True)
    for old in folder.glob(f"{cid}.*"):
        old.unlink(missing_ok=True)
    dest = folder / f"{cid}{ext}"
    with open(dest.with_name(dest.name + ".part"), "wb") as out:
        while chunk := await file.read(1 << 20):
            out.write(chunk)
    dest.with_name(dest.name + ".part").replace(dest)

    def apply(q):
        for c in q["chapters"]:
            if c["id"] == cid:
                c["voiceover"] = {"file": f"voiceover/{dest.name}", "name": name, "size": dest.stat().st_size,
                                  "time": time.time()}
    store.update(pid, apply)
    return pipeline.public(pipeline.submit(pid, ["voiceover"], None, [cid], "redo"))


@app.delete("/api/projects/{pid}/chapters/{cid}/voiceover")
def remove_voiceover(pid: str, cid: str):
    """Forget the chapter's recording: its lines go back to having no voice, for Voice to read them."""
    _project(pid)
    _no_running_job(pid)
    d = store.project_dir(pid)

    def apply(p):
        for x in p["panels"]:
            if x["chapter"] != cid:
                continue
            (d / "audio" / f"{x['id']}_rec.wav").unlink(missing_ok=True)  # also a clip whose line was edited since
            if x.get("audio_source") == "recording":
                if x.get("audio") == f"{x['id']}_rec.wav":
                    x["audio"], x["duration"] = None, 0.0
                x.pop("audio_source", None)
                x.pop("voice_match", None)
        for c in p["chapters"]:
            if c["id"] == cid and c.get("voiceover"):
                (d / c["voiceover"]["file"]).unlink(missing_ok=True)
                c.pop("voiceover")
    return store.update(pid, apply)


# ---- background music: the project's own tracks, in its music folder (see music.py) ----

@app.post("/api/projects/{pid}/music")
async def add_music(pid: str, files: list[UploadFile]):
    """Add tracks to the end of the project's music (a name already there gets a number)."""
    _project(pid)
    folder = store.project_dir(pid) / "music"
    folder.mkdir(exist_ok=True)
    added, refused = [], []
    for file in files:
        name = os.path.basename(file.filename or "track")
        if Path(name).suffix.lower() not in music.FORMATS:
            refused.append(name)
            continue
        dest, n = folder / name, 1
        while dest.exists():
            n += 1
            dest = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        with open(dest.with_name(dest.name + ".part"), "wb") as out:
            while chunk := await file.read(1 << 20):
                out.write(chunk)
        dest.with_name(dest.name + ".part").replace(dest)
        seconds = music.duration(dest)
        if seconds <= 4 * music.FADE:
            dest.unlink(missing_ok=True)
            refused.append(name)
            continue
        added.append({"file": f"music/{dest.name}", "name": name, "seconds": round(seconds, 2)})
    if not added and refused:
        raise HTTPException(400, f"{', '.join(refused)}: not an audio file this can play "
                                 f"({', '.join(music.FORMATS)}), or under {4 * music.FADE:g} seconds long")
    return store.update(pid, lambda p: p.setdefault("music", []).extend(added))


@app.delete("/api/projects/{pid}/music/{name}")
def remove_music(pid: str, name: str):
    _project(pid)
    d = store.project_dir(pid)

    def apply(p):
        for t in [t for t in p.get("music") or [] if t["file"] == f"music/{name}"]:
            (d / t["file"]).unlink(missing_ok=True)
            p["music"].remove(t)
    return store.update(pid, apply)


@app.put("/api/projects/{pid}/music/order")
def reorder_music(pid: str, files: list[str] = Body(..., embed=True)):
    _project(pid)

    def apply(p):
        have = {t["file"]: t for t in p.get("music") or []}
        p["music"] = [have[f] for f in files if f in have] + [t for f, t in have.items() if f not in files]
    return store.update(pid, apply)



# ---- backdrop video: a file looped behind the panels instead of the blurred sides (video.VideoBg) ----

@app.get("/api/projects/{pid}/backdrop")
def get_backdrop(pid: str):
    """The video playing behind the project's panels, if one's chosen (its backdrop folder's file)."""
    _project(pid)
    f = video.backdrop_file(store.project_dir(pid))
    return {"file": f.name if f else None}


@app.post("/api/projects/{pid}/backdrop")
async def set_backdrop(pid: str, file: UploadFile):
    """Choose the video behind the panels (Video settings → Sides → A video file). One at a time."""
    _project(pid)
    name = os.path.basename(file.filename or "backdrop.mp4")
    if Path(name).suffix.lower() not in video.BACKDROP_EXTS:
        raise HTTPException(400, f"{name}: not a video this can play ({', '.join(video.BACKDROP_EXTS)})")
    folder = store.project_dir(pid) / "backdrop"
    folder.mkdir(exist_ok=True)
    dest = folder / name
    with open(dest.with_name(dest.name + ".part"), "wb") as out:
        while chunk := await file.read(1 << 20):
            out.write(chunk)
    dest.with_name(dest.name + ".part").replace(dest)
    cap = cv2.VideoCapture(str(dest))
    ok = cap.isOpened() and bool(cap.read()[0])
    cap.release()
    if not ok:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, f"{name}: this video can't be played")
    for old in folder.iterdir():  # one backdrop at a time: the new one replaces the old
        if old != dest:
            old.unlink(missing_ok=True)
    return {"file": dest.name}


@app.delete("/api/projects/{pid}/backdrop")
def remove_backdrop(pid: str):
    """Take the backdrop video away: the sides are the picture's blurred copy again."""
    _project(pid)
    folder = store.project_dir(pid) / "backdrop"
    if folder.is_dir():
        for f in folder.iterdir():
            f.unlink(missing_ok=True)
    return {"ok": True}


@app.get("/api/addons/vosk")
def vosk_status():
    return {**voiceover.DOWNLOAD.status(), "installed": voiceover.installed()}


@app.post("/api/addons/vosk/install")
def vosk_install():
    try:
        voiceover.DOWNLOAD.start()
    except ValueError as e:
        raise HTTPException(400, str(e))
    return vosk_status()


@app.post("/api/addons/vosk/cancel")
def vosk_cancel():
    voiceover.DOWNLOAD.cancel()
    return vosk_status()


@app.delete("/api/addons/vosk")
def vosk_remove():
    for job in pipeline.jobs.values():
        if job["status"] in pipeline.ACTIVE and job.get("step") == "voiceover":
            raise HTTPException(409, "A recording is being split right now; try again when that's done")
    try:
        voiceover.DOWNLOAD.remove()
    except ValueError as e:
        raise HTTPException(409, str(e))
    return vosk_status()


@app.put("/api/projects/{pid}/chapters/order")
def reorder_chapters(pid: str, ids: list[str] = Body(..., embed=True)):
    _project(pid)

    def apply(p):
        by_id = {c["id"]: c for c in p["chapters"]}
        if set(ids) != set(by_id):
            raise HTTPException(400, "Order must list every chapter once")
        p["chapters"] = [by_id[i] for i in ids]
    return store.update(pid, apply)


# ---- panels ----------------------------------------------------------------

@app.patch("/api/projects/{pid}/panels/{panel_id}")
def edit_panel(pid: str, panel_id: str, changes: dict = Body(...)):
    _project(pid)

    def apply(p):
        for panel in p["panels"]:
            if panel["id"] == panel_id:
                if "narration" in changes:  # the scene's line, whichever of its pieces the page named
                    panel = scenes.line_of(next(g for g in scenes.all_groups(p["panels"])
                                                if any(x["id"] == panel_id for x in g)))
                if "narration" in changes and changes["narration"] != panel["narration"]:
                    panel["narration"] = script.colloquial(str(changes["narration"]), p["settings"])
                    panel["audio"], panel["duration"] = None, 0.0  # (a recorded line too: it no longer matches)
                    panel["script_done"] = True  # a hand-written (or deliberately emptied) line counts as done
                if "text" in changes:
                    panel["text"] = str(changes["text"])
                if "enabled" in changes:
                    panel["enabled"] = bool(changes["enabled"])
                    if panel.get("credits"):  # left out as credits: your choice stands when they're found again
                        panel["credits_kept"] = panel["enabled"]
                if "pending" in changes:  # marked to come back to (a pending task); unmarking drops its note
                    panel["pending"] = bool(changes["pending"])
                    if not panel["pending"]:
                        panel.pop("note", None)
                if "note" in changes:  # what needs doing there; writing one marks the scene pending
                    note = str(changes["note"]).strip()
                    if note:
                        panel["note"], panel["pending"] = note, True
                    else:
                        panel.pop("note", None)
                return panel
        raise HTTPException(404, "Panel not found")
    return store.update(pid, apply)


@app.put("/api/projects/{pid}/panels/{panel_id}/cover")
def set_cover(pid: str, panel_id: str, boxes: list = Body(..., embed=True)):
    """A piece's black boxes, as drawn in the app: [[left, top, right, bottom], ...] as fractions of its
    picture. They replace the ones you drew before, and the finder's and the writer's that you kept or
    removed (sent with by "auto" or "claude", those keep their source)."""
    _project(pid)

    def apply(p):
        for panel in p["panels"]:
            if panel["id"] == panel_id:
                kept = []
                for b in boxes:
                    box, by = (b.get("box"), b.get("by", "you")) if isinstance(b, dict) else (b, "you")
                    box = cover.clean(box) if box is not None else None
                    if box:
                        kept.append({"box": box, "by": by if by in ("auto", "claude") else "you"})
                panel["cover"] = kept
                if not kept:
                    panel.pop("cover")
                return panel
        raise HTTPException(404, "Panel not found")
    return store.update(pid, apply)


@app.put("/api/projects/{pid}/panels/{panel_id}/bubbles/{k}")
def edit_translation(pid: str, panel_id: str, k: int, english: str | None = Body(None, embed=True),
                     kind: str | None = Body(None, embed=True)):
    """A translated text box's English or kind, as you correct it: the panel's text for the script follows.
    Returns the panel."""
    _project(pid)
    if kind is not None and kind not in translate.KINDS:
        raise HTTPException(400, f"kind must be one of {', '.join(translate.KINDS)}")

    def apply(p):
        panel = next((x for x in p["panels"] if x["id"] == panel_id), None)
        boxes = (panel or {}).get("bubbles") or []
        if not 0 <= k < len(boxes):
            raise HTTPException(404, "That text box is gone (Read text ran again)")
        if english is not None:
            boxes[k]["english"] = english.strip()
        if kind is not None:
            boxes[k]["kind"] = kind
        boxes[k]["edited"] = True
        panel["text"] = translate.writer_text(boxes)
        return copy.deepcopy(panel)
    return store.update(pid, apply)


@app.get("/api/addons/ocr-cjk")
def cjk_status():
    return ocr.CJK.status()


@app.post("/api/addons/ocr-cjk/install")
def cjk_install():
    try:
        return ocr.CJK.start()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/addons/ocr-cjk/cancel")
def cjk_cancel():
    ocr.CJK.cancel()
    return ocr.CJK.status()


@app.delete("/api/addons/ocr-cjk")
def cjk_remove():
    try:
        return ocr.CJK.remove()
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.get("/api/projects/{pid}/panels/{panel_id}/same")
def same_picture(pid: str, panel_id: str):
    """The pieces at the start or end of other chapters with the same picture (the scan group's page or the
    series' card, repeated), so a choice on one can be made on them too."""
    p = _project(pid)
    return {"ids": credits.same(p, store.project_dir(pid), panel_id)}


@app.get("/api/projects/{pid}/panels/{panel_id}/path")
def panel_picture_path(pid: str, panel_id: str):
    """A piece's picture's full path on this PC — copied to find the file by hand (a replace)."""
    p = _project(pid)
    panel = next((x for x in p["panels"] if x["id"] == panel_id), None)
    if panel is None:
        raise HTTPException(404, "Panel not found")
    return {"path": str((store.project_dir(pid) / "panels" / panel["file"]).resolve())}


@app.get("/api/projects/{pid}/credits/kinds")
def credit_kinds(pid: str, chapters: str = ""):
    """The pieces left out as the scan group's pages, by kind (each picture once, with its copies), to check
    them; chapters: comma-separated ids, to show only the kinds in those."""
    p = _project(pid)
    return {"kinds": credits.kinds(p, store.project_dir(pid), [c for c in chapters.split(",") if c] or None)}


@app.post("/api/projects/{pid}/panels/choose")
def choose_panels(pid: str, ids: list[str] = Body(..., embed=True), enabled: bool = Body(..., embed=True)):
    """Use or leave out these pieces, as your choice (see credits.choose). Returns the pieces changed."""
    _project(pid)
    return {"panels": store.update(pid, lambda p: copy.deepcopy(credits.choose(p, ids, enabled)))}


@app.post("/api/projects/{pid}/panels/blank")
def blank_panels(pid: str):
    """The ids of enabled pieces whose picture is (almost) empty — gutter slivers, page edges and flat
    gaps the cut left behind — for the scene list's Empty pieces filter."""
    p = _project(pid)
    d = store.project_dir(pid)
    out = []
    for x in p["panels"]:
        if not x.get("enabled", True):
            continue
        gray = panels.imread_gray(d / "panels" / x["file"])
        if gray is not None and panels.is_blank(gray):
            out.append(x["id"])
    return {"ids": out}


@app.post("/api/projects/{pid}/panels/delete")
def delete_panels(pid: str, ids: list[str] = Body(..., embed=True)):
    """These pieces are deleted for good: their records, picture files and voices — one piece, a whole
    scene's, or the Empty pieces scan's. A scene left headless starts over on its first surviving
    piece (its tail can't just fall into the scene above). Detect the chapter's panels again to get
    a piece back."""
    _project(pid)
    _no_running_job(pid)
    dead = set(ids)
    if not dead:
        return {"deleted": 0}
    d = store.project_dir(pid)

    def apply(p):
        gone = [x for x in p["panels"] if x["id"] in dead]
        if not gone:
            return {"deleted": 0}
        # a joined piece follows whatever scene is above it: when its scene's head is deleted its first
        # survivor becomes a head of its own, with its line to be written again
        broken = set()
        keep = []
        for x in p["panels"]:
            if x["id"] in dead:
                if not x.get("joined"):
                    broken.add(x["chapter"])
                continue
            if x.get("joined") and x["chapter"] in broken:
                x["joined"] = False
                if not (x.get("narration") or "").strip() and not x.get("audio"):
                    x["script_done"] = False
            if not x.get("joined"):
                broken.discard(x["chapter"])
            keep.append(x)
        # the files go too — but a survivor's merge record can still name a voice to undo with
        live_audio = {x["audio"] for x in keep if x.get("audio")} | {
            r["audio"] for x in keep for m in x.get("merges") or []
            for r in (m.get("above"), m.get("below"), m.get("head")) if r and r.get("audio")}
        for x in gone:
            (d / "panels" / x["file"]).unlink(missing_ok=True)
            if x.get("replaced"):
                (d / "replaced" / x["replaced"]).unlink(missing_ok=True)
            for m in x.get("merges") or []:
                for k in ("top_file", "below_file"):
                    (d / "merged" / m[k]).unlink(missing_ok=True)
                for r in (m.get("above"), m.get("below"), m.get("head")):
                    if r and r.get("audio") and r["audio"] not in live_audio:
                        (d / "audio" / r["audio"]).unlink(missing_ok=True)
            if x.get("audio") and x["audio"] not in live_audio:
                (d / "audio" / x["audio"]).unlink(missing_ok=True)
        files = {x["file"] for x in gone}
        for key in ("tall_picks", "expand_picks"):
            picks = p["settings"].get(key)
            if picks:
                for f in files:
                    picks.pop(f, None)
        p["panels"] = keep
        p["panels_rev"] = int(time.time())
        return {"deleted": len(gone)}

    return store.update(pid, apply)


def _joined_voice(d, head, panel):
    """Two scenes' voices as one file, for joining them when both are voiced in the same format: the
    merged line keeps its voice instead of being made again. (name, seconds) or None."""
    fa, fb = head.get("audio"), panel.get("audio")
    if not fa or not fb:
        return None
    pa, pb = d / "audio" / fa, d / "audio" / fb
    try:
        da, ra = sf.read(pa, dtype="float32", always_2d=True)
        db, rb = sf.read(pb, dtype="float32", always_2d=True)
    except Exception:
        return None
    if ra != rb or da.shape[1] != db.shape[1]:
        return None  # different rates or channels: the merged line is voiced again instead
    out = np.concatenate([da, db])
    name = f"{head['id']}_join{uuid.uuid4().hex[:4]}.wav"
    sf.write(d / "audio" / name, out, ra)
    return name, round(len(out) / ra, 3)


def _take_narration(head, panel, d=None, voice=False):
    """panel's scene joins head's, as join_panel does: its narration moves to the head. voice joins the
    two scenes' voices too (when both are voiced the same way), else the merged line is voiced again."""
    text = " ".join(t for t in (head.get("narration", "").strip(), panel.get("narration", "").strip()) if t)
    head["narration"], head["script_done"] = text, bool(text) or head.get("script_done", False)
    joined = d and voice and _joined_voice(d, head, panel)
    for x in (head, panel):
        x["audio"], x["duration"] = None, 0.0
        x.pop("voice_match", None)
        x.pop("audio_source", None)
    if joined:
        head["audio"], head["duration"], head["audio_rev"] = joined[0], joined[1], int(time.time())
    panel["joined"], panel["narration"], panel["script_done"] = True, "", True


@app.post("/api/projects/{pid}/panels/{panel_id}/join")
def join_panel(pid: str, panel_id: str, joined: bool = Body(..., embed=True),
               voice: bool = Body(False, embed=True)):
    """Join a scene onto the scene above it, or split a scene so this piece starts a new one.
    voice: keep the two scenes' voices too, joined as the merged line's voice."""
    _project(pid)
    _no_running_job(pid)
    d = store.project_dir(pid)

    def apply(p):
        enabled = [x for x in p["panels"] if x.get("enabled", True)]
        scene = next((g for g in scenes.all_groups(p["panels"]) if any(x["id"] == panel_id for x in g)), None)
        if scene is None:
            raise HTTPException(404, "Panel not found")
        panel = next(x for x in scene if x["id"] == panel_id)
        if joined:
            panel = next((x for x in scene if x.get("enabled", True)), None)  # its line's piece (place_lines)
            if panel is None:
                raise HTTPException(400, "This scene is left out of the video: use one of its pieces first")
            i = next(k for k, x in enumerate(enabled) if x is panel)
            if i == 0 or enabled[i - 1]["chapter"] != panel["chapter"]:
                raise HTTPException(400, "The first scene of a chapter can't be joined to the one above")
            head = scenes.head_of(p["panels"], enabled[i - 1])
            _take_narration(head, panel, d, voice)
            scenes.join_up(p["panels"], enabled[i - 1], panel)
        elif panel.get("joined"):
            panel["joined"] = False
            if any(x.get("enabled", True) for x in scene[:scene.index(panel)]):
                # a new scene: it needs its own narration, which Run all will write
                panel["narration"], panel["script_done"] = "", False
                panel["audio"], panel["duration"] = None, 0.0
    return store.update(pid, apply)


def _turned(box, degrees, w, h):
    """A box [x0, y0, x1, y1] turned with its picture, degrees clockwise (90, 180 or 270); w × h is the
    picture's size before the turn (1 × 1 for boxes kept as fractions)."""
    l, t, r, b = box
    if degrees == 90:
        return [h - b, l, h - t, r]
    if degrees == 180:
        return [w - r, h - b, w - l, h - t]
    return [t, w - r, b, w - l]


def _turned_pick(v, degrees):
    """A drawn part kept on a picture (tall_picks/expand_picks, as fractions) turned with it: a single
    box, or a list of parts — each a box or {"side": [boxes]} for pictures joined side by side. Other
    shapes ("split", "pan", a percent) don't point at a place, so they come back as they are."""
    if not isinstance(v, list):
        return v

    def one(r):
        return [round(z, 6) for z in _turned(r, degrees, 1, 1)]
    if len(v) == 4 and all(isinstance(z, (int, float)) and not isinstance(z, bool) for z in v):
        return one(v)
    return [{**e, "side": [one(r) for r in e["side"]]}
            if isinstance(e, dict) and isinstance(e.get("side"), list)
            else one(e) if isinstance(e, list) and len(e) == 4 else e for e in v]


def _turn_record(proj, x, degrees, w, h):
    """A piece's record turned with its picture (inside store.update's apply): its black boxes, text
    boxes and any part drawn to keep all turn too."""
    for c in x.get("cover") or []:
        c["box"] = [round(v, 6) for v in _turned(c["box"], degrees, 1, 1)]
    for b in x.get("bubbles") or []:
        b["box"] = [int(round(v)) for v in _turned(b["box"], degrees, w, h)]
        b["lines"] = [[int(round(v)) for v in _turned(ln, degrees, w, h)]
                      for ln in b.get("lines") or []]
        if degrees != 180:
            b["vertical"] = not b.get("vertical")
    for key in ("tall_picks", "expand_picks"):  # a drawn part turns with its picture
        picks = proj["settings"].get(key)
        if picks and picks.get(x["file"]) not in (None, "auto"):
            picks[x["file"]] = _turned_pick(picks[x["file"]], degrees)


_TURN_HOW = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}


@app.post("/api/projects/{pid}/panels/{panel_id}/rotate")
def rotate_panel(pid: str, panel_id: str, degrees: int = Body(90, embed=True)):
    """Turn a piece's picture a quarter-turn (degrees: 90, 180 or 270, clockwise). The saved image turns,
    so the video and every view of it show it the new way; its black boxes, text boxes and any part drawn
    to keep turn with it."""
    p = _project(pid)
    _no_running_job(pid)
    degrees = int(degrees) % 360
    if degrees not in _TURN_HOW:
        raise HTTPException(400, "degrees must be 90, 180 or 270")
    panel = next((x for x in p["panels"] if x["id"] == panel_id), None)
    if panel is None:
        raise HTTPException(404, "Panel not found")
    pages = [x for x in p["pages"] if x["chapter"] == panel["chapter"]]
    if pipeline._scrolls(p["settings"], pages):
        raise HTTPException(400, "This chapter's video scrolls down the whole strip, so a piece's own picture "
                                 "isn't what it shows — turn the page before Detect panels instead")
    path = store.project_dir(pid) / "panels" / panel["file"]
    img = panels.imread(path)
    if img is None:
        raise HTTPException(404, "That picture's file is gone — detect this chapter's panels again")
    h, w = img.shape[:2]

    def apply(proj):
        for x in proj["panels"]:
            if x["id"] == panel_id:
                _turn_record(proj, x, degrees, w, h)
                proj["panels_rev"] = int(time.time())  # the views show the turned picture
                return x
        raise HTTPException(404, "Panel not found")

    panels.imwrite(path, cv2.rotate(img, _TURN_HOW[degrees]), [cv2.IMWRITE_JPEG_QUALITY, 92])
    return store.update(pid, apply)


@app.post("/api/projects/{pid}/panels/turned")
def turned_panels(pid: str):
    """The pieces whose picture looks the wrong way up — a page scanned sideways or upside down, or a
    piece turned before — and the quarter-turn each one's lettering says it needs (turned.py), for the
    scene list's Turned pieces filter."""
    p = _project(pid)
    return {"turns": turned.scan(p, store.project_dir(pid))}


@app.post("/api/projects/{pid}/panels/turn")
def turn_panels(pid: str, turns: dict = Body(..., embed=True)):
    """Each named piece's picture turned the way it needs ({panel id: degrees}) — the Turned pieces
    scan's verdict for many at once. Pieces of a chapter whose video scrolls (their own picture isn't
    what it shows) or whose file is gone are skipped and named."""
    p = _project(pid)
    _no_running_job(pid)
    want = {i: int(dg) % 360 for i, dg in turns.items()}
    if any(dg not in _TURN_HOW for dg in want.values()):
        raise HTTPException(400, "degrees must be 90, 180 or 270")
    s, d = p["settings"], store.project_dir(pid)
    scrolled = {c["id"] for c in p["chapters"]
                if pipeline._scrolls(s, [x for x in p["pages"] if x["chapter"] == c["id"]])}
    shapes, skipped = {}, []
    for x in p["panels"]:
        if want.get(x["id"]) is None:
            continue
        if x["chapter"] in scrolled:
            skipped.append(x["id"])
            continue
        path = d / "panels" / x["file"]
        img = panels.imread(path)
        if img is None:
            skipped.append(x["id"])
            continue
        shapes[x["id"]] = img.shape[:2]
        panels.imwrite(path, cv2.rotate(img, _TURN_HOW[want[x["id"]]]), [cv2.IMWRITE_JPEG_QUALITY, 92])

    def apply(proj):
        for x in proj["panels"]:
            if x["id"] in shapes:
                h, w = shapes[x["id"]]
                _turn_record(proj, x, want[x["id"]], w, h)
        if shapes:
            proj["panels_rev"] = int(time.time())
        return {"turned": len(shapes), "skipped": skipped}

    return store.update(pid, apply)


@app.post("/api/projects/{pid}/panels/{panel_id}/picture")
async def replace_picture(pid: str, panel_id: str, file: UploadFile):
    """The piece's picture replaced with an uploaded image (a better frame, a fix for a bad cut, art
    made outside). What was there is kept in the project's replaced/ folder so it can be brought back;
    the new picture is saved over the piece's file, so the video and every view show it. Boxes drawn
    for the old picture (black boxes, text boxes, a tall-panel pick) are dropped: they wouldn't sit
    right on another image. The scene's line and voice stay."""
    p = _project(pid)
    _no_running_job(pid)
    panel = next((x for x in p["panels"] if x["id"] == panel_id), None)
    if panel is None:
        raise HTTPException(404, "Panel not found")
    pages = [x for x in p["pages"] if x["chapter"] == panel["chapter"]]
    if pipeline._scrolls(p["settings"], pages):
        raise HTTPException(400, "This chapter's video scrolls down the whole strip, so a piece's own "
                                 "picture isn't what it shows — change the page before Detect panels instead")
    data = np.frombuffer(await file.read(), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if img is None:
        raise HTTPException(400, "That file isn't an image the app can read")
    d = store.project_dir(pid)
    path = d / "panels" / panel["file"]
    if not path.exists():
        raise HTTPException(404, "That picture's file is gone — detect this chapter's panels again")
    keep = d / "replaced"
    keep.mkdir(exist_ok=True)
    backup = keep / f"{panel['id']}_{int(time.time())}{path.suffix}"
    backup.write_bytes(path.read_bytes())

    def apply(proj):
        for x in proj["panels"]:
            if x["id"] == panel_id:
                x["replaced"] = backup.name  # the picture it had, kept for Put the old picture back
                for k in ("cover", "bubbles", "anime", "focus"):
                    x.pop(k, None)
                (proj["settings"].get("tall_picks") or {}).pop(x["file"], None)
                (proj["settings"].get("expand_picks") or {}).pop(x["file"], None)
                proj["panels_rev"] = int(time.time())
                return x
        raise HTTPException(404, "Panel not found")

    panels.imwrite(path, img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return store.update(pid, apply)


@app.post("/api/projects/{pid}/panels/{panel_id}/picture/restore")
def restore_picture(pid: str, panel_id: str):
    """Put back the picture this piece showed before its last replace (kept in replaced/)."""
    p = _project(pid)
    _no_running_job(pid)
    panel = next((x for x in p["panels"] if x["id"] == panel_id), None)
    if panel is None or not panel.get("replaced"):
        raise HTTPException(404, "Panel not found (or nothing was replaced)")
    d = store.project_dir(pid)
    old = d / "replaced" / panel["replaced"]
    if not old.exists():
        raise HTTPException(404, "The picture it had before is gone")
    (d / "panels" / panel["file"]).write_bytes(old.read_bytes())

    def apply(proj):
        for x in proj["panels"]:
            if x["id"] == panel_id:
                x.pop("replaced", None)
                proj["panels_rev"] = int(time.time())
                return x
        raise HTTPException(404, "Panel not found")

    return store.update(pid, apply)


@app.post("/api/projects/{pid}/panels/{panel_id}/erase")
def erase_panel_boxes(pid: str, panel_id: str, boxes: list = Body(..., embed=True)):
    """The text inside boxes drawn on this piece's picture painted out: whatever in the box isn't the
    box's own colour (the letters, a bubble's edge) is filled with that colour — a bubble is left clean
    and empty, everything outside the box untouched. The picture as it was is kept in replaced/ (the
    piece's Put the old picture back undoes it)."""
    p = _project(pid)
    _no_running_job(pid)
    panel = next((x for x in p["panels"] if x["id"] == panel_id), None)
    if panel is None:
        raise HTTPException(404, "Panel not found")
    pages = [x for x in p["pages"] if x["chapter"] == panel["chapter"]]
    if pipeline._scrolls(p["settings"], pages):
        raise HTTPException(400, "This chapter's video scrolls down the whole strip, so a piece's own "
                                 "picture isn't what it shows — erase on the page before Detect panels instead")
    rects = []
    for b in boxes or []:
        if isinstance(b, (list, tuple)) and len(b) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in b):
            l, t, r, bb = [min(1.0, max(0.0, float(v))) for v in b]
            if r - l > 0.005 and bb - t > 0.005:
                rects.append((l, t, r, bb))
    if not rects:
        raise HTTPException(400, "Draw a box over the text first")
    d = store.project_dir(pid)
    path = d / "panels" / panel["file"]
    img = panels.imread(path)
    if img is None:
        raise HTTPException(404, "That picture's file is gone — detect this chapter's panels again")
    keep = d / "replaced"
    keep.mkdir(exist_ok=True)
    backup = keep / f"{panel['id']}_{int(time.time())}{path.suffix}"
    backup.write_bytes(path.read_bytes())
    h, w = img.shape[:2]
    erased = 0
    for l, t, r, bb in rects:
        x0, y0, x1, y1 = round(l * w), round(t * h), round(r * w), round(bb * h)
        region = img[y0:y1, x0:x1]
        if not region.size:
            continue
        bg = np.median(region.reshape(-1, 3), axis=0)  # the box's own colour: the bubble's or caption's inside
        mask = (np.abs(region.astype(np.int16) - bg).max(axis=2) >= 40).astype(np.uint8)
        if not mask.any():
            continue
        mask = cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=2)
        region[mask > 0] = bg.astype(np.uint8)
        erased += 1
    if not erased:
        backup.unlink(missing_ok=True)
        raise HTTPException(400, "Nothing to erase in that box — it all reads as one colour")
    panels.imwrite(path, img, [cv2.IMWRITE_JPEG_QUALITY, 92])

    def apply(proj):
        for x in proj["panels"]:
            if x["id"] == panel_id:
                x["replaced"] = backup.name  # the picture it had, kept for Put the old picture back
                proj["panels_rev"] = int(time.time())
                return x
        raise HTTPException(404, "Panel not found")

    return store.update(pid, apply)


@app.post("/api/projects/{pid}/panels/join-small")
def join_small_panels(pid: str, max_frac: float = Body(0.6, embed=True),
                      chapter: str | None = Body(None, embed=True)):
    """Scenes shorter than max_frac times their widest piece are joined to a neighbour (a chapter's first
    scene takes the scene after it, the rest join the one above — join_panel can't reach past a chapter's
    start). Returns how many scenes joined."""
    _project(pid)
    _no_running_job(pid)
    d = store.project_dir(pid)

    def apply(p):
        enabled = [x for x in p["panels"] if x.get("enabled", True)]
        if chapter:
            enabled = [x for x in enabled if x["chapter"] == chapter]
        by_id = {x["id"]: x for x in p["panels"]}
        joined = 0
        # scenes, chapter by chapter; a scene's size is its pieces stacked (scenes.stack)
        firsts = {g[0]["id"] for g in scenes.groups(p["panels"])}
        heads = [i for i, x in enumerate(enabled) if x["id"] in firsts]
        taken = set()
        for k, i in enumerate(heads):
            if enabled[i]["id"] in taken:
                continue  # a small scene before it already took this one in
            group = enabled[i:heads[k + 1] if k + 1 < len(heads) else len(enabled)]
            dims = []
            for x in group:
                img = panels.imread(d / "panels" / x["file"])
                if img is None:
                    break
                dims.append(img.shape[:2])
            else:
                if sum(h for h, _ in dims) < max_frac * max(w for _, w in dims):
                    same_before = i and enabled[i - 1]["chapter"] == group[0]["chapter"]
                    if same_before:
                        head = scenes.head_of(p["panels"], enabled[i - 1])
                        _take_narration(by_id[head["id"]], group[0], d, voice=True)
                        scenes.join_up(p["panels"], enabled[i - 1], group[0])
                        joined += 1
                    elif k + 1 < len(heads) and enabled[heads[k + 1]]["chapter"] == group[0]["chapter"]:
                        # a chapter's first scene can't join the one above: it takes the scene after it
                        after = by_id[enabled[heads[k + 1]]["id"]]
                        _take_narration(group[0], after, d, voice=True)
                        scenes.join_up(p["panels"], group[-1], after)
                        taken.add(after["id"])
                        joined += 1
        return {"joined": joined}

    return store.update(pid, apply)


@app.post("/api/projects/{pid}/panels/fit-frame")
def fit_frame_panels(pid: str):
    """Every enabled piece whose picture isn't the frame's shape gets a centered frame-aspect drawn
    pick (the biggest 16:9 — or 9:16 — part it can show) in tall_picks. Parts already drawn or
    chosen for a piece stay."""
    _project(pid)
    _no_running_job(pid)
    d = store.project_dir(pid)

    def apply(p):
        W, H = video.frame_size(p["settings"])
        a = W / H
        picks = dict(p["settings"].get("tall_picks") or {})
        fit = 0
        for x in p["panels"]:
            if not x.get("enabled", True) or picks.get(x["file"]) not in (None, "auto"):
                continue  # out of the video, or its part was picked already
            wh = tall.dims(d / "panels" / x["file"])
            if not wh:
                continue
            h, w = wh
            if abs(w - h * a) <= w * 0.02:  # already the frame's shape
                continue
            bw, bh = min(w, h * a), min(h, w / a)
            picks[x["file"]] = [(w - bw) / (2 * w), (h - bh) / (2 * h), (w + bw) / (2 * w), (h + bh) / (2 * h)]
            fit += 1
        p["settings"]["tall_picks"] = picks
        return {"fit": fit}

    return store.update(pid, apply)


@app.post("/api/projects/{pid}/panels/{panel_id}/merge")
def merge_panel(pid: str, panel_id: str):
    """This piece's picture merges into the piece above it: they become one image, kept as the above
    piece's file (stacked, as the video stacks them). Its boxes (black, text) move into the stacked
    picture; if it headed a scene, its narration moves to that scene's head. One chapter, both in the
    video. The two as they were are kept (the piece's "merges") until the piece is detected again or
    merged itself, so Undo merge brings them back."""
    p = _project(pid)
    _no_running_job(pid)
    enabled = [x for x in p["panels"] if x.get("enabled", True)]
    i = next((k for k, x in enumerate(enabled) if x["id"] == panel_id), None)
    if i is None:
        raise HTTPException(404, "Panel not found (a piece left out can't be merged)")
    if i == 0 or enabled[i - 1]["chapter"] != enabled[i]["chapter"]:
        raise HTTPException(400, "The chapter's first piece has nothing above it to merge into")
    above, piece = enabled[i - 1], enabled[i]
    d = store.project_dir(pid)
    top, bottom = panels.imread(d / "panels" / above["file"]), panels.imread(d / "panels" / piece["file"])
    if top is None or bottom is None:
        raise HTTPException(404, "A picture's file is gone — detect this chapter's panels again")
    th, tw = top.shape[:2]
    bh, bw = bottom.shape[:2]
    width, height = max(tw, bw), th + bh
    at, bt = ((width - tw) // 2, 0), ((width - bw) // 2, th)  # each piece, centered (scenes.stack)

    def frac_box(box, off):  # fractions of a piece → fractions of the stacked picture
        ox, oy, w, h = off
        l, t, r, b = box
        return [round(v, 6) for v in ((ox + l * w) / width, (oy + t * h) / height,
                                     (ox + r * w) / width, (oy + b * h) / height)]

    def px_box(box, off):    # pixels of a piece → pixels of the stacked picture
        ox, oy = off[:2]
        l, t, r, b = box
        return [int(round(v)) for v in (l + ox, t + oy, r + ox, b + oy)]

    def apply(proj):
        panels_ = proj["panels"]
        a = next(x for x in panels_ if x["id"] == above["id"])
        b = next(x for x in panels_ if x["id"] == piece["id"])
        # both pieces as they are now, kept for Undo merge (project's merged/ folder)
        before = copy.deepcopy(a)
        keep = d / "merged"
        keep.mkdir(exist_ok=True)
        n = len(a.get("merges") or [])
        names = {"top_file": f"{a['id']}_{n}_top{Path(a['file']).suffix}",
                 "below_file": f"{b['id']}_{n}_below{Path(b['file']).suffix}"}
        (keep / names["top_file"]).write_bytes((d / "panels" / a["file"]).read_bytes())
        (keep / names["below_file"]).write_bytes((d / "panels" / b["file"]).read_bytes())
        a.setdefault("merges", []).append({"above": before, "below": copy.deepcopy(b),
                                           "index": panels_.index(b), **names})
        for c in a.get("cover") or []:
            c["box"] = frac_box(c["box"], (*at, tw, th))
        for bb in a.get("bubbles") or []:
            bb["box"], bb["lines"] = px_box(bb["box"], at), [px_box(ln, at) for ln in bb.get("lines") or []]
        for c in b.get("cover") or []:
            c["box"] = frac_box(c["box"], (*bt, bw, bh))
        if b.get("cover"):
            a["cover"] = (a.get("cover") or []) + b["cover"]
        for bb in b.get("bubbles") or []:
            bb["box"], bb["lines"] = px_box(bb["box"], bt), [px_box(ln, bt) for ln in bb.get("lines") or []]
        if b.get("bubbles"):
            a["bubbles"] = (a.get("bubbles") or []) + b["bubbles"]
        a["text"] = "\n".join(t for t in (a.get("text", ""), b.get("text", "")) if t.strip())
        a["source_text"] = "\n".join(t for t in (a.get("source_text", ""), b.get("source_text", "")) if t.strip())
        if b.get("speakers"):
            a["speakers"] = (a.get("speakers") or []) + b["speakers"]
        if (b.get("narration") or "").strip():  # it headed a scene: the scene's head takes the line
            head = scenes.head_of(panels_, a)
            a["merges"][-1]["head"] = {"id": head["id"], **{k: head.get(k)
                                       for k in ("narration", "script_done", "audio", "duration",
                                                 "audio_source", "voice_match")}}
            text = " ".join(t for t in (head.get("narration", "").strip(), b["narration"].strip()) if t)
            head["narration"], head["script_done"] = text, True
            joined = _joined_voice(d, head, b)  # both voiced the same way: the voices join too
            head["audio"], head["duration"] = None, 0.0
            head.pop("voice_match", None)
            head.pop("audio_source", None)
            if joined:
                head["audio"], head["duration"], head["audio_rev"] = joined[0], joined[1], int(time.time())
        if "y0" in a and "y0" in b:  # the merged piece covers both rows of the strip
            a["y1"] = max(a.get("y1", a["y0"]), b.get("y1", b["y0"]))
        if a.get("box") and b.get("box") and a["page"] == b["page"]:  # where it sits on the page, together
            ax, ay, aw, ah, bx, by, bw2, bh2 = *a["box"], *b["box"]
            a["box"] = [min(ax, bx), min(ay, by), max(ax + aw, bx + bw2) - min(ax, bx),
                        max(ay + ah, by + bh2) - min(ay, by)]
        if a.get("at") and b.get("at"):
            ax, ay, aw, ah, bx, by, bw2, bh2 = *a["at"], *b["at"]
            x, y = min(ax, bx), min(ay, by)
            a["at"] = [x, y, max(ax + aw, bx + bw2) - x, max(ay + ah, by + bh2) - y]
        if b.get("audio"):  # kept, not deleted: Undo merge puts the piece back with its voice
            pass
        (d / "panels" / b["file"]).unlink(missing_ok=True)
        panels.imwrite(d / "panels" / a["file"], scenes.stack([top, bottom]), [cv2.IMWRITE_JPEG_QUALITY, 92])
        proj["panels"] = [x for x in panels_ if x["id"] != b["id"]]
        proj["panels_rev"] = int(time.time())
        return a

    return store.update(pid, apply)


@app.post("/api/projects/{pid}/panels/{panel_id}/unmerge")
def unmerge_panel(pid: str, panel_id: str):
    """Undo the last merge into this piece: the two pictures and the piece's record come back as they
    were (merge kept them)."""
    _project(pid)
    _no_running_job(pid)
    d = store.project_dir(pid)

    def apply(proj):
        panels_ = proj["panels"]
        a = next((x for x in panels_ if x["id"] == panel_id), None)
        if a is None or not a.get("merges"):
            raise HTTPException(404, "Nothing merged into this piece")
        m = a["merges"].pop()
        if not a["merges"]:
            a.pop("merges")
        keep = d / "merged"
        for name, dst in ((m["top_file"], d / "panels" / a["file"]),
                          (m["below_file"], d / "panels" / m["below"]["file"])):
            src = keep / name
            if not src.exists():
                raise HTTPException(409, "The pictures kept for the merge are gone — it can't be undone")
            dst.write_bytes(src.read_bytes())
            src.unlink()
        a.clear()           # the piece's record as it was before the merge (its boxes, its text)
        a.update(m["above"])
        panels_.insert(min(m["index"], len(panels_)), m["below"])
        if m.get("head"):   # a line the merged piece's scene had given the head goes back with it
            head = next((x for x in panels_ if x["id"] == m["head"]["id"]), None)
            if head is not None:
                head.update({k: m["head"][k] for k in ("narration", "script_done", "audio", "duration",
                                                     "audio_source", "voice_match")})
        proj["panels_rev"] = int(time.time())
        return a

    return store.update(pid, apply)


# ---- jobs ------------------------------------------------------------------

@app.post("/api/projects/{pid}/run")
def run(pid: str, steps: list[str] = Body(..., embed=True),
        only: list[str] | None = Body(None, embed=True),
        chapters: list[str] | None = Body(None, embed=True),
        mode: str = Body("missing", embed=True),
        rewrite: list[str] | None = Body(None, embed=True),
        stop: bool = Body(False, embed=True),
        preview: bool = Body(False, embed=True),
        preview_seconds: int = Body(0, embed=True),
        preview_audio: bool = Body(False, embed=True),
        options: dict | None = Body(None, embed=True)):
    """rewrite: chapters whose script is written again from scratch, even when the job only does what's missing
    (Write the chapter again while Voice waits for its wording to be checked). Scan and Suggest names while the
    project's job is paused: done by that job when it waits for the characters' review (pipeline.ask_waiting),
    else run once it's stopped, with stop (the page asks first). preview: a silent test render of the video
    (pipeline.run_video), kept out of the real output. preview_seconds caps it to the first so-many seconds;
    preview_audio voices the capped lines and keeps the sound on. options: more keys a step reads from the job's
    options."""
    p = _project(pid)
    if only and "script" in steps:  # a scene named by a piece left out: its first piece used stands for it
        named = set(only)
        only = only + [u["id"] for g in scenes.all_groups(p["panels"]) if any(x["id"] in named for x in g)
                       and not any(x["id"] in named and x.get("enabled", True) for x in g)
                       for u in [next((x for x in g if x.get("enabled", True)), None)] if u]
    current = pipeline.latest_for(pid)
    if current and current["status"] in pipeline.ACTIVE:
        if pipeline.ask_waiting(current, steps, chapters):
            return pipeline.public(current)
        if not (stop and set(steps) <= {"scan", "names"} and pipeline.stop_paused(current)):
            raise HTTPException(409, "A job is already running for this project")
    opts = dict(options or {}, rewrite=rewrite, preview=preview,
                preview_seconds=preview_seconds if preview else 0,
                preview_audio=preview_audio if preview else False)
    keep = {k: v for k, v in opts.items() if v is not None and v is not False and v != ""}
    return pipeline.public(pipeline.submit(pid, steps, only, chapters, mode, options=keep or None))


@app.post("/api/jobs/{job_id}/cancel")
def cancel(job_id: str):
    job = pipeline.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    job["cancel"] = True
    return pipeline.public(job)


@app.post("/api/jobs/{job_id}/pause")
def pause(job_id: str):
    """Hold the job after the item it's working on; Resume carries on from there."""
    job = pipeline.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    if job["status"] in ("queued", "running"):
        job["pause"] = True
    return pipeline.public(job)


@app.post("/api/jobs/{job_id}/resume")
def resume(job_id: str):
    job = pipeline.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    job["pause"] = False
    return pipeline.public(job)


# ---- environment -----------------------------------------------------------

def chatterbox_status() -> dict:
    """Whether Chatterbox can voice here, its voices, and its model; checked only when it's the voice."""
    if tts.provider_of(store.global_settings()) != "chatterbox":
        return {"reachable": None, "voices": []}
    if not chatterbox.installed():
        return {"reachable": False, "voices": []}
    return {"reachable": True, "voices": chatterbox.voices(), "model": chatterbox.model_ready()}


@app.get("/api/status")
def status(ollama_url: str = "http://localhost:11434"):
    if system.SERVER:  # (a server asks only the saved address, never one a request names)
        ollama_url = store.global_settings().get("ollama_url") or "http://localhost:11434"
    try:
        models = script.list_models(ollama_url)
        ollama_err = None
    except Exception as e:
        models, ollama_err = [], str(e)
    return {
        "os": "windows" if system.WINDOWS else "mac" if sys.platform == "darwin" else "linux",
        "file_manager": system.file_manager(),
        "why_browser": updates.LAUNCH.get("why_browser"),  # (Linux: opened in the browser, its window can't start)
        "server": system.SERVER,  # (on the network behind a login: no folders to show, no phone page)
        "ollama_models": models,
        "ollama_error": ollama_err,
        "chatterbox": chatterbox_status(),
        "ffmpeg": video.find_ffmpeg() is not None,
        # what Automatic means for video export on this computer (Settings → Video → Performance)
        "video": {"nvenc": video.hardware_encoder(video.find_ffmpeg()) is not None,  # any GPU encoder
                  "encoder": video.HARDWARE.get(video.hardware_encoder(video.find_ffmpeg()), ("",))[0],
                  "cores": os.cpu_count(),
                  "auto_gpu": video.drawing_processes({}, True), "auto_cpu": video.drawing_processes({}, False)},
        "charscan": {"installed": charscan.installed()},  # shows the Characters step
        "ocr_english": ocr.ENGLISH.installed(),
        # devices are what the loaded engines run on ("" until first used)
        "gpu": {"available": gpu.available(), "card": gpu.nvidia_card(),
                "ocr": ocr.device if ocr._engine is not None else "",
                "addon": gpu.addon_status()},  # GPU support, the download (Settings → Video → Performance)
        "claude": {**claude.key_status(),
                   "models": [{"id": m, "name": n, "note": claude.MODEL_NOTES.get(m, "")} for m, n in claude.MODELS]},
        "writers": {k: {**cloud.key_status(k), "name": v["name"], "about": v["about"], "keys_url": v["keys_url"],
                        "default_model": v["default_model"],
                        "fallbacks": len(v.get("busy_fallbacks") or [])} for k, v in cloud.PROVIDERS.items()},
        "redraw": {k: {"name": v["name"], "default_model": v["default_model"]} for k, v in youtube.REDRAW.items()},
        "elevenlabs": online_voices.key_status(),
    }


# ---- GPU support (ONNX Runtime's GPU build, with CUDA and cuDNN): downloaded on request (never shipped) ----

@app.get("/api/addons/gpu")
def gpu_addon_status():
    return gpu.addon_status()


@app.post("/api/addons/gpu/install")
def gpu_addon_install():
    try:
        return gpu.install()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/addons/gpu/cancel")
def gpu_addon_cancel():
    gpu.DOWNLOAD.cancel()
    return gpu.addon_status()


@app.delete("/api/addons/gpu")
def gpu_addon_remove():  # (in use, it's only marked removed: the next start deletes it)
    try:
        return gpu.remove()
    except ValueError as e:
        raise HTTPException(409, str(e))


# ---- English text-reading model: downloaded on request (never shipped) ----

SAMPLE_TEXT = ("Previously, a shy new designer moved into the company house, and nothing went quite the way "
               "she had planned.")
SAMPLE_TEXT_HI = ("पिछली बार, गाँव की एक छोटी-सी गली में एक नन्हा लड़का खुद को दुनिया का सबसे बड़ा "
                  "जादूगर समझ रहा था।")


# ---- the Chatterbox model (cloned voices): downloaded on request ----

@app.get("/api/addons/chatterbox")
def chatterbox_addon_status():
    return {**chatterbox.DOWNLOAD.status(), "installed": chatterbox.model_ready()}


@app.post("/api/addons/chatterbox/install")
def chatterbox_addon_install():
    if not chatterbox.model_ready():
        try:
            chatterbox.DOWNLOAD.start()
        except ValueError as e:
            raise HTTPException(409, str(e))
    return chatterbox_addon_status()


@app.post("/api/addons/chatterbox/cancel")
def chatterbox_addon_cancel():
    chatterbox.DOWNLOAD.cancel()
    return chatterbox_addon_status()


@app.delete("/api/addons/chatterbox")
def chatterbox_addon_remove():
    try:
        return chatterbox.DOWNLOAD.remove()
    except ValueError as e:
        raise HTTPException(409, str(e))


# ---- the chatterbox-tts package itself: wheels downloaded on request (never shipped) ----

@app.get("/api/addons/chatterbox-pkg")
def chatterbox_pkg_status():
    return chatterbox.pkg_status()


@app.post("/api/addons/chatterbox-pkg/install")
def chatterbox_pkg_install():
    try:
        return chatterbox.pkg_install()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/addons/chatterbox-pkg/cancel")
def chatterbox_pkg_cancel():
    chatterbox.PKG.cancel()
    return chatterbox.pkg_status()


@app.delete("/api/addons/chatterbox-pkg")
def chatterbox_pkg_remove():  # (in use, it's only marked removed: the next start deletes it)
    try:
        return chatterbox.pkg_remove()
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.post("/api/voice/sample")
def voice_sample(voice: str = Body(...), speed: float = Body(1.0), provider: str = Body("chatterbox"),
                 model: str = Body("")):
    """A short spoken sample, for choosing a voice (an ElevenLabs sample uses about 110 characters of its plan)."""
    speed = max(0.5, min(2.0, speed))
    try:
        if provider == "edge":
            samples = online_voices.edge_speak(SAMPLE_TEXT_HI if voice.startswith("hi-") else SAMPLE_TEXT,
                                               voice, speed)
        elif provider == "elevenlabs":
            samples = online_voices.eleven_speak(SAMPLE_TEXT, voice, model, speed)
        else:  # chatterbox, the default
            language = store.global_settings().get("chatterbox_language", "en")
            samples = chatterbox.speak(SAMPLE_TEXT_HI if language == "hi" else SAMPLE_TEXT,
                                       voice, speed, language)
    except online_voices.Problem as e:
        raise HTTPException(502, str(e))
    buf = io.BytesIO()
    sf.write(buf, samples, tts.SAMPLE_RATE, format="WAV")
    return Response(buf.getvalue(), media_type="audio/wav")


# ---- online voices: Microsoft Edge's (free), ElevenLabs (paid, key stored only on this PC) ----

@app.get("/api/voices/chatterbox")
def chatterbox_voice_list():
    """Chatterbox's built-in voice, then the samples in the voices folder (paths.VOICES) it can clone."""
    return {"voices": chatterbox.voices()}


@app.get("/api/voices/edge")
def edge_voice_list():
    try:
        return {"voices": online_voices.edge_voices()}
    except online_voices.Problem as e:
        raise HTTPException(502, str(e))


@app.get("/api/voices/elevenlabs")
def elevenlabs_lists():
    """The key's voices and the text-to-speech models (needs a key)."""
    try:
        return {"voices": online_voices.eleven_voices(), "models": online_voices.eleven_models()}
    except online_voices.Problem as e:
        raise HTTPException(401 if e.kind == "key" else 502, str(e))


@app.put("/api/voices/elevenlabs/key")
def set_elevenlabs_key(key: str = Body(..., embed=True)):
    key = key.strip()
    if len(key) < 16 or " " in key:
        raise HTTPException(400, "That doesn't look like an API key")
    online_voices.save_key(key)
    return check_elevenlabs_key()


@app.delete("/api/voices/elevenlabs/key")
def delete_elevenlabs_key():
    online_voices.delete_key()
    return online_voices.key_status()


@app.post("/api/voices/elevenlabs/check")
def check_elevenlabs_key():
    try:
        sub = online_voices.eleven_check()
        left = (f": {sub['used']:,} of {sub['limit']:,} characters used this month"
                if isinstance(sub.get("used"), int) and isinstance(sub.get("limit"), int) else "")
        return {**online_voices.key_status(), "ok": True, "message": f"Key works{left}", **sub}
    except online_voices.Problem as e:
        why = "The key was rejected by ElevenLabs" if e.kind == "key" else f"Couldn't check the key: {e}"
        return {**online_voices.key_status(), "ok": False, "message": why}


@app.get("/api/video-speed")
def video_speed(resolution: int = 1080, fps: int = 30, video_style: str = "auto", video_encoder: str = "auto"):
    """About how long an hour of video takes to make with these settings, on this computer (drawing it,
    then joining the chapters)."""
    s = {"resolution": resolution, "fps": fps, "video_style": video_style, "video_encoder": video_encoder}
    return {"seconds_per_hour": round((estimates.seconds_per_unit(estimates.key("video", s)) * fps
                                       + estimates.seconds_per_unit("join")) * 3600)}


# ---- the subject finder for pan and zoom (U2-Net-p): downloaded on request (never shipped) ----

@app.get("/api/addons/focus")
def focus_status():
    return focus.DOWNLOAD.status()


@app.post("/api/addons/focus/install")
def focus_install():
    try:
        return focus.DOWNLOAD.start()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/addons/focus/cancel")
def focus_cancel():
    focus.DOWNLOAD.cancel()
    return focus.DOWNLOAD.status()


@app.delete("/api/addons/focus")
def focus_remove():
    for job in pipeline.jobs.values():  # the model is open while a video is planned
        if job["status"] in pipeline.ACTIVE and job.get("step") in ("video", "editors"):
            raise HTTPException(409, "A video is being made right now; try again when that's done")
    focus.forget()
    try:
        return focus.DOWNLOAD.remove()
    except ValueError as e:
        raise HTTPException(409, str(e))


# ---- the box finder for black boxes (anime_censor_detection): downloaded on request (never shipped) ----

@app.get("/api/addons/boxes")
def boxes_status():
    return cover.DOWNLOAD.status()


@app.post("/api/addons/boxes/install")
def boxes_install():
    try:
        return cover.DOWNLOAD.start()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/addons/boxes/cancel")
def boxes_cancel():
    cover.DOWNLOAD.cancel()
    return cover.DOWNLOAD.status()


@app.delete("/api/addons/boxes")
def boxes_remove():
    for job in pipeline.jobs.values():  # the model is open while boxes are found
        if job["status"] in pipeline.ACTIVE and job.get("step") in ("boxes", "video", "editors"):
            raise HTTPException(409, "Boxes are being found or a video made right now; try again when that's done")
    cover.forget()
    try:
        return cover.DOWNLOAD.remove()
    except ValueError as e:
        raise HTTPException(409, str(e))


# ---- the anime look for videos (anime.py): AnimeGANv2, downloaded on request (never shipped) ----

@app.get("/api/addons/anime")
def anime_status():
    return anime.DOWNLOAD.status()


@app.post("/api/addons/anime/install")
def anime_install():
    try:
        return anime.DOWNLOAD.start()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/addons/anime/cancel")
def anime_cancel():
    anime.DOWNLOAD.cancel()
    return anime.DOWNLOAD.status()


@app.delete("/api/addons/anime")
def anime_remove():
    for job in pipeline.jobs.values():  # the model is open while a video is planned
        if job["status"] in pipeline.ACTIVE and job.get("step") in ("video", "editors"):
            raise HTTPException(409, "A video is being made right now; try again when that's done")
    anime.forget()
    try:
        return anime.DOWNLOAD.remove()
    except ValueError as e:
        raise HTTPException(409, str(e))


# ---- the outpainter for Fill the frame (LaMa): downloaded on request (never shipped) ----

@app.get("/api/addons/lama")
def lama_status():
    return outpaint.DOWNLOAD.status()


@app.post("/api/addons/lama/install")
def lama_install():
    try:
        return outpaint.DOWNLOAD.start()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/addons/lama/cancel")
def lama_cancel():
    outpaint.DOWNLOAD.cancel()
    return outpaint.DOWNLOAD.status()


@app.delete("/api/addons/lama")
def lama_remove():
    for job in pipeline.jobs.values():  # the model is open while a video is planned
        if job["status"] in pipeline.ACTIVE and job.get("step") in ("video", "editors"):
            raise HTTPException(409, "A video is being made right now; try again when that's done")
    outpaint.forget()
    try:
        return outpaint.DOWNLOAD.remove()
    except ValueError as e:
        raise HTTPException(409, str(e))


# ---- sources (sources.py): getting chapters from sites through plugins members bring, gallery-dl or Suwayomi ----

def _sourced(fn, *args):
    """Run a source call, its problems as messages the page shows."""
    try:
        return fn(*args)
    except sources.SiteCheck as e:  # (the page offers the site's window when a plugin gives one: X-Site-Check)
        raise HTTPException(400, str(e), headers={"X-Site-Check": json.dumps(e.check)})
    except sources.SourceError as e:
        raise HTTPException(400, str(e))
    except requests.RequestException as e:
        raise HTTPException(502, f"The source didn't answer: {e}")


@app.get("/api/sources")
def sources_status():
    s = store.global_settings()
    return {"sources": sources.available(), "plugins": sources.plugins(), "repos": s.get("plugin_repos") or [],
            "lists": {u: sources.list_status.get(u) for u in s.get("plugin_repos") or []},
            "gallery_dl": sources.gallery_dl.status(), "suwayomi": sources.suwayomi.status(),
            "new_counts": sources.new_counts, "official_list": plugins.OFFICIAL_LIST}


@app.get("/api/sources/new")
def sources_new_counts():
    """New chapters per project, from the check when the app started (and Check for new chapters since)."""
    return sources.new_counts


@app.post("/api/sources/plugins")
async def sources_add_plugin(file: UploadFile):
    _may_add_code()
    data = await file.read(sources.MAX_FILE + 1)
    return _sourced(sources.add_plugin, file.filename or "plugin.py", data)


@app.put("/api/sources/plugins/{pid}")
def sources_switch_plugin(pid: str, enabled: bool = Body(..., embed=True)):
    sources.set_enabled(pid, enabled)
    return {"plugins": sources.plugins()}


@app.put("/api/sources/plugins")
def sources_switch_plugins(ids: list[str] = Body(..., embed=True), enabled: bool = Body(..., embed=True)):
    """Several plugins switched on or off at once (a list's All on / All off)."""
    sources.set_enabled_many(ids, enabled)
    return {"plugins": sources.plugins()}


@app.delete("/api/sources/plugins/{pid}")
def sources_remove_plugin(pid: str):
    sources.remove_plugin(pid)
    return {"plugins": sources.plugins()}


@app.put("/api/sources/suwayomi-login")
def sources_suwayomi_login(user: str = Body("", embed=True), password: str = Body("", embed=True)):
    """The Suwayomi server's user name and password, for when it asks for a login (kept in
    data\\suwayomi_login.json; empty forgets them)."""
    sources.suwayomi.set_login(user.strip(), password)
    return sources.suwayomi.status()


@app.get("/api/sources/repo")
def sources_repo(url: str):
    return _sourced(sources.repo, url)


@app.post("/api/sources/repos")
def sources_add_repo(url: str = Body(..., embed=True)):
    _may_add_code()
    """Add a plugin list, and install every source plugin on it (sources.sync_repo: adult ones switched off)."""
    url = url.strip()
    _sourced(sources.repo, url)  # only a link that gives a plugin list is kept
    repos = store.global_settings().get("plugin_repos") or []
    if url not in repos:
        store.update_global({"plugin_repos": repos + [url]})
    synced = _sourced(sources.sync_repo, url)
    return {**_sourced(sources.repo, url), "synced": synced}


@app.post("/api/sources/repos/sync")
def sources_sync_repo(url: str = Body(..., embed=True)):
    """Check a list now: its new plugins installed, new versions got."""
    synced = _sourced(sources.sync_repo, url)
    return {**_sourced(sources.repo, url), "synced": synced}


@app.delete("/api/sources/repos")
def sources_remove_repo(url: str = Body(..., embed=True), plugins: bool = Body(False, embed=True)):
    """Take a list out; with plugins, the plugins installed from it are removed too."""
    store.update_global({"plugin_repos": [u for u in store.global_settings().get("plugin_repos") or [] if u != url]})
    removed = sources.forget_repo(url, plugins)
    return {"repos": store.global_settings()["plugin_repos"], "removed": removed}


@app.post("/api/sources/repos/install")
def sources_install(url: str = Body(..., embed=True), id: str = Body(..., embed=True)):
    _may_add_code()
    return _sourced(sources.install, url, id)


@app.get("/api/sources/link")
def sources_for_link(url: str):
    return sources.for_link(url)


@app.post("/api/sources/search")
def sources_search(key: str = Body(..., embed=True), query: str = Body(..., embed=True), page: int = Body(1, embed=True)):
    return _sourced(sources.search, key, query, page)


SEARCH_AT_ONCE = 8  # sources one search-many asks at the same time (each plugin runs in a process of its own)


@app.post("/api/sources/search-many")
def sources_search_many(keys: list[str] = Body(..., embed=True), query: str = Body(..., embed=True),
                        page: int = Body(1, embed=True)):
    """One search in several sources, each one's answer sent as soon as it comes, as a line of JSON: {"key", "items",
    "more"}, or {"key", "error"} with "check" when a site wants its check for a person. The page shows each source's
    results as they're found, on one request (so the results' covers aren't kept waiting behind the searches)."""
    def one(key: str) -> dict:
        try:
            return {"key": key, **sources.search(key, query, page)}
        except sources.SiteCheck as e:
            return {"key": key, "error": str(e), "check": e.check}
        except sources.SourceError as e:
            return {"key": key, "error": str(e)}
        except requests.RequestException as e:
            return {"key": key, "error": f"The source didn't answer: {e}"}
        except Exception as e:  # (one source's fault doesn't stop the others)
            return {"key": key, "error": str(e) or type(e).__name__}

    def lines():
        keys_ = list(dict.fromkeys(keys))
        if not keys_:
            return
        pool = ThreadPoolExecutor(max_workers=min(SEARCH_AT_ONCE, len(keys_)))
        try:
            for done in as_completed([pool.submit(one, k) for k in keys_]):
                yield json.dumps(done.result(), default=str) + "\n"
        finally:  # (the page stopped listening: the sources not yet asked aren't)
            pool.shutdown(wait=False, cancel_futures=True)
    return StreamingResponse(lines(), media_type="application/x-ndjson")


@app.post("/api/sources/browse")
def sources_browse(key: str = Body(..., embed=True), list: str = Body(..., embed=True), page: int = Body(1, embed=True)):
    return _sourced(sources.browse, key, list, page)


@app.post("/api/sources/series")
def sources_series(key: str = Body(..., embed=True), ref: str = Body(..., embed=True)):
    return _sourced(sources.series, key, ref)


@app.post("/api/sources/characters")
def sources_characters(key: str = Body(..., embed=True), ref: str = Body(..., embed=True)):
    return {"characters": _sourced(sources.characters, key, ref)}


@app.get("/api/sources/image/{token}")
def sources_image(token: str):
    data, kind = _sourced(sources.fetch_image, token)
    return Response(data, media_type=kind, headers={"Cache-Control": "max-age=86400"})


# ---- feature plugins (plugins.py): Settings → Manage plugins, installed from Recap Studio's own list ----

@app.post("/api/restart")
def restart_app(force: bool = Body(False, embed=True)):
    """Close the app and open it again (plugins installed or switched since it started are loaded then). A running
    job stops where it is, as when the app is closed: Continue picks it up."""
    running = [j for j in pipeline.jobs.values() if j["status"] in pipeline.ACTIVE]
    if running and not force:
        raise HTTPException(409, f"{len(running)} job{'s are' if len(running) != 1 else ' is'} running")
    updates.restart()
    return {"restarting": True}


@app.get("/api/plugins")
def plugins_status():
    return {"plugins": plugins.public(), "list": plugins.OFFICIAL_LIST, "restart": plugins.changed,
            "file_types": [{"ext": ext, "name": t["name"]} for ext, t in importer.FILE_TYPES.items()]}


@app.get("/api/plugins/list")
def plugins_list():
    """Recap Studio's own plugin list (feature plugins and source plugins), with what's installed."""
    return _sourced(sources.repo, plugins.OFFICIAL_LIST)


@app.post("/api/plugins/install")
def plugins_install(id: str = Body(..., embed=True)):
    return _sourced(sources.install, plugins.OFFICIAL_LIST, id)


@app.post("/api/plugins/update-all")
def plugins_update_all():
    """Every plugin got again from its list, even up-to-date ones: Recap Studio's own list (feature plugins included)
    and every source list in Settings. A list that can't be reached doesn't stop the others."""
    repos = []
    for url in [plugins.OFFICIAL_LIST] + (store.global_settings().get("plugin_repos") or []):
        if url not in repos:
            repos.append(url)
    lists, errors = {}, {}
    for url in repos:
        try:
            lists[url] = {**sources.sync_repo(url, force=True),
                          "name": (sources.list_status.get(url) or {}).get("name") or url}
        except (sources.SourceError, requests.RequestException) as e:
            errors[url] = str(e)
    return {"lists": lists, "errors": errors, "restart": plugins.changed}


@app.put("/api/plugins/{pid}")
def plugins_switch(pid: str, enabled: bool = Body(..., embed=True)):
    plugins.set_enabled(pid, enabled)
    return plugins_status()


@app.delete("/api/plugins/{pid}")
def plugins_remove(pid: str):
    try:
        plugins.remove(pid)
    except plugins.PluginError as e:
        raise HTTPException(400, str(e))
    return plugins_status()


@app.get("/plugin-web/{pid}/{path:path}")
def plugin_web(pid: str, path: str):
    """A running feature plugin's page files (web\\plugin.js, plugin.css and what they load)."""
    f = plugins.web_file(pid, path)
    if not f:
        raise HTTPException(404)
    return FileResponse(f)


@app.get("/api/projects/{pid}/source/new")
def sources_new(pid: str):
    """The chapters of the project's series it doesn't have yet."""
    found = _sourced(sources.new_chapters, _project(pid))
    sources.new_counts[pid] = len(found["series"]["chapters"])
    return found


@app.post("/api/projects/{pid}/download")
def sources_download(pid: str, key: str = Body(..., embed=True), series: dict = Body(..., embed=True),
                     chapters: list[dict] = Body(..., embed=True), place: str = Body("number", embed=True),
                     skip: list[str] = Body([], embed=True)):
    """Get chapters from a source into the project: a job (pipeline.run_download)."""
    _project(pid)
    current = pipeline.latest_for(pid)
    if current and current["status"] in pipeline.ACTIVE:
        raise HTTPException(409, "A job is already running for this project")
    chosen = [{"ref": str(c["ref"]), "name": str(c.get("name") or "Chapter"), "url": str(c.get("url") or "")}
              for c in chapters if isinstance(c, dict) and c.get("ref")]
    if not chosen and not skip:
        raise HTTPException(400, "No chapters chosen")
    found = {"ref": str(series.get("ref", "")), "url": str(series.get("url") or ""), "title": str(series.get("title") or ""),
             "summary": str(series.get("summary") or "")[:1500]}
    return pipeline.public(pipeline.submit(pid, ["download"], options={
        "key": key, "series": found, "chapters": chosen, "place": place, "skip": [str(x) for x in skip]}))


# ---- the bubble finder for cutting webtoons (comic-text-and-bubble-detector): downloaded on request (never shipped) --

@app.get("/api/addons/bubbles")
def bubbles_status():
    return bubbles.DOWNLOAD.status()


@app.post("/api/addons/bubbles/install")
def bubbles_install():
    try:
        return bubbles.DOWNLOAD.start()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/addons/bubbles/cancel")
def bubbles_cancel():
    bubbles.DOWNLOAD.cancel()
    return bubbles.DOWNLOAD.status()


@app.delete("/api/addons/bubbles")
def bubbles_remove():
    for job in pipeline.jobs.values():  # the model is open while chapters are cut
        if job["status"] in pipeline.ACTIVE and job.get("step") == "panels":
            raise HTTPException(409, "Panels are being detected right now; try again when that's done")
    bubbles.forget()
    try:
        return bubbles.DOWNLOAD.remove()
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.get("/api/addons/ocr-en")
def ocr_en_status():
    return {**ocr.ENGLISH.status(), "in_use": ocr.model == "English"}


@app.post("/api/addons/ocr-en/install")
def ocr_en_install():
    try:
        return ocr.ENGLISH.start()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/addons/ocr-en/cancel")
def ocr_en_cancel():
    ocr.ENGLISH.cancel()
    return ocr.ENGLISH.status()


@app.delete("/api/addons/ocr-en")
def ocr_en_remove():
    for job in pipeline.jobs.values():  # the files are open while text is being read
        if job["status"] in pipeline.ACTIVE and job.get("step") == "ocr":
            raise HTTPException(409, "Text is being read right now; try again when that's done")
    try:
        return ocr.ENGLISH.remove()
    except ValueError as e:
        raise HTTPException(409, str(e))


# ---- character scan: models downloaded on request (never shipped); review of the results ----

@app.get("/api/addons/charscan")
def charscan_status():
    return charscan.status()


@app.post("/api/addons/charscan/install")
def charscan_install():
    try:
        return charscan.install()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/addons/charscan/cancel")
def charscan_cancel():
    charscan.cancel_install()
    return charscan.status()


@app.delete("/api/addons/charscan")
def charscan_remove():
    try:
        return charscan.remove()
    except ValueError as e:
        raise HTTPException(409, str(e))


def _scan_group(p: dict, gid: str) -> dict:
    g = next((g for g in (p.get("scan") or {}).get("groups", []) if g["id"] == gid), None)
    if g is None:
        raise HTTPException(404, "That scan result is gone; scan again")
    return g


def _set_group(pid: str, gid: str, **fields) -> dict:
    def apply(p):
        _scan_group(p, gid).update(fields)
    return store.update(pid, apply)


@app.post("/api/projects/{pid}/scan/groups/{gid}/add")
def scan_add(pid: str, gid: str, name: str = Body("", embed=True), gender: str = Body("", embed=True),
             description: str = Body("", embed=True), character: str | None = Body(None, embed=True),
             look: str | None = Body(None, embed=True), new_look: bool = Body(False, embed=True),
             aliases: str = Body("", embed=True), unnamed: bool = Body(False, embed=True),
             rename: bool = Body(False, embed=True), pictures: list[str] | None = Body(None, embed=True)):
    """Make a scanned group a character, or add it to an existing one: to the character itself, to one
    of its other looks (look), or as a new look (new_look, named `name`, noted with `description`).
    The views ticked (pictures: their files) become its pictures; without pictures, the best few. `unnamed`: the story hasn't given their name yet, so `name`
    is their role ("the Director"), which the narrator uses as the story does. `rename`, with `character`
    and a `name`: the story has named them now; the old name (the role) becomes another name."""
    return _add_group(pid, gid, name, gender, description, character, look, new_look, aliases, unnamed, rename,
                      pictures)


@app.post("/api/projects/{pid}/scan/add-named")
def scan_add_named(pid: str, items: list[dict] = Body(..., embed=True)):
    """Add several groups at once (Add all suggested): items [{"group", "name", "gender", "aliases",
    "description"}], biggest group first. A group whose name is already on the list (as a name or another
    name), or whose other names include a listed name, or named like an item before it, is added to that
    character; the others become new characters. Items without a name are skipped. An item's "pictures" are
    the views ticked, as in scan_add."""
    for it in items:
        p = _project(pid)
        g = next((g for g in (p.get("scan") or {}).get("groups", []) if g["id"] == it.get("group")), None)
        name = (it.get("name") or "").strip()
        if not g or g["status"] != "open" or not name:
            continue
        aliases = [a.strip() for a in (it.get("aliases") or "").split(",") if a.strip()]
        known = {}
        for c in p["characters"]:
            for n in [c.get("name") or "", *(c.get("aliases") or "").split(",")]:
                known.setdefault(n.strip().lower(), c["id"])
        named = {(c.get("name") or "").strip().lower(): c["id"] for c in p["characters"]}
        cid = known.get(name.lower()) or next((named[a.lower()] for a in aliases if a.lower() in named), None)
        _add_group(pid, g["id"], name, it.get("gender") or "", it.get("description") or "", cid,
                   aliases=", ".join(([name] if cid else []) + aliases), unnamed=bool(it.get("unnamed")) and not cid,
                   pictures=it.get("pictures"))
    return _project(pid)


def _add_group(pid, gid, name="", gender="", description="", character=None, look=None, new_look=False, aliases="",
               unnamed=False, rename=False, pictures=None):
    p = _project(pid)
    g = _scan_group(p, gid)
    lid = None
    if character:
        c = next((c for c in p["characters"] if c["id"] == character), None)
        if c is None:
            raise HTTPException(404, "Character not found")
        cid = character
        if rename and name.strip():  # the story has named them: the role they went by becomes another name
            def give_name(q):
                c = next(c for c in q["characters"] if c["id"] == cid)
                old = (c.get("name") or "").strip()
                have = [a.strip() for a in (c.get("aliases") or "").split(",") if a.strip()]
                if old and old.lower() != name.strip().lower() and old.lower() not in {a.lower() for a in have}:
                    have.append(old)
                c["name"] = name.strip()
                c["aliases"] = ", ".join(a for a in have if a.lower() != name.strip().lower())
                c["unnamed"] = False
            store.update(pid, give_name)
        if new_look:
            lid = uuid.uuid4().hex[:8]

            def add_look(q):
                next(c for c in q["characters"] if c["id"] == cid).setdefault("looks", []).append(
                    {"id": lid, "label": name.strip() or "another look", "note": description.strip(), "pictures": []})
            store.update(pid, add_look)
        elif look:
            if not any(lk["id"] == look for lk in c.get("looks") or []):
                raise HTTPException(404, "That look was not found")
            lid = look
        else:
            def fill(q):  # an existing character keeps its own words; an empty description gets the suggestion
                c = next(c for c in q["characters"] if c["id"] == cid)
                if not c.get("description", "").strip() and description.strip():
                    c["description"] = description.strip()
                have = [a.strip() for a in (c.get("aliases") or "").split(",") if a.strip()]
                new = [a.strip() for a in aliases.split(",") if a.strip()]  # other names it goes by, kept
                new = [a for a in dict.fromkeys(new) if a.lower() not in {x.lower() for x in [c["name"], *have]}]
                if new:
                    c["aliases"] = ", ".join(have + new)
            store.update(pid, fill)
    else:
        if not name.strip():
            raise HTTPException(400, "Give the character a name first")
        cid = uuid.uuid4().hex[:8]
        store.update(pid, lambda q: q["characters"].append({
            "id": cid, "name": name.strip(), "gender": gender.strip(), "aliases": aliases.strip(),
            "description": description.strip(), "pictures": [], "looks": [], "unnamed": bool(unnamed)}))
    by_id = {x["id"]: x for x in p["panels"]}
    snaps = g["snapshots"][:4] if pictures is None else [s for s in g["snapshots"] if s["file"] in pictures]
    for snap in snaps:  # full-resolution crops of the views shown for review
        x = by_id.get(snap["piece"])
        img = panels.imread(store.project_dir(pid) / "panels" / x["file"]) if x else None
        if img is not None:
            x0, y0, x1, y1 = snap["box"]
            _add_picture(pid, cid, img[y0:y1, x0:x1], lid)
    return _set_group(pid, gid, status="added", character=cid, look=lid)


@app.post("/api/projects/{pid}/scan/groups/{gid}/ignore")
def scan_ignore(pid: str, gid: str):
    _project(pid)
    return _set_group(pid, gid, status="ignored")


@app.post("/api/projects/{pid}/scan/groups/{gid}/reopen")
def scan_reopen(pid: str, gid: str):
    _project(pid)
    return _set_group(pid, gid, status="open", why="reopened")  # (not set aside as credits again)


@app.post("/api/projects/{pid}/scan/groups/{gid}/merge")
def scan_merge(pid: str, gid: str, into: str = Body(..., embed=True)):
    _project(pid)
    try:
        return store.update(pid, lambda p: charscan.merge_groups(p, gid, into))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/projects/{pid}/scan")
def scan_clear(pid: str):
    _project(pid)
    return store.update(pid, charscan.clear)


# ---- Magi v2 add-on (speaker detection): downloaded on request, never shipped ----

@app.get("/api/addons/magi")
def magi_status():
    return magi.status()


@app.post("/api/addons/magi/install")
def magi_install(accept_license: bool = Body(False, embed=True)):
    try:
        return magi.install(accept_license)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/addons/magi/cancel")
def magi_cancel():
    magi.cancel_install()
    return magi.status()


@app.delete("/api/addons/magi")
def magi_remove():
    try:
        return magi.remove()
    except ValueError as e:
        raise HTTPException(409, str(e))


# ---- Claude API key (stored only on this PC, never sent back to the page) ----

@app.put("/api/claude/key")
def set_claude_key(key: str = Body(..., embed=True)):
    key = key.strip()
    if not key.startswith("sk-ant-"):
        raise HTTPException(400, "That doesn't look like an Anthropic API key (they start with sk-ant-)")
    claude.save_key(key)
    return check_claude_key()


@app.delete("/api/claude/key")
def delete_claude_key():
    claude.delete_key()
    return claude.key_status()


@app.post("/api/claude/check")
def check_claude_key():
    import anthropic  # (here, not at the top: the SDK takes seconds to load, and the app starts without it)
    try:
        claude.check_key()
        return {**claude.key_status(), "ok": True, "message": "Key works"}
    except anthropic.AuthenticationError:
        return {**claude.key_status(), "ok": False, "message": "The key was rejected by Anthropic"}
    except Exception as e:
        return {**claude.key_status(), "ok": False, "message": f"Couldn't check the key: {e}"}


# ---- Claude Code as the script writer (claude_code.py): on the user's Claude plan, logged in through its own command ----

@app.get("/api/claude-code")
def claude_code_status(refresh: bool = False):
    return claude_code.status(refresh)


# ---- Antigravity as the script writer (claude_code.py): Google's agy command line, on the user's Google AI plan ----

@app.get("/api/antigravity")
def antigravity_status(refresh: bool = False):
    return claude_code.agy_status(refresh)


@app.post("/api/antigravity/login")
def antigravity_login():
    try:
        return claude_code.agy_login()
    except RuntimeError as e:
        raise HTTPException(404, str(e))


# ---- Grok as the script writer (claude_code.py): xAI's Grok Build command line, on the user's Grok plan ----

@app.get("/api/grok")
def grok_status(refresh: bool = False):
    return claude_code.grok_status(refresh)


@app.post("/api/grok/login")
def grok_login():
    try:
        return claude_code.grok_login()
    except RuntimeError as e:
        raise HTTPException(404, str(e))


# ---- Devin as the script writer (claude_code.py): Cognition's devin command line, on the user's Devin plan ----

@app.get("/api/devin")
def devin_status(refresh: bool = False):
    return claude_code.devin_status(refresh)


@app.post("/api/devin/login")
def devin_login():
    try:
        return claude_code.devin_login()
    except RuntimeError as e:
        raise HTTPException(404, str(e))


@app.post("/api/devin/logout")
def devin_logout():
    try:
        return claude_code.devin_logout()
    except RuntimeError as e:
        raise HTTPException(404, str(e))


# ---- fonts (fonts.py): Linux's stand-ins for Windows' fonts, and the open look-alikes to download ----

@app.get("/api/fonts")
def fonts_status():
    return fonts.status()


@app.post("/api/fonts/download")
def fonts_download():
    try:
        return fonts.download()
    except (OSError, RuntimeError) as e:
        raise HTTPException(502, f"The fonts couldn't be downloaded: {e}")


# ---- Linux: the AppImage in the applications menu (system.py) ----

@app.get("/api/menu")
def menu_status():
    return system.menu_status()


@app.post("/api/menu")
def menu_add():
    try:
        return system.add_to_menu()
    except (OSError, ValueError) as e:
        raise HTTPException(400, f"Recap Studio couldn't be added to the menu: {e}")


@app.delete("/api/menu")
def menu_remove():
    return system.remove_from_menu()


@app.post("/api/claude-code/login")
def claude_code_login():
    try:
        return claude_code.login()
    except RuntimeError as e:
        raise HTTPException(404, str(e))


# ---- MCP (mcp.py): Claude Code works with the open app through these tools ----

@app.post("/mcp")
def mcp_message(request: Request, message: dict | list = Body(...)):
    """MCP's JSON-RPC over HTTP (replies as plain JSON, no event stream). Only this computer's own programs reach
    the app; a web page's request (it carries an Origin) is refused."""
    origin = request.headers.get("origin")
    if origin and not re.match(r"https?://(127\.0\.0\.1|localhost)(:\d+)?$", origin):
        raise HTTPException(403, "Not from a web page")
    replies = [r for m in message if (r := mcp.handle(m)) is not None] if isinstance(message, list) else mcp.handle(message)
    return JSONResponse(replies) if replies else Response(status_code=202)


@app.get("/mcp")
def mcp_stream():
    return Response(status_code=405)  # no server-sent events: every reply comes back with its request


# ---- OpenRouter, Google Gemini, DeepSeek, Groq and Mistral: keys (stored only on this PC) and model lists ----

def _writer(provider: str) -> str:
    if provider not in cloud.PROVIDERS:
        raise HTTPException(404, "Unknown script writer")
    return provider


@app.put("/api/writers/{provider}/key")
def set_writer_key(provider: str, key: str = Body(..., embed=True)):
    key = key.strip()
    if len(key) < 16 or " " in key:
        raise HTTPException(400, "That doesn't look like an API key")
    cloud.save_key(_writer(provider), key)
    return check_writer_key(provider)


@app.delete("/api/writers/{provider}/key")
def delete_writer_key(provider: str):
    cloud.delete_key(_writer(provider))
    return cloud.key_status(provider)


@app.post("/api/writers/{provider}/check")
def check_writer_key(provider: str):
    name = cloud.PROVIDERS[_writer(provider)]["name"]
    try:
        cloud.check_key(provider)
        return {**cloud.key_status(provider), "ok": True, "message": "Key works"}
    except cloud.Problem as e:
        why = f"The key was rejected by {name}" if e.kind == "key" else f"Couldn't check the key: {e}"
        return {**cloud.key_status(provider), "ok": False, "message": why}


@app.post("/api/writers/{provider}/test")
def test_writer_model(provider: str, model: str = Body(..., embed=True)):
    """Send the model one tiny request: shows straight away whether this key can use it."""
    return cloud.test_model(_writer(provider), model.strip())


@app.get("/api/writers/{provider}/models")
def writer_models(provider: str):
    try:
        return {"models": cloud.list_models(_writer(provider))}
    except cloud.Problem as e:
        raise HTTPException(502, f"Couldn't get the list of models: {e}")


@app.get("/api/captions/preview.jpg")
def captions_preview(style: str = "classic", color: str = "yellow", font: str = "Arial Black",
                     orientation: str = "portrait", pid: str = ""):
    """A picture of a caption style (captions.preview), at half size: over one of the project's pictures when
    pid is given, else over a plain background (a project not made yet)."""
    W, H = (540, 960) if orientation == "portrait" else (960, 540)
    background = None
    try:
        p = _project(pid) if pid else None
    except HTTPException:
        p = None
    used = [x for x in (p or {}).get("panels", []) if x.get("enabled", True)]
    if used:
        img = panels.imread(store.project_dir(pid) / "panels" / used[len(used) // 3]["file"])
        if img is not None:
            k = min(W / img.shape[1], H / img.shape[0])
            img = cv2.resize(img, (max(1, round(img.shape[1] * k)), max(1, round(img.shape[0] * k))),
                             interpolation=cv2.INTER_AREA)
            background = np.zeros((H, W, 3), np.uint8)
            y, x = (H - img.shape[0]) // 2, (W - img.shape[1]) // 2
            background[y:y + img.shape[0], x:x + img.shape[1]] = img
    picture = captions.preview({"captions": style if style in captions.STYLES else "classic",
                                "captions_color": color, "captions_font": font}, W, H, background)
    ok, buf = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return Response(buf.tobytes(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/projects/{pid}/open-folder")
def open_folder(pid: str):
    _project(pid)
    _show(store.project_dir(pid) / "output")
    return {"ok": True}


@app.get("/api/projects/{pid}/video-timeline")
def video_timeline_endpoint(pid: str):
    """Where each panel appears in the rendered video (see pipeline.video_timeline): the Video stage's
    player shows what's on screen and offers fixing it there."""
    p = _project(pid)
    tl = pipeline.video_timeline(p, store.project_dir(pid))
    if tl is None:
        raise HTTPException(400, "There's no rendered video yet")
    return tl


@app.post("/api/projects/{pid}/preview-effect")
def preview_effect(pid: str, effect: str = Body("", embed=True)):
    """A few seconds of a scene drawn with the chosen panel effect, as a small mp4 the page plays
    (Video settings → Effect on every scene → Preview)."""
    p = _project(pid)
    panel = next((x for x in p["panels"] if x.get("enabled", True)), None)
    if not panel:
        raise HTTPException(400, "There are no panels to preview on yet")
    s = p["settings"]
    bk = video.backdrop_file(store.project_dir(pid)) if s.get("backdrop_style") == "video" else None
    name = video.preview_effect(store.project_dir(pid) / "panels" / panel["file"], s, effect,
                                store.project_dir(pid) / "output", backdrop=bk)
    return {"file": f"output/{name}"}


@app.post("/api/projects/{pid}/open-video")
def open_video(pid: str):
    p = _project(pid)
    for part in (p.get("output") or {}).get("parts") or []:
        path = store.project_dir(pid) / "output" / (part.get("video") or "")
        if part.get("video") and path.is_file():
            _show(path)  # the default player takes it
            return {"ok": True}
    raise HTTPException(404, "There's no video to play yet")


# ---- the YouTube title and thumbnail (youtube.py; suggested by pipeline.run_title) ----------------

@app.patch("/api/projects/{pid}/youtube")
def edit_title(pid: str, title: str | None = Body(None, embed=True),
               description: str | None = Body(None, embed=True),
               tags: str | list | None = Body(None, embed=True),
               series_desc: str | None = Body(None, embed=True)):
    """The suggested title, description, tags or series text, as edited by hand at Publish."""
    if not _project(pid).get("youtube"):
        raise HTTPException(404, "No title has been suggested yet")

    def apply(p):
        yt = p["youtube"]
        if title is not None:
            yt["title"] = title.strip()[:100]
        if description is not None:
            if not p["settings"].get("youtube_chapters"):
                description = youtube.without_chapters(description)
            yt["description"] = youtube.fit_description(description, p["settings"])
        if tags is not None:
            items = tags if isinstance(tags, list) else str(tags).split(",")
            yt["tags"] = youtube.fit_tags(items)
        if series_desc is not None:
            p["series_desc"] = series_desc.strip()[:1500]  # (top of every upload's description; youtube.full_description)

    return store.update(pid, apply)


@app.get("/api/projects/{pid}/youtube/upload")
def upload_data(pid: str):
    """Everything a manual YouTube upload asks for (Publish → Uploading it by hand): one sheet per video
    part (title, description with its chapter timestamps, tags, the files, the Studio settings)."""
    p = _project(pid)
    if not p.get("youtube"):
        raise HTTPException(404, "No title has been suggested yet")
    parts = youtube.upload_parts(p)
    return {"parts": [{"label": part.get("first") + (f" to {part['last']}" if part.get("last")
                                                     and part.get("last") != part.get("first") else "")
                      if part.get("first") else "",
                      "seconds": part.get("seconds"),
                      "limits": youtube.upload_text(p, part)["limits"],
                      "sheet": youtube.upload_notes(p, part)} for part in parts]}


@app.post("/api/projects/{pid}/youtube/upload")
def save_upload_notes(pid: str):
    """Write each video part's upload sheet next to it in the output folder ("<stem> - YouTube upload.txt")."""
    p = _project(pid)
    if not p.get("youtube"):
        raise HTTPException(404, "No title has been suggested yet")
    return {"files": youtube.save_upload_notes(p)}


@app.post("/api/projects/{pid}/youtube/thumbnail")
def redraw_thumbnail(pid: str, text: str | None = Body(None, embed=True), panel: str | None = Body(None, embed=True),
                     pictures: list[str] | None = Body(None, embed=True), marks: list[dict] | None = Body(None, embed=True)):
    """Draw the thumbnail again: with other words or marks, or other pictures from those it was chosen from (one
    or two; panel: just that one). Marks on a picture taken out move to the one put in."""
    p = _project(pid)
    yt = p.get("youtube")
    if not yt:
        raise HTTPException(404, "No title has been suggested yet")
    before = yt.get("pictures") or [yt["panel"]]
    pics = list(dict.fromkeys(pictures or ([panel] if panel else before)))
    byid = {x["id"]: x for x in p["panels"]}
    if not 1 <= len(pics) <= 2 or any(i not in byid for i in pics):
        raise HTTPException(409, "That picture is gone (panels were detected again): suggest again")
    text = (yt.get("text") or "") if text is None else text.strip()[:60]
    added = [i for i in pics if i not in before]
    marks = [{**m, "picture": m.get("picture") if m.get("picture") in pics or not added else added[0]}
             for m in (yt.get("marks") or [] if marks is None else marks) if isinstance(m, dict)]
    marks = youtube.tidy_marks(marks, pics)
    try:
        drawn = youtube.draw(p, [byid[i] for i in pics], marks, text)
    except RuntimeError as e:
        raise HTTPException(409, str(e))

    def keep(q):
        q["youtube"].update(text=text, pictures=pics, panel=pics[0], marks=marks)
        youtube.keep_drawn(q["youtube"], drawn)
    return store.update(pid, keep)


def _settle(pid: str, **changes):
    def keep(q):
        youtube.settle(q["youtube"], **changes)
    return store.update(pid, keep)


@app.post("/api/projects/{pid}/youtube/custom")
async def custom_thumbnail(pid: str, file: UploadFile):
    """A picture of your own as the thumbnail (fitted to 1280x720), used instead of the drawn one and the AI's."""
    p = _project(pid)
    if not p.get("youtube"):
        raise HTTPException(404, "No title has been suggested yet")
    try:
        custom = youtube.save_custom(p, await file.read())
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return _settle(pid, custom=custom, use="custom")


@app.delete("/api/projects/{pid}/youtube/custom")
def remove_custom_thumbnail(pid: str):
    """Your own picture taken off: the AI's, or the drawn one, is used again."""
    if not (_project(pid).get("youtube") or {}).get("custom"):
        raise HTTPException(404, "There's no picture of yours to take off")
    out = _settle(pid, custom=None, use=None)
    (store.project_dir(pid) / youtube.CUSTOM).unlink(missing_ok=True)
    return out


@app.post("/api/projects/{pid}/youtube/use")
def use_thumbnail(pid: str, which: str = Body(..., embed=True)):
    """Which thumbnail goes up with the video: "drawn", "ai" or "custom"."""
    yt = _project(pid).get("youtube")
    if not yt or which not in ("drawn", "ai", "custom") or (which != "drawn" and not yt.get(which)):
        raise HTTPException(404, "There's no such thumbnail")
    return _settle(pid, use=which)


@app.post("/api/projects/{pid}/youtube/redraw")
def redraw_with_ai(pid: str):
    """Redraw with AI (youtube.redraw): an image model repaints the thumbnail as drawn now. Takes a minute."""
    p = _project(pid)
    if not p.get("youtube"):
        raise HTTPException(404, "No title has been suggested yet")
    try:
        ai = youtube.redraw(p)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return _settle(pid, ai=ai)


@app.get("/api/redraw/{provider}/models")
def redraw_models(provider: str):
    if provider not in youtube.REDRAW:
        raise HTTPException(404, "Unknown service")
    try:
        return {"models": youtube.image_models(provider)}
    except cloud.Problem as e:
        raise HTTPException(502, f"Couldn't get the list of models: {e}")


# ---- files -----------------------------------------------------------------

# (HEAD as well as GET: FastAPI's @get answers GET only, and a HEAD fell through to the page's files, as 404)
@app.api_route("/files/{pid}/{path:path}", methods=["GET", "HEAD"])
def project_file(pid: str, path: str):
    _project(pid)
    base = store.project_dir(pid).resolve()
    target = (base / path).resolve()
    if base not in target.parents or not target.is_file():
        raise HTTPException(404)
    return FileResponse(target, headers={"Cache-Control": "no-cache"})


plugins.load(app)  # the feature plugins' API routes, before the page takes every other path
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
