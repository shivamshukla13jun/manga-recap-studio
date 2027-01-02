"""Video export: pan/zoom over each panel, crossfades, narration audio, subtitles.

Frames are drawn with OpenCV, in several processes at once when there are cores to
spare, and piped in order into one ffmpeg. ffmpeg encodes on the GPU when it can (NVIDIA's
NVENC, AMD's AMF or Intel's Quick Sync), and on the CPU otherwise.
"""
import bisect
import functools
import hashlib
import json
import math
import logging
import multiprocessing as mp
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
from multiprocessing import shared_memory
from pathlib import Path

import cv2
import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw

from . import captions, fonts, fx, outpaint
from .panels import imread
from .scenes import stack
from .tts import SAMPLE_RATE

log = logging.getLogger(__name__)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FFMPEG_MISSING = ("ffmpeg not found. Install it or run setup.ps1." if os.name == "nt" else
                  "ffmpeg not found. Install it with your system's package manager (sudo apt install ffmpeg), "
                  "then restart Recap Studio.")
CPU_ENCODER = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]
# NVIDIA's hardware encoder. On a 1080p webtoon export it ran ~2.5x faster than CPU_ENCODER,
# with a slightly closer match to the source (SSIM) and a ~13% smaller file.
GPU_ENCODER = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "23", "-b:v", "0"]
# AMD's (AMF) and Intel's (Quick Sync) hardware encoders, at about the same quality: constant quality,
# no bitrate target. Not measured here (this PC has only an NVIDIA card); each is tried on a few
# frames first and the CPU is used when it doesn't work (see hardware_encoder).
AMD_ENCODER = ["-c:v", "h264_amf", "-usage", "transcoding", "-quality", "balanced", "-rc", "cqp",
               "-qp_i", "21", "-qp_p", "23"]
INTEL_ENCODER = ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", "23", "-look_ahead", "0"]
# tried in this order when the encoder is Automatic: (who makes it, its arguments)
HARDWARE = {"nvidia": ("NVIDIA", GPU_ENCODER), "amd": ("AMD", AMD_ENCODER), "intel": ("Intel", INTEL_ENCODER)}
# drawing in several processes (see _encode_parallel). A process can have its whole run of frames ready ahead of
# ffmpeg: with fewer slots than the run (4 and 30, as before 0.4.0) the others filled their slots and waited while
# one run was handed over, so only one process drew at a time (measured: 4 processes at one process's speed; with
# 6 and 6, 40% faster on a 720p webtoon chapter, the encoder then being the limit)
BLOCK = 6    # frames a drawing process draws in a row before the next one takes over
SLOTS = 6    # frames each drawing process can have ready ahead of ffmpeg
PARALLEL_PIX_FMT = "yuv420p"  # drawing processes convert to the video's colour format themselves
# While frames are handed to ffmpeg, Python's threads switch more often than the usual 5 ms: the hand-off loop
# gives the interpreter lock up at every wait and write, and a busy thread (a request building a big project's
# answer) would otherwise keep it for up to 5 ms each time, which cut a render to a tenth of its speed
HANDOFF_SWITCH_INTERVAL = 0.0005
# automatic: (at most, one per this many cores). Measured at 1080p on 12 cores: 2 processes gave
# ~12% (GPU encoder) and ~8% (CPU encoder) over 1; more gave no more, as the encoder is then the limit
AUTO_PROCESSES = {"gpu": (2, 4), "cpu": (2, 6)}
# joining the chapters takes about half as long as drawing them (5 h 37 min of 720p video: drawn in 15 minutes
# on the GPU, joined in 7½, mostly encoding the narration on one CPU thread); the app passes its own measure
JOIN_COST = 0.5


def find_ffmpeg() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return None


@functools.lru_cache(maxsize=None)
def _encodes(ffmpeg: str, args: tuple) -> bool:
    """True when this ffmpeg can encode a few frames with these encoder arguments (a hardware encoder
    needs a build that has it, the maker's card and its driver)."""
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                            "-i", "color=c=black:s=256x256:r=30", "-frames:v", "3", *args,
                            "-pix_fmt", output_pix_fmt(list(args)), "-f", "null", "-"],
                           capture_output=True, timeout=30, creationflags=NO_WINDOW)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def hardware_encoder(ffmpeg: str | None) -> str | None:
    """Which GPU's encoder works here ("nvidia", "amd" or "intel"), or None (then the CPU encodes)."""
    return next((k for k, (_, args) in HARDWARE.items() if ffmpeg and _encodes(ffmpeg, tuple(args))), None)


def is_hardware(encoder_args) -> bool:
    return encoder_args is not CPU_ENCODER and list(encoder_args) != CPU_ENCODER


def output_pix_fmt(encoder_args) -> str:
    """The video's colour format: Intel's encoder only takes NV12 (the same 4:2:0 layout, interleaved)."""
    return "nv12" if list(encoder_args)[:2] == ["-c:v", "h264_qsv"] else "yuv420p"


def _ease(p: float) -> float:
    p = min(1.0, max(0.0, p))
    return p * p * (3 - 2 * p)


def _srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


FOCUS_ZOOM = 1.4  # zooming toward a scene's subject goes at most this far past fitting the frame
# filling the frame: a picture taller or wider than this much over the frame's shape pans through
# instead of being cropped that far; anything nearer 16:9 covers it whole, statically (cropped)
PAN_OVERFLOW = 1.5
# an "impact" scene's picture punches in and shakes at its start (see Clip.placement)
IMPACT_SECONDS = 0.7
IMPACT_PX = 10.0
FLASH_SECONDS = 0.25  # a "flash" scene's white flash-in
# the cinematic camera (a "cinematic" scene, Clip._cinematic): a new framing every CINE_CUT_SECONDS, cycling through
# these zooms (wide, close, medium, extreme close); a close-up aims at the subject, else the upper third
CINE_CUT_SECONDS = 1.6
CINE_ZOOMS = (1.05, 1.45, 1.25, 1.55)
CINE_CLOSE = 1.4       # a framing at least this tight is a close-up
CINE_DRIFT = 0.10      # how far a shot drifts across the picture (a fraction of it), at a steady pace
CINE_HEADROOM = 1.02   # the picture covers the frame with this much to spare, so a shake never shows its edge
CINE_PUNCH = 0.14      # the punch-in at each cut, settling in about a fifth of a second
CINE_PUNCH_DECAY = 9.0
CINE_SHAKE = 9.0       # px at 1920 wide, after each cut, dying away fast
CINE_SHAKE_DECAY = 14.0
CINE_FLASH_SECONDS = 0.16  # just after a cut the frame softens and lifts in brightness, back to normal over this
CINE_BLUR = 5.0        # the softening's blur at 1080 high
CINE_LIFT = 22.0       # the brightness lift at a cut

# the sides behind a fitted picture (the backdrop settings): "blur" is its zoomed copy;
# "video" plays the project's backdrop file behind it — a folder holding its one video
BACKDROP_EXTS = (".mp4", ".webm", ".mov", ".mkv", ".m4v", ".avi")


def backdrop_file(project_dir) -> Path | None:
    """The video a project plays behind its panels (backdrop_style "video"), or None."""
    folder = Path(project_dir) / "backdrop"
    if folder.is_dir():
        for f in sorted(folder.iterdir()):
            if f.suffix.lower() in BACKDROP_EXTS:
                return f
    return None


