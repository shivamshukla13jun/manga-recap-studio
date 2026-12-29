"""Reels (the Reels tab): the best moments of the finished video as upright Shorts, TikToks or Reels.

A writer picks them: Gemini watches the video itself (a small copy, sent through its Files API) with the list of
scenes and their times; the others, which don't take video, get the same list with the scenes' pictures. Either way
the answer is scene numbers, never seconds, so a reel starts and ends on a line and shows that line's own pictures.
The reel is then drawn again upright from those scenes (pipeline.run_reels), not cut out of the wide video.

The music under them is one of the beats made here (phonk: cowbell, sliding bass, hard drums), which are nobody
else's recording, or a track of yours.
"""
import logging
import re
import subprocess
import time
import uuid
from pathlib import Path

import numpy as np
import requests
import soundfile as sf

from . import cloud, naming, scenes, store, video, youtube

log = logging.getLogger("recap.reels")

# The model each service picks moments with: Gemini Helium, and what stands beside it at the others
MODELS = {"gemini": "gemini-helium", "openrouter": "google/gemini-helium", "claude": "claude-sonnet-5-5"}
WRITERS = ("gemini", "claude", "openrouter", "mistral", "groq", "deepseek")
GEMINI = "https://generativelanguage.googleapis.com"
SHORTEST = 6.0   # seconds: less than this isn't a reel

SCHEMA = {
    "type": "object",
    "properties": {"moments": {"type": "array", "items": {
        "type": "object",
        "properties": {"first_scene": {"type": "integer"}, "last_scene": {"type": "integer"},
                       "title": {"type": "string"}, "why": {"type": "string"},
                       "hashtags": {"type": "array", "items": {"type": "string"}}},
        "required": ["first_scene", "last_scene", "title", "why", "hashtags"],
        "additionalProperties": False}}},
    "required": ["moments"],
    "additionalProperties": False,
}

INSTRUCTIONS = """You pick the moments of a narrated comic recap that work best as short upright videos (YouTube \
Shorts, Instagram Reels, TikTok) — the clips fans share as "MC badass" edits. You get the video's scenes, numbered, \
with their chapter, time and narration, and the video itself or the scenes' pictures.

Pick up to {count} moments for each chapter, best first within the chapter — the moments fans clip as "MC badass": \
{who} dominating a fight, revealing hidden strength, powering up, taking revenge, outsmarting or humiliating an \
enemy, or landing a cold, savage line. For each one:
- first_scene and last_scene: the scenes it runs over, one after another and in one chapter. Together they last at \
most {seconds} seconds (add up the times).
- It opens on something that stops the scroll: a threat, a reveal, a blow, a betrayal, a shocking line. A viewer who \
knows nothing of the story understands it, and it ends on a payoff or a cliffhanger, not halfway through a thought.
- Judge the pictures as well as the words: striking art, faces and action, not empty backgrounds or plain text.
- title: under 70 characters, a hook that sounds like the moment ("He stopped holding back", "They picked the wrong \
one"), not a recap label.
- why: one short sentence on what makes it work.
- hashtags: 3 to 5, without spaces.

A chapter with no strong moment of his can still offer a reveal or a cliffhanger; a chapter with neither is left \
out. Don't use a scene twice."""


def writer(settings: dict) -> str:
    """Who picks: the one chosen for reels, else the script writer when it can be asked here, else Gemini."""
    for name in (settings.get("reels_provider"), settings.get("llm_provider")):
        if name in WRITERS:
            return name
    return "gemini"


def model(provider: str) -> str:
    return MODELS.get(provider) or cloud.PROVIDERS[provider]["default_model"]


def label(settings: dict) -> str:
    provider = writer(settings)
    return f"{'Claude' if provider == 'claude' else cloud.PROVIDERS[provider]['name']} ({model(provider)})"


# ---- the finished video's scenes and their times -----------------------------------------------------

