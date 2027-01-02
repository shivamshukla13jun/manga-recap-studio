"""The processing steps, and a single background worker that runs them."""
import json
import math
import queue
import re
import shutil
import sys
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time
import traceback
import uuid

import cv2
import numpy as np
import soundfile as sf

from . import (anime, bubbles, captions, chapterfiles, charscan, claude, cloud, cover, credits, editors, estimates, focus, framing, gpu, grouping, hook, magi,
               music, naming, ocr, outpaint, plugins, sources, tall,
               online_voices, panels, scenes, package, script, store, textless, translate, trim, tts, typeset,
               video, voicecheck, voiceover, wording, youtube)

STEPS = ["panels", "ocr", "translate", "characters", "script", "title", "audio", "voicecheck", "enhance", "video"]
STEP_LABELS = {
    "panels": "Detecting panels",
    "enhance": "Enhancing the pictures",
    "ocr": "Reading text",
    "translate": "Translating",
    "characters": "Finding characters",
    "script": "Writing script",
    "title": "Suggesting a title",
    "audio": "Generating voice",
    "voicecheck": "Checking the voice",
    "video": "Rendering video",
    "scan": "Scanning for characters",
    "editors": "Exporting for editors",
    "voiceover": "Splitting your recording",
    "package": "Saving the project as a file",
    "credits": "Finding credit pages",
    "names": "Suggesting names",
    "boxes": "Finding what to cover",
    "download": "Getting chapters",
    "seo": "Researching the packaging",
    "shorts": "Making the Shorts",
    "hook": "Writing the opening hook",
}
# run on their own, never part of Run all
EXTRA_STEPS = ["scan", "editors", "voiceover", "package", "credits", "names", "boxes", "download",
               "seo", "shorts", "hook"]

jobs: dict[str, dict] = {}
_queue: "queue.Queue[str]" = queue.Queue()
ACTIVE = ("queued", "running", "paused")  # a job in one of these holds its project


class Cancelled(Exception):
    pass


def submit(pid: str, steps: list[str], only: list[str] | None = None, chapters: list[str] | None = None,
           mode: str = "missing", options: dict | None = None) -> dict:
    """mode "missing" only does work that isn't done yet (Run all, or Continue);
    "redo" redoes the steps for every panel in scope. Selected panels (only) are always redone.
    options: for Write script with Claude Code from its MCP (claude_code.write_script): agents, workers."""
    steps = [s for s in STEPS + EXTRA_STEPS if s in steps]
    job = {
        "id": uuid.uuid4().hex[:10], "project": pid, "steps": steps, "only": only, "chapters": chapters,
        "mode": "redo" if mode == "redo" else "missing", "options": options or {},
        "status": "queued", "step": None, "progress": 0.0, "message": "", "error": None,
        "created": time.time(), "cancel": False, "pause": False, "pause_reason": None,
    }
    jobs[job["id"]] = job
    _queue.put(job["id"])
    return job


def latest_for(pid: str):
    mine = [j for j in jobs.values() if j["project"] == pid]
    return max(mine, key=lambda j: j["created"]) if mine else None


def public(job):
    return {k: v for k, v in job.items() if k != "cancel"} if job else None


def _worker():
    while True:
        job = jobs[_queue.get()]
        if job["cancel"]:
            job["status"] = "cancelled"
            continue
        job["status"] = "running"
        try:
            for step in job["steps"]:
                _settle_ahead(job, step)
                speed, amount = _start_step(job, step)
                RUNNERS[step](job)
                _learn_speed(job, speed, amount)
            _end_ahead(job)
            job.update(status="done", progress=1.0,
                       message="Finished" + (f". {job['note']}" if job.get("note") else ""))
        except (Cancelled, InterruptedError):
            job.update(status="cancelled", message="Cancelled")
        except Exception as e:  # report any failure to the UI
            traceback.print_exc()
            job.update(status="error", error=str(e), message=f"{STEP_LABELS.get(job['step'], '')} failed",
                       check=getattr(e, "check", None))  # (a site that asked for its check: sources.SiteCheck)
        finally:
            _end_ahead(job, stop=True)  # (a failure or Cancel: what it was doing is stopped)
        plugins.emit("job_done", job=public(job))


def register_step(name: str, label: str, runner) -> None:
    """A step a feature plugin adds (plugins.Plugin.step): run on its own, like the extra steps."""
    if name in STEP_LABELS:
        raise ValueError(f"There's already a step called {name}")
    STEP_LABELS[name] = label
    EXTRA_STEPS.append(name)
    RUNNERS[name] = runner


def unregister_step(name: str) -> None:
    """Take back a plugin's step (its setup failed after adding it)."""
    STEP_LABELS.pop(name, None)
    RUNNERS.pop(name, None)
    if name in EXTRA_STEPS:
        EXTRA_STEPS.remove(name)


def start_worker():
    threading.Thread(target=_worker, daemon=True, name="pipeline").start()


def _start_step(job, step):
    """Note when a step starts and how long it should take (the page shows time left from these)."""
    job.update(step=step, progress=0.0, message=STEP_LABELS[step], step_started=time.time(), paused_for=0.0,
               step_estimate=None, idle=False, join_time=0.0)
    try:
        p = store.load(job["project"])
        amount, _ = estimates.work(step, p, job["chapters"], missing=job["mode"] == "missing")
        speed = estimates.key(step, p["settings"])
        job["step_estimate"] = round(amount * estimates.seconds_per_unit(speed)
                                     + (estimates.join_seconds(p, job["chapters"]) if step == "video" else 0.0))
        return speed, amount
    except Exception:  # an estimate is a nicety; never let it stop the work
        traceback.print_exc()
        return None, 0


def _learn_speed(job, speed, amount):
    """After a step that did its whole share of work, remember how fast this computer did it (the video's
    drawing without the joining, which run_video learns on its own; Finding characters learns its scan's)."""
    if speed and not job["only"] and not job.get("idle") and job["step"] != "characters":
        estimates.learn(speed, amount, time.time() - job["step_started"] - job.get("paused_for", 0.0)
                        - job.get("join_time", 0.0))


def _check(job, until=None):
    """Called between pieces of work: stops a cancelled job, and holds a paused one right here."""
    if job.get("pause") and not job["cancel"]:
        _hold(job, until)
    if job["cancel"]:
        raise Cancelled()


def _hold(job, until=None):
    """Wait until Resume or Cancel (or until() says what it waits for is done, asked every 2 s). Nothing is
    lost: on Resume the job carries on from this point."""
    message, since, asked = job["message"], time.time(), time.time()
    job.update(status="paused", message=job.get("pause_reason") or f"Paused: {message}")
    while job.get("pause") and not job["cancel"]:
        time.sleep(0.3)
        if until and time.time() - asked >= 2:
            asked = time.time()
            if until():
                job["pause"] = False
    job.update(status="running", message=message, pause_reason=None,
               paused_for=job.get("paused_for", 0.0) + time.time() - since)  # not counted in time left


def pause_for(job, reason: str, until=None):
    """Pause because something outside the app needs fixing (credit, API key), until the user resumes, or
    until() says it's done."""
    job.update(pause=True, pause_reason=reason)
    _check(job, until)


def _wait(job, seconds: float, message: str):
    """Wait before trying again, showing a countdown; Pause and Cancel still work meanwhile."""
    end = time.time() + seconds
    while (left := end - time.time()) > 0:
        _check(job)
        job["message"] = message.format(seconds=math.ceil(left))
        time.sleep(min(0.5, left))


def _chapters(job, project):
    """Chapters this job covers, in project order (all when none were chosen)."""
    chosen = set(job["chapters"] or [])
    return [c for c in project["chapters"] if not chosen or c["id"] in chosen]


def _targets(job, project, credits=False):
    """Panels this job should touch: enabled ones in the job's chapters, or just the selected ones.
    credits: also the ones left out as the scan group's pages (Read text: their words tell the
    group's pages from the series' own cards, which are put back), and the ones left out of scenes
    that are used (the script writer is told what they say: scenes.left_out_text)."""
    only = set(job["only"] or [])
    beside = {x["id"] for g in scenes.all_groups(project["panels"]) if any(x.get("enabled", True) for x in g)
              for x in g} if credits else ()
    chapters = {c["id"] for c in _chapters(job, project)}
    return [p for p in project["panels"]
            if (p["id"] in only or p.get("enabled", True) or credits and (p.get("credits") or p["id"] in beside))
            and p["chapter"] in chapters and (not only or p["id"] in only)]


def _skip_done(job) -> bool:
    return job["mode"] == "missing" and not job["only"]


def _rewrite(job) -> set:
    """Chapters whose script this job writes again from scratch even when it only does what's missing (Write the
    chapter again, while Voice waits for their wording to be checked)."""
    return set((job.get("options") or {}).get("rewrite") or [])


# what counts as already done, per panel (the interface mirrors these in app.js)
def ocr_done(panel) -> bool:
    return bool(panel.get("ocr_done"))


def translate_done(panel) -> bool:
    """A raw comic's panel: read, and its text boxes translated as they read now (no text counts as done)."""
    return ocr_done(panel) and (not panel.get("bubbles") or panel.get("translated") == translate.key(panel))


def script_done(panel) -> bool:
    # a scene counts as written only with narration text: an empty line is filled when the script runs again
    return bool((panel.get("narration") or "").strip())


def audio_done(panel, project_dir) -> bool:
    return bool(panel.get("audio")) and (project_dir / "audio" / panel["audio"]).exists()


def _nothing_to_do(job, what):
    job.update(progress=1.0, message=f"{STEP_LABELS[job['step']]}: {what}", idle=True)


# ---- steps -----------------------------------------------------------------

def run_panels(job):
    pid = job["project"]
    p = store.load(pid)
    d = store.project_dir(pid)
    s = p["settings"]
    chapters = _chapters(job, p)
    if _skip_done(job):  # only chapters with no panels yet, or whose panel images went missing
        has_panels = {x["chapter"] for x in p["panels"]}
        broken = {x["chapter"] for x in p["panels"] if not (d / "panels" / x["file"]).exists()}
        grouped = _group_scenes(job, p, [c for c in chapters if c["id"] in has_panels and c["id"] not in broken])
        chapters = [c for c in chapters if c["id"] not in has_panels or c["id"] in broken]
        if grouped:
            job["note"] = f"Put each conversation in one scene in {grouped} chapter{'s' if grouped != 1 else ''}"
            if not chapters:
                return
        if not chapters:
            return _nothing_to_do(job, "every chapter already has panels")
    total_pages = sum(1 for x in p["pages"] if x["chapter"] in {c["id"] for c in chapters})
    pages_done = panel_count = 0

    for ci, chapter in enumerate(chapters):
        cid = chapter["id"]
        pages = [x for x in p["pages"] if x["chapter"] == cid]
        layout = s["layout"]
        if layout == "auto":
            layout = "webtoon" if panels.is_webtoon([(x["w"], x["h"]) for x in pages]) else "pages"
        found, looks, grouped = [], [], False
        around = layout == "webtoon" and bubbles.installed()  # cut around speech bubbles (the bubble finder)
        # new images get fresh file names, so the old panels stay intact until the switch-over
        run_tag = uuid.uuid4().hex[:6]

        def add(page_index, crop, joined=False):
            panel_id = f"{cid}_{len(found):05d}"
            name = f"{panel_id}_{run_tag}.jpg"
            panels.imwrite(d / "panels" / name, crop, [cv2.IMWRITE_JPEG_QUALITY, 92])
            found.append({
                "id": panel_id, "chapter": cid, "page": page_index, "file": name, "joined": joined,
                "text": "", "narration": "", "audio": None, "duration": 0.0, "enabled": True,
            })

        def report(n):
            job["progress"] = (pages_done + n) / max(1, total_pages)
            job["message"] = (f"Detecting panels: {chapter['name']} ({ci + 1}/{len(chapters)}), "
                              f"{panel_count + len(found)} panels")

        try:
            if layout == "webtoon":
                prev_group = None
                for piece in _strip_pieces(p, pages, job, report, around_bubbles=around):
                    # pieces of one detected panel start out joined into one scene
                    add(piece["page"], piece["crop"], joined=piece["group"] == prev_group)
                    found[-1]["y0"], found[-1]["y1"] = piece["y0"], piece["y1"]
                    prev_group = piece["group"]
                    looks.append(piece.get("look"))
                if found and around and s.get("group_scenes", True):  # a conversation is one scene; bare bubbles are left out
                    grouping.group(found, looks, pages[0]["w"], not _scrolls(s, pages))
                    grouped = True
            else:
                for pi, page in enumerate(pages):
                    _check(job)
                    img = panels.imread(store.page_path(p, page))
                    if img is not None:
                        for x, y, w, h in panels.detect(img, s["min_panel_frac"], s["reading_direction"] == "rtl"):
                            add(pi, img[y:y + h, x:x + w])
                            found[-1]["box"] = [int(x), int(y), int(w), int(h)]  # where it sits on its page
                    report(pi + 1)

            def apply(proj, cid=cid, found=found, around=around, grouped=grouped):
                proj["panels"] = [x for x in proj["panels"] if x["chapter"] != cid] + found
                proj["panels_rev"] = int(time.time())
                for c in proj["chapters"]:  # new pieces: Magi's speakers have to be found again
                    if c["id"] == cid:
                        c.pop("magi_done", None)
                        c["grouped"] = grouped
                        if around:  # how it was cut, for matching its pieces again (recover_strip_positions)
                            c["cut_around_bubbles"] = True
                        else:
                            c.pop("cut_around_bubbles", None)
            store.update(pid, apply)
        except BaseException:
            # cancelled or failed partway: drop the half-made images, keep the old panels as they were
            for x in found:
                (d / "panels" / x["file"]).unlink(missing_ok=True)
            raise

        # switched over: now remove the chapter's old panel images and voice audio
        new_files = {x["file"] for x in found}
        for x in p["panels"]:
            if x["chapter"] == cid:
                if x["file"] not in new_files:
                    (d / "panels" / x["file"]).unlink(missing_ok=True)
                if x.get("audio"):
                    (d / "audio" / x["audio"]).unlink(missing_ok=True)
        pages_done += len(pages)
        panel_count += len(found)
    _leave_out_credits(job, pid, [c["id"] for c in chapters])


# Automatic worker counts (measured on an RTX 5060 Ti): text reading is about 2x faster
# with 4 workers and no faster beyond; the voice gains little past 2. Each worker holds
# its own copy of the model in video memory, roughly this many MiB.
AUTO_WORKERS = {"ocr": (4, 1600), "voice": (2, 1300)}


