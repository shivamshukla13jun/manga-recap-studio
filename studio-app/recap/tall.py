"""A panel too tall for the frame, shown as one chosen part or cut into frame-high pieces
(a project's Video stage's panel → Tall panels → Choose for each panel).

A picture taller than the frame can hold (video.PAN_OVERFLOW) is panned through — scrolled.
Here instead: "crop" keeps one frame-high window of it (top, middle, bottom or a chosen spot),
"split" cuts it into overlapping frame-high slices the scene shows one after another, so the
whole panel is seen without scrolling, and "parts" keeps the several regions drawn on it in
its large view, shown in the order drawn. Parts drawn to play together — {"side": [rects]}
in the list — are joined into one picture, side by side in the order kept. Cropped copies and
slices live in the project's crop
folder, named after the picture and the choice, and reused while it doesn't change — untick
the option and the panel is back to scrolling, nothing lost (reversible). A picture whose own
pick was made follows it whatever the project's rule is; "auto" follows the rule.
"""
import hashlib
import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from . import outpaint
from .panels import imread
from .video import PAN_OVERFLOW

VERSION = 2  # bump when the cutting changes, so copies are made again
OVERLAP = 0.08   # how much neighbouring slices share, so nothing is lost at the cut
POS = {"top": 0.0, "middle": 0.5, "bottom": 1.0}


def wanted(settings) -> bool:
    """The project's Tall panels setting asks for more than scrolling, or a pick was made."""
    return settings.get("tall_mode", "pan") != "pan" or bool(settings.get("tall_picks"))


def _pans(h: int, w: int, W: int, H: int) -> bool:
    """Would Clip pan down through a picture this shape? (the same rule it uses)."""
    return h * W > w * H * PAN_OVERFLOW


def dims(path: Path) -> tuple[int, int] | None:
    """A picture's (height, width) from its header, without decoding it; None when unreadable."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size[1], im.size[0]
    except Exception:
        return None


def _painted_ok(h: int, w: int, W: int, H: int) -> bool:
    """Would outpaint.expand fill a picture this shape to the frame's? (its own feasibility math:
    past MAX_PAINT invented it returns None and the picture pans instead)."""
    if abs(w * H - h * W) <= h * W * 0.02:
        return True
    cw, ch = (round(h * W / H), h) if w * H < h * W else (w, round(w * H / W))
    return w * h >= cw * ch * (1 - outpaint.MAX_PAINT)


def tall(h: int, w: int, W: int, H: int, expand: bool) -> bool:
    """A picture this shape pans in the video — too tall to fill the frame, and more than the
    outpainter could paint around when that's on (it already makes those the frame's shape)."""
    return _pans(h, w, W, H) and not (expand and _painted_ok(h, w, W, H))


def _window(w: int, W: int, H: int) -> int:
    """A frame-high slice shaped like a recap shot: a little taller than wide, so it
    fills the frame's height and about half its width (the rest is the blurred sides)."""
    return max(1, int(w * 1.25))


def _choice(settings, name: str) -> tuple:
    """(mode, pos) for one picture: "pan", "crop" at pos 0..1 of the way down, "rect" (the part
    drawn on it in its large view, as [left, top, right, bottom] fractions), "parts" (several
    such parts, shown in the order drawn — a list of rects), or "split". A pick made for it
    wins; "auto" (or none) takes the project's rule and chosen part."""
    pick = (settings.get("tall_picks") or {}).get(name, "auto")
    if isinstance(pick, (list, tuple)):
        num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
        if len(pick) == 4 and all(num(v) for v in pick):
            return "rect", [min(1.0, max(0.0, float(v))) for v in pick]
        rect = lambda r: [min(1.0, max(0.0, float(v))) for v in r]
        ok = lambda r: isinstance(r, (list, tuple)) and len(r) == 4 and all(num(v) for v in r)
        parts = []
        for r in pick:
            if ok(r):
                parts.append(rect(r))
            elif isinstance(r, dict):  # joined parts: one shot, side by side in the order kept
                side = [rect(x) for x in r.get("side") or [] if ok(x)]
                if len(side) > 1:
                    parts.append({"side": side})
                elif side:
                    parts.append(side[0])
        if parts:
            return "parts", parts
    if isinstance(pick, str) and pick in ("pan", "split", "expand"):
        return pick, 0.0
    if isinstance(pick, str) and pick in POS:
        return "crop", POS[pick]
    if isinstance(pick, (int, float)) and not isinstance(pick, bool):
        return "crop", min(1.0, max(0.0, float(pick) / 100.0))  # the picker's 0-100 from the top
    return settings.get("tall_mode", "pan"), POS.get(settings.get("tall_crop", "top"), 0.0)


