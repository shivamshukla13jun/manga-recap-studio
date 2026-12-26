"""Scenes: runs of consecutive panel pieces shown and narrated together.

Panel detection cuts pages finely; a piece marked `joined` belongs to the scene
of the piece above it (within the same chapter). Each scene has one narration
line, stored on its first piece (the head); the video shows the scene's pieces
stacked back together.
"""
import cv2
import numpy as np


def groups(panels: list[dict]) -> list[list[dict]]:
    """Enabled panels (in project order) grouped into scenes; the head comes first. A scene whose first piece is
    left out stays a scene of its own, headed by its first piece used, as the video shows it (all_groups)."""
    used = ([x for x in g if x.get("enabled", True)] for g in all_groups(panels))
    return [g for g in used if g]


LINE = ("narration", "script_done", "audio", "duration", "audio_source", "voice_match", "audio_rev", "voice_check")


def place_lines(panels: list[dict]) -> None:
    """Keep each scene's line on its first piece used (store.load): leaving that piece out, or putting one before
    it back, moves the line, so the scene never reads as unwritten. A scene all left out keeps its line where it is."""
    for g in all_groups(panels):
        head = next((x for x in g if x.get("enabled", True)), None)
        holder = line_of(g)
        if head is None or holder is head or not _has_line(holder) or _has_line(head):
            continue
        for k in LINE:
            head.pop(k, None)
            if k in holder:
                head[k] = holder.pop(k)
        holder.update(narration="", script_done=True, audio=None, duration=0.0)


def join_up(panels: list[dict], above: dict, piece: dict) -> None:
    """Make piece's scene part of above's: every piece between them, left out or not, joins it."""
    ids = [x["id"] for x in panels]
    for x in panels[ids.index(above["id"]) + 1:ids.index(piece["id"]) + 1]:
        x["joined"] = True


def head_of(panels: list[dict], piece: dict) -> dict:
    """The first piece of the scene (groups) an enabled piece is in."""
    return next(g[0] for g in groups(panels) if any(x["id"] == piece["id"] for x in g))


def left_out_text(panels: list[dict]) -> dict[str, list[str]]:
    """What the left-out pieces of the scenes used say, for the script writer: a bubble on its own is often left
    out of the video, but its words are still the story. Piece id -> texts, on the used piece just above in the
    scene (the first one used, for what comes before it). Credits and ads aren't the story."""
    out: dict[str, list[str]] = {}
    for g in all_groups(panels):
        near = next((x for x in g if x.get("enabled", True)), None)
        if near is None:
            continue
        for x in g:
            if x.get("enabled", True):
                near = x
            elif (x.get("text") or "").strip() and not x.get("credits"):
                out.setdefault(near["id"], []).append(x["text"].strip())
    return out


def set_joined(panels: list[dict], members: list[str]) -> None:
    """Make these used pieces (ids, in order) one scene. Left-out pieces between them join it too; a first piece
    whose scene starts with left-out ones stays with those, so their words stay with the scene."""
    at = {x["id"]: i for i, x in enumerate(panels)}
    first, last = at[members[0]], at[members[-1]]
    i = first
    while (panels[i].get("joined") and i > 0 and not panels[i - 1].get("enabled", True)
           and panels[i - 1]["chapter"] == panels[first]["chapter"]):
        i -= 1
    panels[first]["joined"] = i < first and not panels[i].get("joined")
    for x in panels[first + 1:last + 1]:
        x["joined"] = True


def all_groups(panels: list[dict]) -> list[list[dict]]:
    """Like groups(), but keeping pieces left out of the video in their scenes."""
    out: list[list[dict]] = []
    for x in panels:
        if out and x.get("joined") and out[-1][0]["chapter"] == x["chapter"]:
            out[-1].append(x)
        else:
            out.append([x])
    return out


def _has_line(x: dict) -> bool:
    return bool((x.get("narration") or "").strip() or x.get("audio"))


def line_of(group: list[dict]) -> dict:
    """The piece a scene's line lives on: the first used that has one (place_lines keeps it on the first used),
    else any that has one, else the first used. Works on an all_groups() group."""
    return (next((x for x in group if x.get("enabled", True) and _has_line(x)), None)
            or next((x for x in group if _has_line(x)), None)
            or next((x for x in group if x.get("enabled", True)), group[0]))


def _edge_color(img: np.ndarray):
    edge = np.concatenate([img[:, :2].reshape(-1, 3), img[:, -2:].reshape(-1, 3)])
    return tuple(int(v) for v in np.median(edge, axis=0))


def stack(images: list[np.ndarray]) -> np.ndarray:
    """Put a scene's pieces back together top to bottom, centered, padding each
    piece with its own edge color so the joins don't show."""
    images = [im for im in images if im is not None]
    if len(images) == 1:
        return images[0]
    width = max(im.shape[1] for im in images)
    rows = []
    for im in images:
        extra = width - im.shape[1]
        if extra:
            left = extra // 2
            im = cv2.copyMakeBorder(im, 0, 0, left, extra - left, cv2.BORDER_CONSTANT, value=_edge_color(im))
        rows.append(im)
    return np.vstack(rows)
