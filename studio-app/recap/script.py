"""Narration script generation with a local Ollama model."""
import base64
import json
import logging
import re

import cv2
import numpy as np
import requests

from . import scenes


def list_models(base_url: str) -> list[dict]:
    r = requests.get(f"{base_url.rstrip('/')}/api/tags", timeout=5)
    r.raise_for_status()
    return [{"name": m["name"], "size": m.get("size", 0)} for m in r.json().get("models", [])]


def capabilities(base_url: str, model: str) -> list[str]:
    try:
        r = requests.post(f"{base_url.rstrip('/')}/api/show", json={"model": model}, timeout=10)
        r.raise_for_status()
        return r.json().get("capabilities", []) or []
    except requests.RequestException:
        return []


def _jpeg_b64(img_bgr: np.ndarray, max_side: int = 896) -> str:
    h, w = img_bgr.shape[:2]
    s = min(1.0, max_side / max(h, w))
    if s < 1.0:
        img_bgr = cv2.resize(img_bgr, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img_bgr, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return base64.b64encode(buf.tobytes()).decode()


SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"panel": {"type": "integer"}, "narration": {"type": "string"}},
                "required": ["panel", "narration"],
            },
        }
    },
    "required": ["lines"],
}


def _clean(items) -> list[str]:
    return [str(x).strip() for x in items or [] if str(x).strip()]


OUTPUT_LINES = (
    "Output: a JSON object with a \"lines\" array holding exactly one entry per panel you are "
    "given, each with the panel's number (\"panel\") and its narration (\"narration\"). Write a "
    "line for every panel — one without dialogue still says what happens in it; an empty string is "
    "only for a panel with nothing in it."
)


# The video opens each chapter with its title card and the chapter's number spoken; the chapter's first
# narration line is its hook (for a comic split over several requests, of the first one only). The recap's
# own opening goes further: YouTube viewers decide in the first half-minute, so it leads with the turn the
# title promised rather than the comic's world-building (a first minute of setup lost most early viewers).
HOOK = (
    "Open each chapter with a hook: its first narration line is one or two sentences that sell the "
    "chapter's biggest turn, stake or question before the scene-by-scene telling settles in, the way recap "
    "videos open a chapter. Keep it true to this chapter: never give away how it ends or what later "
    "chapters hold.\n"
    "The recap's first chapter goes further: a viewer decides in the first half-minute, so open on the "
    "moment the video's title promised — the betrayal, the murder, the system waking — told as it happens, "
    "or as a flash-forward the telling then returns from, ahead of any world-building. Until that turn is "
    "reached, keep each setup beat (a house's name, a border wall, a bloodline, an introduction) to one "
    "short line; the backstory and the world are woven in once the viewer is invested."
)


# YouTube-safe (the Script and voice stage's panel): how sex scenes are told in a recap YouTube will age-restrict. As far as such
# a video can go and no further: what YouTube takes down is narration that reads as meant to arouse.
YOUTUBE = (
    "YouTube-safe narration. This recap goes on YouTube as an age-restricted video, so sex scenes are told the "
    "way an R-rated film shows them: frankly, but without explicit detail. This overrides anything else in "
    "these instructions about how detailed sex scenes may be.\n"
    "- Say plainly that they kissed, undressed, were naked, and had sex or slept together. The build-up, "
    "passionate kissing (lips, neck, shoulders), clothes and underwear coming off, bodies pressed together, who "
    "pulls whom into bed or climbs on top, gasps and moans, how intense or tender it feels, and the afterglow "
    "are all fine.\n"
    "- Don't name or describe specific sex acts or positions beyond that (no oral sex, no penetration, no 'from "
    "behind'), and don't mention genitals or nipples, or hands or mouths on breasts or between legs. No "
    "orgasms or climaxing, no bodily fluids, no crude or slang words, and no lines that linger on a body as "
    "something to look at.\n"
    "- Give the sex itself a line or two. Fill the rest of the scene's lines with what they say, think and "
    "feel, what it means between them, and what's at stake.\n"
    "- Sex that is forced or pressured, or that happens while someone can't agree (drunk, drugged, asleep, "
    "blackmailed): say what happened in one plain, non-sexual sentence, then stay with the fear, anger or "
    "shock of the person it happens to, the aftermath and the consequences. Never make it sound sexy.\n"
    "- Nudity outside sex (a bath, getting changed) is said in passing, without describing the body.\n"
    "- Swearing and violence keep their real words."
)