def _wide_window(h: int, W: int, H: int) -> int:
    """The widest window that still shows whole in the frame — the horizontal _window."""
    return max(1, int(h * PAN_OVERFLOW * W / H))


def _spread(length: int, win: int) -> list[int]:
    """Window starts covering 0..length-win, evenly spread, neighbours overlapping."""
    n = max(1, math.ceil((length - win) / (win * (1 - OVERLAP))) + 1)
    return [round(k * (length - win) / (n - 1)) for k in range(n)]


def _copy_name(src: Path, W: int, H: int, tag: str) -> str:
    try:
        st = src.stat()
        stat = [str(src), st.st_size, st.st_mtime_ns]
    except OSError:
        stat = [str(src), None, None]
    digest = hashlib.sha1(json.dumps([VERSION, W, H, tag, stat]).encode()).hexdigest()[:16]
    ext = src.suffix.lower() if src.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".jpg"
    return f"{src.stem[:40]}-{digest}{ext}"


def _joined(img: np.ndarray, boxes: list) -> np.ndarray:
    """The picture one drawn part shows: the crop for a single box, or several crops side by
    side (joined parts), all scaled to the smallest height so none is enlarged blurry, on a
    dark gutter between them like the page's own gap."""
    crops = [img[y0:y1, x0:x1] for x0, y0, x1, y1 in boxes]
    crops = [c for c in crops if c.size]
    if len(crops) <= 1:
        return crops[0] if crops else img
    h = min(c.shape[0] for c in crops)
    fit = [cv2.resize(c, (max(1, round(c.shape[1] * h / c.shape[0])), h), interpolation=cv2.INTER_AREA)
           for c in crops]
    gap = max(6, round(h * 0.015))
    out = np.full((h, sum(c.shape[1] for c in fit) + gap * (len(fit) - 1), 3), 24, np.uint8)
    x = 0
    for c in fit:
        out[:, x:x + c.shape[1]] = c
        x += c.shape[1] + gap
    return out


def _save(path: Path, img: np.ndarray):
    params = [cv2.IMWRITE_JPEG_QUALITY, 95] if path.suffix in (".jpg", ".jpeg") else []
    ok, data = cv2.imencode(path.suffix, img, params)
    if not ok:
        raise RuntimeError(f"Couldn't save {path.name}")
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data.tobytes())
    tmp.replace(path)


