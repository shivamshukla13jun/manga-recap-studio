"""Publish's Search packaging is answered inside the title request now (youtube.suggest asks for both
in one): what's left here is the part that's still its own — what a plugin found on YouTube for the
video (plugins.Plugin.packaging_evidence), handed to that request as "what YouTube's search shows now".
"""
import logging

EVIDENCE: list = []  # plugins.Plugin.packaging_evidence: fn(project) -> {"text", "videos", "queries"}: YouTube now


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
