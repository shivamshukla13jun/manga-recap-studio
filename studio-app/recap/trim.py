"""Cut the page's flat margins off a scene's pictures, so the video fills the view with the panel's
art instead of the white strap around it (Settings → Video → Fill the view).

Only the video's copies are cut — the originals keep their margins for reading text and writing the
script. Trimmed copies sit in the project's trim folder, reused while a picture doesn't change. A
chapter that scrolls keeps its strip whole: the margins are part of the layout it pans over.
"""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from .panels import imread

VERSION = 1    # bump when the finding changes, so pictures are trimmed again
DIFF = 48      # colour distance from the margin that counts as art (a faint shade still counts)
SMALLEST = 0.4 # the found art must keep at least this share of the picture, or we keep it whole
EDGE = 0.02    # trims this small count as nothing: the picture already fills the view
ISLAND = 0.25  # a detached blob inside the margin (a floating bubble) under this share of the
               # biggest one is cut away with the margin, not kept half-cropped


def wanted(settings) -> bool:
    return bool(settings.get("trim_margins", True))


def trim_box(img: np.ndarray):
    """The art's rectangle in a panel picture (x0, y0, x1, y1), or None to keep it whole. The margin
    is the flat colour the corners share (webtoon gutters are white or black): we flood it from the
    edges so a light panel (a pale sky) is never mistaken for margin, then take the biggest content
    block — a bubble overlapping the art's edge stays part of it, one floating in the margin is cut
    away whole instead of left half-cropped."""
    h, w = img.shape[:2]
    if h < 40 or w < 40:
        return None
    corners = np.stack([img[0, 0], img[0, w - 1], img[h - 1, 0], img[h - 1, w - 1]]).astype(np.int16)
    margin = np.median(corners, axis=0)
    flat = (np.abs(img.astype(np.int16) - margin).max(axis=2) <= DIFF).astype(np.uint8)
    n, lab = cv2.connectedComponents(flat, connectivity=4)
    edge = {int(x) for x in np.concatenate([lab[0, :], lab[-1, :], lab[:, 0], lab[:, -1]])}
    edge.discard(0)
    if not edge:
        return None  # the corners aren't a flat colour at all: nothing to call margin
    content = ~np.isin(lab, list(edge))
    n2, lab2, stats, _ = cv2.connectedComponentsWithStats(content.astype(np.uint8), connectivity=8)
    if n2 < 2:
        return None
    areas = stats[1:, cv2.CC_STAT_AREA]
    keep = [i for i, a in enumerate(areas, 1) if a >= areas.max() * ISLAND]
    if not keep:
        return None
    x0 = min(int(stats[i, cv2.CC_STAT_LEFT]) for i in keep)
    y0 = min(int(stats[i, cv2.CC_STAT_TOP]) for i in keep)
    x1 = max(int(stats[i, cv2.CC_STAT_LEFT] + stats[i, cv2.CC_STAT_WIDTH]) for i in keep)
    y1 = max(int(stats[i, cv2.CC_STAT_TOP] + stats[i, cv2.CC_STAT_HEIGHT]) for i in keep)
    if (x1 - x0) < w * SMALLEST or (y1 - y0) < h * SMALLEST:
        return None  # suspiciously little left: the corners weren't margin after all
    if x0 < w * EDGE and w - x1 < w * EDGE and y0 < h * EDGE and h - y1 < h * EDGE:
        return None  # already edge to edge
    return x0, y0, x1, y1


def _copy_name(src: Path) -> str:
    try:
        st = src.stat()
        stat = [str(src), st.st_size, st.st_mtime_ns]
    except OSError:
        stat = [str(src), None, None]
    digest = hashlib.sha1(json.dumps([VERSION, stat]).encode()).hexdigest()[:16]
    ext = src.suffix.lower() if src.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".jpg"
    return f"{src.stem[:40]}-{digest}{ext}"


def _save(path: Path, img: np.ndarray):
    params = [cv2.IMWRITE_JPEG_QUALITY, 95] if path.suffix in (".jpg", ".jpeg") else []
    ok, data = cv2.imencode(path.suffix, img, params)
    if not ok:
        raise RuntimeError(f"Couldn't save {path.name}")
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data.tobytes())
    tmp.replace(path)


def attach(items: list, project_dir: Path, settings: dict | None = None, compute: bool = False, workers: int = 1,
           progress=None) -> None:
    """Point each scene's pictures at their trimmed copies: the ones made before, and with compute
    the rest too (workers at a time; progress(done, total)). Strips are left whole, and so is a picture
    with a part drawn on it (settings' tall_picks and expand_picks): the part is measured on the whole
    picture, so cutting the margins first would move it."""
    folder = project_dir / "trim"
    s = settings or {}
    drawn = {f for f, v in (s.get("tall_picks") or {}).items() if isinstance(v, (list, tuple))} | set(s.get("expand_picks") or {})
    todo = {}
    for it in items:
        if it.get("type") != "scene":
            continue  # a strip's margins are its layout: the scroll would stop lining up
        srcs = it.get("image_src") or [Path(p).name for p in it["images"]]
        for name, src in zip(srcs, [Path(p) for p in it["images"]]):
            if name not in drawn:
                todo[src] = folder / _copy_name(src)
    missing = [src for src, dst in todo.items() if not dst.exists()]
    if missing and compute:
        folder.mkdir(parents=True, exist_ok=True)

        def one(src):
            img = imread(src)
            if img is not None:
                box = trim_box(img)
                _save(todo[src], img[box[1]:box[3], box[0]:box[2]] if box else img)
        pool = ThreadPoolExecutor(max(1, workers))
        try:
            for i, f in enumerate([pool.submit(one, src) for src in missing], 1):
                f.result()
                if progress:
                    progress(i, len(missing))
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
    for it in items:
        if it.get("type") == "scene":
            it["images"] = [todo[Path(p)] if Path(p) in todo and todo[Path(p)].exists() else p for p in it["images"]]


def prune(project_dir: Path, items: list) -> None:
    """Delete the trimmed copies that none of items uses any more."""
    folder = project_dir / "trim"
    used = {Path(x).name for it in items for x in (it.get("images") or [])}
    for f in folder.glob("*") if folder.exists() else []:
        if f.name not in used:
            f.unlink(missing_ok=True)