# How much of the story the writer tells (the Script and voice panel's "How much it tells"): a shorter
# recap keeps the turns and stakes and folds the small beats away; only asked for chapters written after.
LENGTH = {
    "short": (
        "This is a short recap: keep the telling terse. One short sentence a scene where a line can "
        "carry it, and one line may cover a few quick consecutive panels. Fold small actions and side "
        "details away; keep the turns, the stakes and what changes."
    ),
    "tight": (
        "This is a very short recap: the turns, the stakes and what changes only. One line may cover "
        "several quick panels; small actions, atmosphere and minor beats are dropped entirely."
    ),
}


# formal book-Hindi a voice reads stiffly; the spoken words replace whole words only — यहाँ, वहीं,
# यहीं, अधिकार and every other word starting the same is kept
_SPOKEN_HI = {"यह": "ये", "वह": "वो", "वे": "वो", "हैं": "है",
              "यदि": "अगर", "तथा": "और", "एवं": "और", "परंतु": "पर", "किंतु": "पर",
              "अत्यंत": "बहुत", "अधिक": "ज़्यादा", "अतः": "इसलिए"}
# (। and ॥ are punctuation, not word characters: a word before them is still whole)
_SPOKEN_HI_RE = re.compile("|".join(fr"(?<![ऀ-ॣ६-ॿ]){w}(?![ऀ-ॣ६-ॿ])" for w in _SPOKEN_HI))


def spoken_hindi(text: str) -> str:
    """Bookish Hindi words become their spoken ones (every narration line passes through)."""
    return _SPOKEN_HI_RE.sub(lambda m: _SPOKEN_HI[m.group(0)], text) if text else text


def colloquial(text: str, settings: dict) -> str:
    """Spoken-word fixes for the narration language; a no-op on every other language."""
    lang = (settings.get("narration_language") or "").lower()
    return spoken_hindi(text) if lang.startswith(("hindi", "hinglish")) else text


# How the parts drawn by hand on real chapters are framed (framing.py has the same rules for the picture alone)
CROPS = (
    "Framing: the answer's \"crops\" lists the part of each piece the video shows: the piece's number, and the part's "
    "left, top, right and bottom edges as fractions (0 to 1) of the piece's own width and height. Look at every "
    "piece and frame it like this:\n"
    "- Show the art and leave out the page: start just below the speech bubbles and blank white or black space above "
    "the art, and end just above the ones below it. A bubble that hangs over the art's edge is left out too, even "
    "if a thin strip of background goes with it. The narration tells the words, so bubbles aren't needed.\n"
    "- Keep the art's whole width (left 0, right 1) unless there is a blank margin beside it.\n"
    "- Don't force the {frame} shape: the part is as tall as the art is, usually about half of a tall piece.\n"
    "- Never cut through a face, and keep the characters and what they do whole: weapon, hands, whoever they face. In "
    "a very tall piece leave out stretches of only sky, smoke, speed lines or big sound-effect letters.\n"
    "- A status or quest window with no character by it is the subject: show the whole window.\n"
    "- Two or three separate panels in one piece: give one entry for each, with the same piece number, top to bottom.\n"
    "- A tall piece shown in slices is measured over the whole piece, top to bottom, not one slice.\n"
    "Leave a piece out of \"crops\" only when it is all art. Don't answer 0, 0, 1, 1 for a piece that has "
    "bubbles or blank space above or below its art."
)


