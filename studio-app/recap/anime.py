"""Redraw every picture in an anime look for the video (a project's Video stage's panel → More
settings → Anime look), by AnimeGANv2 (CC BY-SA 4.0, by Asher Chan et al.; the PyTorch port by
bryandlee), or clean and sharpen it as drawn with IllustrationJaNai V3 SPAN (CC BY-NC 4.0, by
the-database; trained on manga, manhwa and webtoon art). The weights (~35 MB) are downloaded on
request, never shipped with the app.

Stylized copies are kept in the project's anime folder, named after the picture and the style they
come from, and reused while that picture doesn't change.
"""
import hashlib
import json
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from . import addon, store
from .panels import imread

DOWNLOAD = addon.Download(store.ADDONS_DIR / "anime", {
    "face_paint_512_v2.pt": ("Alpha5472/univex-models", "main",
                             "AnimeGANv2-pytorch/face_paint_512_v2.pt", 8601086,
                             "06b88a204eb230889444ad868ee5608f4fce5d4ff7b7738acaa4209c2b8fdca7"),
    "face_paint_512_v1.pt": ("Alpha5472/univex-models", "main",
                             "AnimeGANv2-pytorch/face_paint_512_v1.pt", 8603556,
                             "f27b45d17c6f4d027753026aeb7e0a558bb95cff5d03a207ac06ca0a372d5316"),
    "paprika.pt": ("Alpha5472/univex-models", "main",
                   "AnimeGANv2-pytorch/paprika.pt", 8603556,
                   "3eaba1b6d01e88ea32b16a6006b04eb3f60327c1dcc841de640d3196898da344"),
    "celeba_distill.pt": ("Alpha5472/univex-models", "main",
                          "AnimeGANv2-pytorch/celeba_distill.pt", 8603556,
                          "a3740d98f99efe2ee6c332de2b800f542ddbb2d15e835c07e9bf667c29cef8a7"),
    # "enhance" isn't a repaint: IllustrationJaNai V3detail SPAN S (2x) cleans and sharpens manga,
    # manhwa and webtoon art as drawn (CC BY-NC 4.0, by the-database; ONNX by Lolle2000la — a
    # GitHub release asset, not on Hugging Face)
    "2x_IllustrationJaNai_V3detail_SPAN_S_40k_fp16.onnx": ("", "",
        "https://github.com/komi-kun/komi-kun-upscale-models/releases/download/upscale-models-v1/"
        "2x_IllustrationJaNai_V3detail_SPAN_S_40k_fp16.onnx", 839921,
        "77434949223b70bccd95869c1d52111397180cc9d23b18ef9585f9dc85c238e3"),
})
STYLES = [  # (the setting's value, what the list calls it); "enhance" runs the manhwa model, the rest a GAN
    ("enhance", "Clean up the art (manhwa/manga, keeps the drawing)"),
    ("face_paint_512_v2", "Face paint v2"),
    ("face_paint_512_v1", "Face paint v1"),
    ("paprika", "Paprika"),
    ("celeba_distill", "Celeb distill"),
]
VERSION = 4   # bump when the stylizing changes, so pictures are restyled (4: enhance upscales 2x)
MAX_SIDE = 1400  # bigger pictures are stylized at this size and scaled back (faster, looks the same)
_nets = {}
_sr = None
_lock = threading.Lock()
SR_FILE = "2x_IllustrationJaNai_V3detail_SPAN_S_40k_fp16.onnx"
SR_STYLE = "enhance"
# the same model, asked for on the small pictures only (the Anime look's "enhance small": a picture
# already frame-size or bigger is left as it is — it's only the ones the video would enlarge that
# need the model's sharpening)
SMALL_STYLE = "enhance_small"


def installed() -> bool:
    return DOWNLOAD.installed()


def wanted(settings) -> bool:
    return bool(settings.get("anime_style")) and installed()