def attach(items: list, project_dir: Path, size: tuple, settings: dict, compute: bool = False,
           workers: int = 1, progress=None) -> None:
    """Point each scene's too-tall pictures at their cropped copies or slice copies (in the
    project's crop folder): the ones made before, and with compute the rest too. A split picture
    becomes several, so its scene shows each piece in turn like a scene of several pictures.
    Drawn parts apply to a picture of any shape — tall or not, the drawn region is kept.
    Strips scroll already, so only scenes are cut."""
    W, H = size
    folder = project_dir / "crop"
    todo = {}   # src path -> [(dst path, box to cut out)]
    picks = settings.get("tall_picks") or {}
    for it in items:
        if it.get("type") != "scene":
            continue
        srcs = it.get("image_src") or [Path(p).name for p in it["images"]]
        for i, p in enumerate(it["images"]):
            src = Path(p)
            name = srcs[i] if i < len(srcs) else src.name
            mode, pos = _choice(settings, name)
            if mode in ("pan", "expand") or name in (settings.get("expand_picks") or {}):
                continue  # pan: scrolled; expand/expand_picks: the outpainter owns it
            wh = dims(src)
            # a pick made on the picture applies to it whatever its shape; the project's rule
            # only touches the pictures that pan (too tall to fill the frame)
            picked = picks.get(name) not in (None, "auto")
            if not wh or (mode not in ("rect", "parts") and not picked and not _pans(wh[0], wh[1], W, H)):
                continue
            h, w = wh
            if mode == "rect":  # the part drawn on it: [left, top, right, bottom] fractions
                l, t, r, b = pos
                box = (round(l * w), round(t * h), round(r * w), round(b * h))
                if box[2] - box[0] < 4 or box[3] - box[1] < 4:
                    continue  # a stray click, not a part
                todo[src] = [(folder / _copy_name(src, W, H, f"r{l:g}t{t:g}r{r:g}b{b:g}"), [box])]
                continue
            if mode == "parts":  # the parts drawn on it, each a shot of the scene, in order
                jobs = []  # {"side": [...]} entries are one shot: their parts joined side by side
                for k, part in enumerate(pos):
                    rects = (part.get("side") or []) if isinstance(part, dict) else [part]
                    boxes = [(round(l * w), round(t * h), round(r * w), round(b * h))
                             for l, t, r, b in rects]
                    boxes = [b for b in boxes if b[2] - b[0] >= 4 and b[3] - b[1] >= 4]
                    if boxes:
                        tag = f"p{k}" + "".join(f"r{l:g}t{t:g}r{r:g}b{b:g}" for l, t, r, b in rects)
                        jobs.append((folder / _copy_name(src, W, H, tag), boxes))
                if jobs:
                    todo[src] = jobs
                continue
            win_h, win_w = min(h, _window(w, W, H)), min(w, _wide_window(h, W, H))
            if mode == "crop":  # the window at pos, along the side that overflows the frame
                if h > win_h:
                    y = round(pos * (h - win_h))
                    todo[src] = [(folder / _copy_name(src, W, H, f"{mode}{pos:g}"), (0, y, w, y + win_h))]
                elif w > win_w:
                    x = round(pos * (w - win_w))
                    todo[src] = [(folder / _copy_name(src, W, H, f"{mode}{pos:g}x"), (x, 0, x + win_w, h))]
                continue
            # split: frame-fitting slices down or across; a picture that fits is cut in halves
            jobs = []
            if h > win_h:
                tops = _spread(h, win_h)
                jobs = [(folder / _copy_name(src, W, H, f"s{k}of{len(tops)}"), [(0, y, w, y + win_h)])
                        for k, y in enumerate(tops)]
            elif w > win_w:
                lefts = _spread(w, win_w)
                jobs = [(folder / _copy_name(src, W, H, f"s{k}of{len(lefts)}"), [(x, 0, x + win_w, h)])
                        for k, x in enumerate(lefts)]
            elif picked and h >= w:
                jobs = [(folder / _copy_name(src, W, H, f"s{k}of2"), [b])
                        for k, b in enumerate([(0, 0, w, (h + 1) // 2), (0, h // 2, w, h)])]
            elif picked:
                jobs = [(folder / _copy_name(src, W, H, f"s{k}of2"), [b])
                        for k, b in enumerate([(0, 0, (w + 1) // 2, h), (w // 2, 0, w, h)])]
            todo[src] = jobs
    missing = [(src, dst, boxes) for src, jobs in todo.items() for dst, boxes in jobs if not dst.exists()]
    if missing and compute:
        folder.mkdir(parents=True, exist_ok=True)
        imgs = {}

        def one(job):
            src, dst, boxes = job
            if src not in imgs:
                imgs[src] = imread(src)
            img = imgs[src]
            if img is not None:
                _save(dst, _joined(img, boxes))
        pool = ThreadPoolExecutor(max(1, workers))
        try:
            for i, f in enumerate([pool.submit(one, job) for job in missing], 1):
                f.result()
                if progress:
                    progress(i, len(missing))
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
    for it in items:
        if it.get("type") != "scene":
            continue
        srcs = it.get("image_src") or [Path(p).name for p in it["images"]]
        bub = it.get("bubbled") or [True] * len(it["images"])
        cov = it.get("covers") or [None] * len(it["images"])
        images, bubbled, covers, bases = [], [], [], []
        for i, p in enumerate(it["images"]):
            cut = [dst for dst, _ in todo.get(Path(p), []) if dst.exists()]
            keep = cut or [p]
            images += keep
            bubbled += [bub[i] if i < len(bub) else True] * len(keep)
            covers += [cov[i] if i < len(cov) else None] * len(keep)
            bases += [srcs[i] if i < len(srcs) else Path(p).name] * len(keep)
        it["images"], it["bubbled"] = images, bubbled
        if "covers" in it:
            it["covers"] = covers
        if "image_src" in it:
            it["image_src"] = bases


def prune(project_dir: Path, items: list) -> None:
    """Delete the cropped copies and slices that none of items uses any more."""
    folder = project_dir / "crop"
    used = {Path(x).name for it in items for x in (it.get("images") or [])}
    for f in folder.glob("*") if folder.exists() else []:
        if f.name not in used:
            f.unlink(missing_ok=True)
