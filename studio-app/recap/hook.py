"""The video's opening hook (pipeline._video_hook): the half-minute or so before the story starts that
decides whether a viewer stays. The writer drafts it once from the series and the story — a bold claim or
question about the premise, the hero and what's at stake, ending on a tease — spoken in the narration's
language over the opening chapters' stand-out pictures, ahead of the first chapter's title card.

The hook's text is kept on the project (written again when the narration's language changes), and
its voice file is named by what is said and the voice it's said in, so a re-render doesn't write or
voice it again.
"""
import hashlib
import json
import re
import unicodedata
from pathlib import Path

import soundfile as sf

from . import naming, tts, youtube

SCHEMA = {
    "type": "object",
    "properties": {"scenes": {"type": "array", "items": {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
        "additionalProperties": False}}},
    "required": ["scenes"],
    "additionalProperties": False,
}

INSTRUCTIONS = """You write the opening hook of a narrated recap video of a comic (a webtoon, manga or manhwa) — the \
stretch before the story starts that decides whether a viewer stays or clicks away. You get what the series is \
about — its name, its page on the web, the story as the narrator summarised it and its characters — and you also \
know this series if it is a known one: ground the hook in its real premise.

Answer with "scenes": the hook as a handful of scenes, each one a spoken line of its own — the way a \
chapter's scenes each carry one narration line. Between them, short punchy sentences which
- open the way a recap video does — a bold claim or a question about the premise (not "chapter one", no plain \
readout of the title)
- name the series, set up the world, the hero and what is at stake — the specific premise that makes this \
series what it is, not generic hype
- build through the middle: the genre's promise, what the hero is up against, why viewers of this series stay
- end on a tease the viewer has to stay for — a question or a hint, never a resolution
- stay spoiler-free: the premise and the setup only — no twists, secrets or outcomes

Each "text" is one scene's line — 15 to 30 words said aloud; 3 to 6 scenes, 30 seconds to a minute in all \
(about 80 to 160 words)."""


def spoken(text) -> str:
    """A line reviewed for the voice: stage directions, markup and unsayable symbols out, the rest
    made speakable. The writer's hook sometimes comes back dressed for the page, not the voice —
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


def problem(data) -> str | None:
    """What's wrong with a hook answer, for an agent's FIX (youtube.problem's pattern)."""
    scenes = data.get("scenes")
    ok = (isinstance(scenes, list) and scenes
          and all(isinstance(s.get("text"), str) and s["text"].strip() for s in scenes if isinstance(s, dict))
          and len([s for s in scenes if isinstance(s, dict)]) == len(scenes))
    return None if ok else '"scenes" must be a non-empty list of {"text": a spoken line}'


def scenes_of(rec: dict | None) -> list[dict]:
    """The hook's scenes, whatever shape the record has: v:4 keeps "scenes" ([{text, panels, audio...}]),
    an older record's single "text" (+ "panels") is one scene. Edited by hand, each line voices itself."""
    if not rec:
        return []
    if isinstance(rec.get("scenes"), list):
        return [s for s in rec["scenes"] if isinstance(s, dict)]
    if (rec.get("text") or "").strip():
        return [{"text": rec["text"], "panels": rec.get("panels") or []}]
    return []


def suggest(project: dict, ask=None) -> list[str]:
    """The hook's lines — one per scene — drafted by the writer from the story (in the narration's
    language). ask(instructions, blocks) -> answer is for a writer not asked here (like youtube.suggest's)."""
    s = project["settings"]
    if not youtube.candidates(project):
        raise RuntimeError("There's nothing narrated to write a hook from: write the script first.")
    instructions = INSTRUCTIONS + _language(s) + (youtube.SAFE if s.get("youtube_safe") else "")
    data = ask(instructions, _content(project)) if ask else naming._ask(
        s, instructions, _content(project), SCHEMA, "video_hook")
    # _text, not _clean — the title cleaner cuts at 100 characters
    lines = [spoken(youtube._text(s2.get("text"))) for s2 in data.get("scenes") or [] if isinstance(s2, dict)]
    lines = [t for t in lines if t]
    if not lines:
        raise RuntimeError(f"{naming.writer_label(s)} gave no usable hook")
    return lines


def voice(folder: Path, s: dict, text: str, force: bool = False) -> Path | None:
    """The hook's voice file, made once and kept: the wav's name is a hash of what is said and the voice
    it's said in, so re-rendering doesn't voice it again. force makes it again — "Make the voice again"."""
    text = spoken(text)
    if not text:
        return None
    key = [text, s.get("voice_provider"), s.get("edge_voice"), s.get("elevenlabs_voice"),
           s.get("elevenlabs_model"), s.get("chatterbox_voice"), s.get("chatterbox_language"), s.get("speed"),
           s.get("narration_language")]
    folder.mkdir(exist_ok=True)
    path = folder / (hashlib.sha1(json.dumps(key).encode()).hexdigest()[:16] + ".wav")
    if force or not path.exists():
        samples = tts.speak(text, s)
        sf.write(str(path), samples, tts.SAMPLE_RATE)
    return path


def _language(s: dict) -> str:
    """The hook in the narration's language, worded as the script's is (script.system_prompt): spoken
    Hinglish for Hindi, the language itself for another, nothing extra for English."""
    lang = (s.get("narration_language") or "").strip()
    if not lang or lang.lower().startswith("english"):
        return ""
    hindi = lang.lower().startswith(("hindi", "hinglish"))
    return ("\n\nWrite the hook " + (
        "in spoken Hindi the way a Mumbai storyteller talks to friends: Hindi words in Devanagari, everyday "
        "English words in English letters — Hinglish, never bookish or formal Hindi"
        if hindi else f"in {lang}, the narration's language") + ".")


def _content(project) -> list[dict]:
    """The ask: the series and its premise, the characters, the story as summarised — text only."""
    named = [c for c in project["characters"] if (c.get("name") or "").strip()]
    cast = "\n".join(f"- {c['name']}" + (f": {c['description'].strip()}"
                                        if (c.get("description") or "").strip() else "") for c in named)
    src = project.get("source") or {}
    source = ((src.get("summary") or "").strip())
    where = src.get("title") or src.get("url") or ""
    return [{"type": "text", "text":
             f'The comic: "{project["name"]}".\n\n'
             + (f"It's published as \"{src['title']}\" ({src['url']}).\n\n" if src.get("title") and src.get("url") else
                f"Its page on the web: {where}.\n\n" if where else "")
             + (f"What it's about: {source}\n\n" if source else "")
             + (f"Its characters:\n{cast}\n\n" if cast else "")
             + f"The story, as the narrator summarised it:\n\n{youtube._story(project)}\n\n"
             + 'Answer with "scenes".'}]