def _generator():
    """AnimeGANv2's generator network (bryandlee/animegan2-pytorch's model.py, vendored: it's tiny)."""
    import torch
    import torch.nn as nn

    class ConvNormLReLU(nn.Sequential):
        def __init__(self, in_ch, out_ch, kernel_size=3, stride=1, padding=1, pad_mode="reflect",
                     groups=1, bias=False):
            pad_layer = {"zero": nn.ZeroPad2d, "same": nn.ReplicationPad2d,
                         "reflect": nn.ReflectionPad2d}
            super().__init__(
                pad_layer[pad_mode](padding),
                nn.Conv2d(in_ch, out_ch, kernel_size=kernel_size, stride=stride, padding=0,
                          groups=groups, bias=bias),
                nn.GroupNorm(num_groups=1, num_channels=out_ch, affine=True),
                nn.LeakyReLU(0.2, inplace=True))

    class InvertedResBlock(nn.Module):
        def __init__(self, in_ch, out_ch, expansion_ratio=2):
            super().__init__()
            self.use_res_connect = in_ch == out_ch
            bottleneck = int(round(in_ch * expansion_ratio))
            layers = []
            if expansion_ratio != 1:
                layers.append(ConvNormLReLU(in_ch, bottleneck, kernel_size=1, padding=0))
            layers.append(ConvNormLReLU(bottleneck, bottleneck, groups=bottleneck, bias=True))
            layers.append(nn.Conv2d(bottleneck, out_ch, kernel_size=1, padding=0, bias=False))
            layers.append(nn.GroupNorm(num_groups=1, num_channels=out_ch, affine=True))
            self.layers = nn.Sequential(*layers)

        def forward(self, input):
            out = self.layers(input)
            if self.use_res_connect:
                out = input + out
            return out

    class Generator(nn.Module):
        def __init__(self):
            super().__init__()
            self.block_a = nn.Sequential(
                ConvNormLReLU(3, 32, kernel_size=7, padding=3),
                ConvNormLReLU(32, 64, stride=2, padding=(0, 1, 0, 1)),
                ConvNormLReLU(64, 64))
            self.block_b = nn.Sequential(
                ConvNormLReLU(64, 128, stride=2, padding=(0, 1, 0, 1)),
                ConvNormLReLU(128, 128))
            self.block_c = nn.Sequential(
                ConvNormLReLU(128, 128),
                InvertedResBlock(128, 256, 2),
                InvertedResBlock(256, 256, 2),
                InvertedResBlock(256, 256, 2),
                InvertedResBlock(256, 256, 2),
                ConvNormLReLU(256, 128))
            self.block_d = nn.Sequential(
                ConvNormLReLU(128, 128),
                ConvNormLReLU(128, 128))
            self.block_e = nn.Sequential(
                ConvNormLReLU(128, 64),
                ConvNormLReLU(64, 64),
                ConvNormLReLU(64, 32, kernel_size=7, padding=3))
            self.out_layer = nn.Sequential(
                nn.Conv2d(32, 3, kernel_size=1, stride=1, padding=0, bias=False),
                nn.Tanh())

        def forward(self, input):
            import torch.nn.functional as F
            out = self.block_a(input)
            half_size = out.size()[-2:]
            out = self.block_b(out)
            out = self.block_c(out)
            out = F.interpolate(out, half_size, mode="bilinear", align_corners=True)
            out = self.block_d(out)
            out = F.interpolate(out, input.size()[-2:], mode="bilinear", align_corners=True)
            out = self.block_e(out)
            return self.out_layer(out)

    return Generator()


def _net(style: str, gpu: bool):
    """The style's generator, loaded once per style, on the GPU when the app uses it."""
    global _nets
    with _lock:
        key = (style, gpu)
        if key not in _nets:
            import torch
            net = _generator()
            net.load_state_dict(torch.load(DOWNLOAD.path(style + ".pt"), map_location="cpu",
                                           weights_only=True))
            device = "cuda" if gpu and torch.cuda.is_available() else "cpu"
            _nets[key] = (net.to(device).eval(), device)
        return _nets[key]


def _sr_model():
    """The enhance session (onnxruntime, on the GPU when the app uses it — around ten seconds a
    page on a CPU: the picture is fed at up to ENHANCE_FEED and upscaled 2x)."""
    global _sr
    with _lock:
        if _sr is None:
            import onnxruntime as ort
            from . import gpu
            use_gpu = store.global_settings().get("use_gpu", True)
            try:
                _sr = ort.InferenceSession(str(DOWNLOAD.path(SR_FILE)), providers=gpu.providers(use_gpu))
            except Exception:  # the GPU session didn't start: the CPU
                _sr = ort.InferenceSession(str(DOWNLOAD.path(SR_FILE)), providers=["CPUExecutionProvider"])
        return _sr


ENHANCE_FEED = 1_400_000  # fed at most this many pixels (speed vs detail); smaller pictures whole
ENHANCE_OUT = 9_000_000   # the enhanced copy at most this many pixels: it's a 2x picture the video
                          # scales down to the frame — that downscale is what makes it look sharper


