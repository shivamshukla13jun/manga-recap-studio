"""Paint the sides a scene's picture is missing to fill the video's frame (a project's Video
stage's panel → Fill the frame → Paint the missing sides), so it covers the view whole instead of
being cropped: outpainting. The painter is LaMa — "Resolution-robust Large Mask Inpainting with
Fourier Convolutions" (Apache-2.0, Suvorov et al., advimman/lama; ONNX export by Carve, ~208 MB,
downloaded on request, never shipped). The picture is padded to the frame's shape, the padding is
the mask LaMa fills — at its fixed 512×512 input, squashed, then scaled back, so only what it
paints is ever touched by the squash, never the picture itself.

Expanded copies are kept in the project's outpaint folder, named after the picture and the frame
they were made for, and reused while the picture doesn't change.
"""
import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from . import addon, store
from .panels import imread

DOWNLOAD = addon.Download(store.ADDONS_DIR / "lama", {
    "lama_fp32.onnx": ("Carve/LaMa-ONNX", "c3c0c9e468934d62e79c329e35d82dd09ff8c444",
                       "lama_fp32.onnx", 208044816,
                       "1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6"),
})
VERSION = 1  # bump when the expanding changes, so pictures are expanded again
FEED = 512   # the model's fixed input size
MAX_PAINT = 0.6  # the most of a canvas the model invents (pictures past that pan through the frame)
_session = None
_lock = threading.Lock()


def installed() -> bool:
    return DOWNLOAD.installed()


def _fill(settings) -> str:
    """How the missing sides are made: "lama" paints them (the model), "blur" stretches the
    picture's own colours over them — always matches the art, needs no model."""
    return (settings or {}).get("expand_fill") or "lama"


def _able(settings) -> bool:
    return installed() if _fill(settings) == "lama" else True


def wanted(settings) -> bool:
    """The project's Video stage's panel → Paint the missing sides on, and the model here (not
    needed when the fill is the picture's own colours)."""
    return bool(settings.get("frame_expand")) and _able(settings)


def picked(settings) -> set:
    """The pictures to expand one by one: marked "expand" in tall_picks (whole picture), or with a
    drawn part in expand_picks (that part is kept and the painter fills around it). Both apply even
    when the project's Paint the missing sides is off."""
    return ({name for name, pick in (settings.get("tall_picks") or {}).items() if pick == "expand"}
            | set((settings.get("expand_picks") or {})))


def needed(settings) -> bool:
    """Any picture is to get its sides painted — the project's rule, or a piece's "expand" pick —
    and the model is here (not needed when the fill is the picture's own colours)."""
    return (bool(settings.get("frame_expand")) or bool(picked(settings))) and _able(settings)


def fills_frame(settings) -> bool:
    """Fill the frame covers the view by cropping; Paint the missing sides covers it by painting,
    so it fills the frame on its own."""
    return bool(settings.get("frame_fill")) or wanted(settings)


def _lama():
    """The inpainting session, loaded once, on the GPU when the app uses it (a second or so a
    picture on a CPU: the whole padded canvas is squashed to the model's fixed input)."""
    global _session
    with _lock:
        if _session is None:
            import onnxruntime as ort
            from . import gpu
            use_gpu = store.global_settings().get("use_gpu", True)
            try:
                _session = ort.InferenceSession(str(DOWNLOAD.path("lama_fp32.onnx")),
                                                providers=gpu.providers(use_gpu))
            except Exception:  # the GPU session didn't start: the CPU
                _session = ort.InferenceSession(str(DOWNLOAD.path("lama_fp32.onnx")),
                                                providers=["CPUExecutionProvider"])
        return _session


def forget() -> None:
    global _session
    with _lock:
        _session = None