def _seconds(stamp: str) -> float:
    h, m, s = stamp.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def timeline(project: dict, part: dict) -> list[dict]:
    """The scenes in one part of the finished video, from its subtitles: [{"id" (the scene's first piece),
    "chapter", "name", "start", "end", "text"}]. A line changed since the video was made isn't in it."""
    try:
        srt = (store.project_dir(project["id"]) / part["srt"]).read_text(encoding="utf-8-sig")
    except (OSError, KeyError):
        return []
    cues = [(_seconds(a), _seconds(b), _plain(text)) for a, b, text in re.findall(
        r"(\d+:\d\d:\d\d[,.]\d+) --> (\d+:\d\d:\d\d[,.]\d+)[^\n]*\n(.*?)(?=\n\s*\n|\Z)", srt.replace("\r\n", "\n"), re.S)]
    names = [c["name"] for c in project["chapters"]]
    first = names.index(part["first"]) if part.get("first") in names else 0
    last = names.index(part["last"], first) if part.get("last") in names[first:] else len(names) - 1
    out, at = [], 0
    for c in project["chapters"][first:last + 1]:
        for g in scenes.all_groups([x for x in project["panels"] if x["chapter"] == c["id"]]):
            text = _plain(scenes.line_of(g).get("narration"))
            if not text or not any(x.get("enabled", True) for x in g):
                continue
            for k in range(at, len(cues)):  # a line can be split over several cues
                if not cues[k][2] or not text.startswith(cues[k][2]):
                    continue
                end = k
                while end + 1 < len(cues) and cues[end][2] != text and cues[end + 1][2] \
                        and " ".join(x[2] for x in cues[k:end + 2]) == text[:len(" ".join(x[2] for x in cues[k:end + 2]))]:
                    end += 1
                out.append({"id": g[0]["id"], "chapter": c["id"], "name": c["name"], "start": cues[k][0],
                            "end": cues[end][1], "text": text})
                at = end + 1
                break
    return out


def _listing(rows: list[dict]) -> str:
    clock = lambda t: f"{int(t // 60)}:{int(t % 60):02}"  # noqa: E731
    lines, chapter = [], None
    for n, r in enumerate(rows, 1):
        if r["chapter"] != chapter:
            chapter = r["chapter"]
            lines.append(f"\n{r['name']}")
        lines.append(f"Scene {n} [{clock(r['start'])}-{clock(r['end'])}, {r['end'] - r['start']:.0f} s]: {r['text']}")
    return "\n".join(lines).strip()


def tidy(data: dict, rows: list[dict], count: int, seconds: float, part: dict | None = None) -> list[dict]:
    """The writer's picks as moments: inside one chapter, no longer than asked, no scene twice, at most count for a
    chapter, in story order. The part's video is kept on each, for the card's Preview button."""
    out, used, per = [], set(), {}
    for m in data.get("moments") or []:
        try:
            a, b = int(m["first_scene"]) - 1, int(m["last_scene"]) - 1
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= a <= b < len(rows):
            continue
        b = max(i for i in range(a, b + 1) if rows[i]["chapter"] == rows[a]["chapter"])
        while b > a and rows[b]["end"] - rows[a]["start"] > seconds + 1:
            b -= 1
        r, length = rows[a], rows[b]["end"] - rows[a]["start"]
        if used & set(range(a, b + 1)) or length < SHORTEST or per.get(r["chapter"], 0) >= count:
            continue
        used |= set(range(a, b + 1))
        per[r["chapter"]] = per.get(r["chapter"], 0) + 1
        tags = [re.sub(r"[\s#]+", "", str(t)) for t in m.get("hashtags") or []]
        out.append({"id": uuid.uuid4().hex[:8], "chapter": r["chapter"], "name": r["name"],
                    **({"part": part["video"]} if part else {}),
                    "scenes": [x["id"] for x in rows[a:b + 1]], "start": round(r["start"], 2),
                    "seconds": round(length, 1), "title": _plain(m.get("title"))[:100] or r["name"],
                    "why": _plain(m.get("why"))[:300], "hashtags": ["#" + t for t in dict.fromkeys(tags) if t][:5]})
    return sorted(out, key=lambda m: m["start"])


# ---- asking ------------------------------------------------------------------------------------------

