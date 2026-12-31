"""Picture effects for the video (video.py draws them): the changes between scenes (ripple, whip, slice, dots) and
the looks drawn over every frame (bw, rain, bw_rain). Each one is a function of its inputs alone, so frames drawn in
parallel processes come out the same as drawn in one."""
import functools
import math

import cv2
import numpy as np

TRANSITIONS = ("ripple", "whip", "slice", "dots")
LOOKS = ("bw", "rain", "bw_rain")


def transition(prev: np.ndarray, new: np.ndarray, progress: float, kind: str, out: np.ndarray | None = None):
    """The frame between two pictures (BGR uint8, the same size): prev at progress 0, new at 1."""
    p = min(1.0, max(0.0, float(progress)))
    res = {"ripple": _ripple, "whip": _whip, "slice": _slice, "dots": _dots}[kind](prev, new, p)
    if out is None:
        return res
    np.copyto(out, res)
    return out


def _ripple(prev, new, p):
    """A wave runs through the picture, which dips toward black and comes back up as the new one shows."""
    amp = math.sin(math.pi * p)
    src = prev if p < 0.5 else new
    if amp <= 1e-9:
        return src.copy()
    H, W = src.shape[:2]
    y = np.arange(H, dtype=np.float32)[:, None]
    x = np.arange(W, dtype=np.float32)[None, :]
    wave = (amp * 0.012 * W) * np.sin(y / H * 2 * math.pi * 2.5 + p * 4 * math.pi)
    mx = np.ascontiguousarray((x + wave).astype(np.float32))
    my = np.ascontiguousarray(np.broadcast_to(y, (H, W)))
    warped = cv2.remap(src, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    return cv2.convertScaleAbs(warped, alpha=1.0 - 0.85 * amp, beta=0)


def _whip(prev, new, p):
    """Both pictures slide left, the new one in from the right, smeared sideways while they move."""
    H, W = prev.shape[:2]
    off = int(round(p * W))
    out = np.ascontiguousarray(np.hstack((prev, new))[:, off:off + W])
    k = int(round(math.sin(math.pi * p) * W * 0.035))
    return cv2.blur(out, (2 * k + 1, 1)) if k > 0 else out


def _slice(prev, new, p):
    """A slanted window opens on the new picture; the old one beside it is softened while the window moves."""
    H, W = prev.shape[:2]
    reach = (W / 2 + 0.6 * H / 2) * 1.001  # the farthest any pixel lies from the slant's centre line
    dist = np.abs((np.arange(W, dtype=np.float32)[None, :] - W / 2)
                  + 0.6 * (np.arange(H, dtype=np.float32)[:, None] - H / 2))
    sigma = 7.0 * math.sin(math.pi * p)
    side = cv2.GaussianBlur(prev, (0, 0), sigma) if sigma > 0.2 else prev
    return np.where((dist < p * reach)[..., None], new, side)


@functools.lru_cache(maxsize=8)
def _dot_grid(H: int, W: int, cell: int):
    """Per pixel: its distance from its cell's centre and its cell; per cell: when its dot starts to grow."""
    y = np.arange(H, dtype=np.float32)[:, None]
    x = np.arange(W, dtype=np.float32)[None, :]
    dist = np.hypot(x % cell - cell / 2, y % cell - cell / 2).astype(np.float32)
    rp, cp = (np.arange(H) // cell)[:, None], (np.arange(W) // cell)[None, :]
    nr, nc = int(rp[-1, 0]) + 1, int(cp[0, -1]) + 1
    ri, ci = np.arange(nr, dtype=np.int64)[:, None], np.arange(nc, dtype=np.int64)[None, :]
    start = ((ri * 73856093) ^ (ci * 19349663)) % 1000 / 1000 * 0.6  # a dot per cell, not all at once
    return dist, start.astype(np.float32), rp, cp


def _dots(prev, new, p):
    """Halftone dots grow in every cell, at different times, until the new picture fills the frame."""
    H, W = prev.shape[:2]
    cell = max(10, W // 56)
    dist, start, rp, cp = _dot_grid(H, W, cell)
    radius = np.clip(p * 1.6 - start, 0.0, 1.0) * (cell * 0.75)  # 0.75 cell: past the corner, so all covered at 1
    return np.where((dist < radius[rp, cp])[..., None], new, prev)


def look(frame: np.ndarray, time: float, kind: str) -> np.ndarray:
    """A look drawn over the frame at time seconds into the video, in place: bw (black and white, a little
    punchier), rain (thin streaks falling), or bw_rain (both)."""
    if kind not in LOOKS:
        return frame
    if kind != "rain":
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        frame[:] = cv2.cvtColor(cv2.convertScaleAbs(grey, alpha=1.12, beta=-10), cv2.COLOR_GRAY2BGR)
    if kind != "bw":
        _rain(frame, time)
    return frame


def _rain(frame: np.ndarray, time: float) -> None:
    H, W = frame.shape[:2]
    gap = max(6, W // 90)
    for j in range(W // gap):
        h = ((j + 1) * 2654435761) % 4294967296  # each streak's own numbers, from its column
        x = j * gap + h % gap
        speed = H * (0.9 + 0.6 * ((h >> 8) % 1000) / 1000)
        length = H * (0.035 + 0.045 * ((h >> 18) % 1000) / 1000)
        start = ((h >> 4) % 1000) / 1000 * (H + length)
        y = (time * speed + start) % (H + length) - length
        cv2.line(frame, (int(x), int(y)), (int(x - 0.12 * length), int(y + length)), (190, 190, 190), 1,
                 cv2.LINE_AA)