def _workers(settings, kind: str) -> int:
    """How many items to work on at once. 0 in settings means automatic: on the GPU, as
    many as fit in the video memory that's free right now (Ollama may be holding some);
    on the CPU just one, since each model already uses every core (measured: 2 workers
    made CPU text reading about 45% slower)."""
    n = int(settings.get("parallel_workers", 0) or 0)
    if n > 0:
        return n
    if not (settings.get("use_gpu", True) and gpu.available()):
        return 1
    most, per_worker = AUTO_WORKERS[kind]
    free = gpu.free_memory_mb()
    if free is None:
        return 2
    return max(1, min(most, (free - 500) // per_worker))


def _in_parallel(job, items, fn, workers):
    """Run fn on items, up to `workers` at a time, yielding (item, result) in the original
    order (so saving, progress and Continue behave as if it ran one by one). Cancelling
    stops new work; the few items already running finish first."""
    if workers <= 1:
        for item in items:
            _check(job)
            yield item, fn(item)
        return
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=f"{job.get('step', 'work')}-worker")
    pending: deque = deque()
    source = iter(items)

    def fill():
        while len(pending) < workers * 2:  # keep a few ready so the GPU never waits
            item = next(source, _END)
            if item is _END:
                return
            pending.append((item, pool.submit(fn, item)))

    try:
        fill()
        while pending:
            _check(job)
            item, future = pending.popleft()
            result = future.result()
            fill()
            yield item, result
    finally:
        for _, future in pending:
            future.cancel()
        pool.shutdown(wait=True)


_END = object()

STRIP_GROUP = 30  # webtoon pages stitched per detection pass, to bound memory use


def _strip_pieces(p, pages, job=None, report=None, with_groups=False, middle_cuts=False, around_bubbles=False):
    """Detect a webtoon chapter's pieces. Each gets page, crop, group (unique in the
    chapter) and y0/y1: its rows in the chapter strip, with every page scaled to the
    chapter's first page width (the strip the scrolling video shows). middle_cuts: cut as
    versions before 0.1.7 did (panels.detect_strip). around_bubbles: no cuts through the speech
    bubbles the bubble finder finds (bubbles.py), and each piece's "look" (grouping.measure)."""
    width = pages[0]["w"]
    out, groups, offset, gbase = [], [], 0.0, 0
    zones = None
    if around_bubbles:
        seen = {}

        def zones(imgs):
            seen.update(pages=imgs, finds=[])  # (the pages at one width, as the pieces are cut)
            return bubbles.zones(imgs, (lambda: _check(job)) if job else None, seen["finds"])
    for g in range(0, len(pages), STRIP_GROUP):
        if job:
            _check(job)
        chunk = pages[g:g + STRIP_GROUP]
        imgs = [im for im in (panels.imread(store.page_path(p, x)) for x in chunk) if im is not None]
        if imgs:
            scale = width / imgs[0].shape[1]
            res = panels.detect_strip(imgs, with_groups=with_groups, middle_cuts=middle_cuts, zones=zones)
            pieces, found_groups = res if with_groups else (res, [])
            for page_offset, crop, gi, a, b in pieces:
                out.append({"page": g + page_offset, "crop": crop, "group": gbase + gi,
                            "y0": round(offset + a * scale), "y1": round(offset + b * scale)})
                if zones:
                    out[-1]["look"] = _look(seen["pages"], seen["finds"], a, b)
            for gi, a, b, shape in found_groups:
                groups.append({"group": gbase + gi, "y0": round(offset + a * scale),
                               "y1": round(offset + b * scale), "shape": shape})
            gbase += max([x[2] for x in pieces], default=-1) + 1
        offset += sum(x["h"] * width / x["w"] for x in chunk)
        if report:
            report(min(len(pages), g + STRIP_GROUP))
    return (out, groups) if with_groups else out


def _look(pages, finds, a, b) -> dict:
    """grouping.measure of rows a to b of these pages, all of one width, stacked."""
    rows, top = [], 0
    for im in pages:
        rows.append(im[max(0, a - top):max(0, b - top)])
        top += im.shape[0]
    return grouping.measure(np.vstack(rows), [(x0, y0 - a, x1, y1 - a, kind) for x0, y0, x1, y1, kind in finds
                                              if y0 < b and y1 > a])


def _group_scenes(job, p, chapters) -> int:
    """Make scenes (grouping.py) in webtoon chapters detected before detection did, as long as nothing is written
    for them yet. Pieces left out by hand stay left out. Returns how many chapters were grouped."""
    if not p["settings"].get("group_scenes", True) or not bubbles.installed():
        return 0
    n = 0
    for chapter in chapters:
        pieces = [x for x in p["panels"] if x["chapter"] == chapter["id"]]
        if (chapter.get("grouped") or not chapter.get("cut_around_bubbles") or not pieces
                or any((x.get("narration") or "").strip() or x.get("audio") or x.get("y1") is None for x in pieces)):
            continue
        job["message"] = f"Putting each conversation in one scene: {chapter['name']}"
        pages = [x for x in p["pages"] if x["chapter"] == chapter["id"]]
        width, looks, offset = pages[0]["w"], {}, 0.0
        for g in range(0, len(pages), STRIP_GROUP):
            chunk = pages[g:g + STRIP_GROUP]
            imgs = [im for im in (panels.imread(store.page_path(p, x)) for x in chunk) if im is not None]
            end = offset + sum(x["h"] * width / x["w"] for x in chunk)
            if len(imgs) == len(chunk):
                W = imgs[0].shape[1]
                imgs = [im if im.shape[1] == W else cv2.resize(im, (W, int(im.shape[0] * W / im.shape[1]))) for im in imgs]
                finds, scale = [], width / W
                bubbles.zones(imgs, lambda: _check(job), finds)
                for x in pieces:
                    if offset <= (x["y0"] + x["y1"]) / 2 < end:
                        looks[x["id"]] = _look(imgs, finds, max(0, round((x["y0"] - offset) / scale)),
                                               round((x["y1"] - offset) / scale))
            offset = end
        if len(looks) < len(pieces):  # a page that can't be read: left as it was detected
            continue
        grouping.group(pieces, [looks[x["id"]] for x in pieces], width, not _scrolls(p["settings"], pages))
        made = {x["id"]: (x["joined"], x["enabled"]) for x in pieces}

        def apply(proj, cid=chapter["id"], made=made):
            now = [x for x in proj["panels"] if x["chapter"] == cid]
            if {x["id"] for x in now} != set(made):  # changed meanwhile
                return
            for x in now:
                x["joined"], x["enabled"] = made[x["id"]][0], x.get("enabled", True) and made[x["id"]][1]
            next(c for c in proj["chapters"] if c["id"] == cid)["grouped"] = True
        store.update(p["id"], apply)
        n += 1
    return n


def recover_strip_positions(p, chapter) -> bool:
    """Give an already-detected webtoon chapter's panels their place in the strip.

    Detection is re-run (read-only) and matched to the stored panel images by order
    and size: first against today's fine pieces, then against whole panels as
    earlier versions cut them; and again with cuts as versions before 0.1.7 placed them. A chapter
    cut around speech bubbles is matched that way first, while the bubble finder is installed.
    Returns True when every panel got y0/y1."""
    from PIL import Image
    d = store.project_dir(p["id"])
    stored = [x for x in p["panels"] if x["chapter"] == chapter["id"]]
    pages = [x for x in p["pages"] if x["chapter"] == chapter["id"]]
    if not stored or not pages:
        return False
    sizes = []
    for x in stored:
        try:
            with Image.open(d / "panels" / x["file"]) as im:
                sizes.append((im.size[1], im.size[0]))
        except OSError:
            return False
    ways = [(False, False), (True, False)]
    if chapter.get("cut_around_bubbles") and bubbles.installed():
        ways.insert(0, (False, True))
    for middle_cuts, around in ways:
        pieces, groups = _strip_pieces(p, pages, with_groups=True, middle_cuts=middle_cuts, around_bubbles=around)
        cands = ([(x["crop"].shape[:2], x["y0"], x["y1"]) for x in pieces],
                 [(tuple(x["shape"]), x["y0"], x["y1"]) for x in groups])
        cand = next((c for c in cands if len(c) == len(stored)
                     and all(tuple(k[0]) == s for k, s in zip(c, sizes))), None)
        if cand:
            ranges = {x["id"]: (c[1], c[2]) for x, c in zip(stored, cand)}

            def apply(proj):
                for x in proj["panels"]:
                    if x["id"] in ranges:
                        x["y0"], x["y1"] = ranges[x["id"]]
            store.update(p["id"], apply)
            for x in stored:
                x["y0"], x["y1"] = ranges[x["id"]]
            return True
    return False


def run_ocr(job):
    pid = job["project"]
    p = store.load(pid)
    d = store.project_dir(pid)
    targets = _targets(job, p, credits=True)
    magi_chapters = _magi_chapters(job, p)
    if _skip_done(job):  # detecting panels again resets this
        targets = [x for x in targets if not ocr_done(x)]
        if not targets and not magi_chapters:
            return _nothing_to_do(job, "all panels already read")
    texts = {}
    missing = []  # panels whose image file is gone: left unread so they show up as not done
    s = p["settings"]
    use_gpu = s.get("use_gpu", True)

    english = ocr.use_english(s)  # the English model, when downloaded and switched on
    lang = ocr.language(s)  # a raw comic: each bubble kept with its box and original text, for Translate
    if lang != "en" and targets:
        _reader_ready(job, lang)
    kind, joiner, rtl = ocr.model_for(s), "" if lang in ("zh", "ja") else " ", s.get("reading_direction") == "rtl"

    def read(panel):
        img = panels.imread(d / "panels" / panel["file"])
        if img is None:
            return None
        if lang == "en":
            return ocr.read_text(img, use_gpu=use_gpu, english=english)
        return ocr.put_right(ocr.read_bubbles(img, kind, joiner, rtl, use_gpu=use_gpu), lang)

    for i, (panel, text) in enumerate(_in_parallel(job, targets, read, _workers(s, "ocr"))):
        if text is None:
            missing.append(panel)
        else:
            texts[panel["id"]] = text
        job["progress"] = (i + 1) / max(1, len(targets))
        job["message"] = f"Reading text: panel {i + 1}/{len(targets)}"
        if (i + 1) % 20 == 0 or i + 1 == len(targets):
            if lang == "en":
                _merge(pid, "text", dict(texts), mark="ocr_done")
            else:
                _merge_bubbles(pid, dict(texts))
            texts.clear()
    if missing:
        names = {c["id"]: c["name"] for c in p["chapters"]}
        where = ", ".join(dict.fromkeys(names.get(x["chapter"], "?") for x in missing))
        raise RuntimeError(f"{len(missing)} panel images are missing ({where}). "
                           "Tick those chapters and run Detect panels again, then Read text.")
    if magi_chapters:
        _run_magi(job, pid, magi_chapters)
    _leave_out_credits(job, pid, list({x["chapter"] for x in targets}))  # the text can find more of them


def _reader_ready(job, lang):
    """A raw comic's reader, there before reading: the CJK one (downloaded when it isn't yet), or a plugin's."""
    if lang in ocr.READERS:
        ready = ocr.READERS[lang].get("ready")
        if ready:
            ready(job)
        return
    _cjk_reader(job)


def _cjk_reader(job):
    """The Korean, Chinese and Japanese text reader (ocr.CJK), downloaded first when it isn't yet."""
    if ocr.CJK.installed():
        return
    try:
        ocr.CJK.start()
    except ValueError:
        pass  # (already downloading)
    while True:
        st = ocr.CJK.status()
        if st["installed"]:
            return
        if st["state"] == "error":
            raise RuntimeError(f"The text reader for Korean, Chinese and Japanese didn't download: {st['error']}")
        if st["state"] != "installing":
            raise RuntimeError("The text reader for Korean, Chinese and Japanese wasn't downloaded")
        if job["cancel"]:
            ocr.CJK.cancel()
            raise Cancelled()
        job["message"] = f"Downloading the text reader for Korean, Chinese and Japanese: {st['message']}"
        job["progress"] = st["progress"]
        time.sleep(0.5)


def _merge_bubbles(pid, found: dict):
    """A raw comic's text as read: each panel's bubbles, their original text together as source_text. A panel
    whose bubbles read as before keeps their translation; otherwise its English text waits for Translate."""
    def apply(proj):
        for panel in proj["panels"]:
            if panel["id"] not in found:
                continue
            old = panel.get("bubbles") or []
            new = found[panel["id"]]
            same = [b.get("text") for b in old] == [b["text"] for b in new]
            for b, before in zip(new, old if same else []):
                b.update({k: before[k] for k in ("kind", "english") if k in before})
            panel["bubbles"] = new
            panel["source_text"] = "\n".join(b["text"] for b in new)
            panel["ocr_done"] = True
            if not same:
                panel["text"] = ""
                panel.pop("translated", None)
    store.update(pid, apply)


def run_translate(job):
    """A raw comic (the project's language isn't English): the script writer translates each chapter's text
    boxes (translate.py). Each panel's text becomes the English, for the script and the rest."""
    pid = job["project"]
    p = store.load(pid)
    s = p["settings"]
    lang = ocr.language(s)
    if lang == "en":
        return _nothing_to_do(job, "the comic is in English")
    targets = [x for x in _targets(job, p) if x.get("bubbles")]
    if _skip_done(job):
        targets = [x for x in targets if not translate_done(x)]
    if not targets:
        return _nothing_to_do(job, "the text read is all translated")
    chapters = [c for c in _chapters(job, p) if any(x["chapter"] == c["id"] for x in targets)]
    label = naming.writer_label(s)
    ask = _agent_ask(job, p, "translate")
    missed, ok = 0, False
    try:
        for ci, c in enumerate(chapters):
            _check(job)
            job["progress"] = ci / len(chapters)
            job["message"] = (f"Translating from {ocr.LANGUAGES[lang]} with {label}: {c['name']} "
                              f"({ci + 1}/{len(chapters)})")
            found, n = translate.chapter(store.load(pid), c, [x for x in targets if x["chapter"] == c["id"]],
                                         ask=ask)
            missed += n
            _save_translation(pid, found)
        ok = True
    finally:
        if ask:
            ask.close(ok=ok)
    if missed:
        _add_note(job, f"{missed} text box{'es' if missed != 1 else ''} got no translation, even when asked again "
                       "(the scene list at Script and voice shows them)")


def _save_translation(pid, found: dict):
    def apply(proj):
        for x in proj["panels"]:
            boxes = found.get(x["id"])
            if boxes is None or len(boxes) != len(x.get("bubbles") or []):
                continue
            for b, t in zip(x["bubbles"], boxes):
                b.update(kind=t["kind"], english=t["english"])
            x["text"] = translate.writer_text(x["bubbles"])
            x["translated"] = translate.key(x)
    store.update(pid, apply)


# ---- the scan group's pages at the start and end of chapters (see credits.py) ----------

def _leave_out_credits(job, pid, chapter_ids, always=False) -> str:
    """Leave out the credits, notices and ads at either end of these chapters (the Chapters stage's panel: on by
    default, or always for Find them now). Returns a note on what was left out."""
    p = store.load(pid)
    if not chapter_ids or not (always or p["settings"].get("leave_out_credits", True)):
        return ""
    job["message"] = "Finding the scan group's pages at the start and end of chapters"
    followed = set()
    found = credits.find(p, store.project_dir(pid), chapter_ids, cancelled=lambda: job["cancel"], followed=followed)
    result = {}
    store.update(pid, lambda q: result.update(n=credits.apply(q, found, followed)))
    hit = sum(1 for ids in found.values() if ids)
    note = (f"Left out {result['n']} pieces at the start or end of {hit} chapter{'s' if hit != 1 else ''} "
            "(the scan group's credits, notices and ads)" if result["n"] else "")
    # (it counts what's left out now: a second look in the same job, after Read text, replaces the first's note)
    old = job.pop("credits_note", None)
    if note or old:
        job["note"] = ". ".join([x for x in (job.get("note") or "").split(". ") if x and x != old] + [note] * bool(note))
    if note:
        job["credits_note"] = note
    return note


def _credits_hold(job):
    """Before the script: while pieces left out as the scan group's pages in the chapters it's about to write
    haven't been checked, wait for the check (Check them: a choice per kind, credits.kinds), or for Resume,
    which leaves them out as found and doesn't ask about them again. Not when the project trusts what's
    found, or for selected scenes."""
    pid = job["project"]
    p = store.load(pid)
    s = p["settings"]
    if job["only"] or not s.get("leave_out_credits", True) or s.get("credits_review", "review") == "trust":
        return
    chapters = {g[0]["chapter"] for g in _scene_targets(job, p)}
    d = store.project_dir(pid)
    todo = [x for x in p["panels"] if x["chapter"] in chapters and credits.unchecked(x)]
    blank = {x["id"] for x in todo if credits.blank(d, x)}
    if blank:  # (they go with the pages around them)
        store.update(pid, lambda q: [x.update(credits_seen=True) for x in q["panels"] if x["id"] in blank])
    if len(todo) == len(blank):
        return
    kinds = [k for k in credits.kinds(store.load(pid), d, list(chapters)) if k["open"]]
    waiting = lambda: [x["id"] for x in store.load(pid)["panels"]  # noqa: E731
                       if x["chapter"] in chapters and credits.unchecked(x)]
    job["waiting_for"] = "credits"
    try:
        pause_for(job, f"Paused before the script: {len(kinds)} kind{'s' if len(kinds) != 1 else ''} of the scan "
                       "group's pages to check. Keep or leave out each one (Check them) and the script is written, "
                       "or Resume to leave them out as found.",
                  until=lambda: not waiting())
    finally:
        job.pop("waiting_for", None)
        left = set(waiting())
        if left:  # (resumed: not asked about again)
            store.update(pid, lambda q: [x.update(credits_seen=True) for x in q["panels"] if x["id"] in left])


def run_credits(job):
    """Find them now (the Chapters stage's panel): the credits, notices and ads in the job's chapters."""
    pid = job["project"]
    p = store.load(pid)
    chapters = [c["id"] for c in _chapters(job, p) if any(x["chapter"] == c["id"] for x in p["panels"])]
    if not chapters:
        return _nothing_to_do(job, "detect panels first")
    note = _leave_out_credits(job, pid, chapters, always=True)
    job["note"] = note or "No credits or notices found at the start or end of these chapters"


def run_boxes(job):
    """Find boxes now (the Script and voice stage's panel → YouTube-safe): the box finder looks at the pieces used in the job's chapters
    that it hasn't looked at yet, or at all of them again (Find again: its earlier boxes are replaced, yours
    and the writer's stay). See cover.py."""
    pid = job["project"]
    p = store.load(pid)
    if not cover.installed():
        raise RuntimeError("Download the box finder first: Settings → Video → Black boxes")
    looked, boxed = _find_boxes(job, p, _chapters(job, p), redo=job["mode"] == "redo")
    if not looked:
        return _nothing_to_do(job, "the box finder has looked at every piece used in these chapters")
    job["note"] = f"Looked at {looked} piece{'s' if looked != 1 else ''}; {boxed} need{'s' if boxed == 1 else ''} covering"


def _find_boxes(job, p, chapters, redo=False, doing="Finding what to cover") -> tuple[int, int]:
    """Run the box finder on the pieces used in chapters (the ones it hasn't looked at, or all with redo),
    saving chapter by chapter (a Cancel keeps what's done). A webtoon chapter's pieces are searched for along
    its strip (cover.find_strip), and keep where they sit in it; others one by one.
    Returns (pieces looked at, pieces given boxes)."""
    d = store.project_dir(p["id"])
    todo = {}
    for x in p["panels"]:
        if x.get("enabled", True) and (redo or x.get("cover_checked") != cover.VERSION):
            todo.setdefault(x["chapter"], []).append(x)
    work = [(c, todo[c["id"]]) for c in chapters if c["id"] in todo]
    total, done, boxed = sum(len(xs) for _, xs in work), 0, 0
    for c, pieces in work:
        _check(job)
        mine = [x for x in p["panels"] if x["chapter"] == c["id"]]
        pages = [x for x in p["pages"] if x["chapter"] == c["id"]]

        def report(k, n, c=c, before=done, count=len(pieces)):
            job["progress"] = (before + count * k / max(1, n)) / max(1, total)
            job["message"] = f"{doing}: {c['name']} ({min(before + round(count * k / max(1, n)), total)}/{total} pieces)"
            _check(job)
        at = {}
        if pages and all("y0" in x for x in mine):
            found, at = cover.find_strip(p, pages, pieces, STRIP_GROUP, progress=report)
        else:
            found = {}
            for k, x in enumerate(pieces, 1):
                img = panels.imread(d / "panels" / x["file"])
                found[x["id"]] = cover.find(img) if img is not None else []
                report(k, len(pieces))

        def apply(proj, found=found, at=at):
            for x in proj["panels"]:
                if x["id"] in found:
                    cover.set_boxes(x, "auto", found[x["id"]])
                if x["id"] in at:
                    x["at"] = at[x["id"]]
        store.update(p["id"], apply)
        done += len(pieces)
        boxed += sum(1 for v in found.values() if v)
    return total, boxed


# ---- Magi (optional add-on): who says each line --------------------------------------

def _magi_chapters(job, p) -> list[dict]:
    """Chapters for Magi in this Read text job: none unless it's installed and switched on."""
    if job["only"] or not p["settings"].get("use_magi") or not magi.installed():
        return []
    chapters = [c for c in _chapters(job, p) if any(x["chapter"] == c["id"] for x in p["panels"])]
    return [c for c in chapters if not c.get("magi_done")] if _skip_done(job) else chapters


def _magi_bank(p) -> dict:
    """The character pictures Magi matches the people it finds against, each with its name."""
    d = store.project_dir(p["id"]) / "characters"
    bank = {"images": [], "names": []}
    for c in p["characters"]:
        for n in [n for x in [c, *(c.get("looks") or [])] for n in x.get("pictures") or []]:
            if c.get("name", "").strip() and (d / n).is_file():  # other looks count as the character
                bank["images"].append(str(d / n))
                bank["names"].append(c["name"].strip())
    return bank


def _run_magi(job, pid, chapters):
    """Ask Magi who says each line; its guesses go on the pieces as "speakers" for the script writers."""
    bank = _magi_bank(store.load(pid))
    if not bank["images"]:
        job["note"] = ("Magi was skipped: add pictures to your characters (the Characters stage) "
                       "so it can tell who is who.")
        return
    tmp = store.project_dir(pid) / "magi_tmp"
    job.update(progress=0.0, message="Finding speakers: starting Magi")
    session = magi.Session(lambda: _check(job))
    try:
        for ci, chapter in enumerate(chapters):
            _check(job)
            p = store.load(pid)
            pieces = [x for x in p["panels"] if x["chapter"] == chapter["id"]]
            pages = [x for x in p["pages"] if x["chapter"] == chapter["id"]]
            job["progress"] = ci / len(chapters)
            job["message"] = f"Finding speakers with Magi: {chapter['name']} ({ci + 1}/{len(chapters)})"
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir()
            webtoon = _is_webtoon(p["settings"], pages) and all("y0" in x for x in pieces)
            if webtoon:  # Magi expects pages: cut the strip into page-sized chunks between panels
                strip = magi.Strip(p, pages)
                spans = magi.strip_chunks(strip, sorted(pieces, key=lambda x: x["y0"]))
                files = []
                for k, (_, _, y0, y1) in enumerate(spans):
                    files.append(str(tmp / f"{k:04d}.png"))
                    panels.imwrite(files[-1], strip.rows(y0, y1))
            else:
                files = [str(store.page_path(p, pg)) for pg in pages]
            lines = []
            for k, found in enumerate(session.chapter(files, bank)):
                for ln in found:
                    x0, y0, x1, y1 = ln["box"]
                    if webtoon:
                        core0, core1, top, _ = spans[k]
                        y = top + (y0 + y1) / 2
                        if core0 <= y < core1:  # outside the core it's the neighbouring chunk's line
                            lines.append({**ln, "y": y})
                    else:
                        lines.append({**ln, "page": k, "center": ((x0 + x1) / 2, (y0 + y1) / 2)})
            placed = magi.place_lines(pieces, lines)

            def apply(proj, cid=chapter["id"], placed=placed):
                for x in proj["panels"]:
                    if x["chapter"] == cid:
                        x["speakers"] = placed.get(x["id"], [])
                for c in proj["chapters"]:
                    if c["id"] == cid:
                        c["magi_done"] = True
            store.update(pid, apply)
    finally:
        session.close()
        shutil.rmtree(tmp, ignore_errors=True)


def _scene_targets(job, project) -> list[list[dict]]:
    """Scenes to narrate: those in the job's chapters, or the ones holding selected panels."""
    only = set(job["only"] or [])
    chapters = {c["id"] for c in _chapters(job, project)}
    out = [g for g in scenes.groups(project["panels"])
           if g[0]["chapter"] in chapters and (not only or any(x["id"] in only for x in g))]
    if _skip_done(job):
        rewrite = _rewrite(job)
        out = [g for g in out if not script_done(g[0]) or g[0]["chapter"] in rewrite]
    return out


def _scene_image(d, group):
    return scenes.stack([panels.imread(d / "panels" / x["file"]) for x in group])


def _scene_text(group, beside=None) -> str:
    """beside: scenes.left_out_text, what the scene's left-out pieces say."""
    text = "\n".join(t for x in group for t in [x.get("text"), *(beside or {}).get(x["id"], [])] if t)
    guesses = "; ".join(g for g in (magi.describe(x.get("speakers")) for x in group) if g)
    return text + (f"\n(Automatic speaker guesses, often wrong; trust the image: {guesses})" if guesses else "")


def run_script(job):
    if not job["only"]:
        p = store.load(job["project"])
        _group_scenes(job, p, _chapters(job, p))
    _credits_hold(job)
    p = store.load(job["project"])
    _Ahead.begin(job, p)  # (Make the recap: chapters voiced and rendered as the online writer finishes them)
    from . import claude_code
    if claude_code.agent_writer(p["settings"]) or job.get("options", {}).get("agents"):
        return claude_code.write_script(job, p)  # agents on the user's plan: Claude Code's, Antigravity's or Grok's
    if p["settings"].get("llm_provider") == "claude":
        return _script_claude(job, p)
    if p["settings"].get("llm_provider") in cloud.PROVIDERS:
        return _script_cloud(job, p, p["settings"]["llm_provider"])
    targets = _scene_targets(job, p)
    if not targets:
        return _nothing_to_do(job, "all scenes already have narration")
    _script_ollama(job, p, targets)


def _script_ollama(job, p, targets, label=None):
    """Narrate scenes with the local Ollama model, a few at a time."""
    pid, s = p["id"], p["settings"]
    d = store.project_dir(pid)
    url, model = s["ollama_url"], s["ollama_model"]
    if not model:
        models = script.list_models(url)
        if not models:
            raise RuntimeError("No Ollama models installed. Run e.g. 'ollama pull gemma3' first.")
        model = models[0]["name"]
    caps = script.capabilities(url, model)
    use_vision = bool(s["use_vision"]) and "vision" in caps
    think = "thinking" in caps
    system = script.system_prompt(s, p["characters"],
                                   series=p.get("name"), synopsis=(p.get("source") or {}).get("summary"))
    markers = script.chapter_markers(p)
    # context: narration written before the first scene (panels are kept in story order)
    order = {x["id"]: i for i, x in enumerate(p["panels"])}
    first = order[targets[0][0]["id"]] if targets else 0
    history = [x["narration"] for x in p["panels"][:first] if x["narration"]][-6:]
    size = max(1, int(s["panels_per_batch"]))
    beside = scenes.left_out_text(p["panels"])
    done = 0
    for b in range(0, len(targets), size):
        _check(job)
        chunk = targets[b:b + size]
        batch = []
        for n, group in enumerate(chunk, start=1):
            img = _scene_image(d, group) if use_vision else None
            batch.append((n, img, _scene_text(group, beside), markers.get(group[0]["id"], "")))
        result = script.narrate_batch(
            url, model, system, batch, "\n".join(history), use_vision, think, float(s["temperature"])
        )
        lines = {group[0]["id"]: result.get(n, "") for n, group in enumerate(chunk, start=1)}
        _merge(pid, "narration", lines, clear_audio=True, mark="script_done")
        history.extend(t for t in lines.values() if t)
        history = history[-6:]
        done += len(chunk)
        job["progress"] = done / max(1, len(targets))
        job["message"] = f"Writing script with {label or model}: scene {done}/{len(targets)}"


# ---- Claude: a whole chapter per request ----------------------------------------

def _story_context(p, chapter) -> str:
    """Summary of the story before this chapter, plus its most recent narration lines.
    The series premise (from its source page) is always included as background so the writer
    knows why this story exists and what drives it — not just the last few lines."""
    ids = [c["id"] for c in p["chapters"]]
    idx = ids.index(chapter["id"])
    summary = next((c.get("summary") for c in reversed(p["chapters"][:idx]) if c.get("summary")), "")
    before = set(ids[:idx])
    recent = [x["narration"] for x in p["panels"] if x["chapter"] in before and x.get("narration")][-4:]
    parts = []
    premise = (p.get("source") or {}).get("summary")
    if premise:
        label = ("The series, what it's about (use it to frame this opening chapter)"
                 if idx == 0 else "The series (background — keep this in mind through the whole chapter)")
        parts.append(f"{label}: {premise}")
    if summary:
        parts.append(f"Story so far (background notes): {summary}")
    if recent:
        parts.append("Most recent narration:\n" + "\n".join(recent))
    return "\n\n".join(parts)


def _script_claude(job, p):
    import anthropic  # (here, not at the top: the SDK takes seconds to load, and the app starts without it)
    pid, s = p["id"], p["settings"]
    model = s.get("claude_model") or "claude-haiku-5-5"
    label = dict(claude.MODELS).get(model, model)
    instructions = script.system_prompt(s, p["characters"], output=claude.OUTPUT_SCENES,
                                        series=p.get("name"), synopsis=(p.get("source") or {}).get("summary"))
    only = set(job["only"] or [])
    api = _claude_api(job)
    chapters = _chapters(job, p)
    worked = False
    for ci, chapter in enumerate(chapters):
        tries = 0
        while True:  # one pass per attempt at this chapter; a wait or pause sends it round again
            _check(job)
            p = store.load(pid)  # earlier chapters' summaries and narration feed this one
            groups = [g for g in scenes.groups(p["panels"]) if g[0]["chapter"] == chapter["id"]]
            if only:
                write = [g for g in groups if any(x["id"] in only for x in g)]
            elif job["mode"] == "redo" or chapter["id"] in _rewrite(job):
                write = groups
            else:
                write = [g for g in groups if not script_done(g[0])]
            if not write:
                break
            worked = True
            # a fresh chapter (or a redo) lets Claude regroup; otherwise keep the grouping and fill gaps
            regroup = not only and len(write) == len(groups)
            job["progress"] = ci / len(chapters)
            job["message"] = f"Writing script with {label}: {chapter['name']} ({ci + 1}/{len(chapters)})"
            def ask(effort=None):
                return lambda where, flat, context, fixed, scroll: claude.narrate(
                    model, instructions, where, flat, context, fixed=fixed, api=api, scroll=scroll, effort=effort,
                    cover=bool(s.get("youtube_safe")))
            try:
                try:
                    _api_chapter(job, p, chapter, groups, None if regroup else write, label, ask())
                except (claude.CutOff, anthropic.APITimeoutError):
                    # Claude ran too long (usually thinking about a big chapter): once more, thinking less
                    job["message"] = f"Writing script with {label}: {chapter['name']} (retrying, thinking less)"
                    _api_chapter(job, p, chapter, groups, None if regroup else write, label, ask("low"))
            except (claude.CutOff, anthropic.APITimeoutError) as e:
                _claude_fallback(job, p, chapter, write, f"Claude ran too long twice: {e}")
            except anthropic.APIError as e:
                problem = _claude_problem(e)
                if problem == "busy" and tries < len(RETRY_WAITS):
                    _wait(job, RETRY_WAITS[tries],
                          f"Claude is busy ({type(e).__name__}); trying {chapter['name']} again in {{seconds}} s")
                    tries += 1
                    continue
                if problem:
                    pause_for(job, PAUSE_REASONS[problem].format(chapter=chapter["name"], error=type(e).__name__))
                    tries = 0
                    api = _claude_api(job)  # the key may have been changed while paused
                    continue
                if not isinstance(e, anthropic.BadRequestError):
                    raise
                _claude_fallback(job, p, chapter, write, f"Claude rejected the request: {e.message}")
            except (claude.Declined, ValueError, KeyError) as e:
                _claude_fallback(job, p, chapter, write, f"{type(e).__name__}: {e}")
            break
    if not worked:
        _nothing_to_do(job, "all scenes already have narration")
    elif note := wording_note(pid, [c["id"] for c in chapters]):
        job["note"] = ". ".join(x for x in (job.get("note"), note) if x)


RETRY_WAITS = (30, 120, 300)  # seconds to wait before trying again while Claude is busy or unreachable
PAUSE_REASONS = {
    "credit": ("Paused: your Anthropic account is out of credit. Add credit at console.anthropic.com "
               "(Settings → Billing), then press Resume to carry on from {chapter}."),
    "key": ("Paused: Claude didn't accept the API key, or none is saved. Fix it in Settings → Script "
            "writer, then press Resume to carry on from {chapter}."),
    "busy": "Paused: Claude is still unavailable after several tries ({error}). Press Resume to try {chapter} again.",
}
CLOUD_PAUSE = {  # the same for every service in cloud.py
    "credit": ("Paused: your {service} account is out of credit. Add credit at {billing}, then press Resume to "
               "carry on from {chapter}."),
    "key": ("Paused: {service} didn't accept the API key, or none is saved. Fix it in Settings → Script writer, "
            "then press Resume to carry on from {chapter}."),
    "busy": ("Paused: {service} is still unavailable after several tries ({error}). Press Resume to try {chapter} "
             "again, or choose another model in Settings → Script writer first."),
    "model": "Paused: choose which {service} model to use in Settings → Script writer, then press Resume.",
    "quota": ("Paused: {service} has no allowance left for {model} on this key ({error}). Check your plan, billing "
              "or limits at {billing}, or choose another model in Settings → Script writer, then press Resume."),
    "unavailable": ("Paused: {service} can't use the model {model} with this key ({error}). Choose another model in "
                    "Settings → Script writer, then press Resume."),
}


def _claude_problem(e: Exception) -> str | None:
    """'credit', 'key' or 'busy' for API errors that adding credit, fixing the key or waiting can fix."""
    if "anthropic" not in sys.modules:  # (not loaded: not one of its errors)
        return None
    import anthropic
    if isinstance(e, anthropic.APIStatusError) and "credit" in str(e).lower():
        return "credit"
    if isinstance(e, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return "key"
    if isinstance(e, (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError,
                      anthropic.OverloadedError, anthropic.ServiceUnavailableError,
                      anthropic.DeadlineExceededError)):
        return "busy"
    return None


def _claude_api(job):
    """A client with the saved key; with no key at all, pause until one is added."""
    while not any(claude.key_status().values()):  # saved in Settings, or ANTHROPIC_API_KEY
        pause_for(job, PAUSE_REASONS["key"].format(chapter="where it stopped"))
    return claude.client()


def _claude_fallback(job, p, chapter, write, reason, who="Claude"):
    """The online writer couldn't narrate this chapter: write it with the local model instead."""
    traceback.print_exc()
    p = store.load(p["id"])
    ids = {g[0]["id"] for g in write}
    targets = [g for g in scenes.groups(p["panels"]) if g[0]["id"] in ids]
    _script_ollama(job, p, targets, label=f"the local model ({chapter['name']}: {who} unavailable)")
    _set_chapter(p["id"], chapter["id"], narrator=f"local model (fallback): {reason[:200]}")
    _written(job, chapter["id"])


def _script_cloud(job, p, provider):
    """Narrate whole chapters with OpenRouter, Google Gemini, DeepSeek, Groq or Mistral (see cloud.py), like Claude:
    busy services are waited for; when a provider has busy_fallbacks (see cloud.PROVIDERS) the next
    fallback model is tried before waiting; key or credit problems pause the job straight away;
    a chapter the service can't do is written by the local model."""
    info = cloud.PROVIDERS[provider]
    service, pid = info["name"], p["id"]
    only = set(job["only"] or [])
    chapters = _chapters(job, p)
    worked = False
    for ci, chapter in enumerate(chapters):
        tries = 0
        fallback_i = 0  # index into info["busy_fallbacks"] for the current busy streak
        while True:  # one pass per attempt at this chapter; a wait or pause sends it round again
            _check(job)
            p = store.load(pid)  # earlier chapters' summaries feed this one; settings may change while paused
            s = p["settings"]
            model = s.get(f"{provider}_model") or info["default_model"]
            if not model:
                pause_for(job, CLOUD_PAUSE["model"].format(service=service))
                continue
            if not cloud.has_key(provider):
                pause_for(job, CLOUD_PAUSE["key"].format(service=service, chapter=chapter["name"]))
                continue
            groups = [g for g in scenes.groups(p["panels"]) if g[0]["chapter"] == chapter["id"]]
            if only:
                write = [g for g in groups if any(x["id"] in only for x in g)]
            elif job["mode"] == "redo" or chapter["id"] in _rewrite(job):
                write = groups
            else:
                write = [g for g in groups if not script_done(g[0])]
            if not write:
                break
            worked = True
            regroup = not only and len(write) == len(groups)
            # when a fallback is active (busy streak), use it instead of the user's chosen model
            # (cloud_model_only: never switch — the busy model waits instead)
            fallbacks = [] if s.get("cloud_model_only", True) else (info.get("busy_fallbacks") or [])
            active_model = fallbacks[fallback_i - 1] if fallback_i > 0 and fallback_i <= len(fallbacks) else model
            label = f"{service} ({active_model})"
            instructions = script.system_prompt(s, p["characters"], output=claude.OUTPUT_SCENES,
                                                series=p.get("name"), synopsis=(p.get("source") or {}).get("summary"))
            job["progress"] = ci / len(chapters)
            job["message"] = f"Writing script with {label}: {chapter['name']} ({ci + 1}/{len(chapters)})"
            try:
                _api_chapter(job, p, chapter, groups, None if regroup else write, label,
                             lambda where, flat, context, fixed, scroll, m=active_model: cloud.narrate(
                                 provider, m, instructions, where, flat, context, fixed, scroll,
                                 cover=bool(s.get("youtube_safe"))),
                             budget=info.get("part_tokens", claude.PART_TOKENS), max_images=info.get("max_images"))
                fallback_i = 0  # success: reset fallback so next chapter starts with the preferred model
            except cloud.Problem as e:
                if e.kind == "busy":
                    # try the next fallback model before waiting; if all fallbacks exhausted, wait and reset
                    if fallback_i < len(fallbacks):
                        next_m = fallbacks[fallback_i]
                        job["message"] = (f"{service} ({active_model}) is busy; trying fallback "
                                          f"{next_m} for {chapter['name']}")
                        fallback_i += 1
                        tries = 0
                        continue
                    # all fallbacks exhausted: wait a bit and restart from the preferred model
                    wait = e.wait or RETRY_WAITS[min(tries, len(RETRY_WAITS) - 1)]
                    _wait(job, min(wait, 600), f"{service} is busy or rate-limited; trying {chapter['name']} "
                                               f"again in {{seconds}} s")
                    tries += 1
                    fallback_i = 0
                    continue
                if e.kind == "quota_day":  # every key spent its daily allowance: wait for the reset
                    # (midnight US/Pacific on Gemini) instead of pausing — it comes back on its own
                    _wait(job, e.wait or 3600, f"{service}'s daily limit is reached on every key; it resets "
                                               f"in {{seconds}} s — trying {chapter['name']} again then")
                    tries = 0
                    fallback_i = 0
                    continue
                if e.kind in ("credit", "key", "quota", "model"):
                    reason = CLOUD_PAUSE["unavailable" if e.kind == "model" else e.kind]
                    pause_for(job, reason.format(service=service, billing=info["billing"], chapter=chapter["name"],
                                                 model=active_model, error=str(e)[:120]))
                    tries = 0
                    fallback_i = 0
                    continue
                _claude_fallback(job, p, chapter, write, f"{service}: {e}", who=service)
            except (claude.CutOff, claude.Declined, ValueError, KeyError) as e:
                _claude_fallback(job, p, chapter, write, f"{type(e).__name__}: {e}", who=service)
            break
    if not worked:
        _nothing_to_do(job, "all scenes already have narration")
    elif note := wording_note(pid, [c["id"] for c in chapters]):
        job["note"] = ". ".join(x for x in (job.get("note"), note) if x)


def _set_chapter(pid, cid, **fields):
    def apply(proj):
        for c in proj["chapters"]:
            if c["id"] == cid:
                c.update(fields)
    store.update(pid, apply)


def _api_chapter(job, p, chapter, groups, write, label, narrate, budget=claude.PART_TOKENS, max_images=None):
    """Send a chapter (split into parts if it is very long) to an online writer (Claude or another
    service) and apply the scenes it returns.

    write is None to let the writer regroup all pieces, or the scenes whose narration is missing.
    narrate(where, pieces, context, fixed, scroll) -> (scenes, summary), as claude.narrate; for a YouTube-safe
    project (scenes, summary, black boxes), and the boxes replace the writer's earlier ones on those pieces.
    budget: input tokens per request; max_images: pictures per request, for services that limit them.
    """
    pid = p["id"]
    d = store.project_dir(pid)
    write_heads = {g[0]["id"] for g in write} if write is not None else None
    pages = [x for x in p["pages"] if x["chapter"] == chapter["id"]]
    scroll = _scrolls(p["settings"], pages)
    beside = scenes.left_out_text(p["panels"])
    items = []  # one entry per scene: its pieces with images and text
    for g in groups:
        pieces = []
        for x in g:
            img = panels.imread(d / "panels" / x["file"])
            if img is None:
                raise ValueError(f"panel image missing: {x['file']}")
            guesses = magi.describe(x.get("speakers"))  # Magi's, when it has run on this chapter
            pieces.append({"id": x["id"], "img": img, "text": x.get("text", ""), "speakers": guesses,
                           "beside": beside.get(x["id"], []),
                           "starts": x is g[0] if chapter.get("grouped") else None,
                           "translated": bool(x.get("bubbles")),
                           "tokens": claude.piece_tokens(img, "".join([x.get("text", ""), guesses, *beside.get(x["id"], [])])),
                           "images": claude.piece_images(img)})
        items.append(pieces)
    if write is None:  # the writer regroups the pieces anyway, so a scene too big for one request is cut
        units = []
        for sc in items:
            chunk, t, n = [], 0, 0
            for x in sc:
                if chunk and (t + x["tokens"] > budget or (max_images and n + x["images"] > max_images)):
                    units.append(chunk)
                    chunk, t, n = [], 0, 0
                chunk.append(x)
                t += x["tokens"]
                n += x["images"]
            units.append(chunk)
        items = units
    # parts never split a scene: pack whole scenes up to the token budget (and the picture limit)
    parts, cur, used, pics = [], [], 0, 0
    for scene_pieces in items:
        t = sum(x["tokens"] for x in scene_pieces)
        n = sum(x["images"] for x in scene_pieces)
        if cur and (used + t > budget or (max_images and pics + n > max_images)):
            parts.append(cur)
            cur, used, pics = [], 0, 0
        cur.append(scene_pieces)
        used += t
        pics += n
    if cur:
        parts.append(cur)

    context = _story_context(p, chapter)
    summary = ""
    for k, part in enumerate(parts, 1):
        _check(job)
        flat = [x for sc in part for x in sc]
        fixed = None
        if write_heads is not None:
            fixed, n = [], 1
            heads = {x["id"]: x for x in p["panels"]}
            for sc in part:
                head = heads[sc[0]["id"]]
                fixed.append({"first": n, "last": n + len(sc) - 1, "narration": head.get("narration", ""),
                              "write": sc[0]["id"] in write_heads})
                n += len(sc)
        name = chapter["name"] + (f" (part {k} of {len(parts)})" if len(parts) > 1 else "")
        if len(parts) > 1:
            job["message"] = f"Writing script with {label}: {name}"
        series = p["name"].strip()  # the title is a strong hint about the story; "Untitled" is none
        where = f"{name} of {json.dumps(series)}" if series and series != "Untitled" else name
        result, summary, *marked = narrate(where, flat, context, fixed, scroll)
        ids = [x["id"] for x in flat]
        shown = {}  # the part to show of each piece: the writer's, checked against the picture (framing.py)
        if marked and not scroll:
            for n_, x in enumerate(flat, 1):
                shown[x["id"]] = framing.choose(x["img"], [box for k_, box in marked[-1] if k_ == n_])

        def apply(proj, result=result, ids=ids, fixed=fixed, marked=marked, shown=shown):
            by_id = {x["id"]: x for x in proj["panels"]}
            covers = marked[0] if len(marked) > 1 else None
            if covers is not None:
                for k, pid_ in enumerate(ids, 1):
                    cover.set_boxes(by_id[pid_], "claude", [box for n, box in covers if n == k])
            for first, last, narration in result:
                members = ids[first - 1:last]
                if fixed is not None and not next(sc for sc in fixed if sc["first"] == first)["write"]:
                    continue
                scenes.set_joined(proj["panels"], members)
                for j, pid_ in enumerate(members):
                    x = by_id[pid_]
                    x["narration"] = script.colloquial(narration, proj["settings"]) if j == 0 else ""
                    x["script_done"] = True
                    x["audio"], x["duration"] = None, 0.0
            if shown:  # where you haven't picked one; its own from an earlier writing is replaced
                st = proj["settings"]
                picks, expand = st.setdefault("tall_picks", {}), st.get("expand_picks") or {}
                ai = st.setdefault("ai_picks", [])
                for pid_, part in shown.items():
                    file = by_id[pid_].get("file")
                    if not file or file in expand or (file in picks and file not in ai):
                        continue
                    if file in ai:
                        ai.remove(file)
                    picks.pop(file, None)
                    if part:
                        picks[file] = part
                        ai.append(file)
        store.update(pid, apply)
        recent = [n for _, _, n in result if n][-4:]
        context = (f"Story so far (background notes): {summary}\n\n" if summary else "") + (
            "Most recent narration:\n" + "\n".join(recent) if recent else "")
    _set_chapter(pid, chapter["id"], summary=summary, narrator=label)
    _check_wording(pid, chapter["id"])
    _written(job, chapter["id"])


def _check_wording(pid, cid):
    """After a YouTube-safe chapter is written: keep what wording.find flags in it on the chapter (Check wording in
    the chapter list), leaving out lines the user chose to keep."""
    def apply(proj):
        c = next(c for c in proj["chapters"] if c["id"] == cid)
        lines = [g[0].get("narration") or "" for g in scenes.groups(proj["panels"]) if g[0]["chapter"] == cid]
        kept = set(c.get("wording_kept") or [])
        found = [{k: f[k] for k in ("why", "word", "line")} for f in wording.find(lines) if f["line"] not in kept]
        if found and proj["settings"].get("youtube_safe"):
            c["wording"] = found
        else:
            c.pop("wording", None)
    store.update(pid, apply)


def wording_flags(p, c) -> list[dict]:
    """The chapter's flagged lines (_check_wording) that still read the same: an edited line drops out."""
    lines = {g[0].get("narration") for g in scenes.groups(p["panels"]) if g[0]["chapter"] == c["id"]}
    return [w for w in c.get("wording") or [] if w["line"] in lines]


def wording_note(pid, chapter_ids) -> str:
    """For a script job's note: the chapters whose wording to check."""
    p = store.load(pid)
    flagged = [(c["name"], len(wording_flags(p, c))) for c in p["chapters"] if c["id"] in chapter_ids]
    flagged = [(name, n) for name, n in flagged if n]
    if not flagged:
        return ""
    return ("Check the wording of " + ", ".join(f"{name} ({n} line{'s' if n != 1 else ''})" for name, n in flagged)
            + ": it may go further than YouTube-safe allows (Check wording, in the Chapters stage's list)")


VOICE_PAUSE = {  # online voices (see online_voices.Problem): what to fix before Resume
    "key": "Paused: {service} needs a working API key (Settings → Voice). Add it, then Resume. ({error})",
    "quota": "Paused: your {service} plan has no characters left. Add more, or switch to another voice in "
             "Settings → Voice, then Resume. ({error})",
    "voice": "Paused: {service} can't use the chosen voice. Pick another in Settings → Voice, then Resume. ({error})",
    "busy": "Paused: {service} isn't answering (tried a few times). Check that it's reachable, then Resume. "
            "({error})",
    "bad": "Paused: {service} wouldn't voice a line. Edit its narration or switch voices, then Resume. ({error})",
}


def _line_panels(job, p):
    """The piece carrying each scene's line the job covers (scenes.line_of): usually the scene's first
    piece. When that piece is left out but pieces of the scene stay in, the line stays on it — Voice
    voices it and the video says it over the pieces shown. The pieces the job names (only) pick their
    whole scene's line-holder, whatever piece of the scene was pointed at."""
    only = set(job["only"] or [])
    chapters = {c["id"] for c in _chapters(job, p)}
    out = []
    for g in scenes.all_groups(p["panels"]):
        if g[0]["chapter"] not in chapters:
            continue
        if only:
            if not any(x["id"] in only for x in g):
                continue
        elif not any(x.get("enabled", True) for x in g):
            continue
        out.append(scenes.line_of(g))
    return out


def _voice_targets(job, p, d):
    """The panels Voice would voice in this job, and those voiced from your own recording (never replaced)."""
    targets = _line_panels(job, p)
    recorded = [x for x in targets if from_recording(x, d)]
    targets = [x for x in targets if not from_recording(x, d)]
    if _skip_done(job):  # lines that have narration but no voice yet
        targets = [x for x in targets if x.get("narration", "").strip() and not audio_done(x, d)]
    return targets, recorded


def _wording_waiting(job) -> list[str]:
    """The chapters (with how many lines) whose lines flagged by the wording check this Voice job would voice."""
    p = store.load(job["project"])
    if not p["settings"].get("youtube_safe"):
        return []
    targets, _ = _voice_targets(job, p, store.project_dir(p["id"]))
    out = []
    for c in _chapters(job, p):
        lines = {w["line"] for w in wording_flags(p, c)}
        n = sum(1 for x in targets if x["chapter"] == c["id"] and x.get("narration") in lines)
        if n:
            out.append(f"{c['name']} ({n} line{'s' if n != 1 else ''})")
    return out


def _wording_hold(job):
    """Before voicing a YouTube-safe project, wait while chapters have lines the wording check flagged: until
    each is checked (lines edited, kept as they are, or the chapter written again) or the user presses Resume,
    which voices them as they are."""
    waiting = _wording_waiting(job)
    if not waiting:
        return
    job["waiting_for"] = "wording"
    try:
        pause_for(job, f"Paused before Voice: {', '.join(waiting)} may go further than YouTube-safe allows. "
                       "Check the wording and Voice carries on, or Resume to voice it as it is.",
                  until=lambda: not _wording_waiting(job))
    finally:
        job.pop("waiting_for", None)


def run_audio(job):
    pid = job["project"]
    _wording_hold(job)
    p = store.load(pid)  # (after the wait: lines may have been edited meanwhile)
    s = p["settings"]
    d = store.project_dir(pid)
    targets, recorded = _voice_targets(job, p, d)

    def report(i, n):
        job["progress"] = i / max(1, n)
        job["message"] = f"Generating voice: panel {i}/{n}"
    if targets:
        _voice_lines(job, p, d, targets, report)
    intros = _voice_intros(job, store.load(pid), d)
    if not targets and not intros:
        return _nothing_to_do(job, "every narration line already has a voice"
                              + (f" ({len(recorded)} from your recording)" if recorded else ""))


def voice_checked(panel) -> bool:
    """Whether the voice check has listened to this line's audio as it is now."""
    return bool(panel.get("audio")) and (panel.get("voice_check") or {}).get("rev") == panel.get("audio_rev")


def _get_hindi(job):
    """The voice check's Hindi recognizer, downloaded (44 MB) the first time it's needed. False when it can't be."""
    if voicecheck.hindi_installed():
        return True
    dl = voicecheck.HINDI
    try:
        dl.start()
    except ValueError:  # (already downloading)
        pass
    while dl.state["state"] == "installing":
        job["message"] = f"Checking the voice: getting the Hindi speech recognizer ({dl.state['message']})"
        if job["cancel"]:
            dl.cancel()
        _check(job)
        time.sleep(0.5)
    return voicecheck.hindi_installed()


def run_voicecheck(job):
    """Listen to each generated line and compare it with its script (voicecheck.py): sound past the script's ends is
    cut off; a line that doesn't match (words missing, words that aren't in it, a long silence) is made again and
    checked again, the best take kept. Lines from your own recording are left as they are. A changed line's audio
    file changes, so Render video draws its chapter again instead of reusing the piece made before."""
    pid = job["project"]
    p = store.load(pid)
    s, d = p["settings"], store.project_dir(pid)
    targets = [x for x in _line_panels(job, p)
               if (x.get("narration") or "").strip() and audio_done(x, d) and not from_recording(x, d)]
    only = set(job["only"] or [])
    # chapter 0's lines: the hook scenes' voices live on the hook record, not a panel — a check that
    # covers chapter 1 (they play inside its piece) listens to them too, and their verdicts land on
    # the record's scenes; picking one scene's line (only) never pulls them in
    hook_lines = []
    if not only and p["chapters"] and s.get("hook_intro", True) and (
            p["chapters"][0]["id"] in {c["id"] for c in _chapters(job, p)}):
        hook_lines = [(i, sc) for i, sc in enumerate(hook.scenes_of(p.get("hook")))
                      if (sc.get("text") or "").strip() and sc.get("audio")
                      and (d / "audio" / sc["audio"]).exists()]
    if job["mode"] != "redo":
        targets = [x for x in targets if x["id"] in only or not voice_checked(x)]
        hook_lines = [(i, sc) for i, sc in hook_lines
                      if not sc.get("voice_check") or not voice_checked(sc)]
    total = len(targets) + len(hook_lines)
    if not total:
        return _nothing_to_do(job, "every voiced line has been checked")
    # the queue: a panel's line, or a hook scene's — (the spoken text, its file, its rev, where the
    # verdict lands); the hook's are keyed ("hook", the scene's index) for save()
    queue = [(x["narration"].strip(), d / "audio" / x["audio"], x.get("audio_rev"), ("panel", x["id"]))
             for x in targets] + [
             (script.colloquial(hook.spoken(sc["text"]), s), d / "audio" / sc["audio"],
              sc.get("audio_rev"), ("hook", i)) for i, sc in hook_lines]
    note = ""
    if any(voicecheck.language(t, s) == "hi" for t, _, _, _ in queue) and not _get_hindi(job):
        note = " (the Hindi speech recognizer couldn't be downloaded: only the silence at the ends was checked)"
    timed = [x for x in p["panels"] if x.get("duration") and (x.get("narration") or "").strip()]
    pace = float(np.median([x["duration"] / max(1, len(re.sub(r"\s+", "", x["narration"]))) for x in timed])
                 ) if len(timed) >= 8 else None
    tries = max(0, int(s.get("voice_check_tries", 2)))
    counts = {"cut": 0, "again": 0, "flagged": 0}
    results, problem = {}, []

    def save():
        if not results:
            return
        done = dict(results)
        results.clear()

        def apply(proj):
            h = proj.get("hook")
            if isinstance(h, dict) and isinstance(h.get("scenes"), list):
                hs = hook.scenes_of(h)
                for i in (k for kind, k in done if kind == "hook"):
                    if i < len(hs):
                        hs[i].update(done[("hook", i)])
            for panel in proj["panels"]:
                if ("panel", panel["id"]) in done:
                    panel.update(done[("panel", panel["id"])])
        store.update(pid, apply)

    try:
        for i, (text, path, rev, key) in enumerate(queue, 1):
            _check(job)
            job["progress"] = (i - 1) / total
            job["message"] = (f"Checking the voice: line {i}/{total}"
                              f" · {counts['cut']} trimmed, {counts['again']} made again")
            samples, rate = sf.read(path, dtype="float32")
            if samples.ndim > 1:
                samples = samples.mean(axis=1)
            got = voicecheck.check(samples, rate, text, s, pace)
            best, best_rate, best_check, takes, changed = samples, rate, got, 1, False
            while not best_check["ok"] and takes <= tries:
                _check(job)
                job["message"] = (f"Checking the voice: line {i}/{total} didn't match "
                                  f"({best_check['why']}): making it again, take {takes + 1}")
                try:
                    take = tts.speak(text, s)
                except online_voices.Problem as e:  # (the voice's model, key or plan: Voice sorts that out; kept)
                    problem[:] = [str(e)[:160]]
                    break
                takes += 1
                c = voicecheck.check(take, tts.SAMPLE_RATE, text, s, pace)
                if c["score"] > best_check["score"]:
                    best, best_rate, best_check, changed = take, tts.SAMPLE_RATE, c, True
            cut = best_check["cut"]
            if cut[0] > 0 or cut[1] < len(best) / best_rate - 1e-3:
                best, changed = voicecheck.trimmed(best, best_rate, cut), True
                counts["cut"] += 1
            counts["again"] += takes > 1
            counts["flagged"] += not best_check["ok"]
            fields = {}
            if changed:
                sf.write(path, best, best_rate)
                rev = int(time.time())
                fields = {"duration": len(best) / best_rate, "audio_rev": rev}
            fields["voice_check"] = {"rev": rev, "ok": best_check["ok"], "why": best_check["why"],
                                     "match": best_check["match"], "takes": takes}
            results[key] = fields
            if len(results) >= 10:
                save()
    finally:  # (also on Cancel: the lines already checked are kept)
        save()
    job["note"] = (f"Voice check: {total} line{'s' if total != 1 else ''} checked, "
                   f"{counts['cut']} trimmed, {counts['again']} made again"
                   + (f", {counts['flagged']} still need a listen (marked on their scenes)" if counts["flagged"] else "")
                   + note + (f". Lines couldn't be made again: {problem[0]}" if problem else ""))


def _intro_words(name: str) -> str:
    """A chapter's name as it's spoken over the title card ("Ch. 12" is read as "Chapter 12")."""
    return re.sub(r"^(?:ch|chap)\.?\s+", "Chapter ", name.strip(), flags=re.I)


def _brief(text: str, words: int = 24) -> str:
    """A summary's start, short enough to say over the title card in a few seconds: whole sentences when they
    fit, else a clean cut."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    parts = text.split()
    if len(parts) <= words:
        return text
    cut = " ".join(parts[:words])
    end = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"), cut.rfind("।"))
    return cut[:end + 1] if end > len(cut) * 0.55 else cut.rstrip(",;:—–- ") + "…"


def _voice_intros(job, p, d) -> int:
    """Each chapter's number spoken over its title card (the intro a video opens with, video.IntroSegment):
    one line per chapter, kept with the scenes' voice files in audio/. A chapter voiced from your own
    recording keeps its silence there. Returns how many were voiced now."""
    s, pid = p["settings"], p["id"]
    if not s.get("intro_card", True):
        return 0
    provider = tts.provider_of(s)
    service = online_voices.PROVIDERS.get(provider, provider)
    todo = []
    for c in _chapters(job, p):
        if (c.get("voiceover") or {}).get("file"):  # its voice is your recording: no generated line
            continue
        if not any(x["chapter"] == c["id"] and x.get("enabled", True) for x in p["panels"]):
            continue  # a chapter with no scenes gets no card
        spoken = _intro_words(c["name"])
        k = next((i for i, ch in enumerate(p["chapters"]) if ch["id"] == c["id"]), 0)
        if k:  # the hook into it: the chapter's name, then a breath on what the last one left
            brief = _brief((p["chapters"][k - 1].get("summary") or ""))
            if brief:
                spoken = f"{spoken}. {brief}"
        else:  # the series' first chapter: its name, then the premise it opens on (the source's
            # series description when we have it, else the chapter's own summary)
            hook = _brief((p.get("source") or {}).get("summary") or (c.get("summary") or ""), 18)
            spoken = (f"{p['name']}. {spoken}" if p.get("name") else spoken) + (f". {hook}" if hook else "")
        if (job["mode"] == "redo" or c.get("intro_text") != spoken
                or not (d / "audio" / (c.get("intro_audio") or " ")).exists()):
            todo.append((c, spoken))
    made = 0
    for c, spoken in todo:
        _check(job)
        job["message"] = f"Generating voice: {c['name']}'s title"
        while True:
            try:
                samples = tts.speak(spoken, s)
                break
            except online_voices.Problem as e:  # pause until the key, plan or voice is sorted out, then again
                pause_for(job, VOICE_PAUSE[e.kind].format(service=service, error=str(e)[:160]))
                s.update(store.load(pid)["settings"])
        (d / "audio").mkdir(exist_ok=True)
        name = f"intro-{c['id']}.wav"
        sf.write(d / "audio" / name, samples, tts.SAMPLE_RATE)
        _set_chapter(pid, c["id"], intro_audio=name, intro_text=spoken, intro_rev=int(time.time()))
        made += 1
    return made


def _voice_lines(job, p, d, targets, report, give_up=False):
    """Voice these narration lines, a few at a time, saving every 20 (and what's done when stopped). An online
    voice's problem (key, plan, voice) pauses the job until it's sorted out, or, with give_up, is raised (the work
    ahead leaves the line for Voice, which pauses)."""
    pid, s = p["id"], p["settings"]
    results = {}
    provider = tts.provider_of(s)
    service = online_voices.PROVIDERS.get(provider, provider)

    def speak(panel):
        text = panel.get("narration", "").strip()
        if not text:
            return None, 0.0
        while True:
            try:
                samples = tts.speak(text, s)
                break
            except online_voices.Problem as e:  # pause until the key, plan or voice is sorted out, then try again
                if give_up:
                    raise
                pause_for(job, VOICE_PAUSE[e.kind].format(service=service, error=str(e)[:160]))
                now = store.load(pid)  # the voice, or this line, may have been changed meanwhile
                s.update(now["settings"])
                text = next((x.get("narration", "") for x in now["panels"] if x["id"] == panel["id"]), "").strip()
                if not text:
                    return None, 0.0
        name = f"{panel['id']}.wav"
        sf.write(d / "audio" / name, samples, tts.SAMPLE_RATE)
        return name, len(samples) / tts.SAMPLE_RATE

    workers = online_voices.WORKERS[provider] if provider in online_voices.WORKERS else _workers(s, "voice")
    try:
        for i, (panel, result) in enumerate(_in_parallel(job, targets, speak, workers)):
            results[panel["id"]] = result
            report(i + 1, len(targets))
            if (i + 1) % 20 == 0:
                _save_audio(pid, dict(results))
                results.clear()
    finally:  # (also on Cancel: the lines already voiced are kept)
        if results:
            _save_audio(pid, results)


def _save_audio(pid, results):
    def apply(proj):
        for panel in proj["panels"]:
            if panel["id"] in results:
                panel["audio"], panel["duration"] = results[panel["id"]]
                panel["audio_rev"] = int(time.time())
                panel.pop("audio_source", None)  # a generated voice, not a recording
                panel.pop("voice_match", None)
    store.update(pid, apply)


# ---- Working ahead: voice and video while the script is written ----------------------------------

class _Side(dict):
    """A job-like dict for work done beside a job (_Ahead), so the steps' helpers can do it: Pause and Cancel are
    the job's own (its _check holds or stops with the job, and stopped ends it early); its message is shown(text)."""

    def __init__(self, job, show, stopped: threading.Event):
        super().__init__(id=job["id"], project=job["project"], steps=[], only=None, chapters=None, mode="missing",
                         options={}, status="running", step="ahead", progress=0.0, message="")
        self.job, self.show, self.stopped = job, show, stopped

    def __getitem__(self, key):
        if key == "cancel":
            return bool(self.job["cancel"] or self.stopped.is_set())
        return super().__getitem__(key)

    def get(self, key, default=None):
        if key == "cancel":
            return self["cancel"]
        if key == "pause":
            return self.job.get("pause")
        return super().get(key, default)

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        if key == "message":
            self.show(value)

    def update(self, *args, **fields):
        super().update(*args, **fields)
        if "message" in fields:
            self.show(fields["message"])


_AHEAD: dict = {}  # job id → its _Ahead (kept apart: jobs go to the page as JSON)


class _Ahead:
    """Make the recap's work ahead. While an online writer (Claude, Claude Code or a cloud service) writes the
    script, this PC mostly waits; so each chapter it finishes (after the ones already written) is voiced, then its
    video piece rendered, on a thread beside the job. Voice and Render video then only have what's left: Voice passes
    over lines that have a voice, and Render video reuses a chapter's piece while nothing it shows has changed
    (video.piece_signature).

    It's only a head start: what isn't done here (a failure, an online voice's key or plan, a YouTube-safe chapter
    whose wording waits to be checked, a line changed since) Voice and Render video do as before. When Voice starts,
    no new chapter is taken and a chapter being voiced is finished first (a render may go on beside Voice); Render
    video waits for that render. The local writer (Ollama) gets none: it needs this PC's GPU itself."""

    def __init__(self, job, render: bool):
        self.job, self.render = job, render
        self.stopped = threading.Event()  # the job failed or ended: stop now
        self.closing = False              # Voice has started: no new chapters
        self.todo: deque = deque()
        self.cv = threading.Condition()
        self.voicing = threading.Lock()   # held while a chapter is voiced
        self.voiced, self.rendered = [], []
        self.side = _Side(job, self._show, self.stopped)
        self.thread = threading.Thread(target=self._run, daemon=True, name="ahead")

    @classmethod
    def begin(cls, job, p):
        """For a script job that voices too (Make the recap, Continue), with an online writer and chapters to write."""
        s = p["settings"]
        online = (s.get("llm_provider") in ("claude", "claude_code", "antigravity", "grok", "devin") or s.get("llm_provider") in cloud.PROVIDERS
                  or (job.get("options") or {}).get("agents"))
        if not online or job["only"] or "audio" not in job["steps"] or job["id"] in _AHEAD:
            return
        groups, rewrite = scenes.groups(p["panels"]), _rewrite(job)
        written, writing = [], 0
        for c in _chapters(job, p):
            heads = [g[0] for g in groups if g[0]["chapter"] == c["id"]]
            if job["mode"] == "redo" or c["id"] in rewrite or not all(script_done(h) for h in heads):
                writing += 1
            elif heads:
                written.append(c["id"])
        if not writing:  # (Voice and Render video follow straight away)
            return
        ahead = cls(job, render="video" in job["steps"])
        ahead.todo.extend(written)
        job["ahead"] = ""  # (the key made now: the page may be reading the job while it changes)
        _AHEAD[job["id"]] = ahead
        ahead.thread.start()

    def written(self, cid):
        with self.cv:
            if not self.closing and cid not in self.todo:
                self.todo.append(cid)
                self.cv.notify()

    def _next(self):
        with self.cv:
            while not self.todo and not self.closing and not self.side["cancel"]:
                self.cv.wait(1.0)
            return None if self.closing or self.side["cancel"] else self.todo.popleft()

    def _run(self):
        try:
            while (cid := self._next()) is not None:
                _check(self.side)  # (a paused job holds this too)
                p = store.load(self.job["project"])
                chapter = next((c for c in p["chapters"] if c["id"] == cid), None)
                if chapter is None or not self._ready(p, chapter):
                    continue
                with self.voicing:
                    if self.closing:
                        break
                    self._voice(p, chapter)
                if self.render:
                    self._render(chapter)
        except (Cancelled, InterruptedError):
            pass
        except Exception:  # noqa: BLE001  (a head start only: Voice and Render video do the rest, and say what's wrong)
            traceback.print_exc()
        finally:
            self._show("")

    def _ready(self, p, chapter) -> bool:
        """Every scene narrated, and in a YouTube-safe project no line waiting to have its wording checked (Voice
        holds those for you)."""
        heads = [g[0] for g in scenes.groups(p["panels"]) if g[0]["chapter"] == chapter["id"]]
        if not heads or not all(script_done(h) for h in heads):
            return False
        return not (p["settings"].get("youtube_safe") and wording_flags(p, chapter))

    def _voice(self, p, chapter):
        d = store.project_dir(p["id"])
        self.side["chapters"] = [chapter["id"]]
        targets, _ = _voice_targets(self.side, p, d)
        if not targets:
            return
        _voice_lines(self.side, p, d, targets, give_up=True,
                     report=lambda i, n: self._show(f"voicing {chapter['name']} ({i}/{n})"))
        self.voiced.append(chapter["name"])

    def _render(self, chapter):
        p = store.load(self.job["project"])  # (with the voice just saved)
        d = store.project_dir(p["id"])
        lines = [x for x in p["panels"] if x["chapter"] == chapter["id"] and x.get("enabled", True)
                 and (x.get("narration") or "").strip()]
        if not lines or not all(audio_done(x, d) for x in lines):  # (a line without a voice yet: Voice comes first)
            return
        self.side["chapters"] = [chapter["id"]]
        plan, _ = _video_plan(self.side, p, d, [chapter], "rendering")
        name = chapter["name"]
        if video.render_ahead(plan[0]["items"], d / "render", chapter["id"], p["settings"],
                              lambda f: self._show(f"rendering {name} ({int(f * 100)}%)"),
                              lambda: self.side["cancel"]):
            self.rendered.append(name)

    def _show(self, doing):
        """On the job (the page adds it to the job's line): "Working ahead: rendering Chapter 4 (40%); 3 chapters
        voiced, 2 rendered"."""
        voiced, rendered = len(self.voiced), len(self.rendered)
        first = voiced or rendered
        done = (f"{first} chapter{'s' if first != 1 else ''} "
                + ("voiced" + (f", {rendered} rendered" if rendered else "") if voiced else "rendered")) if first else ""
        parts = [x for x in (doing, done) if x]
        self.job["ahead"] = "Working ahead: " + "; ".join(parts) if parts else ""

    def close(self):
        """Voice is starting: take no new chapter, and finish voicing the one being voiced."""
        with self.cv:
            self.closing = True
            self.cv.notify()
        with self.voicing:
            pass

    def finish(self):
        """Wait for what's being done (Cancel still stops it)."""
        self.close()
        while self.thread.is_alive():
            self.thread.join(0.5)


def _written(job, cid):
    """A writer finished a chapter's narration (_api_chapter, or its local fallback)."""
    if ahead := _AHEAD.get(job.get("id")):
        ahead.written(cid)


def _settle_ahead(job, step):
    """Before Voice, the work ahead takes no new chapter (one being voiced is finished first); before Render video,
    a chapter being rendered ahead is finished, so it's reused."""
    ahead = _AHEAD.get(job["id"])
    if not ahead or step not in ("audio", "voicecheck", "video"):
        return
    if step in ("audio", "voicecheck"):
        job["message"] = "Finishing the chapter being voiced ahead"
        ahead.close()
    else:
        job["message"] = "Finishing the chapter being rendered ahead"
        ahead.finish()
    _check(job)


def _end_ahead(job, stop=False):
    """The job is ending: wait for the work ahead (stopping it first after a failure or Cancel), and note what it
    did."""
    ahead = _AHEAD.pop(job["id"], None)
    if not ahead:
        return
    if stop:
        ahead.stopped.set()
    ahead.finish()
    job["ahead"] = ""  # (emptied, not removed: the page may be reading the job)
    voiced, rendered = len(ahead.voiced), len(ahead.rendered)
    if not stop and (voiced or rendered):
        first = voiced or rendered
        did = (f"{first} chapter{'s were' if first != 1 else ' was'} "
               + ("voiced" + (f" and {rendered} rendered" if rendered else "") if voiced else "rendered"))
        _add_note(job, f"{did} while the script was being written")


def run_download(job):
    """Get chapters from a source (sources.py: a member's plugin, gallery-dl or Suwayomi) into the project. Run
    again after a failure, it carries on: chapters already there are passed over."""
    o = job["options"]

    def progress(f, message):
        job["progress"], job["message"] = f, message
    res = sources.download(job["project"], o["key"], o["series"], o["chapters"], o.get("place") or "number",
                           o.get("skip") or [], progress, lambda: _check(job))
    sources.new_counts.pop(job["project"], None)
    job["note"] = f"Added {res['chapters']} chapter{'s' * (res['chapters'] != 1)} ({res['pages']} pages)"
    if res.get("copies"):
        n = len(res["copies"])
        job["note"] += (f". Passed over {n} chapter{'s' * (n != 1)} the site lists twice: " + ", ".join(
            f"{x['chapter']} (the same pages as {' and '.join(x['same_as'])})" for x in res["copies"]))
    if res["duplicates"]:
        job["note"] += ". Same pages as another chapter: " + ", ".join(
            f"{x['chapter']} and {x['same_as']}" for x in res["duplicates"])


def run_package(job):
    """Save the whole project as one file in its output folder (see package.py)."""
    pid = job["project"]
    p = store.load(pid)
    d = store.project_dir(pid)
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", p["name"])[:100].strip(" .") or "project"

    def prog(f):
        job["progress"] = f
        job["message"] = f"Saving the project as a file: {int(f * 100)}%"
    res = package.save(pid, d / "output" / f"{stem}{package.SUFFIX}", prog, lambda: job["cancel"])
    store.update(pid, lambda q: q.update(package={"file": f"output/{res['file'].name}", "size": res["size"],
                                                  "time": time.time()}))
    size = f"{res['size'] / 1e9:.1f} GB" if res["size"] >= 1e9 else f"{max(1, round(res['size'] / 1e6))} MB"
    job["note"] = f"Saved {res['file'].name} ({size}, {res['files']} files) in the output folder"


def from_recording(panel, project_dir) -> bool:
    """A line voiced from the chapter's own recording (see run_voiceover)."""
    return panel.get("audio_source") == "recording" and audio_done(panel, project_dir)


def run_voiceover(job):
    """Split a chapter's own recording (uploaded from the chapter's 🎙 button) into its scenes' lines,
    checked against the script (see voiceover.py). Lines not found in it keep what they had."""
    pid = job["project"]
    p = store.load(pid)
    d = store.project_dir(pid)
    ffmpeg = video.find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(video.FFMPEG_MISSING)
    if not voiceover.installed():
        raise RuntimeError("The speech recognizer isn't downloaded yet: get it from the chapter's 🎙 button.")
    for k, chapter in enumerate(_chapters(job, p)):
        rec = chapter.get("voiceover") or {}
        if not rec.get("file") or not (d / rec["file"]).exists():
            raise RuntimeError(f"{chapter['name']} has no recording: add one with its 🎙 button.")
        heads = [g[0] for g in scenes.groups(p["panels"])
                 if g[0]["chapter"] == chapter["id"] and (g[0].get("narration") or "").strip()]
        if not heads:
            raise RuntimeError(f"{chapter['name']} has no narration yet: write its script first, then record it.")

        def prog(f, k=k):
            job["progress"] = (k + f) / len(job["chapters"] or [1])
            job["message"] = (f"Splitting your recording of {chapter['name']}: "
                              f"{'listening' if f < 0.85 else 'cutting it into lines'} ({int(f * 100)}%)")
        (d / "audio").mkdir(exist_ok=True)
        stem = lambda x: f"{x['id']}_rec"  # noqa: E731
        res = voiceover.split(d / rec["file"], [(stem(x), x["narration"]) for x in heads], d / "audio", ffmpeg,
                              prog, lambda: job["cancel"])
        by_name = {x["name"]: x for x in res["lines"]}
        now = int(time.time())

        def apply(proj, by_name=by_name, chapter=chapter, res=res):
            check = []
            for x in proj["panels"]:
                got = by_name.get(stem(x))
                if not got:
                    continue
                if got["file"]:
                    x["audio"], x["duration"], x["audio_rev"] = got["file"], round(got["seconds"], 3), now
                    x["audio_source"], x["voice_match"] = "recording", got["heard"]
                if got["heard"] < voiceover.GOOD:
                    check.append({"id": x["id"], "heard": got["heard"], "found": bool(got["file"])})
            for c in proj["chapters"]:
                if c["id"] == chapter["id"]:
                    c["voiceover"] = {**(c.get("voiceover") or {}), "seconds": round(res["seconds"], 1),
                                      "heard": res["heard"], "lines": len(res["lines"]),
                                      "found": sum(1 for x in res["lines"] if x["file"]), "check": check,
                                      "extras": res["extras"][:30], "split": time.time()}
        store.update(pid, apply)
        found = sum(1 for x in res["lines"] if x["file"])
        job["note"] = (f"{chapter['name']}: {found} of {len(res['lines'])} lines found in your recording, "
                       f"{int(res['heard'] * 100)}% of the script's words heard")


def _output_stem(project, chapters) -> str:
    """The video's name (without .mp4): the project's, as its folder is named (store.folder_name: one Windows
    takes, up to 60 characters), and for some of its chapters the range after it ("Solo Leveling - Chapter 1 to
    Chapter 10")."""
    title = store.folder_name(project.get("name") or "")
    if len(chapters) == len(project["chapters"]):
        return title
    names = [chapters[0]["name"]] + ([chapters[-1]["name"]] if len(chapters) > 1 else [])
    stem = f"{title} - " + " to ".join(names)
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem)[:120].strip(" .")


def video_items(p, d, chapter, recover=None, prepare=None, redo=False) -> tuple[list, bool]:
    """What a chapter's video shows: the whole strip scrolling (a webtoon set to scroll), or one clip
    per scene. recover(chapter) finds strip positions that are missing (None: show it as scenes).
    Settings → Video can ask for the pictures without their text (textless.py) and for scenes to zoom
    toward their subject (focus.py): what was made before is used, and, given prepare(what, done,
    total) for progress, the rest is made now.
    Returns (items, as planned: False when a chapter meant to scroll is shown as scenes)."""
    cid = chapter["id"]
    pieces = [x for x in p["panels"] if x["chapter"] == cid]
    pages = [x for x in p["pages"] if x["chapter"] == cid]
    if not any(x.get("enabled", True) for x in pieces):  # nothing used (a chapter that's only a notice): no video
        return [], True
    planned = True
    if _scrolls(p["settings"], pages):
        if all("y0" in x for x in pieces) or (recover and recover(chapter)):
            # the whole chapter scrolls; each scene's line plays while it passes the middle
            strip = {"type": "strip",
                     "pages": [(store.page_path(p, x), x["w"], x["h"]) for x in pages],
                     "scenes": _strip_scenes(d, pieces)}
            if p["settings"].get("youtube_safe"):
                covered = [x for x in pieces if x.get("enabled", True) and cover.boxes(x)]
                _locate(p, pages, [x for x in covered if "at" not in x] if prepare else [])
                strip["covers"] = [r for x in covered if "at" in x for r in cover.in_strip(x)]
            if typesets(p["settings"]) and prepare:  # where each piece with text sits in the strip, for its English
                _locate(p, pages, [x for x in pieces if x.get("bubbles") and "at" not in x])
            return _prepared(p, d, [strip], prepare, pieces, redo), True
        planned = False
    items = [x for x in (_scene_item(p, d, g) for g in scenes.all_groups(pieces)) if x]
    return _prepared(p, d, items, prepare, pieces, redo), planned


def _scene_item(p, d, g) -> dict | None:
    """A scene's clip: its pieces shown in turn, its line said. None when all its pieces are left out."""
    used = [x for x in g if x.get("enabled", True)]
    if not used:
        return None
    holder = scenes.line_of(g)  # the line stays the scene's even when the head piece is left out
    return {
        "type": "scene",
        "images": [d / "panels" / x["file"] for x in used],
        "image_src": [x["file"] for x in used],  # each picture's own panel, for per-panel picks (tall.py)
        "bubbled": [bool(x.get("bubbles")) for x in used],
        "effect": _panel_effect(p["settings"], used),
        "audio": d / "audio" / holder["audio"] if holder.get("audio") else None,
        "narration": holder.get("narration", ""),
        **({"covers": [cover.boxes(x) for x in used]} if p["settings"].get("youtube_safe") else {}),
    }


# A scene's hit or loud beat, from a SFX bubble (short "OUCH!" / 딱 / 쾅 token) or action in its line:
# the video punches in and shakes there (see Clip "impact").
_IMPACT_SFX = re.compile(
    r"^(?:[A-Za-z]{2,12}|[가-힣]{1,6})!$|^(?:ouch|ow|boom|bang|pow|wham|slam|thud|crash|smash|roar|hup|crack|"
    r"thwack|bam|whack)$|^(?:딱|쾅|팍|펑|콰|탕|빵|휙|콩|퍽|콰앙|우당탕|쨍)$", re.I)
_IMPACT_SAID = re.compile(
    r"scream|shout|yell|attack|blast|explod|crash|punch|kick|roar|slam|smash|stabs?|"
    r"चिल्ल|चीख|हमला|धमाक|टकर|धड़ाम|ज़ोरदार", re.I)


def _panel_effect(s: dict, group) -> str | None:
    """The move a scene's shot gets (Clip.placement): what Settings → Video → Effect on every scene asks
    for, or, on "auto", the punch and shake only where a hit or loud beat is heard."""
    want = s.get("panel_effect", "auto")
    if want == "auto":
        return "impact" if _scene_impact(group) else None
    return None if want in ("", "none") else want


def _best_moments(p, d, cid, n=4) -> list:
    """A chapter's stand-out pictures for the title card's slideshow: its action scenes first, then a
    spread of the rest so the card isn't one picture seen twice."""
    groups = [g for g in scenes.groups([x for x in p["panels"] if x["chapter"] == cid])
              if g[0].get("enabled", True)]
    step = max(1, len(groups) // n)
    picks = [g[0] for g in groups if _scene_impact(g)] + [groups[i][0] for i in range(0, len(groups), step)]
    out, seen = [], set()
    for x in picks:
        if x["id"] in seen:
            continue
        seen.add(x["id"])
        out.append(d / "panels" / x["file"])
        if len(out) >= n:
            break
    return out


def _scene_impact(group) -> bool:
    for x in group:
        if any(_IMPACT_SFX.search(w) for w in re.findall(r"\S+", x.get("text") or "")):
            return True
    return bool(_IMPACT_SAID.search(group[0].get("narration") or ""))


def _locate(p, pages, pieces):
    """Find where webtoon pieces with black boxes sit in their strip (cover.locate), once: it's kept."""
    if not pieces:
        return
    found = cover.locate(p, pages, pieces, STRIP_GROUP)
    for x in pieces:
        if x["id"] in found:
            x["at"] = found[x["id"]]

    def apply(proj):
        for x in proj["panels"]:
            if x["id"] in found:
                x["at"] = found[x["id"]]
    store.update(p["id"], apply)


def _strip_scenes(d, pieces) -> list[dict]:
    """A scrolling strip's scenes, each cut where its pieces go from left out to used or back: a scene
    whose start is left out (the scan group's credits, say) shows from its first piece used. The
    scene's one line is said on its first run shown — taken from the piece carrying it, which keeps
    the line even when that piece itself is left out (scenes.line_of)."""
    out = []
    for g in scenes.all_groups(pieces):
        holder = scenes.line_of(g)
        runs, said = [], False
        for x in g:
            if runs and runs[-1][-1].get("enabled", True) == x.get("enabled", True):
                runs[-1].append(x)
            else:
                runs.append([x])
        for run in runs:
            on = run[0].get("enabled", True)
            take = on and not said  # the line plays once, when the scene's used part starts
            said = said or take
            out.append({"y0": min(x["y0"] for x in run), "y1": max(x["y1"] for x in run),
                        "enabled": on,
                        "audio": d / "audio" / holder["audio"] if take and holder.get("audio") else None,
                        "narration": holder.get("narration", "") if take else ""})
    return out


def typesets(s) -> bool:
    """A translated comic whose video shows the English in the pictures (typeset.py)."""
    return bool(s.get("typeset")) and ocr.language(s) != "en"


def _prepared(p, d, items, prepare, pieces, redo=False):
    """items with the pictures Settings → Video asks for (see video_items); pieces: the chapter's panels.
    redo remakes the styled copies (the Enhance pictures step's Redo)."""
    s = p["settings"]
    if typesets(s):  # the English in place of the text it translates (instead of removing the text)
        typeset.attach(items, p, d, pieces, compute=prepare is not None, workers=_workers(s, "ocr"),
                       progress=prepare and (lambda done, total: prepare("putting the English in the pictures",
                                                                         done, total)))
    elif s.get("remove_text"):  # first, so subjects are found in the pictures as the video shows them
        textless.attach(items, d, compute=prepare is not None, settings=s, workers=_workers(s, "ocr"),
                        progress=prepare and (lambda done, total: prepare("removing the text from the pictures",
                                                                          done, total)))
    if anime.wanted(s):  # redrawn in the anime look, on whatever the video would show (cleaned, typeset)
        anime.attach(items, d, compute=prepare is not None, settings=s, workers=_workers(s, "ocr"),
                     redo=redo,
                     progress=prepare and (lambda done, total: prepare("redrawing the pictures in the anime look",
                                                                       done, total)))
    if s.get("youtube_safe"):  # after the text is removed, so the boxes are drawn over the cleaned pictures
        cover.attach(items, d, compute=prepare is not None)
    if trim.wanted(s):  # after the boxes: they're drawn in the picture's own frame, then it goes marginless
        trim.attach(items, d, s, compute=prepare is not None, workers=_workers(s, "ocr"),
                    progress=prepare and (lambda done, total: prepare("filling the view with the pictures",
                                                                      done, total)))
    if outpaint.needed(s):  # last thing the picture gets: its missing sides painted to the frame's shape
        outpaint.attach(items, d, video.frame_size(s), s, compute=prepare is not None,
                        workers=_workers(s, "ocr"),
                        progress=prepare and (lambda done, total: prepare("painting the missing sides",
                                                                          done, total)))
    if tall.wanted(s):  # after the painting, so only what still pans is cut (tall panels: a part, or slices)
        tall.attach(items, d, video.frame_size(s), s, compute=prepare is not None,
                    workers=_workers(s, "ocr"),
                    progress=prepare and (lambda done, total: prepare("cutting the tall panels",
                                                                      done, total)))
    if focus.wanted(s) and video.scene_motion(s):
        focus.attach(items, d, compute=prepare is not None,
                     progress=prepare and (lambda done, total: prepare("finding each scene's subject", done, total)))
    if s.get("backdrop_style") == "video":  # a video behind the panels instead of the blurred sides
        bk = video.backdrop_file(d)
        if bk:
            for it in items:
                it["backdrop"] = str(bk)
    return items


def _video_parts(p, plan, chapters, seconds) -> list:
    """How the chapters are split into videos (Settings → Video → Split into parts), given each
    chapter's exact length: [(file stem, [chapter indexes in plan])]."""
    s = p["settings"]
    mode = s.get("video_split", "none")
    groups = [list(range(len(plan)))]
    if mode == "chapters":
        n = max(1, int(s.get("video_split_chapters") or 1))
        groups = [list(range(i, min(i + n, len(plan)))) for i in range(0, len(plan), n)]
    elif mode == "hours":
        limit = max(0.05, float(s.get("video_split_hours") or 11)) * 3600
        groups, cur, used = [], [], 0.0
        for i, length in enumerate(seconds):
            if cur and used + length > limit:
                groups.append(cur)
                cur, used = [], 0.0
            cur.append(i)
            used += length
        groups.append(cur)
    stem = _output_stem(p, chapters)
    if len(groups) == 1:
        return [(stem, groups[0])]

    def name(k, g):
        span = plan[g[0]]["name"] + (f" to {plan[g[-1]]['name']}" if len(g) > 1 else "")
        return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", f"{stem} - Part {k} ({span})")[:150].strip(" .")
    return [(name(k, g), g) for k, g in enumerate(groups, 1)]


def _video_plan(job, p, d, chapters, doing, prune=True):
    """What each chapter's video shows (see video_items): ([{"id", "name", "items", "weight"}],
    names of chapters meant to scroll that are shown as scenes). prune: drop the made pictures no chapter shows
    any more (not when p's look isn't the project's own: the Shorts')."""
    if p["settings"].get("youtube_safe") and cover.installed():  # pieces the box finder hasn't looked at yet
        if _find_boxes(job, p, chapters, doing=f"{doing}: finding what to cover")[0]:
            p["panels"] = store.load(p["id"])["panels"]
    plan, not_scrolling = [], []
    for chapter in chapters:
        job["message"] = f"{doing}: preparing {chapter['name']}"

        def prepare(what, done, total, name=chapter["name"]):
            job["message"] = f"{doing}: {what}, {name} ({done}/{total})"
            _check(job)
        items, planned = video_items(p, d, chapter, recover=lambda c: recover_strip_positions(p, c), prepare=prepare)
        items = _plugin_scenes(p, chapter, items)
        if not planned:
            not_scrolling.append(chapter["name"])
        if items and p["settings"].get("intro_card", True):  # each chapter opens with its title card
            k = next((i for i, c in enumerate(p["chapters"]) if c["id"] == chapter["id"]), 0)
            behind = p["chapters"][k - 1]["id"] if k else chapter["id"]  # a recap's pictures are last chapter's
            intro = {"type": "intro", "title": p["name"], "subtitle": chapter["name"],
                     "images": _best_moments(p, d, behind)}
            if chapter.get("intro_audio"):  # its number, spoken over the card (Voice makes the line)
                intro["audio"] = d / "audio" / chapter["intro_audio"]
                intro["narration"] = chapter.get("intro_text") or chapter["name"]
            items = [intro] + items
        if items:
            plan.append({"id": chapter["id"], "name": chapter["name"], "items": items,
                         "weight": max(1.0, estimates.video_seconds(p, {chapter["id"]}))})
    if not plan:
        raise RuntimeError("No panels to render. Import pages and detect panels first.")
    if p["settings"].get("remove_text") and prune and len(chapters) == len(p["chapters"]):
        textless.prune(d, [it for ch in plan for it in ch["items"]])  # copies of pictures no longer used
    if typesets(p["settings"]) and prune and len(chapters) == len(p["chapters"]):
        typeset.prune(d, [it for ch in plan for it in ch["items"]])
    if p["settings"].get("youtube_safe") and prune and len(chapters) == len(p["chapters"]):
        cover.prune(d, [it for ch in plan for it in ch["items"]])
    if trim.wanted(p["settings"]) and prune and len(chapters) == len(p["chapters"]):
        trim.prune(d, [it for ch in plan for it in ch["items"]])
    if outpaint.needed(p["settings"]) and prune and len(chapters) == len(p["chapters"]):
        outpaint.prune(d, [it for ch in plan for it in ch["items"]])
    if tall.wanted(p["settings"]) and prune and len(chapters) == len(p["chapters"]):
        tall.prune(d, [it for ch in plan for it in ch["items"]])
    return plan, not_scrolling


SCENE_HOOKS: list = []  # plugins.Plugin.scenes: fn(project, chapter, items) -> the items to render


def _plugin_scenes(p, chapter, items):
    """The chapter's scenes as the plugins want them (order, length, what's shown), before drawing; one that
    fails is logged and left out."""
    for fn in SCENE_HOOKS:
        try:
            changed = fn(p, chapter, items)
        except Exception:
            traceback.print_exc()
            continue
        if changed is not None:
            items = changed
    return items


def run_enhance(job):
    """Make the pictures the video will show (styled in the Anime look, cleaned of text, boxes, subject
    marks) ahead of rendering — what _prepared makes, made now so Render video reuses it. Pictures
    already prepared are kept; Redo remakes the styled copies."""
    pid = job["project"]
    p = store.load(pid)
    s = p["settings"]
    style = s.get("anime_style")
    if not (style or s.get("remove_text") or typesets(s) or s.get("youtube_safe") or focus.wanted(s)
            or outpaint.needed(s) or tall.wanted(s)):
        return _nothing_to_do(job, "nothing to prepare: the Anime look and the other picture options are "
                                   "off (the Video stage's panel)")
    if style and not anime.installed():
        raise RuntimeError("Download the anime look first: Settings → Video → Anime look")
    d = store.project_dir(pid)
    chapters = _chapters(job, p)
    redo = job["mode"] == "redo"
    for ci, chapter in enumerate(chapters, 1):
        job["message"] = f"Enhancing the pictures: {chapter['name']} ({ci}/{len(chapters)})"
        _check(job)

        def prepare(what, done, total, c=chapter["name"]):
            job["message"] = f"Enhancing the pictures: {what}, {c} ({done}/{total})"
            _check(job)

        video_items(p, d, chapter, recover=lambda c: recover_strip_positions(p, c), prepare=prepare,
                    redo=redo)
        if style:  # the page counts a chapter's panels as done for the style they were prepared in
            cid = chapter["id"]
            store.update(pid, lambda q: [x.update(anime=style) for x in q["panels"]
                                         if x["chapter"] == cid and x.get("enabled", True)])


def _preview_scope(p, chapters, seconds):
    """How much of the video a `seconds`-long test render reaches: per chapter the number of scene
    items to keep (its title card counts for free), and the scene heads in it (so a test render
    with sound voices only their lines). Mirrors SceneSegment's duration estimate."""
    s = p["settings"]
    lead = float(s["transition_seconds"]) * 0.5
    keep, heads, left = {}, [], float(seconds)
    for c in chapters:
        n = 0
        for g in scenes.all_groups([x for x in p["panels"] if x["chapter"] == c["id"]]):
            used = [x for x in g if x.get("enabled", True)]
            if not used:
                continue
            h = scenes.line_of(g)
            n += 1
            heads.append(h)
            left -= max(float(s["min_panel_seconds"]),
                        len((h.get("narration") or "").split()) / 2.6 + lead + float(s["pad_seconds"]),
                        video.SHOT_SECONDS * len(used))
            if left <= 0:
                break
        keep[c["id"]] = n
        if left <= 0:
            break
    return keep, heads


def _hook_picks(p, n=8):
    """The hook scenes' picture pool: an old record's picked panels (hook.panels, in your order) when one
    is still around, else chapter 1's own scenes in the order its video shows them — so chapter 0's
    pictures lead straight into chapter 1's. Later chapters' stand-out scenes fill in only when chapter 1
    gives nothing. Each scene's own picks are honoured in _scene_picks, not here."""
    by_id = {x["id"]: x for x in p["panels"]}
    mine = [by_id[i] for i in (p.get("hook") or {}).get("panels") or []
            if i in by_id and by_id[i].get("enabled", True)]
    if mine:
        return mine
    first = p["chapters"][0]["id"] if p["chapters"] else None
    pieces = [x for x in p["panels"] if x["chapter"] == first]
    out = [next((x for x in g if x.get("enabled", True)), None) for g in scenes.all_groups(pieces)]
    out = [x for x in out if x][:n]
    if out:
        return out
    picks, seen = [], set()
    for c in p["chapters"][:5]:
        groups = [g for g in scenes.groups([x for x in p["panels"] if x["chapter"] == c["id"]])
                  if g[0].get("enabled", True)]
        if not groups:
            continue
        picks += [g[0] for g in groups if _scene_impact(g)][:1] + [groups[len(groups) // 2][0]]
        if len(picks) >= n:
            break
    for x in picks:
        if x["id"] not in seen:
            seen.add(x["id"])
            out.append(x)
    return out[:n]


def _hook_scenes(p) -> list[dict]:
    """The hook's scenes, migrating an older single-text record in place (its panels and voice move onto
    the scene) so edits and voice files have a stable home. Stored only when the shape changes."""
    rec = p.get("hook") or {}
    if isinstance(rec.get("scenes"), list):
        return rec["scenes"]
    scenes = hook.scenes_of(rec)
    if scenes and rec.get("audio"):  # the single voice file belongs to the single line
        scenes[0].update(audio=rec["audio"], duration=rec.get("duration"), audio_rev=rec.get("audio_rev"))
    rec = {k: v for k, v in rec.items() if k in ("lang", "by", "created")}
    rec.update(scenes=scenes, v=4)
    store.update(p["id"], lambda q: q.update(hook=rec))
    p["hook"] = rec
    return scenes


def _hook_write(job, p) -> list[dict] | None:
    """The hook's scenes written by the writer now (an agent ask, or naming._ask), kept on the project —
    each scene's picked panels survive the rewrite. None when it couldn't be written: noted; the video
    renders without it either way."""
    s = p["settings"]
    job["message"] = f"Writing the opening hook with {naming.writer_label(s)}"
    _check(job)
    ask, lines = None, []
    try:
        ask = _agent_ask(job, p, "hook")  # an agent writer answers through its agents, like the title's
        lines = hook.suggest(p, ask=ask) if ask else hook.suggest(p)
    except Cancelled:
        raise
    except Exception as e:
        _add_note(job, f"The opening hook couldn't be written: {e}")
    finally:
        if ask:
            ask.close(ok=bool(lines))
    if not lines:
        return None
    old = hook.scenes_of(p.get("hook"))
    lang = (s.get("narration_language") or "").strip()
    scenes = [{"text": t, "panels": list((old[i] if i < len(old) else {}).get("panels") or [])}
              for i, t in enumerate(lines)]
    rec = {"scenes": scenes, "lang": lang, "by": naming.writer_label(s), "v": 4, "created": time.time()}
    store.update(p["id"], lambda q: q.update(hook=rec))
    p["hook"] = rec
    return scenes


def _hook_voice(job, p, d, s, i, sc, force=False):
    """Hook scene i's voice file (hook.voice), kept on the scene so the card can play it — None when it
    couldn't be voiced: noted, never raised. The record's scenes must be migrated already (_hook_scenes)."""
    # voicing takes minutes on some voices — say so, or the job looks stuck after the writing is done
    job["message"] = "Voicing the opening hook (this can take a few minutes)"
    _check(job)
    try:
        path = hook.voice(d / "audio", s, script.colloquial(sc.get("text") or "", s), force=force)
    except Cancelled:
        raise
    except Exception as e:
        _add_note(job, f"The opening hook couldn't be voiced: {e}")
        return None
    if path:
        secs, rev = round(sf.info(str(path)).duration, 3), time.time()
        sc.update(audio=path.name, duration=secs, audio_rev=rev)

        def record(q):
            hs = hook.scenes_of(q.get("hook"))
            if q.get("hook") is not None and isinstance(q["hook"].get("scenes"), list) and i < len(hs):
                hs[i].update(audio=path.name, duration=secs, audio_rev=rev)
        store.update(p["id"], record)
    return path


def _scene_picks(p, sc, pool, i, n):
    """A hook scene's panels: its own picks (set on the card), else its share of the automatic pool —
    contiguous chunks, so the scenes move through chapter 1's moments in order."""
    by_id = {x["id"]: x for x in p["panels"]}
    mine = [by_id[j] for j in sc.get("panels") or [] if j in by_id and by_id[j].get("enabled", True)]
    if mine:
        return mine
    a, b = i * len(pool) // max(1, n), (i + 1) * len(pool) // max(1, n)
    return pool[a:b] or pool[i:i + 1]


def _video_hook(job, p, d, voice=True) -> list[dict] | None:
    """The video's opening scenes (hook.py): the series' concept on screen, one item per hook scene —
    each line voiced and played over its panels, joined into chapter 1's piece ahead of its title card.
    The lines are written once and kept on the project (again when the narration's language changes);
    voice files are kept by hash. None when the hook is off, a silent test render has none written yet,
    or it couldn't be made — the video renders without it either way."""
    s = p["settings"]
    if not s.get("hook_intro", True):
        return None
    rec = p.get("hook") or {}
    lang = (s.get("narration_language") or "").strip()
    scenes = hook.scenes_of(rec)
    if not (scenes and rec.get("lang") == lang and rec.get("v") in (3, 4)):
        if not voice:  # a silent test render doesn't write it
            return None
        scenes = _hook_write(job, p)
        if not scenes:
            return None
    else:
        scenes = _hook_scenes(p)  # an old-shape record's text becomes its first scene here
    pool = _hook_picks(p)
    # only scenes with a line render — they split the pool among themselves, but the voice records by
    # the scene's own index in the stored list
    todo = [(i, sc) for i, sc in enumerate(scenes) if (sc.get("text") or "").strip()]
    n = len(todo)
    items = []
    for j, (i, sc) in enumerate(todo):
        picks = _scene_picks(p, sc, pool, j, n)
        if not picks:
            continue
        audio = _hook_voice(job, p, d, s, i, sc) if voice else None
        item = {"type": "scene",
                "images": [d / "panels" / x["file"] for x in picks],
                "image_src": [x["file"] for x in picks],
                "bubbled": [bool(x.get("bubbles")) for x in picks],
                # a recap open is a fast edit — the cinematic camera, unless the project forces another look
                "effect": s.get("panel_effect", "auto") if s.get("panel_effect", "auto") not in ("auto",) else "cinematic",
                "audio": audio, "narration": script.colloquial(hook.spoken(sc["text"]), s),
                **({"covers": [cover.boxes(x) for x in picks]} if s.get("youtube_safe") else {})}

        def preparing(what, done, total):  # the hook's pictures as the video shows them
            job["message"] = f"Rendering video: {what}, the opening hook ({done}/{total})"
            _check(job)
        items.append(_prepared(p, d, [item], preparing, picks)[0])
    if not items:
        _add_note(job, "The opening hook didn't render: the first chapters have no enabled scenes to show.")
        return None
    return items


def run_hook(job):
    """One step ▾ → the opening hook's step, and the scene card's buttons: "redo" writes the hook's
    scenes again and voices them; "missing" writes only when none is kept, and voices what isn't;
    options.voice voices kept lines — a scene index for that scene ("Make the voice again"), or true
    for every unvoiced one."""
    pid = job["project"]
    voice_opt = (job.get("options") or {}).get("voice")
    voice_only = isinstance(voice_opt, int)  # true is an int too
    p = store.load(pid)
    d, s = store.project_dir(pid), p["settings"]
    rec = p.get("hook") or {}
    lang = (s.get("narration_language") or "").strip()
    usable = hook.scenes_of(rec) and rec.get("lang") == lang and rec.get("v") in (3, 4)

    if voice_only:
        scenes = _hook_scenes(p)
        single = not isinstance(voice_opt, bool)
        if not usable:
            _add_note(job, "The opening hook isn't written yet — nothing to voice.")
            return
        if single and not 0 <= voice_opt < len(scenes):
            _add_note(job, f"The opening hook has no scene {voice_opt + 1} to voice.")
            return
        todo = [(voice_opt, scenes[voice_opt])] if single else list(enumerate(scenes))
        made = [i for i, sc in todo if _hook_voice(job, p, d, s, i, sc, force=bool(sc.get("audio")))]
        note = (f"The opening hook's scene {voice_opt + 1} is voiced" if single and made
                else "The opening hook is voiced" if made
                else "The opening hook's voice couldn't be made (it retries at render)")
    else:
        wrote = False
        if job["mode"] == "redo" or not usable:
            if not youtube.candidates(p):
                raise RuntimeError("There's nothing narrated to write a hook from: write the script first.")
            scenes = _hook_write(job, p)
            if not scenes:
                return
            wrote = True
        else:
            scenes = _hook_scenes(p)
        unvoiced = [i for i, sc in enumerate(scenes)
                    if not sc.get("audio") or not (d / "audio" / sc["audio"]).exists()]
        for i in unvoiced:
            _hook_voice(job, p, d, s, i, scenes[i])
        if not wrote and not unvoiced:
            note = "The opening hook is already written and voiced"
        else:
            left = [i for i in unvoiced if not scenes[i].get("audio")]
            note = ("The opening hook is written" if wrote else "The opening hook is voiced") \
                + (f" — {len(left)} scene(s) unvoiced (the voice failed; it retries at render)" if left else "")
    if not s.get("hook_intro", True):
        note += " — it's off in Video settings, so the video won't use it until ticked"
    _add_note(job, note + ".")


def _hook_items_readonly(p, d) -> list[dict]:
    """The hook's video items as _video_hook builds them, read-only: voice files only where the scene
    record already has one (nothing is written or voiced here). For video_timeline."""
    s = p["settings"]
    rec = p.get("hook") or {}
    if not s.get("hook_intro", True):
        return []
    lang = (s.get("narration_language") or "").strip()
    scenes = hook.scenes_of(rec)
    if not (scenes and rec.get("lang") == lang and rec.get("v") in (3, 4)):
        return []
    pool = _hook_picks(p)
    todo = [(i, sc) for i, sc in enumerate(scenes) if (sc.get("text") or "").strip()]
    n = len(todo)
    items = []
    for j, (i, sc) in enumerate(todo):
        picks = _scene_picks(p, sc, pool, j, n)
        if not picks:
            continue
        audio = d / "audio" / sc["audio"] if sc.get("audio") and (d / "audio" / sc["audio"]).exists() else None
        items.append({"type": "scene",
                      "images": [d / "panels" / x["file"] for x in picks],
                      "image_src": [x["file"] for x in picks],
                      "bubbled": [bool(x.get("bubbles")) for x in picks],
                      "audio": audio, "narration": script.colloquial(hook.spoken(sc["text"]), s)})
    return items


def _audio_len(path) -> float | None:
    """A voice file's seconds, None when there's no readable file (the scene then paces by its words)."""
    if not path:
        return None
    try:
        return sf.info(str(path)).duration
    except Exception:
        return None


def video_timeline(p, d) -> dict | None:
    """Where each panel appears in the rendered video, so the player can fix panels while watching:
    {"parts": [{"seconds", "entries": [[t, dur, panel file], ...] (time in the part, gaps — title cards —
    simply not listed), "chapters": [{"id", "name", "t", "seconds", "stale"}]}]}.

    Scene timing is recomputed as video.py renders it (scene_seconds/shot_offsets) from the project's
    current items, then each chapter's entries are fitted to its rendered piece's exact length — exact
    for a chapter unchanged since rendering; a chapter whose timing shifted (its line re-voiced, scenes
    edited) is marked stale, its entries approximate. Strip-scrolling chapters have no per-panel entries.
    Nothing is written, voiced or prepared here: pieces missing their made pictures just time by less.
    """
    out = p.get("output")
    if not out or not (out.get("parts") or out.get("video")):
        return None
    s = p["settings"]
    render_dir = d / "render"
    pieces: dict[str, tuple[float, float]] = {}  # chapter id -> (piece seconds, json mtime), newest piece kept
    if render_dir.is_dir():
        for f in render_dir.glob("*.json"):
            if "-" not in f.name:
                continue
            try:
                secs = float(json.loads(f.read_text(encoding="utf-8"))["seconds"])
            except Exception:
                continue
            cid = f.name[:-5].rsplit("-", 1)[0]
            if cid not in pieces or f.stat().st_mtime > pieces[cid][1]:
                pieces[cid] = (secs, f.stat().st_mtime)
    opening = None  # the hook's items, built only if chapter 1 is in the video
    names = [c["name"] for c in p["chapters"]]

    def build(k):
        """A chapter's video items, as the render saw them (read-only: nothing prepared or voiced here)."""
        nonlocal opening
        chapter = p["chapters"][k]
        items, _planned = video_items(p, d, chapter, recover=None, prepare=None)
        items = _plugin_scenes(p, chapter, items)
        if items and s.get("intro_card", True):
            behind = p["chapters"][k - 1]["id"] if k else chapter["id"]
            intro = {"type": "intro", "title": p["name"], "subtitle": chapter["name"],
                     "images": _best_moments(p, d, behind)}
            if chapter.get("intro_audio"):
                intro["audio"] = d / "audio" / chapter["intro_audio"]
                intro["narration"] = chapter.get("intro_text") or chapter["name"]
            items = [intro] + items
        if k == 0:
            if opening is None:
                opening = _hook_items_readonly(p, d)
            if opening:
                items = list(opening) + items  # the hook rides inside chapter 1's piece, ahead of its title card
        return {"chapter": chapter, "items": items}

    def timed(ch):
        """The chapter's entries and computed length, from its items; False when a strip scrolls it."""
        entries, t = [], 0.0
        for it in ch["items"]:
            if it.get("type") == "strip":
                return None
            if it.get("type") == "intro":
                t += video.intro_seconds(_audio_len(it.get("audio")), s)
                continue
            dur = video.scene_seconds(_audio_len(it.get("audio")), it.get("narration", ""), s, len(it["images"]))
            srcs = it.get("image_src") or ["" for _ in it["images"]]
            for (off, shot), file in zip(video.shot_offsets(dur, it.get("bubbled"), len(it["images"])), srcs):
                entries.append([round(t + off, 3), round(shot, 3), file])
            t += dur
        return entries, t

    parts_meta = out.get("parts") or [{"seconds": None, "first": names[0] if names else "",
                                       "last": names[-1] if names else ""}]
    parts, start = [], 0
    for meta in parts_meta:
        try:
            a = names.index(meta.get("first"), start)
        except ValueError:
            a = start
        try:
            b = names.index(meta.get("last"), a)
        except ValueError:
            b = len(names) - 1
        entries, chs, t = [], [], 0.0
        for k in range(a, b + 1):
            if k >= len(p["chapters"]):
                break
            cid = p["chapters"][k]["id"]
            if cid not in pieces:  # not in this render (a notice-only chapter, or never rendered)
                continue
            ch = build(k)
            piece_secs = pieces[cid][0]
            got = timed(ch)
            stale = False
            if got is not None:
                centries, computed = got
                scale = piece_secs / computed if computed > 0.05 else 1.0
                stale = abs(scale - 1.0) > 0.02  # its items no longer time like the render did
                if abs(scale - 1.0) > 0.001:
                    centries = [[round(x[0] * scale, 3), round(x[1] * scale, 3), x[2]] for x in centries]
                entries += [[round(x[0] + t, 3), x[1], x[2]] for x in centries]
            chs.append({"id": cid, "name": ch["chapter"]["name"], "t": round(t, 3),
                        "seconds": round(piece_secs, 3), "stale": stale})
            t += piece_secs
        parts.append({"seconds": meta.get("seconds") or round(t, 1), "entries": entries, "chapters": chs})
        start = b + 1
    return {"parts": parts}


def run_video(job):
    """Render chapter by chapter (reusing chapters already made, see video.render_chapters), then
    join them into one video or several parts. A "preview" job (the Video stage's Test render) is a
    quick look at the rendering: saved as 'preview - <chapters>' in the output folder, and the real
    video isn't touched. preview_seconds caps it to the first so-many seconds; preview_audio keeps
    the voice (and music) on."""
    pid = job["project"]
    p = store.load(pid)
    d = store.project_dir(pid)
    chapters = _chapters(job, p)
    preview = bool(job["options"].get("preview"))
    prev_audio = preview and bool(job["options"].get("preview_audio"))
    seconds = float(job["options"].get("preview_seconds") or 0) if preview else 0
    doing = "Test render" if preview else "Rendering video"
    # a test render can stop at the first so-many seconds: _preview_scope says how many scene items
    # of each chapter that is, so the plan is capped — and, with sound on, only their lines are voiced
    keep, heads = _preview_scope(p, chapters, seconds) if seconds else (None, None)
    scope = heads if (prev_audio and heads is not None) else _line_panels(job, p)
    # a scene with a line to say never goes in silent: narration lines Voice hasn't voiced yet (it was
    # skipped, stopped early or the chapter was written again after) get their voice now; lines voiced
    # from your own recording keep it (a silent test render voices nothing on purpose)
    unvoiced = [] if preview and not prev_audio else [x for x in scope
                if (x.get("narration") or "").strip() and not audio_done(x, d) and not from_recording(x, d)]
    if unvoiced:
        (d / "audio").mkdir(exist_ok=True)

        def vreport(i, n):
            job["message"] = f"Rendering video: voicing the lines without one first ({i}/{n})"
        _voice_lines(job, p, d, unvoiced, vreport)
    made = _voice_intros(job, p, d) if not preview or prev_audio else 0
    if unvoiced or made:
        p = store.load(pid)  # the lines' new audio files are saved on them
    opening = _video_hook(job, p, d, voice=not preview or prev_audio)
    plan, not_scrolling = _video_plan(job, p, d, chapters, doing)
    if opening and plan[0]["id"] == p["chapters"][0]["id"]:
        # chapter 1's own opening scenes: the hook's lines, then the title card, then scene 1 — one
        # stretch of video, no chapter break (a render of later chapters doesn't start at 0, no hook)
        plan[0]["items"][:0] = opening
        plan[0]["weight"] += sum(sf.info(str(it["audio"])).duration for it in opening if it.get("audio")) or 30.0
    if preview:
        if keep:  # the first ~seconds of scenes only (a chapter past the budget drops out, card and all)
            for ch in plan:
                # the hook rides inside chapter 1's items — it counts toward the capped preview's budget
                n, capped = keep.get(ch["id"], 0), []
                for it in ch["items"]:
                    if it.get("type") == "intro":
                        if n:
                            capped.append(it)
                    elif n:
                        if it.get("type") == "strip":
                            it = {**it, "scenes": it.get("scenes", [])[:n]}
                            n = 0
                        else:
                            n -= 1
                        capped.append(it)
                ch["items"] = capped
            plan = [ch for ch in plan if ch["items"]]
        if not prev_audio:  # no voice anywhere: the scenes' lines, the strip's scenes, the title card's
            for ch in plan:
                for it in ch["items"]:
                    it["audio"] = None
                    for sc in it.get("scenes") or []:
                        sc["audio"] = None
    how = {"note": ""}

    def prog(f):
        job["progress"] = f
        job["message"] = f"{doing}{how['note']}: {int(f * 100)}%"
    s = p["settings"]  # joining a second of video, as a share of drawing one (for the bar)
    join_cost = estimates.seconds_per_unit("join") / (
        estimates.seconds_per_unit(estimates.key("video", s)) * int(s.get("fps") or 30))
    tracks = music.tracks(p) if s.get("background_music") and (not preview or prev_audio) else []
    bed = (lambda seconds: (music.playlist(p, seconds, d / "render" / "music"), float(s.get("music_volume", 0.25)))
           ) if tracks else None
    parts = ((lambda seconds: [(re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", f"preview - {_output_stem(p, chapters)}"), list(range(len(plan))))])
             if preview else (lambda seconds: _video_parts(p, plan, chapters, seconds)))
    # a preview's pieces go in their own folder: a silent piece's signature differs from the voiced
    # one's, and sharing render/ would have _clean_cache delete the real chapter pieces
    result = video.render_chapters(plan, parts, d / "output",
                                   d / "render" / "preview" if preview else d / "render", s,
                                   prog, lambda: job["cancel"], status=lambda note: how.update(note=f" ({note})"),
                                   between=lambda: _check(job), join_cost=join_cost, music=bed,
                                   fresh=job["mode"] == "redo")
    job["join_time"] = result["join_time"]  # left out of the drawing speed _learn_speed takes from this step
    estimates.learn("join", result["joined"], result["join_time"])
    outs = result["parts"]
    if preview:
        def keep(proj):
            proj["preview"] = {"video": f"output/{outs[0]['video'].name}", "time": time.time(),
                               "seconds": round(outs[0]["seconds"], 1)}
        store.update(pid, keep)
        about = f"the first ~{int(seconds)} s" if seconds else "the whole video"
        sound = "with voice" if prev_audio else "silent"
        job["note"] = f"Test render saved as {outs[0]['video'].name} ({about}, {sound})"
        return
    def apply(proj):
        proj["output"] = {
            "video": f"output/{outs[0]['video'].name}", "srt": f"output/{outs[0]['srt'].name}", "time": time.time(),
            "parts": [{"video": f"output/{o['video'].name}", "srt": f"output/{o['srt'].name}",
                       "chapters": f"output/{o['chapters'].name}", "seconds": round(o["seconds"], 1),
                       "first": o["first"], "last": o["last"]} for o in outs]}
    store.update(pid, apply)
    try:  # the thumbnail says which chapters the video covers: drawn again when it was others
        drawn = youtube.refresh_badges(store.load(pid))
        if drawn:
            store.update(pid, lambda q: youtube.keep_drawn(q["youtube"], drawn))
    except (OSError, RuntimeError) as e:
        _add_note(job, f"The thumbnail's chapters couldn't be updated: {e}")
    shorts = []
    if s.get("shorts"):  # (the video is saved by now: stopping here, or a problem, doesn't lose it)
        started, held = time.time(), job.get("paused_for", 0.0)
        try:
            shorts = _make_shorts(job, store.load(pid), d)
        except InterruptedError:
            raise
        except (OSError, RuntimeError) as e:
            _add_note(job, f"The Shorts couldn't be made: {e}")
        # (left out of the video's drawing speed, as the joining is)
        job["join_time"] += time.time() - started - (job.get("paused_for", 0.0) - held)
    plugins.emit("video_rendered", project=store.load(pid), parts=[o["video"] for o in outs], shorts=shorts)
    notes = []
    names = dict(zip((c["id"] for c in p["chapters"]), chapterfiles.folder_names([c["name"] for c in p["chapters"]])))

    def sorting(k, n, name):
        job["progress"] = k / n
        job["message"] = f"Saving each chapter's folder: {name} ({k + 1}/{n})"
        _check(job)
    try:  # (the video is saved by now: a full disk here doesn't lose it)
        chapterfiles.save(plan, [names[ch["id"]] for ch in plan], result["pieces"], d / "output" / "chapters", bed,
                          [str(tracks), s.get("music_volume", 0.25)] if tracks else None, sorting, lambda: job["cancel"])
        notes.append("Each chapter's files are in the output folder's chapters folder")
    except InterruptedError:
        raise
    except (OSError, RuntimeError) as e:
        notes.append(f"The chapters' own folders couldn't all be saved: {e}")
    if result["reused"]:
        notes.append(f"Reused {result['reused']} chapter{'s' if result['reused'] != 1 else ''} already rendered, "
                     f"made {result['made']}")
    if len(outs) > 1:
        notes.append(f"Saved as {len(outs)} parts")
    if shorts:
        notes.append(f"Cut into {len(shorts)} Shorts of up to {int(s['shorts'])} seconds (the output folder's shorts folder), all in portrait")
    if captions.style_of(s):
        notes.append("With captions")
    if tracks:
        notes.append(f"With background music ({len(tracks)} track{'s' if len(tracks) != 1 else ''})")
    elif s.get("background_music"):
        notes.append("Background music is on, but the project has no tracks yet: add them in the Video stage's panel → Background music")
    if not_scrolling:
        notes.append("Shown as scenes instead of scrolling (detect panels again to scroll): "
                     + ", ".join(not_scrolling[:5]) + (" …" if len(not_scrolling) > 5 else ""))
    _add_note(job, ". ".join(notes))  # (after the notes of Make the recap's earlier steps)


def run_editors(job):
    """Export the chapters as a timeline for video editors (Settings: editor_export; see editors.export)."""
    pid = job["project"]
    p = store.load(pid)
    d = store.project_dir(pid)
    chapters = _chapters(job, p)
    kind = p["settings"].get("editor_export", "resolve")
    doing = f"Exporting for {editors.KINDS.get(kind, kind)}"
    plan, not_scrolling = _video_plan(job, p, d, chapters, doing)
    how = {"note": ""}

    def prog(f):
        job["progress"] = f
        job["message"] = f"{doing}{how['note']}: {int(f * 100)}%"
    whole = len(chapters) == len(p["chapters"])
    name = p["name"] if whole else f"{p['name']}: {plan[0]['name']}" + (
        f" to {plan[-1]['name']}" if len(plan) > 1 else "")
    result = editors.export(plan, kind, _output_stem(p, chapters), name, d / "output", d / "editors", p["settings"],
                            prog, lambda: job["cancel"], status=lambda note: how.update(note=f" ({note})"),
                            between=lambda: _check(job))

    def apply(proj):
        proj["editors"] = {"file": f"output/{result['file'].name}", "srt": f"output/{result['srt'].name}",
                           "kind": kind, "time": time.time(), "size": result["size"],
                           "seconds": round(result["seconds"], 1), "clips": result["clips"],
                           "first": plan[0]["name"], "last": plan[-1]["name"]}
    store.update(pid, apply)
    notes = [f"Saved {result['file'].name} ({result['size'] / 1e9:.1f} GB)" if result["size"] >= 1e9
             else f"Saved {result['file'].name} ({max(1, round(result['size'] / 1e6))} MB)"]
    if result["reused"]:
        notes.append(f"Reused {result['reused']} chapter{'s' if result['reused'] != 1 else ''} already rendered "
                     f"for editors, made {result['made']}")
    if not_scrolling:
        notes.append("Shown as scenes instead of scrolling (detect panels again to scroll): "
                     + ", ".join(not_scrolling[:5]) + (" …" if len(not_scrolling) > 5 else ""))
    job["note"] = ". ".join(notes)


def _scrolls(settings, pages) -> bool:
    """Whether a chapter's video scrolls down its strip (the script is then written to follow
    the scroll): a webtoon, set to scroll in the project, with the app's video style on Automatic."""
    return (settings.get("video_style", "auto") == "auto" and settings.get("webtoon_video", "scroll") == "scroll"
            and _is_webtoon(settings, pages))


def _is_webtoon(settings, pages) -> bool:
    layout = settings.get("layout", "auto")
    if layout == "auto":
        return panels.is_webtoon([(x["w"], x["h"]) for x in pages])
    return layout == "webtoon"


def _merge(pid, field, values: dict, clear_audio=False, mark=None):
    def apply(proj):
        for panel in proj["panels"]:
            if panel["id"] in values:
                v = values[panel["id"]]
                panel[field] = script.colloquial(v, proj["settings"]) if field == "narration" else v
                if mark:
                    panel[mark] = True
                if clear_audio:
                    panel["audio"], panel["duration"] = None, 0.0
    store.update(pid, apply)


def run_scan(job):
    """Find the characters in the job's chapters and keep the groups for the user to review."""
    p = store.load(job["project"])
    record = _scan(job, p, [c["id"] for c in _chapters(job, p)])
    n = sum(1 for g in record["groups"] if g["size"] >= 3)
    job["note"] = (f"Found {n} characters (and {len(record['groups']) - n} small groups). "
                   "Review them at the Characters stage." if record["groups"] else "No characters were found.")


def _scan(job, p, chapters) -> dict:
    """Scan these chapters; the new record replaces the project's last scan."""
    pid = p["id"]

    def report(fraction, message):
        job.update(progress=fraction, message=message)

    record = charscan.scan(p, chapters, p["settings"].get("use_gpu", True), lambda: _check(job), report)

    def apply(proj):
        old = (proj.get("scan") or {}).get("id")
        if old:  # the previous scan's snapshots
            for f in (store.project_dir(pid) / "scan").glob(f"{old}_*"):
                f.unlink(missing_ok=True)
        proj["scan"] = record
    store.update(pid, apply)
    return record


# Finding characters (Make the recap, before the script): the narrator writes better knowing who is who
SCAN_FIRST = 5  # chapters scanned, as the scan dialog does by default: the main cast shows up early


def _to_write(project, chapters, missing=True) -> list[str]:
    """The chapters (all when None) whose script the next Write script would write, in project order."""
    chosen = set(chapters or [c["id"] for c in project["chapters"]])
    todo = {g[0]["chapter"] for g in scenes.groups(project["panels"]) if not (missing and script_done(g[0]))}
    return [c["id"] for c in project["chapters"] if c["id"] in chosen and c["id"] in todo]


def characters_to_scan(project, chapters, missing=True) -> list[str]:
    """What Finding characters scans: in a project never scanned and with no named characters, the chapters
    whose script is about to be written (the first SCAN_FIRST, or all as its settings say). Nothing otherwise
    (Scan again is at the Characters stage), or when it's turned off. Characters a plugin preloaded (with a source,
    such as AniList through Find the series) don't count: the scan's groups are matched to them, by their pictures
    and by the writer's names."""
    s = project["settings"]
    if (not s.get("find_characters", True) or project.get("scan")
            or any((c.get("name") or "").strip() and not c.get("source") for c in project["characters"])):
        return []
    todo = _to_write(project, chapters, missing)
    return todo if s.get("characters_chapters") == "all" else todo[:SCAN_FIRST]


def _add_note(job, note: str):
    job["note"] = ". ".join(x for x in (job.get("note"), note) if x)


def _open_groups(project) -> int:
    """Scanned characters still to review (as the review page counts them: small groups aside)."""
    groups = (project.get("scan") or {}).get("groups", [])
    return sum(1 for g in groups if g["status"] == "open" and g["size"] >= naming.MIN_SIZE)


def run_characters(job):
    """Before the script: scan a project that's never been scanned (characters_to_scan) and suggest names. Then,
    as the project's settings say, wait while the scan has characters to review, once per scan, until each is
    added or ignored (Resume writes the script without them); or trust the suggestions and go on."""
    pid = job["project"]
    p = store.load(pid)
    missing = job["mode"] == "missing"
    if not p["settings"].get("find_characters", True):
        return _nothing_to_do(job, "turned off in the project's settings")
    if not _to_write(p, job["chapters"], missing):
        return _nothing_to_do(job, "every chapter has its script")
    chapters = characters_to_scan(p, job["chapters"], missing)
    if chapters and not charscan.installed():
        _add_note(job, "Characters weren't looked for: download the character scan (the Characters stage) and Make "
                       "the recap finds them first")
        return _nothing_to_do(job, "the character scan isn't downloaded")
    trust = p["settings"].get("characters_review") == "trust"
    if chapters:
        started, paused = time.time(), job.get("paused_for", 0.0)
        _scan(job, p, chapters)
        estimates.learn(estimates.key("scan", p["settings"]),
                        sum(1 for x in p["panels"] if x["chapter"] in chapters and x.get("enabled", True)),
                        time.time() - started - (job.get("paused_for", 0.0) - paused))
        if _open_groups(store.load(pid)):
            try:
                _suggest_names(job, store.load(pid))
            except (Cancelled, InterruptedError):
                raise
            except Exception as e:  # the review works without suggestions
                traceback.print_exc()
                _add_note(job, f"Names weren't suggested ({e})")
        if trust:
            added = _trust_names(pid)
            _add_note(job, f"Added {added} character{'s' if added != 1 else ''} as suggested (check them at the "
                           "Characters stage)" if added else "No names were suggested to add")
    if not trust:
        _characters_hold(job)


def _trust_names(pid) -> int:
    """The suggestions taken as they are, as Add all suggested does: each named group, biggest first, becomes a
    character or joins the one with its name (or the listed one it was matched to); extras are ignored, and
    groups without a name stay for the review. The scan isn't waited for after. Returns characters added."""
    from . import server  # (loaded by then: it runs the jobs)
    p = store.load(pid)
    before = len(p["characters"])
    listed = {c["id"]: c["name"] for c in p["characters"]}
    items = []
    for g in sorted((g for g in p["scan"]["groups"] if g["status"] == "open" and g.get("suggestion")),
                    key=lambda g: -g["size"]):
        sug = g["suggestion"]
        if sug.get("extra"):
            server.scan_ignore(pid, g["id"])
        elif sug.get("name") or sug.get("character") in listed:
            items.append({"group": g["id"], "name": sug.get("name") or listed[sug["character"]],
                          **{k: sug.get(k) or "" for k in ("gender", "aliases", "description")}})
    if items:
        server.scan_add_named(pid, items)

    def apply(q):
        q["scan"]["held"] = True
    store.update(pid, apply)
    return len(store.load(pid)["characters"]) - before


def _characters_hold(job):
    """Wait before the script while the scan has characters to review. Scan again and Suggest names pressed
    meanwhile are done by this job (ask_waiting), which then waits again."""
    pid = job["project"]
    p = store.load(pid)
    if not _open_groups(p) or (p.get("scan") or {}).get("held"):
        return
    trouble = ""
    while n := _open_groups(store.load(pid)):
        job["waiting_for"] = "characters"
        try:
            pause_for(job, f"Paused before the script: the character scan found {n} character{'s' if n != 1 else ''} "
                           "to review. Add or ignore each one (Review characters) and the script is written, or "
                           f"Resume to write it now.{trouble}",
                      until=lambda: not _open_groups(store.load(pid)) or bool(job.get("asked")))
        finally:
            job.pop("waiting_for", None)
        asked = job.pop("asked", None)
        if not asked:  # resumed, or each one added or ignored
            break
        trouble = _do_asked(job, asked)

    def apply(q):  # not asked again for this scan
        if q.get("scan"):
            q["scan"]["held"] = True
    store.update(pid, apply)


def ask_waiting(job, steps, chapters) -> bool:
    """Scan again or Suggest names, pressed while Make the recap waits for the scan's characters to be reviewed:
    the waiting job does them (the app runs one job at a time, and this one holds the project), then waits
    again. False when the job isn't waiting for that, or for other steps."""
    if (job.get("status") != "paused" or job.get("waiting_for") != "characters"
            or not steps or not set(steps) <= {"scan", "names"}):
        return False
    job["asked"] = {"scan": "scan" in steps, "names": "names" in steps, "chapters": chapters}
    return True


def _do_asked(job, asked) -> str:
    """What ask_waiting passed on; returns a sentence for the next pause when it failed (the review works
    without it, so the job goes on waiting)."""
    pid, what = job["project"], "Scanning"
    try:
        if asked["scan"]:
            p = store.load(pid)
            record = _scan(job, p, asked["chapters"] or [c["id"] for c in p["chapters"]])
            if not record["groups"]:
                return " The scan found no characters."
        what = "Suggesting names"
        if asked["names"] and _open_groups(store.load(pid)):
            named, total, label = _suggest_names(job, store.load(pid))
            return f" {label} suggested names for {named} of {total} groups."
    except (Cancelled, InterruptedError):
        raise
    except Exception as e:
        traceback.print_exc()
        return f" {what} failed: {e}"
    return ""


def stop_paused(job, seconds: float = 5.0) -> bool:
    """Cancel a paused job so something else can run (Suggest names while Make the recap waits for Claude Code's
    login). It's only waiting, so it ends at once, with nothing lost: running it again carries on from there."""
    if job.get("status") != "paused":
        return False
    job["cancel"] = True
    end = time.time() + seconds
    while job["status"] in ACTIVE and time.time() < end:
        time.sleep(0.1)
    return job["status"] not in ACTIVE


def run_names(job):
    """Ask the script's writer to suggest names for the scan's open groups (see naming.py); the user accepts
    them on the review cards."""
    p = store.load(job["project"])
    _check(job)
    named, total, label = _suggest_names(job, p)
    job["note"] = (f"{label} suggested names for {named} of {total} groups. "
                   "Review them at the Characters stage.")


def _suggest_names(job, p) -> tuple[int, int, str]:
    """Fill in the scan's open groups' suggestions: (how many got a name, how many were asked about, by whom)."""
    pid = p["id"]
    report = lambda fraction, message: job.update(progress=fraction, message=message)  # noqa: E731
    ask = _agent_ask(job, p, "names")
    if ask:  # one agent answers (Claude Code, Antigravity or Grok)
        try:
            sid, found, label = naming.suggest(p, report, ask=ask)
        except BaseException:
            ask.close(ok=False)
            raise
        ask.close(ok=True)
    else:
        sid, found, label = naming.suggest(p, report)

    def apply(proj):
        rec = proj.get("scan") or {}
        if rec.get("id") != sid:  # scanned again meanwhile: these groups are gone
            return
        for g in rec["groups"]:
            if g["id"] in found and g["status"] == "open":
                g["suggestion"] = found[g["id"]]
    store.update(pid, apply)
    return sum(1 for x in found.values() if x["name"] or x["character"]), len(found), label


def run_title(job):
    """After the script (Make the recap, when the project's settings say so; or Suggest again at Publish):
    the packaging's writer suggests the YouTube title, the thumbnail's pictures and marks and the Search
    packaging research in one request (youtube.suggest), the thumbnail is drawn, and then redrawn with AI
    when the project says so. In Make the recap a failure is only noted: the recap goes on without one;
    a failed redraw is only noted either way."""
    pid = job["project"]
    p = store.load(pid)
    alone = job["steps"] == ["title"]
    if not alone and not p["settings"].get("suggest_title", True):
        return _nothing_to_do(job, "turned off in the project's settings")
    if job["mode"] == "missing" and p.get("youtube"):
        return _nothing_to_do(job, "one was suggested already (Suggest again at Publish)")
    try:
        found = _suggest_title(job, p)
    except (Cancelled, InterruptedError):
        raise
    except Exception as e:
        if alone:
            raise
        traceback.print_exc()
        return _add_note(job, f"No title was suggested ({e})")
    byid = {x["id"]: x for x in p["panels"]}
    drawn = youtube.draw(p, [byid[i] for i in found["pictures"]], found["marks"], found["text"])

    def keep(q):
        old = q.get("youtube") or {}  # (your own picture, and which one is used, outlast a new suggestion)
        q["youtube"] = youtube.keep_drawn({k: v for k, v in found.items() if k != "seo"}
                                          | {k: old[k] for k in ("custom", "use") if old.get(k)}, drawn)
        if found.get("seo"):
            q["seo"] = {**found["seo"], "created": time.time()}
    store.update(pid, keep)
    if p["settings"].get("redraw_thumbnail"):
        job["message"] = "Redrawing the thumbnail with AI"
        try:
            ai = youtube.redraw(store.load(pid))
        except Exception as e:  # the title and drawn thumbnail stand: only noted, even when suggested alone
            traceback.print_exc()
            return _add_note(job, f"The thumbnail wasn't redrawn with AI ({e})")
        store.update(pid, lambda q: youtube.settle(q["youtube"], ai=ai))
    if (found.get("seo") or {}).get("review_problem"):
        _add_note(job, f"The draft wasn't looked over a second time ({found['seo']['review_problem']})")


def _agent_ask(job, p, kind):
    """The chapter-agent asker for a helper task (names, title, translate) when its writer is an agent
    (Claude Code or Antigravity), else None so naming._ask answers — which is also when Settings gives the
    task its own writer (the packaging ask's writer is an API one, so it never comes here then)."""
    from . import claude_code
    s = p["settings"]
    if not claude_code.agent_writer({**s, "llm_provider": naming._provider(s, "seo" if kind == "title" else "helper")}):
        return None
    return {"names": claude_code.NameAsker, "title": claude_code.TitleAsker,
            "translate": claude_code.TranslateAsker, "hook": claude_code.HookAsker}[kind](job, p)


def _suggest_title(job, p) -> dict:
    label = naming.writer_label(p["settings"], "seo")
    job["message"] = f"Researching the title and packaging with {label}"

    def between():
        _check(job)
        job.update(progress=0.5, message=f"{label} is editing its own draft of the packaging")
    ask = _agent_ask(job, p, "title")
    if not ask:
        return youtube.suggest(p, between=between)
    try:
        found = youtube.suggest(p, ask=ask, between=between)
    except BaseException:
        ask.close(ok=False)
        raise
    ask.close(ok=True)
    return found


def _make_shorts(job, p, d) -> list[Path]:
    """The finished video's parts as Shorts, always in portrait: a landscape project's chapters are drawn again
    upright first (kept in render/shorts, so only changed ones are drawn the next time), then cut. Returns them,
    and saves them on the project."""
    s = p["settings"]
    parts = [x for x in (p.get("output") or {}).get("parts") or [] if (d / x["video"]).is_file()]
    if not parts:
        raise RuntimeError("Make the video first: the Shorts are cut from its chapters.")
    upright = {**p, "settings": {**s, "orientation": "portrait", "shorts": int(s.get("shorts") or 0) or 60}}
    look = upright["settings"]
    names = [c["name"] for c in p["chapters"]]
    tracks = music.tracks(p) if s.get("background_music") else []
    bed = (lambda seconds: (music.playlist(p, seconds, d / "render" / "music"), float(s.get("music_volume", 0.25)))
           ) if tracks else None
    already = s.get("orientation") == "portrait"  # (then the video's own chapters are the ones to cut)
    work = d / "render" if already else d / "render" / "shorts"
    made = []
    for k, part in enumerate(parts):
        def tell(what, f, k=k):
            job["progress"] = (k + f) / len(parts)
            job["message"] = f"Making the Shorts: {what}{f', part {k + 1} of {len(parts)}' if len(parts) > 1 else ''}"

        tell("getting the pictures ready", 0.0)
        if part["first"] not in names or part["last"] not in names:
            raise RuntimeError("The video's chapters have changed since it was made: make the video again first.")
        chapters = p["chapters"][names.index(part["first"]):names.index(part["last"]) + 1]
        plan, _ = _video_plan(job, upright, d, chapters, "Making the Shorts", prune=False)
        stem = Path(part["video"]).stem
        result = video.render_chapters(plan, lambda seconds: [("whole", list(range(len(plan))))], work / "whole", work, look,
                                       lambda f: tell(f"drawing in portrait, {int(f * 100)}%", 0.8 * f),
                                       lambda: job["cancel"], between=lambda: _check(job), music=bed,
                                       fresh=job["mode"] == "redo" and not already)
        whole = result["parts"][0]
        try:
            made += video.make_shorts(whole, look, lambda f: tell(f"cutting, {int(f * 100)}%", 0.8 + 0.2 * f),
                                      lambda: job["cancel"], stem, d / "output" / "shorts")
        finally:
            for x in ("video", "srt", "wav", "chapters"):
                whole[x].unlink(missing_ok=True)

    def keep(proj):
        proj["output"].update(shorts=[f"output/shorts/{x.name}" for x in made], shorts_portrait=True,
                              shorts_time=time.time())
    store.update(p["id"], keep)
    return made


def run_shorts(job):
    """The Shorts tab's Make the Shorts: the finished video's Shorts, without making the video again."""
    pid = job["project"]
    made = _make_shorts(job, store.load(pid), store.project_dir(pid))
    job["note"] = f"Made {len(made)} Short{'s' if len(made) != 1 else ''} in portrait: they're in the output folder's shorts folder"


def run_seo(job):
    """Publish → Search packaging's own button: the research rides in the title suggestion's one request
    now (youtube.suggest answers both), so run that — it also refreshes the suggestion and thumbnail."""
    job["steps"], job["mode"] = ["title"], "redo"
    run_title(job)
    job["note"] = "The packaging is at Publish → Search packaging"


RUNNERS = {"panels": run_panels, "ocr": run_ocr, "translate": run_translate, "characters": run_characters,
           "script": run_script,
           "title": run_title, "audio": run_audio, "voicecheck": run_voicecheck, "enhance": run_enhance, "video": run_video,
           "scan": run_scan, "editors": run_editors, "voiceover": run_voiceover, "package": run_package,
           "credits": run_credits, "names": run_names, "boxes": run_boxes, "download": run_download,
           "seo": run_seo, "shorts": run_shorts, "hook": run_hook}