def _small_copy(src: Path, dst: Path, cancelled) -> None:
    """The video as Gemini needs it: it looks at about a frame a second, so 360p at 2 frames is plenty to send."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    code, err = video._run([video.find_ffmpeg(), "-y", "-loglevel", "error", "-i", str(src), "-vf", "fps=2,scale=-2:360",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-pix_fmt", "yuv420p", "-c:a", "aac",
                            "-ac", "1", "-b:a", "48k", "-movflags", "+faststart", str(dst)], cancelled)
    if code:
        raise RuntimeError(f"The video couldn't be made ready to send: {err[-300:]}")


def _checked(r) -> dict:
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400:
        err = data.get("error") if isinstance(data, dict) else None
        raise cloud._problem(r.status_code, (err or {}).get("message") or r.text[:300], r.headers)
    return data


def _watch(key: str, clip: Path, instructions: str, text: str, say, cancelled) -> dict:
    """Send the video to Gemini with one key (a sent file belongs to its key) and ask; the file is deleted after."""
    head = {"x-goog-api-key": key}
    say("sending the video to Gemini")
    start = requests.post(f"{GEMINI}/upload/v1beta/files", timeout=cloud.QUICK, json={"file": {"display_name": "recap"}},
                          headers={**head, "X-Goog-Upload-Protocol": "resumable", "X-Goog-Upload-Command": "start",
                                   "X-Goog-Upload-Header-Content-Length": str(clip.stat().st_size),
                                   "X-Goog-Upload-Header-Content-Type": "video/mp4"})
    _checked(start)
    with open(clip, "rb") as f:
        sent = _checked(requests.post(start.headers["X-Goog-Upload-URL"], data=f, timeout=cloud.TIMEOUT, headers={
            "X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"}))["file"]
    try:
        until = time.time() + 900
        while sent.get("state") != "ACTIVE":
            if sent.get("state") == "FAILED" or time.time() > until:
                raise RuntimeError("Gemini couldn't read the video. Try again.")
            if cancelled():
                raise InterruptedError("cancelled")
            say("Gemini is opening the video")
            time.sleep(3)
            sent = _checked(requests.get(f"{GEMINI}/v1beta/{sent['name']}", headers=head, timeout=cloud.QUICK))
        say("Gemini is watching the video (a few minutes)")
        data = _checked(requests.post(f"{GEMINI}/v1beta/interactions", headers=head, timeout=cloud.TIMEOUT, json={
            "model": model("gemini"), "store": False, "system_instruction": instructions,
            "input": [{"type": "video", "uri": sent["uri"], "mime_type": "video/mp4"}, {"type": "text", "text": text}],
            "response_format": {"type": "text", "mime_type": "application/json", "schema": SCHEMA}}))
    finally:
        try:
            requests.delete(f"{GEMINI}/v1beta/{sent['name']}", headers=head, timeout=cloud.QUICK)
        except requests.RequestException:
            pass  # (Google deletes it by itself after two days)
    said = "".join(c.get("text") or "" for step in data.get("steps") or [] if step.get("type") == "model_output"
                   for c in step.get("content") or [] if c.get("type") == "text")
    log.info("reels: Gemini's usage %s", data.get("usage"))
    return cloud._json(said)


def _ask_gemini(src: Path, work: Path, instructions: str, text: str, say, cancelled) -> dict:
    keys = cloud._keys("gemini")
    if not keys:
        raise RuntimeError("Add your Google Gemini key in Settings → Script writer first (or its keys reached their "
                           "daily limit), or pick another writer in the Reels tab's panel.")
    clip = work / f"watch-{uuid.uuid4().hex[:8]}.mp4"
    try:
        say("making a small copy of the video to send")
        _small_copy(src, clip, cancelled)
        for k, key in enumerate(keys):
            try:
                return _watch(key, clip, instructions, text, say, cancelled)
            except cloud.Problem as e:  # this key is refused or used up: the next one may do
                if e.kind not in ("key", "quota", "quota_day", "credit") or k == len(keys) - 1:
                    raise RuntimeError(f"Gemini: {e}") from e
            except requests.RequestException as e:
                raise RuntimeError(f"The connection to Gemini dropped ({type(e).__name__}). Try again.") from e
    finally:
        clip.unlink(missing_ok=True)


def _ask_other(project: dict, provider: str, instructions: str, text: str, rows: list[dict]) -> dict:
    """A writer that takes no video: the scenes' pictures instead, numbered like the scenes."""
    s = {**project["settings"], "seo_provider": provider, "seo_model": model(provider)}
    d, by_id = store.project_dir(project["id"]), {x["id"]: x for x in project["panels"]}
    per = youtube.COLS * youtube.ROWS
    most = (naming._max_images(s, "seo") or 12) * per
    blocks = [{"type": "text", "text": text}]
    for k in range(0, min(len(rows), most), per):
        sheet = [by_id[r["id"]] for r in rows[k:k + per]]
        blocks += [{"type": "text", "text": f"The pictures of scenes {k + 1} to {k + len(sheet)}:"},
                   {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                "data": youtube._sheet(d, sheet, k + 1)}}]
    return naming._ask(s, instructions, blocks, SCHEMA, "recap_reels", task="seo")