class VideoBg:
    """A video looping behind the panels instead of the picture's blurred sides.

    Only the path lives in it until a frame is asked for, so a clip carrying it stays cheap
    to send to a drawing process. offset: where in the video it starts — the renderer sets
    each scene's to where it begins, so the background plays continuously across the chapter."""

    def __init__(self, path, W: int, H: int, alpha: float, offset: float = 0.0):
        self.path, self.W, self.H = str(path), W, H
        self.alpha, self.offset = min(1.0, max(0.0, float(alpha))), float(offset)
        self._cap = self._last = None
        self._pos, self._frames = -1, 0
        self._fps = 25.0

    def __getstate__(self):  # sent to drawing processes without the open video
        return {**self.__dict__, "_cap": None}

    def frame(self, t: float):
        """The backdrop at t seconds in, covering the frame at alpha brightness; None when the
        video can't be read (the caller falls back to the blurred copy)."""
        if self._cap is None:
            cap = cv2.VideoCapture(self.path)
            if not cap.isOpened():
                return None
            self._fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
            self._frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
            self._cap = cap
        idx = max(0, int((t + self.offset) * self._fps))
        if self._frames:
            idx %= self._frames  # it loops
        if idx == self._pos:
            return self._last
        if idx < self._pos:  # an earlier frame is asked for (a crossfade, or a loop point): rewind
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            self._pos = idx - 1
        fr = None
        while self._pos < idx:
            ok, fr = self._cap.read()
            if not ok:  # a tail that won't read (a count too high): keep the last good frame for it
                self._pos = idx
                break
            self._pos += 1
        if fr is not None:
            w, h = fr.shape[1], fr.shape[0]
            s = max(self.W / w, self.H / h)
            img = cv2.resize(fr, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
            y0, x0 = max(0, (img.shape[0] - self.H) // 2), max(0, (img.shape[1] - self.W) // 2)
            img = img[y0:y0 + self.H, x0:x0 + self.W]
            self._last = img if self.alpha == 1.0 else cv2.convertScaleAbs(img, alpha=self.alpha)
        return self._last


def _cine_fit(pw: int, ph: int, W: int, H: int) -> tuple[str, float, float]:
    """A picture on the cinematic camera: (mode, its scale at the base framing, its largest scale). A picture too tall
    or wide to frame is panned through at the scale that fills the frame's width or height; any other covers the frame
    and is framed in turn (see Clip._cinematic)."""
    if ph * (W / pw) > H * PAN_OVERFLOW:
        s = W / pw * CINE_HEADROOM
        return "cine_pan_v", s, s * (1 + CINE_PUNCH)
    if pw * (H / ph) > W * PAN_OVERFLOW:
        s = H / ph * CINE_HEADROOM
        return "cine_pan_h", s, s * (1 + CINE_PUNCH)
    s = max(W / pw, H / ph) * CINE_HEADROOM
    return "cine", s, s * max(CINE_ZOOMS) * (1 + CINE_PUNCH)


def _drift(aim: float, half: float, span: float, flip: bool) -> tuple[float, float]:
    """A shot's aim across the picture (fractions), from one side of its span to the other, steadily: span long, kept
    where the frame stays on the picture (half: the frame's half-size in picture fractions), flipped for every other shot."""
    lo, hi = half, 1 - half
    span = min(span, hi - lo)
    a = min(max(aim - span / 2, lo), hi - span)
    return (a + span, a) if flip else (a, a + span)


class Clip:
    def __init__(self, img: np.ndarray, duration: float, W: int, H: int, motion: bool, focus=None,
                 effect=None, fill=False, backdrop=None, bg_alpha=0.85, bg_kind="blur"):
        """focus: the scene's subject [center x, center y, width, height] as fractions of the picture (see
        focus.py); a scene that zooms then zooms in toward it instead of the middle.
        fill: cover the whole frame, cropping the overflow, instead of fitting inside a blurred backdrop —
        a picture too tall or wide to crop is panned through, filling the frame the whole way.
        backdrop: a VideoBg playing behind the fitted picture instead of the blurred copy;
        bg_alpha: the sides' brightness when it blurs (or when the video can't be read);
        bg_kind: "sharp" fills the sides with the picture itself, full detail, not the blur."""
        self.duration = duration
        self.effect = effect
        self.vbg, self.bg_alpha, self.bg_kind = backdrop, min(1.0, max(0.0, float(bg_alpha))), bg_kind
        self.W, self.H = W, H
        ph, pw = img.shape[:2]
        margin = 1.0  # the panel touches the frame's edges, like recap videos do
        self.mode, s_max = None, None
        self.subject = (float(focus[0]), float(focus[1])) if focus else (0.5, 1 / 3)  # a close-up's aim
        if effect == "cinematic":
            self.mode, fit, s_max = _cine_fit(pw, ph, W, H)
        elif fill:
            # a little past exactly covering (1.04), so a shake or punch never shows a sliver of backdrop
            s_w, s_h = W / pw, H / ph
            if ph * s_w > H * PAN_OVERFLOW:
                self.mode, self.s_pan = "pan_v", s_w * 1.04   # tall: full width, panned down through it
                fit = s_max = self.s_pan
            elif pw * s_h > W * PAN_OVERFLOW:
                self.mode, self.s_pan = "pan_h", s_h * 1.04   # wide: full height, panned across it
                fit = s_max = self.s_pan
            elif motion:
                self.mode, fit, s_max = "zoom", max(s_w, s_h) * 1.04, max(s_w, s_h) * 1.04 * 1.06
            else:
                self.mode, fit, s_max = "static", max(s_w, s_h) * 1.04, max(s_w, s_h) * 1.04
        if self.mode is None:
            fit = min(W * margin / pw, H * margin / ph)
            # pan scale: fill the frame's width (or height), but keep at least a
            # roughly square window of the panel in view so it isn't over-zoomed
            scale_w = max(fit, min(W * margin / pw, H * margin / (0.75 * pw)))
            scale_h = max(fit, min(H * margin / ph, W * margin / (0.75 * ph)))
            tall = ph * scale_w > H * 1.25
            wide = pw * scale_h > W * 1.25
            # a long or wide picture sits centered, the whole of it in view like a normal scene —
            # panning through it reads as scrolling; an action scene's kick comes from the
            # impact punch instead
            if motion and not (tall or wide):
                self.mode, s_max = "zoom", fit * 1.06
            else:
                self.mode, s_max = "static", fit
        self.fit = fit
        self.end = None  # zooming toward the subject: (scale, picture center on screen) at the end
        if self.mode == "zoom" and focus:
            fx, fy, fw, fh = focus

            def center(size, screen, f, s):  # along one side: the subject toward the middle, the picture
                span = size * s              # staying inside the frame where it fits, covering it where it doesn't
                left = min(max(0.0, screen - span), max(min(0.0, screen - span), screen / 2 - f * span))
                return left + span / 2

            def off(s, cx, cy):  # how far the subject is from the middle of the frame
                return np.hypot(cx + (fx - 0.5) * pw * s - W / 2, cy + (fy - 0.5) * ph * s - H / 2)
            # in far enough that the subject fills about 3/4 of the frame, within limits; less when that
            # would carry a subject near the picture's edge further from the middle than it starts
            s1 = min(fit * FOCUS_ZOOM, max(fit * 1.06, fit * 0.75 / max(fw, fh, 1e-3)))
            start = off(fit, W / 2, H / 2)
            while s1 > fit * 1.06 and off(s1, center(pw, W, fx, s1), center(ph, H, fy, s1)) > start:
                s1 = max(fit * 1.06, s1 * 0.97)
            self.end = (s1, center(pw, W, fx, s1), center(ph, H, fy, s1))
            s_max = s1
        # the sharp backdrop needs the picture at full detail: it's made here, before the
        # pre-shrink below softens it (the blurred copy is small anyway, made lazily after)
        self.bg = (self._sharp_bg(img, pw, ph) if self.vbg is None and self.bg_kind == "sharp" else None)
        # pre-shrink big sources once so per-frame warps stay cheap
        pre = min(1.0, s_max * 1.05)
        if pre < 1.0:
            img = cv2.resize(img, (max(1, int(pw * pre)), max(1, int(ph * pre))), interpolation=cv2.INTER_AREA)
        self.img, self.pre = img, pre
        self.pw, self.ph = pw, ph
        self.s_pan = s_max
        # the blurred backdrop, made lazily only when there's no video playing behind instead
        if self.vbg is None and self.bg is None:
            self.bg = self._blur_bg()
        self._still = None  # a static clip's picture, drawn once (never when an effect animates it)
        self._white = np.full((H, W, 3), 255, np.uint8) if effect == "flash" else None

    def _sharp_bg(self, img: np.ndarray, pw: int, ph: int) -> np.ndarray:
        """The picture cover-scaled to fill the frame at full detail — the sides it sits in."""
        W, H = self.W, self.H
        cover = max(W / pw, H / ph)
        bg = cv2.resize(img, (int(pw * cover) + 2, int(ph * cover) + 2),
                        interpolation=cv2.INTER_AREA if cover < 1 else cv2.INTER_LINEAR)
        y0, x0 = (bg.shape[0] - H) // 2, (bg.shape[1] - W) // 2
        return (bg[y0:y0 + H, x0:x0 + W].astype(np.float32) * self.bg_alpha).astype(np.uint8)

    def _blur_bg(self) -> np.ndarray:
        """The picture cover-scaled to fill the frame, blurred and dimmed — the sides it sits in."""
        W, H, pw, ph = self.W, self.H, self.pw, self.ph
        cover = max(W / pw, H / ph)
        small = cv2.resize(self.img, (max(1, int(pw * cover / 8)), max(1, int(ph * cover / 8))),
                           interpolation=cv2.INTER_AREA)
        small = cv2.GaussianBlur(small, (0, 0), 4)
        bg = cv2.resize(small, (int(pw * cover) + 2, int(ph * cover) + 2), interpolation=cv2.INTER_LINEAR)
        y0 = (bg.shape[0] - H) // 2
        x0 = (bg.shape[1] - W) // 2
        return (bg[y0:y0 + H, x0:x0 + W].astype(np.float32) * self.bg_alpha).astype(np.uint8)

    def frame(self, t: float, out: np.ndarray | None = None) -> np.ndarray:
        """The picture at time t, drawn into out (H x W x 3) when given."""
        if self._still is not None:
            if out is None:
                return self._still.copy()
            np.copyto(out, self._still)
            return out
        W, H, pw, ph = self.W, self.H, self.pw, self.ph
        if self.effect == "cinematic":
            s, tx, ty = self._cinematic(t)
        else:
            s, tx, ty = self.placement(_ease(t / self.duration) if self.duration > 0 else 1.0)
        k = s / self.pre  # scale relative to the pre-shrunk image
        b = self.vbg.frame(t) if self.vbg is not None else None
        if b is None:  # the blurred copy — or the fallback when the backdrop video can't be read
            if self.bg is None:
                self.bg = self._blur_bg()
            b = self.bg
        if out is None:
            out = b.copy()
        else:
            np.copyto(out, b)
        x0, y0 = max(0, int(np.ceil(tx))), max(0, int(np.ceil(ty)))
        x1, y1 = min(W, int(tx + pw * s)), min(H, int(ty + ph * s))
        if x1 > x0 and y1 > y0:  # warp only the part of the frame the panel covers
            M = np.float32([[k, 0, tx - x0], [0, k, ty - y0]])
            out[y0:y1, x0:x1] = cv2.warpAffine(self.img, M, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                                               borderMode=cv2.BORDER_CONSTANT)
        if self.effect == "cinematic" and self.mode == "cine":
            self._cut_look(out, math.fmod(t, CINE_CUT_SECONDS))
        if self._white is not None and t < FLASH_SECONDS:  # a hit of white that fades as the shot settles in
            np.copyto(out, cv2.addWeighted(out, 1 - 0.85 * (1 - t / FLASH_SECONDS), self._white,
                                           0.85 * (1 - t / FLASH_SECONDS), 0))
        if self.mode == "static" and not self.effect:
            self._still = out.copy()
        return out

    def _cinematic(self, t: float) -> tuple[float, float, float]:
        """Where the picture is at t seconds on the cinematic camera (CINE_*): each cut punches in and the framing
        changes; a shot drifts steadily across the picture; a close-up aims at the subject. The picture always covers
        the frame, the shake and punch included. A picture too tall or wide to frame is panned through, with only the
        punch-in at each cut."""
        W, H, pw, ph = self.W, self.H, self.pw, self.ph
        n = max(0, int(t // CINE_CUT_SECONDS))
        local = t - n * CINE_CUT_SECONDS  # seconds since this cut
        punch = 1 + CINE_PUNCH * math.exp(-CINE_PUNCH_DECAY * local)
        if self.mode != "cine":  # tall or wide: steadily scrolled through, its scale punched
            s = self.fit * punch
            along = min(1.0, max(0.0, t / self.duration))
            if self.mode == "cine_pan_v":
                return s, (W - pw * s) / 2, (H - ph * s) * along
            return s, (W - pw * s) * along, (H - ph * s) / 2
        z = CINE_ZOOMS[n % len(CINE_ZOOMS)]
        base = self.fit * z  # the scale this framing is made at; the punch only zooms in from it
        s = base * punch
        hx, hy = W / (2 * pw * base), H / (2 * ph * base)  # half the frame, in picture fractions at base
        aim = self.subject if z >= CINE_CLOSE else (0.5, 0.5)
        ax0, ax1 = _drift(aim[0], hx, CINE_DRIFT, n % 2 == 1)
        ay0, ay1 = _drift(aim[1], hy, CINE_DRIFT, n % 2 == 1)
        u = local / CINE_CUT_SECONDS
        cx, cy = ax0 + (ax1 - ax0) * u, ay0 + (ay1 - ay0) * u
        shake = CINE_SHAKE * W / 1920 * math.exp(-CINE_SHAKE_DECAY * local)
        tx = W / 2 - cx * pw * s + shake * math.sin(local * 91.0 + n)
        ty = H / 2 - cy * ph * s + shake * math.cos(local * 113.0 + 2 * n)
        return s, min(0.0, max(W - pw * s, tx)), min(0.0, max(H - ph * s, ty))

    def _cut_look(self, out: np.ndarray, local: float) -> None:
        """Just after a cut the frame softens and lifts in brightness, back to normal over CINE_FLASH_SECONDS."""
        k = 1 - local / CINE_FLASH_SECONDS
        if k <= 0:
            return
        soft = cv2.GaussianBlur(out, (0, 0), CINE_BLUR * k * self.H / 1080)
        np.copyto(out, cv2.convertScaleAbs(soft, alpha=1.0, beta=CINE_LIFT * k))

    def placement(self, p: float) -> tuple[float, float, float]:
        """Where the panel is at eased progress p (0 to 1): its scale (screen pixels per panel
        pixel) and the screen position of its top-left corner."""
        W, H, pw, ph = self.W, self.H, self.pw, self.ph
        if self.effect == "cinematic":
            return self._cinematic(p * self.duration)
        if self.mode == "pan_v":
            s = self.s_pan
            top, bottom = 0.0, H - ph * s
            tx, ty = (W - pw * s) / 2, top + (bottom - top) * p
        elif self.mode == "pan_h":
            s = self.s_pan
            left, right = 0.0, W - pw * s
            tx, ty = left + (right - left) * p, (H - ph * s) / 2
        elif self.end:  # scale and the picture's center both move evenly, as an editor's keyframes would
            s1, cx, cy = self.end
            s = self.fit + (s1 - self.fit) * p
            x, y = W / 2 + (cx - W / 2) * p, H / 2 + (cy - H / 2) * p
            tx, ty = x - pw * s / 2, y - ph * s / 2
        else:
            s = self.fit * (1 + 0.06 * p) if self.mode == "zoom" else self.fit
            tx, ty = (W - pw * s) / 2, (H - ph * s) / 2
        if self.effect == "impact":  # a hit or loud beat: punch a little way in, then shake as it settles
            t = min(p * self.duration, IMPACT_SECONDS)
            k = math.exp(-4.5 * t)
            s *= 1.0 + 0.10 * k
            tx += IMPACT_PX * k * math.sin(t * 39.0)
            ty += IMPACT_PX * k * math.cos(t * 47.0)
        elif self.effect == "zoom":  # a steady push the whole shot, even a long still panel
            s *= 1.0 + 0.10 * p
        elif self.effect == "shake":  # a restless, handheld feel through the shot
            t = p * self.duration
            tx += 3.5 * math.sin(t * 31.0) + 1.6 * math.sin(t * 13.7)
            ty += 3.0 * math.cos(t * 29.0) + 1.4 * math.cos(t * 11.3)
        return s, tx, ty


def _load_audio(path) -> np.ndarray | None:
    if not path or not Path(path).exists():
        return None
    a, _ = sf.read(path, dtype="float32")
    return a.mean(axis=1) if a.ndim > 1 else a


PIECE_FADE = 0.35   # crossfade between the pieces of a scene shown one after another
SHOT_SECONDS = 2.0  # each piece of a scene gets at least this long, or many-piece scenes flash by


def scene_seconds(audio_len: float | None, narration: str, settings, n_images: int) -> float:
    """A scene's seconds on screen: the line's length (its words at reading pace when there's no voice),
    the lead-in and padding asked for, at least the shortest shot — and a silent scene gives each piece
    a real shot. What SceneSegment times by, also used to map the video's time back to its panels."""
    lead = float(settings["transition_seconds"]) * 0.5
    spoken = audio_len if audio_len is not None else len((narration or "").split()) / 2.6
    dur = max(float(settings["min_panel_seconds"]), spoken + lead + float(settings["pad_seconds"]))
    if audio_len is None:
        dur = max(dur, SHOT_SECONDS * n_images)
    return dur


def shot_offsets(duration: float, bubbled, n: int) -> list[tuple[float, float]]:
    """Each piece's (start, seconds) inside a scene of n pictures shown in turn: a piece holding text
    stays up a little longer. What SceneSegment._build cuts the scene's time into."""
    if n <= 1:
        return [(0.0, duration)]
    weights = [(1.4 if b else 1.0) for b in list(bubbled or [])[:n]] + [1.0] * max(0, n - len(list(bubbled or [])))
    total, out, at = sum(weights), [], 0.0
    for w in weights:
        dur = duration * w / total
        out.append((at, dur))
        at += dur
    return out


def intro_seconds(audio_len: float | None, settings) -> float:
    """A chapter title card's seconds: the spoken number's length when it's voiced. What TitleCard times by."""
    lead = float(settings["transition_seconds"]) * 0.5
    return max(INTRO_SECONDS, (audio_len or 0.0) + lead + float(settings["pad_seconds"]))


class SceneSegment:
    """One scene shown with pan/zoom: its pieces as separate shots in turn (a single piece: as before)."""

    def __init__(self, item, settings, W, H):
        lead = float(settings["transition_seconds"]) * 0.5
        audio = _load_audio(item.get("audio"))
        # its line's time: the voice file's length, or how long the words would take to say (a
        # silent test render has no voice but still plays at the line's pace)
        self.duration = scene_seconds(len(audio) / SAMPLE_RATE if audio is not None else None,
                                      item.get("narration", ""), settings, len(item["images"]))
        # (time in segment, samples, subtitle text) for each narration line
        self.events = [(lead, audio, item.get("narration", ""))] if audio is not None else []
        self.images, self.W, self.H, self.motion = item["images"], W, H, scene_motion(settings)
        self.bubbled = item.get("bubbled") or [True] * len(self.images)
        self.effect = item.get("effect")
        self.focus = item.get("focus")
        self.fill = outpaint.fills_frame(settings)
        self.backdrop = item.get("backdrop")  # a video behind the pictures, or None for the picture's sides
        self.bg_alpha = float(settings.get("backdrop_alpha", 0.85))
        self.bg_kind = settings.get("backdrop_style", "blur")  # "sharp": the picture unblurred
        self.video_offset = 0.0  # where the scene starts in the chapter: render_piece sets it
        self._clips = None

    def _vbg(self, at: float = 0.0):
        return (VideoBg(self.backdrop, self.W, self.H, self.bg_alpha, offset=self.video_offset + at)
                if self.backdrop else None)

    def _build(self) -> list:
        if len(self.images) == 1:
            return [(Clip(stack([imread(p) for p in self.images]), self.duration, self.W, self.H, self.motion,
                          self.focus, self.effect, fill=self.fill,
                          backdrop=self._vbg(), bg_alpha=self.bg_alpha, bg_kind=self.bg_kind), 0.0)]
        # several pieces: a shot each inside the scene's time instead of scrolling the stack; a piece
        # holding text stays up a little longer (the words are what the line is about)
        offsets = shot_offsets(self.duration, self.bubbled, len(self.images))
        return [(Clip(imread(path), dur, self.W, self.H, self.motion, None, self.effect,
                      fill=self.fill, backdrop=self._vbg(at), bg_alpha=self.bg_alpha,
                      bg_kind=self.bg_kind), at)
                for (at, dur), path in zip(offsets, self.images)]

    def frame(self, t, out=None):
        if self._clips is None:
            self._clips = self._build()
        if len(self._clips) == 1:
            return self._clips[0][0].frame(t, out)
        i = 0
        for k, (_, start) in enumerate(self._clips):
            if start <= t:
                i = k
        clip, start = self._clips[i]
        local = t - start
        if i > 0 and local < PIECE_FADE:  # crossfade in from the piece before
            prev = self._clips[i - 1][0]
            a = _ease(local / PIECE_FADE)
            new = clip.frame(local, np.empty((self.H, self.W, 3), np.uint8))
            out = cv2.addWeighted(prev.frame(prev.duration), 1 - a, new, a, 0, dst=out)
            return out
        return clip.frame(local, out)

    def release(self):
        self._clips = None

    def __getstate__(self):  # sent to drawing processes without loaded images
        return {**self.__dict__, "_clips": None}


INTRO_SECONDS = 3.0  # a chapter's title card stays up at least this long
INTRO_ZOOM = 1.14    # the card is drawn this much bigger and eases down to the frame, a slow push in
INTRO_BLEND = 0.28   # one backdrop melts into the next this fast
INTRO_SHOTS = 5      # at most this many of the chapter's stand-out panels pass behind the card


class IntroSegment:
    """A chapter's opening card, a beat before its first scene: the series' name in big letters, the
    chapter's under it, over the chapter's stand-out pictures blurred and dark, drifting past one after
    another while the card eases in (item["images"]; the one "image" is used when that's all there is).
    The chapter's number — and the last chapter's recap — is spoken over it when Voice made the line
    (item["audio"]); the card then stays up for as long as the line takes."""

    def __init__(self, item, settings, W, H):
        lead = float(settings["transition_seconds"]) * 0.5
        audio = _load_audio(item.get("audio"))
        self.duration = intro_seconds(len(audio) / SAMPLE_RATE if audio is not None else None, settings)
        self.events = [(lead, audio, item.get("narration", ""))] if audio is not None else []
        self.W, self.H = W, H
        paths = item.get("images") or ([item["image"]] if item.get("image") else [None])
        self.bigs = [cv2.resize(self._backdrop(imread(p) if p else None),
                                (int(W * INTRO_ZOOM), int(H * INTRO_ZOOM)), interpolation=cv2.INTER_AREA)
                     for p in paths[:INTRO_SHOTS]]
        # the words as a see-through layer laid over the drifting backdrops, so a crossfade never ghosts them
        ovl = self._text(str(item.get("title") or ""), str(item.get("subtitle") or ""))
        self._ovl_rgb = ovl[..., :3].astype(np.float32)
        self._ovl_a = (ovl[..., 3:4].astype(np.float32) / 255)

    def _backdrop(self, src):
        """One picture as the card's backdrop: covering the frame, blurred and dark."""
        W, H = self.W, self.H
        if src is None:
            return np.zeros((H, W, 3), np.uint8)
        ph, pw = src.shape[:2]
        cover = max(W / pw, H / ph)
        small = cv2.resize(src, (max(1, int(pw * cover / 8)), max(1, int(ph * cover / 8))),
                           interpolation=cv2.INTER_AREA)
        small = cv2.GaussianBlur(small, (0, 0), 7)
        bg = cv2.resize(small, (int(pw * cover) + 2, int(ph * cover) + 2), interpolation=cv2.INTER_LINEAR)
        y0, x0 = (bg.shape[0] - H) // 2, (bg.shape[1] - W) // 2
        return (bg[y0:y0 + H, x0:x0 + W].astype(np.float32) * 0.34).astype(np.uint8)

    def _text(self, title, subtitle):
        """The words on a clear layer (BGRA, frame-sized): the series' name as big as fits (two lines when
        long), a rule, then the chapter's name, smaller and softer."""
        W, H = self.W, self.H
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)

        def fit(text, size, floor):
            while size > floor:
                f = fonts.load("arial-black", size)
                lines = self._wrap(d, text, f, W * 0.86)
                if len(lines) <= 2:
                    return f, lines
                size = int(size * 0.85)
            return fonts.load("arial-black", floor), self._wrap(d, text, fonts.load("arial-black", floor), W * 0.86)

        title = title.strip() or " "
        tf, lines = fit(title, int(H * 0.13), int(H * 0.05))
        lh = int(tf.size * 1.15)
        y = H // 2 - (len(lines) * lh) // 2 - (int(H * 0.09) if subtitle.strip() else 0)
        for line in lines[:2]:
            self._say(d, W // 2, y + lh // 2, line, tf, (255, 255, 255))
            y += lh
        if subtitle.strip():
            y += int(H * 0.035)
            bar = int(W * 0.18)
            d.rectangle([W // 2 - bar // 2, y, W // 2 + bar // 2, y + max(2, H // 300)], fill=(232, 176, 63))
            sf_ = fonts.load("segoe-black", int(tf.size * 0.42))
            self._say(d, W // 2, y + int(H * 0.07), subtitle.strip().upper(), sf_, (219, 224, 235))
        return np.array(im)[..., [2, 1, 0, 3]].copy()  # BGRA, as the frames keep their colours

    @staticmethod
    def _wrap(d, text, font, width):
        words, lines, cur = text.split(), [], ""
        for w in words:
            t = f"{cur} {w}".strip()
            if cur and d.textlength(t, font=font) > width:
                lines.append(cur)
                cur = w
            else:
                cur = t
        if cur:
            lines.append(cur)
        return lines or [" "]

    @staticmethod
    def _say(d, x, y, text, font, fill):
        d.text((x + 2, y + 2), text, font=font, anchor="mm", fill=(0, 0, 0))
        d.text((x, y), text, font=font, anchor="mm", fill=fill)

    def _shot(self, big, p):
        """The card at eased progress p of its turn on screen: drawn a little big, easing down to the frame."""
        z = INTRO_ZOOM - (INTRO_ZOOM - 1.0) * p
        w, h = max(1, int(self.W * z)), max(1, int(self.H * z))
        x0, y0 = (big.shape[1] - w) // 2, (big.shape[0] - h) // 2
        return cv2.resize(big[y0:y0 + h, x0:x0 + w], (self.W, self.H), interpolation=cv2.INTER_LINEAR)

    def frame(self, t, out=None):
        n = len(self.bigs)
        slot = self.duration / n if n else self.duration
        i = min(n - 1, max(0, int(t / slot))) if slot > 0 else 0
        local = t - i * slot
        p = _ease(min(1.0, local / slot)) if slot > 0 else 1.0
        win = self._shot(self.bigs[i], p)
        if i > 0 and local < INTRO_BLEND:  # this backdrop melts in over the one before
            prev = self._shot(self.bigs[i - 1], 1.0)
            a = _ease(local / INTRO_BLEND)
            win = cv2.addWeighted(prev, 1 - a, win, a, 0)
        win = (win.astype(np.float32) * (1 - self._ovl_a) + self._ovl_rgb * self._ovl_a).astype(np.uint8)
        if out is None:
            return win
        np.copyto(out, win)
        return out

    def release(self):
        pass


def preview_effect(panel: Path, settings: dict, effect: str, out_dir: Path, backdrop=None) -> str:
    """One panel drawn with the chosen scene effect for a few seconds, as a small mp4 in output/:
    what Video settings' Preview plays (the panel's own picture, at 480p and no sound)."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(FFMPEG_MISSING)
    W, H = (854, 480) if settings.get("orientation") != "portrait" else (480, 854)
    fps, seconds = 15, 3.0
    clip = Clip(imread(panel), seconds, W, H, scene_motion(settings),
                effect=effect if effect not in ("", "none") else None,
                fill=outpaint.fills_frame(settings),
                backdrop=(VideoBg(backdrop, W, H, float(settings.get("backdrop_alpha", 0.85)))
                          if backdrop else None),
                bg_alpha=float(settings.get("backdrop_alpha", 0.85)),
                bg_kind=settings.get("backdrop_style", "blur"))
    out_dir.mkdir(exist_ok=True)
    name = f"preview-{effect or 'none'}.mp4"
    proc = subprocess.Popen([ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
                             "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
                             "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                             "-movflags", "+faststart", str(out_dir / name)], stdin=subprocess.PIPE)
    for i in range(int(seconds * fps)):
        proc.stdin.write(clip.frame(i / fps).tobytes())
    proc.stdin.close()
    if proc.wait():
        raise RuntimeError("ffmpeg couldn't draw the preview")
    return name


class StripSegment:
    """A webtoon chapter as one strip, scrolled top to bottom.

    Each scene's narration plays while the middle of the screen passes through that
    scene, so the scroll slows down for long lines and speeds up through quiet parts.
    """
    MAX_SPEED = 600     # screen pixels per second while a line is read (at 1080p; scaled for others)
    QUIET_SPEED = 350   # scenes without narration
    SKIP_SPEED = 1800   # scenes left out of the video
    LEAD, START_HOLD, END_HOLD = 0.12, 0.8, 1.0

    def __init__(self, item, settings, W, H):
        """item: {"pages": [(path, w, h)], "scenes": [{"y0", "y1", "audio", "narration", "enabled"}]},
        scene rows given in the strip with every page scaled to the first page's width."""
        self.W, self.H, self.fps = W, H, int(settings["fps"])
        # strip width on screen: filling the frame takes it edge to edge, as a portrait frame always does
        self.sw = W if H > W or outpaint.fills_frame(settings) else int(W * 0.42) // 2 * 2
        self._bg_alpha = min(1.0, max(0.0, float(settings.get("backdrop_alpha", 0.85))))
        self.vbg = (VideoBg(item["backdrop"], W, H, self._bg_alpha)
                    if item.get("backdrop") else None)
        self.video_offset = 0.0  # where the strip starts in the chapter: render_piece sets it
        base = item["pages"][0][1]
        self.scale = self.sw / base
        self.paths = [path for path, _, _ in item["pages"]]
        self.heights = [max(1, round(h * base / w * self.scale)) for _, w, h in item["pages"]]
        self.offsets = np.cumsum([0] + self.heights)
        self.strip_h = int(self.offsets[-1])
        self.cache: dict[int, np.ndarray] = {}

        scenes = item["scenes"]
        spans = [(sc["y0"] * self.scale, sc["y1"] * self.scale) for sc in scenes]
        # make scenes contiguous: the gutter between two scenes is split between them
        edges = [0.0] + [(spans[i][1] + spans[i + 1][0]) / 2 for i in range(len(spans) - 1)] + [float(self.strip_h)]
        pad = float(settings["pad_seconds"])
        px = min(W, H) / 1080  # speeds are for 1080p: the same pace through the story at any size
        # scenes left out (the scan group's credits and ads, or unticked) aren't shown at all: the strip the
        # video scrolls is the scenes used, each stretch of them joined straight onto the next. Rows below
        # are in that strip; self.runs places its stretches in the whole one
        on = [i for i, sc in enumerate(scenes) if sc.get("enabled", True)]
        shown = on or list(range(len(scenes)))  # (none used: all of it, left-out scenes passing quickly)
        self.runs, at = [], {}  # (first row, last row + 1, where it starts in the strip shown); scene -> run
        for i in shown:
            lo, hi = int(np.ceil(edges[i] - 1e-6)), int(np.floor(edges[i + 1] + 1e-6))
            if self.runs and at.get(i - 1) == len(self.runs) - 1:
                a, _, v = self.runs[-1]
                self.runs[-1] = (a, hi, v)
            else:
                self.runs.append((lo, hi, self.runs[-1][2] + self.runs[-1][1] - self.runs[-1][0] if self.runs else 0))
            at[i] = len(self.runs) - 1

        def row(i, y):  # where row y of the whole strip, in scene i, is in the strip shown
            a, b, v = self.runs[at[i]]
            return v + min(max(y, a), b) - a
        self.begin, self.strip_h = 0, self.runs[-1][2] + self.runs[-1][1] - self.runs[-1][0]
        t = self.START_HOLD
        top0 = row(shown[0], edges[shown[0]])
        keys_t, keys_y, self.events = [0.0, t], [top0, top0], []
        self.voiced = []  # the scene each of events belongs to
        ends = []
        for i, sc in enumerate(scenes):
            if i in at:
                height = max(1.0, edges[i + 1] - edges[i])
                audio = _load_audio(sc.get("audio")) if sc.get("enabled", True) else None
                if not sc.get("enabled", True):
                    d = height / (self.SKIP_SPEED * px)
                elif audio is not None:
                    d = max(self.LEAD + len(audio) / SAMPLE_RATE + pad, height / (self.MAX_SPEED * px))
                    self.events.append((t + self.LEAD, audio, sc.get("narration", "")))
                    self.voiced.append(i)
                elif (sc.get("narration") or "").strip():  # no voice (a test render): still the line's pace
                    d = max(self.LEAD + len(sc["narration"].split()) / 2.6 + pad, height / (self.MAX_SPEED * px))
                else:
                    d = max(0.5, height / (self.QUIET_SPEED * px))
                if keys_y[-1] != row(i, edges[i]):  # past a stretch left out: carry on from where this starts
                    keys_t.append(t)
                    keys_y.append(row(i, edges[i]))
                t += d
                keys_t.append(t)
                keys_y.append(row(i, edges[i + 1]))
            ends.append(t)  # (a scene not shown takes no time)
        self.duration = t + self.END_HOLD
        # scene i passes the middle of the screen from bounds[i] to bounds[i + 1]
        self.bounds = [self.START_HOLD] + ends + [self.duration]
        keys_t.append(self.duration)
        keys_y.append(keys_y[-1])
        # reading line (middle of the screen) per frame, eased so speed changes are gentle
        n = int(self.duration * self.fps) + 1
        y = np.interp(np.arange(n) / self.fps, keys_t, keys_y)
        sigma = 0.3 * self.fps
        k = np.exp(-0.5 * (np.arange(-int(3 * sigma), int(3 * sigma) + 1) / sigma) ** 2)
        y = np.convolve(np.pad(y, len(k) // 2, mode="edge"), k / k.sum(), mode="valid")
        self.top = np.clip(y - H / 2, self.begin, max(self.begin, self.strip_h - H))

    def _page(self, k):
        if k not in self.cache:
            img = imread(self.paths[k])
            if img is None:
                img = np.zeros((self.heights[k], self.sw, 3), np.uint8)
            self.cache[k] = cv2.resize(img, (self.sw, self.heights[k]), interpolation=cv2.INTER_AREA)
        return self.cache[k]

    def _shown(self, a, b):
        """Rows a to b of the strip shown, as stretches (first row, last row + 1) of the whole one."""
        return [(lo + s - v, lo + e - v) for lo, hi, v in self.runs
                for s, e in [(max(a, v), min(b, v + hi - lo))] if s < e]

    def _rows(self, a, b):
        parts, spans = [], self._shown(a, b)
        for ra, rb in spans:
            for k in range(len(self.paths)):
                lo, hi = max(ra, self.offsets[k]), min(rb, self.offsets[k + 1])
                if lo < hi:
                    parts.append(self._page(k)[lo - self.offsets[k]:hi - self.offsets[k]])
        for k in [k for k in self.cache
                  if all(self.offsets[k + 1] < ra - self.H or self.offsets[k] > rb + self.H for ra, rb in spans)]:
            del self.cache[k]  # keep only pages near the view
        return np.vstack(parts)

    def frame(self, t, out=None):
        """The picture at time t, drawn into out (H x W x 3) when given."""
        W, H, sw = self.W, self.H, self.sw
        # (the tiny nudge stops rounding, e.g. 3/30 * 30 = 2.9999…, from repeating one frame and skipping the next)
        idx = min(int(t * self.fps + 1e-6), len(self.top) - 1)
        top = int(round(self.top[idx]))
        bottom = min(self.strip_h, top + H)
        x0, y0 = (W - sw) // 2, max(0, (H - (bottom - top)) // 2)
        # blurred, darkened backdrop from what's on screen; it changes slowly, so it is
        # built small and refreshed every 3 frames (from the view at that frame, so the
        # picture depends only on the frame, whichever process draws it)
        key = idx - idx % 3
        if getattr(self, "_bg_idx", None) != key:
            ktop = int(round(self.top[key]))
            small = cv2.resize(self._rows(ktop, min(self.strip_h, ktop + H)), (max(1, W // 12), max(1, H // 12)),
                               interpolation=cv2.INTER_AREA)
            small = cv2.convertScaleAbs(cv2.GaussianBlur(small, (0, 0), 3), alpha=self._bg_alpha)
            self._bg, self._bg_idx = cv2.resize(small, (W, H), interpolation=cv2.INTER_LINEAR), key
        bg = self._bg
        if self.vbg is not None:  # a video behind the strip instead of the blurred sides
            self.vbg.offset = self.video_offset
            v = self.vbg.frame(t)
            if v is not None:
                bg = v
        if out is None:
            out = np.empty((H, W, 3), np.uint8)
        # backdrop around the strip, then the strip's rows copied straight from the pages
        out[:, :x0] = bg[:, :x0]
        out[:, x0 + sw:] = bg[:, x0 + sw:]
        out[:y0, x0:x0 + sw] = bg[:y0, x0:x0 + sw]
        out[y0 + bottom - top:, x0:x0 + sw] = bg[y0 + bottom - top:, x0:x0 + sw]
        y = y0
        for ra, rb in self._shown(top, bottom):
            for k in range(len(self.paths)):
                lo, hi = max(ra, self.offsets[k]), min(rb, self.offsets[k + 1])
                if lo < hi:
                    out[y + lo - ra:y + hi - ra, x0:x0 + sw] = self._page(k)[lo - self.offsets[k]:hi - self.offsets[k]]
            y += rb - ra
        return out

    def release(self):
        self.cache.clear()

    def __getstate__(self):  # sent to drawing processes without loaded pages
        return {**self.__dict__, "cache": {}, "_bg": None, "_bg_idx": None}


OVERLAYS: list = []  # plugins.Plugin.overlay: fn(settings) -> a picture laid over every frame, or None


class Overlay:
    """A plugin's picture laid over every frame (a channel's logo, say): fitted and placed once, then blended in.
    spec: {"image": a picture file (PNG with transparency, or any picture), "where": "top-left", "top-right",
    "bottom-left" or "bottom-right", "width": its width as a share of the frame's (0.12), "margin": the gap to the
    edges as a share of the frame's shorter side (0.03), "opacity": 0 to 1 (1)}."""

    def __init__(self, spec: dict, W: int, H: int):
        img = cv2.imread(str(spec["image"]), cv2.IMREAD_UNCHANGED)
        if img is None:
            raise ValueError(f"{spec['image']} isn't a picture")
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        if img.shape[2] == 3:
            img = np.dstack([img, np.full(img.shape[:2], 255, np.uint8)])
        w = max(8, min(W, int(W * float(spec.get("width", 0.12)))))
        h = max(1, min(H, round(img.shape[0] * w / img.shape[1])))
        img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
        m = int(min(W, H) * float(spec.get("margin", 0.03)))
        where = str(spec.get("where", "top-right"))
        self.x = m if "left" in where else W - w - m
        self.y = m if "top" in where else H - h - m
        self.x, self.y = max(0, min(self.x, W - w)), max(0, min(self.y, H - h))
        self.bgr = img[:, :, :3].astype(np.float32)
        self.alpha = img[:, :, 3:4].astype(np.float32) / 255.0 * max(0.0, min(1.0, float(spec.get("opacity", 1.0))))

    def draw(self, frame: np.ndarray) -> None:
        h, w = self.bgr.shape[:2]
        roi = frame[self.y:self.y + h, self.x:self.x + w]
        roi[:] = (roi * (1.0 - self.alpha) + self.bgr * self.alpha).astype(np.uint8)


def _overlay_specs(settings) -> list[dict]:
    """What the plugins lay over the frames, for this project; one that fails is logged and left out."""
    out = []
    for fn in OVERLAYS:
        try:
            spec = fn(settings)
        except Exception:
            log.exception("A plugin's overlay failed")
            continue
        if spec and spec.get("image") and Path(spec["image"]).is_file():
            out.append(spec)
    return out


def overlays_for(settings, W: int, H: int) -> list[Overlay]:
    out = []
    for spec in _overlay_specs(settings):
        try:
            out.append(Overlay(spec, W, H))
        except Exception:
            log.exception("A plugin's overlay couldn't be read")
    return out


class _Timeline:
    """Which segment is on screen at each frame, with crossfades between segments.
    A frame's picture depends only on its number, so any process can draw any frame."""

    def __init__(self, segments, fps: int, tr: float, fade: int = 0, plan=None, look: str = "none"):
        """fade: frames to fade in from black at the start and out to black at the end (a chapter piece).
        plan: (kind, seconds) of the change into each segment (transition_plan); the default is a crossfade of tr.
        look: a look drawn over every frame (fx.look), "none" for none."""
        self.segments, self.fps, self.tr, self.fade = segments, fps, tr, fade
        self.plan = plan if plan is not None else [("fade", tr)] * len(segments)
        self.look = look
        self.durations = [s.duration for s in segments]
        self.starts = list(np.concatenate([[0.0], np.cumsum(self.durations)[:-1]]))
        self.frames = int(float(sum(self.durations)) * fps)
        self._released = 0  # segments before this one have had their images freed
        self.captions = None  # captions.Captions drawn over the frames, when the project has them
        self.overlays = []  # plugins' pictures over every frame (Overlay)

    def draw(self, f: int, out: np.ndarray, spare: np.ndarray) -> np.ndarray:
        """Frame f drawn into out; spare holds the previous segment's picture during a change into the next."""
        t = f / self.fps
        i = max(0, bisect.bisect_right(self.starts, t) - 1)
        while self._released < i - 1:  # free images of segments already shown
            self.segments[self._released].release()
            self._released += 1
        local = t - self.starts[i]
        frame = self.segments[i].frame(local, out)
        kind, span = self.plan[i]
        if i > 0 and span > 0 and local < span:
            prev = self.segments[i - 1].frame(self.durations[i - 1] + local, spare)
            if kind == "fade":
                a = _ease(local / span)
                cv2.addWeighted(prev, 1 - a, frame, a, 0, dst=frame)
            else:
                fx.transition(prev, frame, local / span, kind, out=frame)
        if self.look != "none":
            fx.look(frame, t, self.look)
        if self.fade and (f < self.fade or f >= self.frames - self.fade):
            k = min(1.0, (f + 0.5) / self.fade, (self.frames - f - 0.5) / self.fade)
            cv2.convertScaleAbs(frame, dst=frame, alpha=_ease(max(0.0, k)))
        for overlay in self.overlays:
            overlay.draw(frame)
        if self.captions:
            self.captions.draw(frame, t)
        return frame

    def release(self):
        for seg in self.segments:
            seg.release()
        self._released = 0


MIXED_TRANSITIONS = fx.TRANSITIONS  # "mixed" takes these in turn, one change after another
FX_TRANSITION_SECONDS = 0.3  # a ripple, whip, slice or dots change lasts at least this long


def transition_plan(settings, count: int) -> list[tuple[str, float]]:
    """(kind, seconds) of the change into each of count segments (none into the first). A crossfade keeps the
    transition_seconds; the others last at least FX_TRANSITION_SECONDS."""
    style = settings.get("transition_style", "fade")
    tr = float(settings["transition_seconds"])
    plan = [("fade", 0.0)]
    for i in range(1, count):
        kind = MIXED_TRANSITIONS[(i - 1) % len(MIXED_TRANSITIONS)] if style == "mixed" else style
        plan.append((kind, max(tr, FX_TRANSITION_SECONDS)) if kind in fx.TRANSITIONS else ("fade", tr))
    return plan


def _timeline(segments, settings, fps: int, fade: int = 0) -> "_Timeline":
    """The timeline of a video's segments, with the transitions and look the settings choose."""
    return _Timeline(segments, fps, float(settings["transition_seconds"]), fade=fade,
                     plan=transition_plan(settings, len(segments)), look=settings.get("scene_look", "none"))


class _Reel:
    """Segments one after another with nothing joining them, each drawn for its given number of
    frames (a video editor's crossfade uses a segment's frames past where the next one starts).
    Draws like _Timeline, so the same encoders take it."""

    def __init__(self, segments, lengths, fps: int):
        self.segments, self.fps = segments, fps
        self.starts = [int(x) for x in np.cumsum([0] + list(lengths[:-1]))]
        self.frames = int(sum(lengths))
        self._released = 0

    def draw(self, f: int, out: np.ndarray, spare: np.ndarray) -> np.ndarray:
        i = bisect.bisect_right(self.starts, f) - 1
        while self._released < i:  # free images of segments already drawn
            self.segments[self._released].release()
            self._released += 1
        return self.segments[i].frame((f - self.starts[i]) / self.fps, out)

    def release(self):
        for seg in self.segments:
            seg.release()
        self._released = 0


def segment(item, settings, W, H):
    """What draws one of render()'s items."""
    if item.get("type") == "strip":
        return StripSegment(item, settings, W, H)
    if item.get("type") == "intro":
        return IntroSegment(item, settings, W, H)
    return SceneSegment(item, settings, W, H)


RESOLUTIONS = {1080: (1920, 1080), 720: (1280, 720), 480: (854, 480), 360: (640, 360)}


def frame_size(settings) -> tuple[int, int]:
    w, h = RESOLUTIONS.get(int(settings.get("resolution") or 1080), RESOLUTIONS[1080])
    return (w, h) if settings["orientation"] == "landscape" else (h, w)


def scene_motion(settings) -> bool:
    """Whether scenes shown one at a time pan and zoom (see the video_style setting)."""
    style = settings.get("video_style", "auto")
    return style == "motion" or (style == "auto" and bool(settings.get("motion", True)))


def drawing_processes(settings: dict, gpu: bool) -> int:
    """How many processes draw video frames. 0 in settings means automatic: enough to keep the
    GPU encoder busy, or fewer on the CPU encoder, which itself needs most of the cores."""
    n = int(settings.get("video_workers", 0) or 0)
    if n > 0:
        return n
    cores = os.cpu_count() or 4
    most, cores_each = AUTO_PROCESSES["gpu" if gpu else "cpu"]
    return max(1, min(most, cores // cores_each))


def render(items, out_dir: Path, settings: dict, progress=None, cancelled=None, stem: str = "recap",
           status=None):
    """items, in order: {"type": "scene", "images": [piece paths], "audio", "narration"} for a
    scene shown as a still, or {"type": "strip", "pages": [...], "scenes": [...]} for a webtoon
    chapter that scrolls (see StripSegment). Consecutive items crossfade.
    status: called with a short note on how the video is being made, e.g. "GPU encoder, 3 drawing processes".

    Writes <stem>.mp4, <stem>.srt and <stem>.wav into out_dir; returns (video_path, srt_path).
    """
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(FFMPEG_MISSING)
    W, H = frame_size(settings)
    fps = int(settings["fps"])
    timeline = _timeline([segment(it, settings, W, H) for it in items], settings, fps)
    total = float(sum(timeline.durations))

    # audio track + subtitles
    track = np.zeros(int(total * SAMPLE_RATE) + SAMPLE_RATE, dtype=np.float32)
    srt = []
    for seg, st in zip(timeline.segments, timeline.starts):
        for at, a, text in seg.events:
            o = int((st + at) * SAMPLE_RATE)
            track[o:o + len(a)] += a[: len(track) - o]
            if text.strip():
                srt.append(f"{len(srt) + 1}\n{_srt_time(st + at)} --> {_srt_time(st + at + len(a) / SAMPLE_RATE)}\n"
                           f"{text.strip()}\n")
        seg.events = []  # samples are in the track now
    np.clip(track, -1, 1, out=track)
    out_dir.mkdir(parents=True, exist_ok=True)
    wav = out_dir / f"{stem}.wav"
    sf.write(wav, track, SAMPLE_RATE)
    del track  # can be gigabytes for a long video; ffmpeg reads it from the file
    srt_path = out_dir / f"{stem}.srt"
    srt_path.write_text("\n".join(srt), encoding="utf-8")

    video = out_dir / f"{stem}.mp4"
    first = chapter_encoder(settings)
    encoders = [first, CPU_ENCODER] if is_hardware(first) else [CPU_ENCODER]
    for n, encoder_args in enumerate(encoders):
        gpu = is_hardware(encoder_args)
        workers = drawing_processes(settings, gpu)

        def cmd(pix_fmt):
            return [ffmpeg, "-y", "-loglevel", "error",
                    "-f", "rawvideo", "-pix_fmt", pix_fmt, "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
                    "-i", str(wav),
                    *encoder_args, "-pix_fmt", output_pix_fmt(encoder_args),
                    "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
                    str(video)]

        def tell(processes):
            if status:
                status(f"{'GPU' if gpu else 'CPU'} encoder, {processes} drawing process{'es' if processes > 1 else ''}")
        tell(workers)
        try:
            if workers > 1:
                try:
                    _encode_parallel(cmd(PARALLEL_PIX_FMT), PARALLEL_PIX_FMT, timeline, W, H, workers,
                                     progress, cancelled)
                except _WorkersFailed as e:  # e.g. processes can't be started here: draw in this one
                    log.warning("Couldn't draw video frames in several processes, using one: %s", e)
                    timeline.release()
                    tell(1)
                    _encode(cmd("bgr24"), timeline, W, H, progress, cancelled)
            else:
                _encode(cmd("bgr24"), timeline, W, H, progress, cancelled)
            break
        except _EncoderFailed as e:
            if n + 1 == len(encoders) or e.frames > fps:  # only an encoder that fails to start is swapped
                raise RuntimeError(str(e)) from None
            log.warning("GPU video encoding didn't start, using the CPU instead: %s", e)
            timeline.release()
    return video, srt_path


class _EncoderFailed(RuntimeError):
    def __init__(self, message, frames):
        super().__init__(message)
        self.frames = frames  # frames handed to ffmpeg before it failed


class _WorkersFailed(RuntimeError):
    """The drawing processes couldn't start (nothing was drawn)."""


def _encode(cmd, timeline, W, H, progress, cancelled):
    """Draw every frame in this process and pipe it into ffmpeg. Frames are drawn into a few
    reused buffers while a writer thread feeds ffmpeg, so drawing and encoding overlap."""
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    free, ready = queue.Queue(), queue.Queue()
    for _ in range(4):
        free.put(np.empty((H, W, 3), np.uint8))
    spare = np.empty((H, W, 3), np.uint8)
    broken = []

    def write():
        while (frame := ready.get()) is not None:
            if not broken:
                try:
                    proc.stdin.write(memoryview(frame))
                except OSError as e:  # ffmpeg stopped reading (it failed or was killed)
                    broken.append(e)
            free.put(frame)

    writer = threading.Thread(target=write, daemon=True, name="video-writer")
    writer.start()
    total_frames = timeline.frames
    f = 0
    switch = sys.getswitchinterval()
    sys.setswitchinterval(HANDOFF_SWITCH_INTERVAL)
    try:
        for f in range(total_frames):
            if cancelled and cancelled():
                raise InterruptedError("cancelled")
            if broken:
                break
            ready.put(timeline.draw(f, free.get(), spare))
            if progress and f % timeline.fps == 0:
                progress(f / max(1, total_frames))
        ready.put(None)
        writer.join()
        try:
            proc.stdin.close()
        except OSError as e:
            broken.append(e)
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0 or broken:
            raise _EncoderFailed(f"ffmpeg failed: {err[-800:] or broken[0]}", f)
    except BaseException:
        ready.put(None)
        proc.kill()
        writer.join(timeout=10)  # a write blocked on ffmpeg fails once it is killed
        for pipe in (proc.stdin, proc.stderr):
            try:
                pipe.close()
            except OSError:
                pass
        raise
    finally:
        sys.setswitchinterval(switch)


def _encode_parallel(cmd, pix_fmt, timeline, W, H, workers, progress, cancelled):
    """Draw frames in several processes and pipe them into ffmpeg in order. Process k draws
    blocks k, k + workers, k + 2 * workers, ... of BLOCK frames into its own SLOTS in shared
    memory; this process only hands each finished frame to ffmpeg, so drawing isn't limited
    to one core. The pictures are the same as drawing them all here."""
    yuv = pix_fmt == "yuv420p"
    fb = H * W * 3 // 2 if yuv else H * W * 3
    ctx = mp.get_context("spawn")
    shm = shared_memory.SharedMemory(create=True, size=workers * SLOTS * fb)
    free = [ctx.Semaphore(SLOTS) for _ in range(workers)]
    filled = [ctx.Semaphore(0) for _ in range(workers)]
    stop, errors = ctx.Event(), ctx.Queue()
    procs, proc, f = [], None, 0
    switch = sys.getswitchinterval()
    sys.setswitchinterval(HANDOFF_SWITCH_INTERVAL)
    try:
        try:
            for k in range(workers):
                pr = ctx.Process(target=_draw_frames, name=f"video-draw-{k}", daemon=True,
                                 args=(k, workers, shm.name, (H, W), yuv, timeline, free[k], filled[k], stop, errors))
                pr.start()
                procs.append(pr)
        except Exception as e:
            raise _WorkersFailed(f"{type(e).__name__}: {e}") from e
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        used = [0] * workers
        broken = None
        n = timeline.frames
        for f in range(n):
            k = (f // BLOCK) % workers
            while not filled[k].acquire(timeout=0.25):
                if cancelled and cancelled():
                    raise InterruptedError("cancelled")
                if not errors.empty() or not procs[k].is_alive():
                    try:
                        why = errors.get(timeout=1)
                    except queue.Empty:
                        why = f"drawing process {k} stopped (exit code {procs[k].exitcode})"
                    if f == 0:
                        raise _WorkersFailed(why)
                    raise RuntimeError(f"Drawing video frames failed: {why}")
            if cancelled and f % timeline.fps == 0 and cancelled():
                raise InterruptedError("cancelled")
            off = (k * SLOTS + used[k] % SLOTS) * fb
            try:
                proc.stdin.write(shm.buf[off:off + fb])
            except OSError as e:  # ffmpeg stopped reading
                broken = e
                break
            used[k] += 1
            free[k].release()
            if progress and f % timeline.fps == 0:
                progress(f / max(1, n))
        try:
            proc.stdin.close()
        except OSError as e:
            broken = broken or e
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0 or broken:
            raise _EncoderFailed(f"ffmpeg failed: {err[-800:] or broken}", f)
    finally:
        sys.setswitchinterval(switch)
        stop.set()
        if proc and proc.poll() is None:  # stopped early: cancelled or failed
            proc.kill()
            proc.wait()
        for pr in procs:
            pr.join(timeout=5)
            if pr.is_alive():
                pr.terminate()
        if proc:
            for pipe in (proc.stdin, proc.stderr):
                try:
                    pipe.close()
                except OSError:
                    pass
        try:
            shm.close()
        except BufferError:
            pass
        shm.unlink()


def _draw_frames(k, workers, shm_name, shape, yuv, timeline, free, filled, stop, errors):
    """A drawing process (see _encode_parallel)."""
    shm = shared_memory.SharedMemory(name=shm_name)
    H, W = shape
    fb = H * W * 3 // 2 if yuv else H * W * 3
    slots = [np.ndarray((H * 3 // 2, W) if yuv else (H, W, 3), np.uint8, shm.buf, (k * SLOTS + s) * fb)
             for s in range(SLOTS)]
    bgr, spare = np.empty((H, W, 3), np.uint8), np.empty((H, W, 3), np.uint8)
    slot = None
    try:
        c = 0
        for start in range(k * BLOCK, timeline.frames, workers * BLOCK):
            for f in range(start, min(timeline.frames, start + BLOCK)):
                while not free.acquire(timeout=0.5):
                    if stop.is_set():
                        return
                slot = slots[c % SLOTS]
                if yuv:
                    cv2.cvtColor(timeline.draw(f, bgr, spare), cv2.COLOR_BGR2YUV_I420, dst=slot)
                else:
                    timeline.draw(f, slot, spare)
                c += 1
                filled.release()
    except BaseException:
        errors.put(traceback.format_exc()[-1500:])
    finally:
        slots = slot = None  # views on the shared memory must go before it closes
        try:
            shm.close()
        except BufferError:
            pass


# ---- rendering by chapter -----------------------------------------------------
# A project's video is made one chapter at a time. Each chapter becomes a "piece" (its video, its
# narration and its subtitles), kept in the project's render folder under a fingerprint of all it
# depends on: a stopped render picks up where it left off, and after an edit only the chapters that
# changed are made again. The pieces are then joined, without encoding the video again, into one
# video or into parts (for a site's length limit), each with subtitles and a YouTube chapter list.
# Each chapter fades in from black and out to black, so pieces join cleanly whenever they were made.

PIECE_VERSION = 9  # bump when the drawing changes, so pieces made before are made again


def _stat(path):
    try:
        st = Path(path).stat()
        return [str(path), st.st_size, st.st_mtime_ns]
    except (OSError, TypeError, ValueError):
        return [str(path), None, None]


def piece_signature(items, settings, encoder_args) -> str:
    """Fingerprint of a chapter's piece: its pages or panel pictures, voice files and narration, and
    the video settings that change the picture. While it stays the same, the piece is reused."""
    content = []
    for it in items:
        if it.get("type") == "intro":
            content.append(["intro", it.get("title", ""), it.get("subtitle", ""),
                            [_stat(x) for x in (it.get("images") or ([it["image"]] if it.get("image") else []))],
                            _stat(it["audio"]) if it.get("audio") else None, it.get("narration", "")])
        elif it.get("type") == "strip":
            ends_out = it["scenes"] and not (it["scenes"][0].get("enabled", True) and it["scenes"][-1].get("enabled", True))
            on = [i for i, sc in enumerate(it["scenes"]) if sc.get("enabled", True)]
            cut = bool(on) and len(on) < on[-1] - on[0] + 1  # left out between scenes used: cut out, not passed
            content.append(["strip", [_stat(p) + [w, h] for p, w, h in it["pages"]],
                            [[sc["y0"], sc["y1"], bool(sc.get("enabled", True)),
                              _stat(sc["audio"]) if sc.get("audio") else None, sc.get("narration", "")]
                             for sc in it["scenes"]], *(["trimmed"] if ends_out else []), *(["cut"] if cut else []),
                            *([_stat(it["backdrop"])] if it.get("backdrop") else [])])
        else:
            content.append(["scene", [_stat(p) for p in it["images"]],
                            _stat(it["audio"]) if it.get("audio") else None, it.get("narration", ""),
                            it.get("effect"), it.get("bubbled"),
                            *([it["focus"]] if it.get("focus") else []),
                            *([_stat(it["backdrop"])] if it.get("backdrop") else [])])  # pieces made before keep their names
    look = [frame_size(settings), int(settings["fps"]), float(settings["transition_seconds"]),
            float(settings["pad_seconds"]), float(settings["min_panel_seconds"]), scene_motion(settings),
            settings.get("webtoon_video", "scroll"), float(settings.get("backdrop_alpha", 0.85)),
            *(["fill"] if outpaint.fills_frame(settings) else []),
            *(["sharp-bg"] if settings.get("backdrop_style") == "sharp" else [])]  # pieces made before keep their names
    if settings.get("transition_style", "fade") not in ("", "fade"):  # (only what's not the default: pieces keep their names)
        look += ["transition", settings["transition_style"]]
    if settings.get("scene_look", "none") not in ("", "none"):
        look += ["look", settings["scene_look"]]
    look += captions.signature(settings)  # (nothing when they're off: pieces made before stay the same)
    look += [[_stat(s["image"]), {k: v for k, v in s.items() if k != "image"}]
             for s in _overlay_specs(settings)]  # plugins' pictures over the frames (none: the same as before)
    blob = json.dumps([PIECE_VERSION, look, list(encoder_args), content], default=str)
    return hashlib.sha1(blob.encode()).hexdigest()[:16]


def _piece_file(base: Path, kind: str) -> Path:
    return Path(f"{base}.{kind}")


def piece_done(base: Path) -> bool:
    """A finished piece (its .json is put in place last, after the video and the audio)."""
    return all(_piece_file(base, k).exists() for k in ("mp4", "wav", "json"))


def chapter_encoder(settings) -> list:
    """The encoder a render starts with: the first GPU encoder that works here (NVIDIA, AMD, Intel),
    unless the setting says CPU. It may still fall back to the CPU if the GPU one won't start."""
    kind = None if settings.get("video_encoder", "auto") == "cpu" else hardware_encoder(find_ffmpeg())
    return HARDWARE[kind][1] if kind else CPU_ENCODER


def render_piece(items, base: Path, settings, encoder_args, workers, progress=None, cancelled=None) -> dict:
    """Make one chapter's piece: <base>.mp4 (video only), <base>.wav (its narration, exactly as long)
    and <base>.json (its length and subtitles). Files only take their final names once complete."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(FFMPEG_MISSING)
    W, H = frame_size(settings)
    fps = int(settings["fps"])
    tr = float(settings["transition_seconds"])
    timeline = _timeline([segment(it, settings, W, H) for it in items], settings, fps, fade=round(tr * 0.5 * fps))
    for seg, st in zip(timeline.segments, timeline.starts):
        seg.video_offset = st  # a backdrop video plays continuously across the chapter
    n = round(timeline.frames * SAMPLE_RATE / fps)  # the narration runs exactly as long as the frames
    track = np.zeros(n, dtype=np.float32)
    subs, pages, style = [], [], captions.style_of(settings)
    for it, seg, st in zip(items, timeline.segments, timeline.starts):
        files = ([it["scenes"][i].get("audio") for i in seg.voiced] if it.get("type") == "strip"
                 else [it.get("audio")] * len(seg.events))
        for (at, a, text), file in zip(seg.events, files):
            o = int((st + at) * SAMPLE_RATE)
            if o < n:
                track[o:o + len(a)] += a[: n - o]
            if text.strip():
                subs.append([round(st + at, 3), round(st + at + len(a) / SAMPLE_RATE, 3), text.strip()])
                if style:
                    pages += captions.pages(captions.words(text, a, SAMPLE_RATE, file,
                                                           listen=settings.get("captions_listen", True)),
                                            style, st + at)
        seg.events = []
    if pages:
        timeline.captions = captions.Captions(captions.track(pages), settings, W, H)
    timeline.overlays = overlays_for(settings, W, H)
    np.clip(track, -1, 1, out=track)
    tmp = {k: _piece_file(base, f"part.{k}") for k in ("mp4", "wav", "json")}
    base.parent.mkdir(parents=True, exist_ok=True)
    try:
        sf.write(tmp["wav"], track, SAMPLE_RATE)
        del track

        def cmd(pix_fmt):
            return [ffmpeg, "-y", "-loglevel", "error",
                    "-f", "rawvideo", "-pix_fmt", pix_fmt, "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
                    *encoder_args, "-pix_fmt", output_pix_fmt(encoder_args), "-an", str(tmp["mp4"])]
        _draw(cmd, timeline, W, H, workers, progress, cancelled)
        info = {"frames": timeline.frames, "fps": fps, "seconds": timeline.frames / fps, "subs": subs}
        tmp["json"].write_text(json.dumps(info), encoding="utf-8")
        for k in ("mp4", "wav", "json"):  # the .json last: it marks the piece as finished
            tmp[k].replace(_piece_file(base, k))
        return info
    finally:
        for f in tmp.values():
            f.unlink(missing_ok=True)


def _draw(cmd, timeline, W, H, workers, progress, cancelled):
    """Draw the timeline into ffmpeg (cmd(pix_fmt) -> its command line), in several processes when asked."""
    if workers > 1:
        try:
            return _encode_parallel(cmd(PARALLEL_PIX_FMT), PARALLEL_PIX_FMT, timeline, W, H, workers, progress,
                                    cancelled)
        except _WorkersFailed as e:  # e.g. processes can't be started here: draw in this one
            log.warning("Couldn't draw video frames in several processes, using one: %s", e)
            timeline.release()
    _encode(cmd("bgr24"), timeline, W, H, progress, cancelled)


def render_reel(segments, lengths, path: Path, settings, encoder_args, workers, progress=None, cancelled=None):
    """Draw segments one after another, each for its number of frames (see _Reel), into path: a video
    with no sound and a keyframe every 2 seconds, so an editor can cut it anywhere and still play
    smoothly. The file only takes its name once complete."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(FFMPEG_MISSING)
    W, H = frame_size(settings)
    fps = int(settings["fps"])
    tmp = path.with_name(path.stem + ".part.mp4")
    path.parent.mkdir(parents=True, exist_ok=True)

    def cmd(pix_fmt):
        return [ffmpeg, "-y", "-loglevel", "error",
                "-f", "rawvideo", "-pix_fmt", pix_fmt, "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
                *encoder_args, "-g", str(2 * fps), "-pix_fmt", output_pix_fmt(encoder_args), "-an", "-movflags", "+faststart", str(tmp)]
    try:
        _draw(cmd, _Reel(segments, lengths, fps), W, H, workers, progress, cancelled)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def render_ahead(items, cache_dir: Path, chapter_id: str, settings, progress=None, cancelled=None) -> bool:
    """Make one chapter's piece before Render video asks for it (pipeline._Ahead: while the script is still being
    written), named as render_chapters names it, so it's reused there while nothing it shows changes. The GPU
    encoder that works here, else the CPU's, as render_chapters does. True when it was made, False when it was
    already there."""
    first = chapter_encoder(settings)
    encoders = [first, CPU_ENCODER] if is_hardware(first) else [CPU_ENCODER]
    for attempt, encoder_args in enumerate(encoders):
        base = cache_dir / f"{chapter_id}-{piece_signature(items, settings, encoder_args)}"
        if piece_done(base):
            return False
        try:
            render_piece(items, base, settings, encoder_args, drawing_processes(settings, is_hardware(encoder_args)),
                         progress, cancelled)
            return True
        except _EncoderFailed as e:
            if attempt + 1 == len(encoders) or e.frames > int(settings["fps"]):
                raise RuntimeError(str(e)) from None
            log.warning("GPU video encoding didn't start, using the CPU instead: %s", e)
    return False


def render_chapters(chapters, split, out_dir: Path, cache_dir: Path, settings, progress=None, cancelled=None,
                    status=None, between=None, join_cost=JOIN_COST, music=None, fresh=False) -> dict:
    """chapters: [{"id", "name", "items", "weight"}] in order (weight: about how long its video runs).
    Makes the pieces that are missing (reusing the rest); then split([seconds of each chapter]) ->
    [(file stem, [chapter indexes])] decides the parts from the chapters' exact lengths, and each part
    is joined into out_dir: <stem>.mp4, <stem>.srt, <stem>.wav and "<stem> - YouTube chapters.txt".
    music(seconds) -> (concat list, volume) puts background music under each part (see music.py).
    fresh renders every chapter again instead of reusing pieces already made.
    between() runs before each chapter and each part's join (Pause takes effect there); status(note) says what's
    happening.
    progress(fraction) shares the bar between drawing and joining by how long each should take: join_cost
    is how long joining a second of video takes, as a share of drawing one.
    Returns {"parts": [...], "pieces": [each chapter's base], "made": n, "reused": n, "joined": seconds of video joined, "join_time": seconds}."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(FFMPEG_MISSING)
    order = list(range(len(chapters)))
    first = chapter_encoder(settings)
    encoders = [first, CPU_ENCODER] if is_hardware(first) else [CPU_ENCODER]
    for attempt, encoder_args in enumerate(encoders):
        gpu = is_hardware(encoder_args)
        workers = drawing_processes(settings, gpu)
        how = f"{'GPU' if gpu else 'CPU'} encoder, {workers} drawing process{'es' if workers > 1 else ''}"
        bases = {i: cache_dir / f"{chapters[i]['id']}-{piece_signature(chapters[i]['items'], settings, encoder_args)}"
                 for i in order}
        cached = {i: (not fresh) and piece_done(bases[i]) for i in order}
        ready = sum(1 for i in order if cached[i])
        # the bar: chapters still to draw, then the join (all of it when every chapter is already made)
        to_draw = sum(chapters[i]["weight"] for i in order if not cached[i])
        to_join = join_cost * sum(ch["weight"] for ch in chapters)
        drawn_at = to_draw / (to_draw + to_join) if to_draw else 0.0
        made = reused = 0
        done = 0.0
        try:
            for k, i in enumerate(order):
                if between:
                    between()
                if cancelled and cancelled():
                    raise InterruptedError("cancelled")
                ch = chapters[i]
                if cached[i]:
                    reused += 1
                    continue
                if status:
                    status(f"{how}; {ch['name']}, {k + 1} of {len(order)}"
                           + (f"; {ready} already made" if ready else ""))
                w0, w = done, ch["weight"]
                render_piece(ch["items"], bases[i], settings, encoder_args, workers,
                             (lambda f, w0=w0, w=w: progress(drawn_at * (w0 + f * w) / to_draw)) if progress else None,
                             cancelled)
                made += 1
                done += w
                if progress:
                    progress(drawn_at * done / to_draw)
            break
        except _EncoderFailed as e:
            if attempt + 1 == len(encoders) or e.frames > int(settings["fps"]):
                raise RuntimeError(str(e)) from None
            log.warning("GPU video encoding didn't start, using the CPU instead: %s", e)
    seconds = [json.loads(_piece_file(bases[i], "json").read_text(encoding="utf-8"))["seconds"] for i in order]
    parts = split(seconds)
    whole = sum(seconds) or 1.0
    outs, joined, started = [], 0.0, time.monotonic()
    for n, (stem, idx) in enumerate(parts, 1):
        if between:  # (a pause asked for during the last chapter takes effect here, before the join)
            between()
        if status:
            status(f"{how}; joining {'the chapters' if len(parts) == 1 else f'part {n} of {len(parts)}'}")
        j0, span = joined, sum(seconds[i] for i in idx)
        outs.append(_join_part(ffmpeg, stem, [(chapters[i]["name"], bases[i]) for i in idx], out_dir, cancelled,
                               (lambda f, j0=j0, span=span: progress(drawn_at + (1 - drawn_at) * (j0 + f * span) / whole))
                               if progress else None, music))
        joined += span
    _clean_cache(cache_dir, {chapters[i]["id"]: bases[i].name for i in order})
    if progress:
        progress(1.0)
    return {"parts": outs, "pieces": [bases[i] for i in order], "made": made, "reused": reused, "joined": sum(seconds),
            "join_time": time.monotonic() - started}


def _yt_time(seconds: float, hours: bool) -> str:
    s = int(seconds)  # rounded down, so a chapter's mark is never after its start
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h}:{m:02}:{s:02}" if hours else f"{m}:{s:02}"


def _concat_line(path: Path) -> str:
    """A line of ffmpeg's concat list (single quotes inside a name are written '\\'')."""
    return "file '" + path.resolve().as_posix().replace("'", "'\\''") + "'\n"


def _music_mix(volume: float, seconds: float) -> str:
    """The filter putting the music (input 2) under the narration (input 1): the music at its volume, fading in
    at the start and out at the end, the two added (not averaged, which would halve the voice) and kept from
    clipping."""
    return (f"[1:a]pan=stereo|c0=c0|c1=c0,aresample=48000[voice];"
            f"[2:a]volume={volume:.3f},afade=t=in:d=2,afade=t=out:st={max(0.0, seconds - 3):.3f}:d=3[music];"
            "[voice][music]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.97[a]")


def _free_stem(out_dir: Path, stem: str) -> str:
    """A stem whose .mp4 can be written over: the plain one, else the first free 'name (n)' — a player
    holding the video open keeps Windows from replacing it, so the new render lands beside it."""
    for suffix in ("", " (2)", " (3)", " (4)", " (5)"):
        cand = stem + suffix
        video = out_dir / f"{cand}.mp4"
        if not video.exists():
            return cand
        try:
            with video.open("ab"):
                pass
            return cand
        except OSError:
            continue
    return stem + " (6)"


def _join_part(ffmpeg, stem, pieces, out_dir: Path, cancelled=None, progress=None, music=None) -> dict:
    """Join chapter pieces [(name, base)] into one video, copying the video as it is and encoding the
    narration once (with music(seconds) -> (concat list, volume): the music under it), plus its subtitles
    and a YouTube chapter list (paste it into the description). <stem>.wav stays the narration alone.
    progress(fraction) follows ffmpeg's position in the video."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = _free_stem(out_dir, stem)
    infos = [json.loads(_piece_file(b, "json").read_text(encoding="utf-8")) for _, b in pieces]
    starts = [0.0]
    for x in infos[:-1]:
        starts.append(starts[-1] + x["seconds"])
    total = starts[-1] + infos[-1]["seconds"]
    wav = out_dir / f"{stem}.wav"
    # plain WAV can't go past 4 GB (about 24 hours of this narration); RF64 can
    kind = "WAV" if total * SAMPLE_RATE * 2 < 3.9e9 else "RF64"
    with sf.SoundFile(wav, "w", SAMPLE_RATE, 1, subtype="PCM_16", format=kind) as w:
        for _, b in pieces:
            with sf.SoundFile(_piece_file(b, "wav")) as r:
                while len(block := r.read(1 << 20, dtype="float32")):
                    w.write(block)
    listing = out_dir / f"{stem}.pieces.txt"
    listing.write_text("".join(_concat_line(_piece_file(b, "mp4")) for _, b in pieces), encoding="utf-8")
    video = out_dir / f"{stem}.mp4"
    tmp = out_dir / f"{stem}.joining.mp4"
    bed = music(total) if music else None
    audio = ["-map", "0:v", "-map", "1:a"]
    if bed:
        audio = ["-f", "concat", "-safe", "0", "-i", str(bed[0]), "-filter_complex", _music_mix(bed[1], total),
                 "-map", "0:v", "-map", "[a]"]
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-f", "concat", "-safe", "0",
           "-i", str(listing), "-i", str(wav), *audio, "-c:v", "copy", "-c:a", "aac",
           "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(tmp)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    at = [0.0]  # seconds of video written so far, from ffmpeg's progress lines ("out_time_us=...")

    def follow():
        with proc.stdout:
            for line in proc.stdout:
                key, _, value = line.decode(errors="replace").strip().partition("=")
                if key == "out_time_us" and value.isdigit():
                    at[0] = int(value) / 1e6
    threading.Thread(target=follow, daemon=True).start()
    try:
        while True:
            try:
                proc.wait(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if cancelled and cancelled():
                    proc.kill()
                    proc.wait()
                    raise InterruptedError("cancelled")
                if progress:  # the last bit is kept for the end, when the file is rewritten to play from the start
                    progress(0.98 * min(1.0, at[0] / max(total, 0.001)))
        err = proc.stderr.read().decode(errors="replace")
        if proc.returncode != 0:
            raise RuntimeError(f"Joining the chapters failed: {err[-800:]}")
        tmp.replace(video)
    finally:
        proc.stderr.close()  # (stdout is closed by its reader when ffmpeg ends)
        listing.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    srt, lines = out_dir / f"{stem}.srt", []
    for info, st in zip(infos, starts):
        for a, b, text in info["subs"]:
            lines.append(f"{len(lines) + 1}\n{_srt_time(st + a)} --> {_srt_time(st + b)}\n{text}\n")
    srt.write_text("\n".join(lines), encoding="utf-8")
    chapters = out_dir / f"{stem} - YouTube chapters.txt"
    chapters.write_text("".join(f"{_yt_time(st, total >= 3600)} {name}\n" for (name, _), st in zip(pieces, starts)),
                        encoding="utf-8")
    return {"video": video, "srt": srt, "wav": wav, "chapters": chapters, "seconds": total,
            "first": pieces[0][0], "last": pieces[-1][0],
            "lines": [[st + a, st + b] for info, st in zip(infos, starts) for a, b, _ in info["subs"]]}


# ---- Shorts: the finished video cut into parts of at most a minute or so, at pauses between lines ------------

def short_spans(lines, total: float, most: float) -> list[tuple[float, float]]:
    """Where to cut a video of total seconds, whose narration lines run [start, end], into Shorts of at most
    `most` seconds: each as long as it can be, ending in the middle of a pause between two lines (never in
    the first 40% of a Short, which would make one too short); straight at `most` when no pause fits."""
    pauses = [(b + a2) / 2 for (_, b), (a2, _) in zip(lines, lines[1:]) if a2 > b]
    cuts, start = [], 0.0
    while total - start > most + 0.05:
        fit = [p for p in pauses if start + 0.4 * most <= p <= start + most]
        start = max(fit) if fit else start + most
        cuts.append(start)
    return list(zip([0.0] + cuts, cuts + [total]))


def _label(text: str, settings, W: int, H: int, path: Path):
    """"Part 3" in big white capitals with a black outline, as a PNG to lay over a Short."""
    from PIL import Image, ImageDraw

    from . import fonts
    size = round(0.06 * min(W, H))
    font = fonts.truetype(captions.font_path(settings), size)
    stroke = max(2, round(size * 0.1))
    box = font.getbbox(text.upper(), stroke_width=stroke)
    img = Image.new("RGBA", (box[2] - box[0] + 8, box[3] - box[1] + 8), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((4 - box[0], 4 - box[1]), text.upper(), font=font, fill=(255, 255, 255, 255),
                             stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
    img.save(path)


def _run(cmd, cancelled=None):
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    while True:
        try:
            _, err = proc.communicate(timeout=0.5)
            return proc.returncode, err.decode(errors="replace")
        except subprocess.TimeoutExpired:
            if cancelled and cancelled():
                proc.kill()
                proc.communicate()
                raise InterruptedError("cancelled")


def make_shorts(part: dict, settings, progress=None, cancelled=None, stem: str | None = None,
                folder: Path | None = None) -> list[Path]:
    """Cut a joined video (a part from render_chapters) into Shorts of at most settings["shorts"] seconds
    (short_spans), in a "shorts" folder beside it: "<stem> - Short 01.mp4" and on, with "Part N" at the top
    when shorts_label. The video is encoded again (cuts fall between keyframes); captions and music come
    with it, unless shorts_sound is "silent". Shorts made before for the same video are deleted first. stem and
    folder: named and put otherwise than after the video. progress(fraction)."""
    ffmpeg = find_ffmpeg()
    most = float(settings.get("shorts") or 0)
    video = Path(part["video"])
    folder = folder or video.parent / "shorts"
    folder.mkdir(parents=True, exist_ok=True)
    stem = stem or video.stem
    sound = ["-an"] if settings.get("shorts_sound") == "silent" else ["-map", "0:a?", "-c:a", "aac", "-b:a", "192k"]
    for old in folder.glob(f"{glob_escape(stem)} - Short *.mp4"):
        old.unlink(missing_ok=True)
    spans = short_spans(part.get("lines") or [], float(part["seconds"]), most)
    W, H = frame_size(settings)
    first = chapter_encoder(settings)
    encoders = [first, CPU_ENCODER] if is_hardware(first) else [CPU_ENCODER]
    out = []
    for n, (a, b) in enumerate(spans, 1):
        dest = folder / f"{stem} - Short {n:02}.mp4"
        tmp = folder / f"{stem} - Short {n:02}.making.mp4"
        label = folder / f"{stem}.label.png"
        top = round((0.1 if H > W else 0.05) * H)
        if settings.get("shorts_label", True) and len(spans) > 1:
            _label(f"Part {n}", settings, W, H, label)
            picture = ["-i", str(label), "-filter_complex", f"[0:v][1:v]overlay=(W-w)/2:{top}[v]", "-map", "[v]"]
        else:
            picture = ["-map", "0:v"]
        try:
            for enc in list(encoders):
                code, err = _run([ffmpeg, "-y", "-loglevel", "error", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}",
                                  "-i", str(video), *picture, *enc, "-pix_fmt", output_pix_fmt(enc),
                                  *sound, "-movflags", "+faststart", str(tmp)], cancelled)
                if code == 0:
                    break
                encoders = [e for e in encoders if e is not enc]  # (the GPU one wouldn't start: the CPU from now on)
                if not encoders:
                    raise RuntimeError(f"Cutting the Shorts failed: {err[-600:]}")
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)
            label.unlink(missing_ok=True)
        out.append(dest)
        if progress:
            progress(n / len(spans))
    return out


def glob_escape(name: str) -> str:
    """name with glob's special characters taken literally."""
    return "".join(f"[{c}]" if c in "*?[" else c for c in name)


def _clean_cache(cache_dir: Path, current: dict):
    """Delete pieces of these chapters made for an earlier version of them (other chapters' are kept)."""
    if not cache_dir.exists():
        return
    for f in cache_dir.iterdir():
        cid = f.name.split("-", 1)[0]
        if cid in current and not f.name.startswith(current[cid] + "."):
            f.unlink(missing_ok=True)