def _enhance(img: np.ndarray) -> np.ndarray:
    """img (BGR) cleaned, sharpened and doubled by the manhwa model (BGR, twice the size — or the
    picture's own size for pieces too tall to feed whole, never smaller)."""
    session = _sr_model()
    h, w = img.shape[:2]
    feed = min(1.0, (ENHANCE_FEED / (h * w)) ** 0.5)
    sh, sw = max(8, round(h * feed)), max(8, round(w * feed))
    small = cv2.resize(img, (sw, sh), interpolation=cv2.INTER_AREA) if feed < 1.0 else img
    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
    x = rgb.transpose(2, 0, 1)[None].astype(np.float16) / np.float16(255)  # the model is fp16
    out = session.run(None, {session.get_inputs()[0].name: x})[0][0]
    out = np.clip(out.astype(np.float32).transpose(1, 2, 0) * 255, 0, 255).round().astype(np.uint8)
    out_bgr = cv2.cvtColor(out, cv2.COLOR_RGB2BGR)
    oh, ow = out_bgr.shape[:2]
    cap = min(1.0, (ENHANCE_OUT / (oh * ow)) ** 0.5)
    if cap < 1.0:
        out_bgr = cv2.resize(out_bgr, (round(ow * cap), round(oh * cap)), interpolation=cv2.INTER_AREA)
    if out_bgr.shape[0] < h or out_bgr.shape[1] < w:
        out_bgr = cv2.resize(out_bgr, (w, h), interpolation=cv2.INTER_CUBIC)  # never less than the source
    return out_bgr


def forget() -> None:
    global _nets, _sr
    with _lock:
        _nets = {}
        _sr = None


def stylize(img: np.ndarray, style: str = "face_paint_512_v2", gpu: bool = True) -> np.ndarray:
    """img (BGR) redrawn in the style's anime look (BGR, same size), or cleaned up and doubled
    when the style is "enhance"."""
    if style == SR_STYLE:
        return _enhance(img)
    import torch
    net, device = _net(style, gpu)
    h, w = img.shape[:2]
    scale = min(1.0, MAX_SIDE / max(h, w))
    small = cv2.resize(img, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA) \
        if scale < 1.0 else img
    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
    x = torch.from_numpy(rgb.transpose(2, 0, 1)[None].astype(np.float32) / 127.5 - 1).to(device)
    with torch.no_grad():
        out = net(x).squeeze(0).clamp(-1, 1).cpu().numpy() * 0.5 + 0.5
    out_bgr = cv2.cvtColor((out.transpose(1, 2, 0) * 255).round().astype(np.uint8), cv2.COLOR_RGB2BGR)
    return cv2.resize(out_bgr, (w, h), interpolation=cv2.INTER_CUBIC) if scale < 1.0 else out_bgr


def _copy_name(src: Path, style: str) -> str:
    try:
        st = src.stat()
        stat = [str(src), st.st_size, st.st_mtime_ns]
    except OSError:
        stat = [str(src), None, None]
    digest = hashlib.sha1(json.dumps([VERSION, style, stat]).encode()).hexdigest()[:16]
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


def attach(items: list, project_dir: Path, compute: bool = False, settings: dict | None = None,
           workers: int = 1, progress=None, redo: bool = False) -> None:
    """Point each item's pictures (a scene's images, a strip's pages) at their stylized copies: the
    ones made before, and with compute the rest too (workers at a time; progress(done, total)).
    redo remakes every copy."""
    s = settings or {}
    style = s.get("anime_style") or "face_paint_512_v2"
    folder = project_dir / "anime"
    todo = {}
    for it in items:
        for src in ([Path(p) for p in it["images"]] if it.get("type") == "scene" else
                    [Path(p) for p, _, _ in it.get("pages", [])]):
            todo[src] = folder / _copy_name(src, style)
    missing = list(todo) if redo else [src for src, dst in todo.items() if not dst.exists()]
    if missing and compute:
        folder.mkdir(parents=True, exist_ok=True)
        gpu = store.global_settings().get("use_gpu", True)
        small_only = style == SMALL_STYLE
        if small_only:
            from . import video
            fw, fh = video.frame_size(s)
        real = SR_STYLE if small_only else style

        def one(src):
            img = imread(src)
            if img is None:
                return
            if small_only and img.shape[0] >= fh and img.shape[1] >= fw:
                try:  # already as big as the frame: kept as it is, so it isn't checked again
                    shutil.copyfile(src, todo[src])
                except OSError:
                    _save(todo[src], img)
            else:
                _save(todo[src], stylize(img, real, gpu))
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
            it["images"] = [todo[Path(p)] if todo[Path(p)].exists() else p for p in it["images"]]
        else:
            it["pages"] = [(todo[Path(p)] if todo[Path(p)].exists() else p, pw, ph)
                           for p, pw, ph in it["pages"]]


def prune(project_dir: Path, items: list) -> None:
    """Delete the stylized copies that none of items uses any more."""
    folder = project_dir / "anime"
    used = {Path(x).name for it in items
            for x in (it.get("images") or [q for q, _, _ in it.get("pages", [])])}
    for f in folder.glob("*") if folder.exists() else []:
        if f.name not in used:
            f.unlink(missing_ok=True)