def find(project: dict, say=lambda text: None, cancelled=lambda: False) -> list[dict]:
    """The best moments of the finished video, chapter by chapter; one request for each part of it."""
    s, d = project["settings"], store.project_dir(project["id"])
    out = project.get("output") or {}
    parts = [x for x in out.get("parts") or [] if (d / x["video"]).is_file()]
    if not parts:
        raise RuntimeError("Make the video first: the moments are picked from the finished one.")
    count, seconds = int(s.get("reels_count") or 2), float(s.get("reels_seconds") or 60)
    lang = (s.get("narration_language") or "").strip()
    written = ("Hinglish: Hindi in Latin letters, as its viewers type it" if lang.lower().startswith(("hindi", "hinglish"))
               else lang or "English")
    # name the lead when he's known ("the protagonist" in his character card, else the first named), so the
    # picker looks for his moments rather than any strong scene
    chars = project.get("characters") or []
    lead = next((c["name"] for c in chars if "protagonist" in (c.get("description") or "").lower()), None) \
        or next((c["name"] for c in chars if c.get("name") and not c.get("unnamed")), None)
    who = f"{lead}, the protagonist," if lead else "the protagonist"
    instructions = (INSTRUCTIONS.format(count=count, seconds=int(seconds), who=who)
                    + (youtube.SAFE if s.get("youtube_safe") else "")
                    + f"\n\nWrite the titles in {written}, and why in simple English.")
    provider, found = writer(s), []
    for part in parts:
        rows = timeline(project, part)
        if not rows:
            continue
        text = f'The recap of "{project["name"]}". Its scenes:\n\n{_listing(rows)}'
        data = (_ask_gemini(d / part["video"], d / "render" / "reels", instructions, text, say, cancelled)
                if provider == "gemini" else _ask_other(project, provider, instructions, text, rows))
        found += tidy(data, rows, count, seconds, part)
    if not found:
        raise RuntimeError("No moments came back. If the script changed since the video was made, make the video "
                           "again first; otherwise try again.")
    return found


# ---- the beats ---------------------------------------------------------------------------------------

RATE = 48000
# name: (beats a minute, the bass's root in Hz, the cowbell's line in semitones over it by half-beat; None rests)
BEATS = {
    "drift": ("Drift phonk", 140, 43.65, [0, None, 0, 3, None, 0, 7, None, 5, None, 3, 5, None, 3, 0, None]),
    "night": ("Night phonk (slower, darker)", 118, 38.89, [0, None, None, 1, 0, None, 5, None, 3, None, None, 1, 0, None, -2, None]),
    "rage": ("Rage phonk (fast)", 156, 46.25, [0, 0, None, 7, None, 6, 7, None, 0, 0, None, 3, None, 5, 3, 1]),
}


