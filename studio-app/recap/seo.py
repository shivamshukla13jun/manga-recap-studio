"""One research pass on the video's search packaging (Publish → Search packaging): the writer
reads the series' premise, the story as the narrator summarised it, the characters and the
packaging already suggested, and returns a search-first title, a description, tags, the terms
it expects people to search, a thumbnail brief and its reasoning — a package the user reviews
and applies over the suggestion.

Honest packaging: it aims the video at the viewers who want it, and promises nothing the video
doesn't hold (no fake keywords, no rank guarantees). It stays saved on the project until asked
again — a one-time pass, not a per-render step.
"""
from . import naming, youtube

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "description": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "thumbnail": {
            "type": "object",
            "properties": {"concept": {"type": "string"}, "text": {"type": "string"}},
            "required": ["concept", "text"],
            "additionalProperties": False},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "string"},
    },
    "required": ["title", "description", "tags", "thumbnail", "keywords", "notes"],
    "additionalProperties": False,
}

INSTRUCTIONS = """You research how a narrated comic-recap video should be packaged for YouTube search and \
suggestions, the way a channel's growth person would. You get the series, what it's about, the story as the \
narrator summarised it, its characters and the packaging suggested for the video already.

Answer with:
- title: a search-first title — the series' name (or what fans search it by) near the start, how people \
actually find recaps ("Solo Leveling Chapter 1 Recap", "Bastard of Swordborne explained"), under 100 \
characters and true to the video. When the suggestion already has a good search title, keep or improve it \
rather than inventing a worse one.
- description: front-loaded — the first two lines (all a search result shows) carry the series' name, what \
kind of story it is and the main search term; then a short paragraph on the premise, a line on what the recap \
covers, a call to subscribe, and three to five hashtags. Plain words, nothing explicit.
- tags: up to 20, the way a fan actually types them — the series' name, its other spellings and short fan \
forms first; then the exact phrases this video answers ("<series> chapter <n> recap", "<series> explained", \
"<series> episode <n>"); the main characters' names; its kind and genre ("reincarnation manhwa", "overpowered \
mc"); recap terms in the narration's language ("manhwa recap in hindi"); and a few broad discovery tags that \
fit (new manhwa, manga recommendations, full episode). Words or short phrases, no "#", nothing off-topic.
- thumbnail: a brief for the thumbnail's art — "concept": who or what dominates the picture, the feeling it \
should give and how it reads small; "text": the 2 to 5 words on it. Honest: nothing the video doesn't show, \
1280x720 in mind.
- keywords: the search terms you expect people to use for this video, most useful first.
- notes: two or three sentences on the thinking — the audience aimed at, which words carry the packaging, and \
what to avoid. No guarantees: search placement and click rates can't be promised, only aimed at."""


def research(project: dict, ask=None) -> dict:
    """The packaging: {"title", "description", "tags", "thumbnail": {"concept", "text"}, "keywords",
    "notes"}. ask(instructions, blocks) -> answer is for a writer not asked here."""
    s = project["settings"]
    instructions = INSTRUCTIONS + (youtube.SAFE if s.get("youtube_safe") else "") + youtube._language(s)
    data = ask(instructions, _content(project)) if ask else naming._ask(
        s, instructions, _content(project), SCHEMA, "seo_package")
    title = youtube._title(data.get("title"))
    if not title:
        raise RuntimeError(f"{naming.writer_label(s)} answered without a title")
    thumb = data.get("thumbnail") or {}
    tags = [t for t in dict.fromkeys(youtube._text(x).lstrip("#").strip()
                                     for x in (data.get("tags") or [])) if t and len(t) <= 60][:20]
    return {
        "title": title,
        "description": youtube.with_disclaimer(youtube._paragraph(data.get("description"))),
        "tags": tags,
        "thumbnail": {"concept": youtube._text(thumb.get("concept"))[:400],
                      "text": youtube._clean(thumb.get("text"))[:60]},
        "keywords": [k for k in dict.fromkeys(youtube._text(x) for x in (data.get("keywords") or []))
                     if k][:15],
        "notes": youtube._text(data.get("notes"))[:600],
    }


def _content(project) -> list[dict]:
    """The ask, in words: the series, its premise, the characters, the story, and the packaging already
    suggested (so research improves on it rather than ignoring it)."""
    named = [c for c in project["characters"] if (c.get("name") or "").strip()]
    cast = "\n".join(f"- {c['name']}" + (f": {c['description'].strip()}"
                                        if (c.get("description") or "").strip() else "") for c in named)
    source = ((project.get("source") or {}).get("summary") or "").strip()
    yt = project.get("youtube") or {}
    lang = (project["settings"].get("narration_language") or "English").strip()
    have = (f'The packaging suggested for the video already:\nTitle: {yt["title"]}\n'
            f"Description: {yt.get('description') or '(none)'}\n"
            f"Tags: {', '.join(yt.get('tags') or []) or '(none)'}\n"
            f"Words on the thumbnail: {yt.get('text') or '(none)'}" if yt.get("title")
            else "No packaging has been suggested for the video yet.")
    return [{"type": "text", "text":
             f'The comic: "{project["name"]}". The video is narrated in {lang}.\n\n'
             + (f"What it's about: {source}\n\n" if source else "")
             + (f"Its characters:\n{cast}\n\n" if cast else "")
             + f"The story, as the narrator summarised it:\n\n{youtube._story(project)}\n\n"
             + have}]