def system_prompt(settings: dict, characters: list[dict], output: str = OUTPUT_LINES,
                  series: str | None = None, synopsis: str | None = None) -> str:
    """The instructions shared by every request: persona, series context, rules, style,
    YouTube-safe wording, cast, run note, output format.

    series: the project's title (e.g. "The Bastard of Swordborne").
    synopsis: a one-paragraph description of what the series is about, from its source page.
    Both are injected early so the writer always understands the full story it is narrating."""
    lang = (settings.get("narration_language") or "").strip()
    from . import store
    prompt = store.prompt_for(settings)
    parts = [prompt.get("persona", "").strip()]
    # series identity: title + synopsis go right after the persona so they anchor everything else
    series = (series or "").strip()
    synopsis = (synopsis or "").strip()
    if series and series != "Untitled":
        if synopsis:
            parts.append(
                f"Series: {series}\n"
                f"What it's about: {synopsis}\n\n"
                "Keep this premise in mind throughout — every scene, reaction and line of narration "
                "should make sense for this story and its world. Never lose sight of what drives the "
                "characters or what the series is really about."
            )
        else:
            parts.append(
                f"Series: {series}\n"
                "Keep the series' title, world and characters in mind throughout every scene."
            )
    rules = _clean(prompt.get("rules"))
    if rules:
        parts.append("Rules:\n" + "\n".join(f"{i}. {r}" for i, r in enumerate(rules, 1)))
    styles = _clean(prompt.get("styles"))
    if styles:
        parts.append("Style:\n" + "\n".join(f"- {s}" for s in styles))
    if (lvl := settings.get("script_length")) in LENGTH:
        parts.append(LENGTH[lvl])
    parts.append(HOOK)
    if lang:
        hindi = lang.lower().startswith("hindi") or lang.lower().startswith("hinglish")
        parts.append(f"Write every narration line in {lang}: natural, spoken {lang}, the way a "
                     "storyteller says it aloud, not a written summary. Write every name in the "
                     f"script of {lang} as it is pronounced" +
                     (" (names in Devanagari, 'Rabus' becomes 'रबस'), but everyday English words "
                      "stay in English letters — the narration is Hinglish, not formal Hindi. Write "
                      "the way a Mumbai storyteller talks to friends: plain everyday words — ये, वो, "
                      "अगर, लेकिन, बहुत, ज़्यादा, एकदम, बिल्कुल — never bookish or formal Hindi like "
                      "यह, वह, वे, यदि, किंतु, अत्यंत, अतः, कृपया or यद्यपि."
                      if hindi else ", never in Latin letters."))
    if settings.get("youtube_safe"):
        parts.append(YOUTUBE)
    cast = []
    for c in characters:
        name = (c.get("name") or "").strip()
        if not name:
            continue
        line = f"- {name}"
        extra = [x for x in [(c.get("gender") or "").strip()] if x]
        if c.get("unnamed"):  # the story hasn't given their name: they're listed by their role
            extra.append(f'their name hasn\'t been given yet: call them "{name}", as the story does, and never make one up')
        aliases = _clean((c.get("aliases") or "").split(","))
        if aliases:
            extra.append("may appear in text as " + ", ".join(aliases))
        if extra:
            line += f" ({'; '.join(extra)})"
        if (c.get("description") or "").strip():
            line += f": {c['description'].strip()}"
        looks = []
        for lk in c.get("looks") or []:  # an alter ego, disguise, transformation, younger self...
            label, note = (lk.get("label") or "").strip(), (lk.get("note") or "").strip()
            if label or note:
                looks.append(f"{label} ({note})" if label and note else label or note)
        if looks:
            line += f"{'' if line.endswith('.') else '.'} Also appears as: {'; '.join(looks)}."
        cast.append(line)
    if cast:
        parts.append("Characters (use these names when you recognize them; when one appears in another of "
                     "their looks, it is still them, so narrate it as them):\n" + "\n".join(cast))
    note = (settings.get("note") or "").strip()
    if note:
        parts.append(f"Note for this run (important, follow it):\n{note}")
    parts += extra_instructions(EXTRA, settings)  # plugins' (the language to write in, say)
    from . import claude  # (here, not at the top: claude imports cv2, slow to load)
    if output == claude.OUTPUT_SCENES:  # the scene-writing writers answer in SCHEMA's shape, "crops" included
        parts.append(CROPS.format(frame="9:16" if settings.get("orientation") == "portrait" else "16:9"))
    parts.append(output)
    return "\n\n".join(p for p in parts if p)