def beat(name: str, folder: Path) -> Path:
    """One of the made beats as a file, made once: about a minute and a half, an intro and then two sections in turn."""
    _, bpm, root, line = BEATS[name]
    out = folder / f"beat-{name}-1.wav"
    if out.exists():
        return out
    half = int(RATE * 30 / bpm)            # half a beat, in samples
    halves = int(96 * RATE / half) // 16 * 16
    mix = np.zeros(half * halves + RATE * 2, np.float32)
    noise = np.random.default_rng(7)
    t = lambda sec: np.arange(int(RATE * sec)) / RATE  # noqa: E731

    def add(at, wave, gain):
        mix[at:at + len(wave)] += (gain * wave).astype(np.float32)

    def cowbell(freq):
        x = t(0.28)
        two = np.sign(np.sin(2 * np.pi * freq * x)) + 0.7 * np.sign(np.sin(2 * np.pi * freq * 1.504 * x))
        return np.tanh(np.convolve(two, np.ones(5) / 5, "same")) * np.exp(-x * 13)

    def bass(freq, sec):
        x = t(sec)
        slide = freq * (1 + 0.5 * np.exp(-x * 28))
        return np.tanh(3.2 * np.sin(2 * np.pi * np.cumsum(slide) / RATE)) * np.exp(-x * 1.6) * np.minimum(1, (sec - x) * 60)

    x = t(0.32)
    kick = np.tanh(2.5 * np.sin(2 * np.pi * np.cumsum(46 + 150 * np.exp(-x * 34)) / RATE)) * np.exp(-x * 9)
    x = t(0.2)
    clap = np.diff(noise.normal(size=len(x) + 1)) * (np.exp(-x * 24) + 0.6 * np.exp(-np.abs(x - 0.012) * 300))
    x = t(0.05)
    hat = np.diff(noise.normal(size=len(x) + 2), 2) * np.exp(-x * 90)
    for k in range(halves):
        at, step, bar = k * half, k % 16, k // 8
        note = line[step]
        if note is not None:
            add(at, cowbell(root * 8 * 2 ** (note / 12)), 0.20)
            add(at + half * 3 // 4, cowbell(root * 8 * 2 ** (note / 12)), 0.05)  # its echo
        if bar < 2:
            continue  # (the intro: the cowbell alone)
        if step in (0, 3, 6, 8, 11) or (bar % 4 == 3 and step == 14):
            add(at, kick, 0.55)
        if step % 8 == 4:
            add(at, clap, 0.16)
        for j in range(2):
            add(at + j * half // 2, hat, 0.035 if j else 0.06)
        if step in (0, 6, 8, 14):
            low = [0, 0, 3, -2][bar % 4]
            add(at, bass(root * 2 ** (low / 12), half * (6 if step in (0, 8) else 2) / RATE), 0.34)
    mix = np.tanh(1.3 * mix)
    folder.mkdir(parents=True, exist_ok=True)
    sf.write(str(out), np.stack([mix, mix], 1) * 0.9, RATE, subtype="PCM_16")
    return out


def track(project: dict) -> dict | None:
    """The music under the reels, as music.playlist takes it, or None for none."""
    d, choice = store.project_dir(project["id"]), project["settings"].get("reels_music", "drift")
    if choice in BEATS:
        f = beat(choice, d / "reels")
        return {"file": f"reels/{f.name}", "seconds": sf.info(str(f)).duration}
    own = (project.get("reels") or {}).get("music")
    return own if choice == "own" and own and (d / own["file"]).is_file() else None


def louden(f: Path, cancelled=None) -> None:
    """Bring a reel to the loudness Shorts and Reels play at (the long video's narration is well under it)."""
    tmp = f.with_name(f.stem + ".louder.mp4")
    try:
        code, err = video._run([video.find_ffmpeg(), "-y", "-loglevel", "error", "-i", str(f), "-c:v", "copy", "-af",
                                f"loudnorm=I=-14:TP=-1.5:LRA=11,aresample={RATE}", "-c:a", "aac", "-b:a", "192k",
                                "-movflags", "+faststart", str(tmp)], cancelled)
        if code:
            raise RuntimeError(f"The reel's sound couldn't be evened out: {err[-300:]}")
        tmp.replace(f)
    finally:
        tmp.unlink(missing_ok=True)


def stem(moment: dict) -> str:
    """A reel's file name: its chapter and title, and its id, so two never share one."""
    name = store.folder_name(f"{moment['name']} - {moment['title']}")[:70].strip(" .-")
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", f"{name} {moment['id']}")
