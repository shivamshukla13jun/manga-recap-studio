"""A short series trailer (Publish → Series trailer): the writer drafts spoiler-free trailer
scripts — a hook line for the opening card and a handful of narration beats, each beat paired
with one of the story's pictures by number — and the chosen one renders like a chapter: the
card, the beats' pictures shown in turn with their lines spoken, the project's music under it
(pipeline.run_trailer).

A trailer sells the series, not the chapter: the premise, the hero and the stakes only — the
writer is told to keep every twist, secret and outcome out of it. Its pictures come from the
same candidates the thumbnail's do (narrated pieces, spread over the story), and its narration
follows the video's own voice and language.
"""
import hashlib
import json
import re
import unicodedata
from pathlib import Path

import soundfile as sf

from . import naming, store, tts, youtube

MAX_BEATS = 10   # a beat is one picture + its spoken line, a few seconds each
MIN_BEATS = 3

LINE = {
    "type": "object",
    "properties": {"narration": {"type": "string"}, "picture": {"type": "integer"}},
    "required": ["narration", "picture"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {"variants": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "hook": {"type": "string"},
            "lines": {"type": "array", "items": LINE},
        },
        "required": ["hook", "lines"],
        "additionalProperties": False}}},
    "required": ["variants"],
    "additionalProperties": False,
}

INSTRUCTIONS = """You write a trailer for a narrated recap series of a comic (a webtoon, manga or manhwa) — the \
short video that opens the series and makes a viewer start chapter one. You get what the series is about, the \
story as the narrator summarised it, its characters and numbered pictures from it.

Answer with two or three alternative trailers ("variants"). Each has:
- hook: the one line said over the opening card that sells the series — the premise as a question or a claim \
("A betrayed prince returns with the power that killed him").
- lines: 6 to 10 beats shown one after another. Each beat has "narration" — one or two spoken sentences \
setting up the premise, the main character and what's at stake — and "picture", the number (1 to N) of the \
picture that goes with it. The last beat ends on a tease — a lingering question or a hint — never a resolution.

Rules:
- Spoiler-free: the premise, the hero and the stakes only. No twists, secrets, character deaths or outcomes \
past the setup — nothing the first episodes wouldn't already tell.
- Each beat's picture shows what its line says: pick the most striking picture that fits it.
- Punchy spoken wording, the way recap trailers sound; 30 to 60 seconds of narration a variant."""


def spoken(text) -> str:
    """A line reviewed for the voice: stage directions, markup and unsayable symbols out, the rest
    made speakable. The writer's beats sometimes come back dressed for the page, not the voice —
    "*dramatic*", [beat], smiles, dashes — which the voice either reads aloud or trips on."""
    t = re.sub(r"\[[^\]]*\]|\{[^}]*\}|<[^>]*>", " ", str(text or ""))  # [stage directions] out
    t = re.sub(r"[*_`~#]+", "", t)  # emphasis and other markup
    t = t.replace("&", " and ").replace("…", ", ")
    t = re.sub(r"[–—]+|\s-\s", ", ", t)  # dashes read as a pause
    t = re.sub(r"[“”«»]", '"', t)
    # letters, numbers, combining marks (Hindi and other scripts read as written) and sentence
    # punctuation stay; every other symbol or control a voice trips on goes
    t = "".join(c if unicodedata.category(c)[0] in "LMN" or c in " ,.!?;:'\"()-" else " " for c in t)
    return re.sub(r"\s+([,.!?;:])", r"\1", re.sub(r"\s+", " ", t)).strip(" ,")


def suggest(project: dict, ask=None) -> list[dict]:
    """The writer's trailer scripts: [{"hook", "lines": [{"narration", "panel" (a piece's id)}], "seconds"}].
    ask(instructions, blocks) -> answer is for a writer not asked here (like youtube.suggest's)."""
    s = project["settings"]
    shown = youtube.candidates(project)
    if not shown:
        raise RuntimeError("There's nothing narrated to make a trailer from: write the script first.")
    max_images = naming._max_images(s)
    if max_images:
        shown = shown[:max_images * youtube.COLS * youtube.ROWS]
    instructions = INSTRUCTIONS + (youtube.SAFE if s.get("youtube_safe") else "") + youtube._language(s)
    data = ask(instructions, _content(project, shown)) if ask else naming._ask(
        s, instructions, _content(project, shown), SCHEMA, "series_trailer")
    number = {k + 1: x["id"] for k, x in enumerate(shown)}
    out = []
    for v in (data.get("variants") or [])[:3]:
        hook = spoken(youtube._clean(v.get("hook")))
        lines = [{"narration": spoken(youtube._paragraph(l.get("narration"))),
                  "panel": number.get(l.get("picture"))} for l in (v.get("lines") or []) if isinstance(l, dict)]
        lines = [l for l in lines if l["narration"] and l["panel"]][:MAX_BEATS]
        if hook and len(lines) >= MIN_BEATS:
            out.append({"hook": hook, "lines": lines,
                        "seconds": round(sum(len(l["narration"].split()) for l in lines) / 2.6, 1)})
    if not out:
        raise RuntimeError(f"{naming.writer_label(s)} gave no usable trailer script")
    return out


def voice(folder: Path, s: dict, text: str) -> Path | None:
    """A trailer line's voice file, made once and kept: the wav's name is a hash of what is said and the
    voice it's said in, so re-rendering (or a second variant sharing a line) doesn't voice it again."""
    text = spoken(text)
    if not text:
        return None
    key = [text, s.get("voice_provider"), s.get("edge_voice"), s.get("elevenlabs_voice"),
           s.get("elevenlabs_model"), s.get("coqui_voice"), s.get("coqui_language"),
           s.get("chatterbox_voice"), s.get("chatterbox_language"), s.get("speed"),
           s.get("narration_language")]
    path = folder / (hashlib.sha1(json.dumps(key).encode()).hexdigest()[:16] + ".wav")
    if not path.exists():
        samples = tts.speak(text, s)
        sf.write(str(path), samples, tts.SAMPLE_RATE)
    return path


def stem(project: dict) -> str:
    """The trailer file's name in the output folder: 'trailer - <series>'."""
    title = store.folder_name(project.get("name") or "")
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", f"trailer - {title}")[:120].strip(" .")


def _content(project, shown) -> list[dict]:
    """The ask: the series and its premise, the characters, the story as summarised, then the numbered
    picture sheets to pick beats from (the same numbered-sheet format the title's pick uses)."""
    named = [c for c in project["characters"] if (c.get("name") or "").strip()]
    cast = "\n".join(f"- {c['name']}" + (f": {c['description'].strip()}"
                                        if (c.get("description") or "").strip() else "") for c in named)
    source = ((project.get("source") or {}).get("summary") or "").strip()
    d = store.project_dir(project["id"])
    per = youtube.COLS * youtube.ROWS
    sheets = [shown[k:k + per] for k in range(0, len(shown), per)]
    blocks = [{"type": "text", "text":
               f'The comic: "{project["name"]}".\n\n'
               + (f"What it's about: {source}\n\n" if source else "")
               + (f"Its characters:\n{cast}\n\n" if cast else "")
               + f"The story, as the narrator summarised it:\n\n{youtube._story(project)}"}]
    for k, sheet in enumerate(sheets):
        first = k * per + 1
        blocks.append({"type": "text", "text": f"Pictures {first} to {first + len(sheet) - 1}:"})
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                   "data": youtube._sheet(d, sheet, first)}})
    blocks.append({"type": "text", "text": "Answer with the variants: each a hook line and its beats, every "
                                           f"beat's picture a number from 1 to {len(shown)}."})
    return blocks
