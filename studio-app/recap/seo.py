"""Publish's Search packaging is answered inside the title request now (youtube.suggest asks for both
in one): what's left here is the part that's still its own — what a plugin found on YouTube for the
video (plugins.Plugin.packaging_evidence), handed to that request as "what YouTube's search shows now",
and what people type into YouTube's search box for it (searches: the box's own suggestions; no account or key).
"""
import logging
import re

import requests

SUGGEST = "https://suggestqueries.google.com/complete/search"
MOST = 70  # suggestions handed to the writer

EVIDENCE: list = []  # plugins.Plugin.packaging_evidence: fn(project) -> {"text", "videos", "queries"}: YouTube now


def _asks(project) -> list[str]:
    """What to begin typing: the series by each of its names, and its kind of recap, in the narration's language."""
    s = project["settings"]
    lang = re.split(r"[\s(]", (s.get("narration_language") or "English").strip())[0].lower()
    comic = "manhwa" if s.get("layout") == "webtoon" else "manga"
    out = []
    for name in (project["name"], (project.get("source") or {}).get("title")):
        name = re.sub(r"\s+", " ", name or "").strip().lower()
        if name:
            out += [name, f"{name} {lang}", f"{name} season", f"{name} explained"]
    out += [f"{comic} recap in {lang}", f"{comic} explained in {lang}", f"{comic} explained in {lang} season 1",
            f"best {comic} {lang}"]
    return list(dict.fromkeys(out))


def searches(project) -> list[str]:
    """What people search YouTube for around this video, the series' own first; what was got so far when it stops
    answering (the research goes on without the rest)."""
    from . import youtube
    code, out = youtube.language_code(project["settings"]) or "en", []
    for q in _asks(project):
        try:
            r = requests.get(SUGGEST, params={"client": "firefox", "ds": "yt", "hl": code, "q": q}, timeout=8)
            r.raise_for_status()
            out += [x.strip() for x in r.json()[1] if isinstance(x, str) and x.strip()]
        except (requests.RequestException, ValueError, LookupError, TypeError) as e:
            logging.getLogger(__name__).warning("YouTube's search suggestions couldn't be read: %s", e)
            break
    return list(dict.fromkeys(out))[:MOST]


def _evidence(project) -> tuple[dict | None, str]:
    """What a plugin found on YouTube for this video, and why there's nothing when it couldn't look."""
    problem = ""
    for fn in EVIDENCE:
        try:
            found = fn(project)
            if found and found.get("text"):
                return found, ""
        except Exception as e:
            logging.getLogger("recap.plugins").exception("Looking at YouTube for the packaging failed")
            problem = str(e)[:300]
    return None, problem