def expand(img: np.ndarray, W: int, H: int, fill: str = "lama") -> np.ndarray | None:
    """img (BGR) in the frame's shape (W:H): the sides it's missing filled in — by LaMa ("lama"),
    or by the picture itself stretched over the canvas and blurred ("blur": the sides carry the
    picture's own colours, so they never smear or go off-palette). Already the frame's shape,
    about: returned as it is. So far off the frame's shape that most of the canvas would be
    invented (very tall or wide pictures — they smear, and pan better): None."""
    h, w = img.shape[:2]
    if abs(w * H - h * W) <= h * W * 0.02:  # already about the frame's shape
        return img
    if w * H < h * W:
        cw, ch = round(h * W / H), h  # too narrow: sides painted left and right
    else:
        cw, ch = w, round(w * H / W)  # too wide: strips painted above and below
    if w * h / (cw * ch) < 1 - MAX_PAINT:
        return None
    x0, y0 = (cw - w) // 2, (ch - h) // 2
    if fill == "blur":
        filled = cv2.GaussianBlur(cv2.resize(img, (cw, ch), interpolation=cv2.INTER_LINEAR),
                                  (0, 0), max(cw, ch) / 12)
        filled[y0:y0 + h, x0:x0 + w] = img  # the picture itself, untouched
        return filled
    canvas = np.zeros((ch, cw, 3), np.uint8)
    canvas[y0:y0 + h, x0:x0 + w] = img
    mask = np.full((ch, cw), 255, np.uint8)
    mask[y0:y0 + h, x0:x0 + w] = 0
    # the model's input is fixed at 512², so the whole canvas is squashed to it; its answer is
    # only kept where the mask is, so the squash softens the paint, never the picture
    small = cv2.cvtColor(cv2.resize(canvas, (FEED, FEED)), cv2.COLOR_BGR2RGB)
    smask = cv2.resize(mask, (FEED, FEED), interpolation=cv2.INTER_NEAREST)
    session = _lama()
    feeds = {}
    for inp in session.get_inputs():
        c = inp.shape[1] if len(inp.shape) == 4 else 0
        feeds[inp.name] = (small.transpose(2, 0, 1)[None].astype(np.float32) / 255.0 if c == 3
                           else (smask > 127).astype(np.float32)[None, None])
    out = session.run(None, feeds)[0][0]
    filled = cv2.cvtColor(np.clip(out.transpose(1, 2, 0), 0, 255).astype(np.uint8), cv2.COLOR_RGB2BGR)
    filled = cv2.resize(filled, (cw, ch), interpolation=cv2.INTER_CUBIC)
    filled[y0:y0 + h, x0:x0 + w] = img  # the picture itself, untouched
    return filled


def _copy_name(src: Path, W: int, H: int, tag: str = "") -> str:
    try:
        st = src.stat()
        stat = [str(src), st.st_size, st.st_mtime_ns]
    except OSError:
        stat = [str(src), None, None]
    digest = hashlib.sha1(json.dumps([VERSION, W, H, tag, stat]).encode()).hexdigest()[:16]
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


def attach(items: list, project_dir: Path, size: tuple, settings: dict | None = None,
           compute: bool = False, workers: int = 1, progress=None) -> None:
    """Point each scene's pictures at their frame-shaped expanded copies: the ones made before,
    and with compute the rest too (workers at a time; progress(done, total)). Strips already
    fill the width by scrolling, so only scenes get expanded pictures. Without the project's
    frame_expand only the pictures picked "expand" get it (their name in tall_picks)."""
    W, H = size
    every = not settings or bool(settings.get("frame_expand"))
    fill = _fill(settings)
    marks = set() if every else picked(settings)
    rects = (settings.get("expand_picks") or {}) if settings else {}
    folder = project_dir / "outpaint"
    todo, parts = {}, {}  # src -> the drawn part to keep before painting, by its picture's name
    for it in items:
        if it.get("type") != "scene":
            continue
        srcs = it.get("image_src") or [Path(p).name for p in it["images"]]
        for i, p in enumerate(it["images"]):
            name = srcs[i] if i < len(srcs) else Path(p).name
            if not every and name not in marks:
                continue
            src = Path(p)
            rect = rects.get(name)
            if isinstance(rect, (list, tuple)) and len(rect) == 4:
                parts[src] = [min(1.0, max(0.0, float(v))) for v in rect]
            tag = fill + (f":{','.join(f'{v:g}' for v in parts[src])}" if src in parts else "")
            todo[src] = folder / _copy_name(src, W, H, tag)
    missing = [src for src, dst in todo.items() if not dst.exists()]
    if missing and compute:
        folder.mkdir(parents=True, exist_ok=True)

        def one(src):
            img = imread(src)
            if img is None:
                return
            rect = parts.get(src)
            if rect is not None:  # keep the part drawn on it; the painter fills around it
                h0, w0 = img.shape[:2]
                l, t, r, b = rect
                box = (round(l * w0), round(t * h0), round(r * w0), round(b * h0))
                if box[2] - box[0] >= 4 and box[3] - box[1] >= 4:
                    img = img[box[1]:box[3], box[0]:box[2]]
            out = expand(img, W, H, fill)
            if out is not None and (out is not img or rect is not None):
                _save(todo[src], out)  # out is img: the part alone is already frame-shaped — still a copy
            elif out is None and rect is not None:
                _save(todo[src], img)  # too much to invent: the part shows as it was drawn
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
    """Delete the expanded copies that none of items uses any more."""
    folder = project_dir / "outpaint"
    used = {Path(x).name for it in items for x in (it.get("images") or [])}
    for f in folder.glob("*") if folder.exists() else []:
        if f.name not in used:
            f.unlink(missing_ok=True)