EXTRA: list = []  # plugins.Plugin.script_instructions: fn(settings) -> more instructions for the narration


def extra_instructions(hooks: list, settings: dict) -> list[str]:
    """What the plugins add to a request's instructions; one that fails is logged and left out."""
    out = []
    for fn in hooks:
        try:
            text = (fn(settings) or "").strip()
        except Exception:
            logging.getLogger("recap.plugins").exception("A plugin's instructions failed")
            continue
        if text:
            out.append(text)
    return out


def chapter_markers(project: dict) -> dict[str, str]:
    """Scene head id -> note for the model where a chapter starts or ends (enabled panels only)."""
    names = {c["id"]: c["name"] for c in project["chapters"]}
    by_chapter: dict[str, list[str]] = {}
    for group in scenes.groups(project["panels"]):
        by_chapter.setdefault(group[0]["chapter"], []).append(group[0]["id"])
    marks: dict[str, str] = {}
    for cid, ids in by_chapter.items():
        name = names.get(cid, "a new chapter")
        marks[ids[0]] = f"start of {name}"
        marks[ids[-1]] = f"start and end of {name}" if len(ids) == 1 else f"end of {name}"
    return marks


def user_prompt(batch_texts: list[tuple], story_so_far: str, use_vision: bool) -> str:
    """The per-request part: story so far plus the text read from each panel.

    batch_texts: (number, ocr_text) or (number, ocr_text, chapter_marker) per panel.
    """
    lines = []
    for item in batch_texts:
        n, text, mark = (tuple(item) + ("",))[:3]
        lines.append(f"Panel {n}{f' ({mark})' if mark else ''}: {json.dumps(text or '')}")
    if story_so_far:
        context = f"Story so far (most recent narration):\n{story_so_far}\n\nContinue naturally from where it left off. "
    else:
        context = "This is the beginning of the story.\n\n"
    return (
        context
        + f"Narrate the next {len(batch_texts)} panels"
        + (", attached as images in this order" if use_vision else "")
        + ". Text read from each panel (by OCR, so it may contain errors):\n"
        + "\n".join(lines)
    )


def narrate_batch(base_url, model, system, batch, story_so_far, use_vision, think_capable, temperature):
    """batch: list of (number, image_bgr, ocr_text, chapter_marker). Returns {number: narration}.

    The instructions go in the same message as the panels rather than a separate system
    message: in testing, gemma via Ollama ignored rules (like past tense) given as a
    system message but followed them reliably when they were part of the request.
    """
    content = system + "\n\n" + user_prompt([(n, t, m) for n, _, t, m in batch], story_so_far, use_vision)
    msg = {"role": "user", "content": content}
    if use_vision:
        msg["images"] = [_jpeg_b64(img) for _, img, _, _ in batch]
    body = {
        "model": model,
        "messages": [msg],
        "stream": False,
        "format": SCHEMA,
        "options": {"temperature": temperature, "num_ctx": 16384},
    }
    if think_capable:
        body["think"] = False
    r = requests.post(f"{base_url.rstrip('/')}/api/chat", json=body, timeout=600)
    r.raise_for_status()
    content = r.json()["message"]["content"]
    data = json.loads(content)
    out = {}
    for line in data.get("lines", []):
        try:
            out[int(line["panel"])] = str(line.get("narration", "")).strip()
        except (KeyError, TypeError, ValueError):
            continue
    return out
