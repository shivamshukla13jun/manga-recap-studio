"""The video's picture effects (fx.py): each change between scenes starts on the old picture and ends on the new one,
keeps the frame's size and is the same every time; the looks; the cinematic camera (video.Clip "cinematic"), which
always covers the frame, punches in at each cut, keeps a steady pace and aims its close-ups at the subject; and the
settings that change a video's pieces."""
import os
import sys

import numpy as np
from helpers import APP, check, data_folder, done

data = data_folder()
os.environ["RECAP_DATA"] = str(data)
sys.path.insert(0, str(APP))

from recap import fx, store, video  # noqa: E402

yy, xx = np.mgrid[0:270, 0:480]  # two smooth pictures, as real pages are (a shift of noise isn't "nearer" anything)
old = np.dstack([xx * 0.5, yy * 0.9, 128 + 0 * xx]).astype(np.uint8)
new = np.dstack([255 - xx * 0.5, 200 - yy * 0.6, 40 + 0 * xx]).astype(np.uint8)


def gap(a, b):
    return float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())


for kind in fx.TRANSITIONS:
    at0, at1 = fx.transition(old, new, 0.0, kind), fx.transition(old, new, 1.0, kind)
    near_old, near_new = fx.transition(old, new, 0.02, kind), fx.transition(old, new, 0.98, kind)
    check(f"{kind} starts on the old picture", gap(at0, old) < 0.5, gap(at0, old))
    check(f"{kind} ends on the new picture", gap(at1, new) < 0.5, gap(at1, new))
    check(f"{kind} just after the start is nearer the old picture, just before the end the new",
          gap(near_old, old) < gap(near_old, new) and gap(near_new, new) < gap(near_new, old),
          (gap(near_old, old), gap(near_old, new), gap(near_new, new), gap(near_new, old)))
    mid = fx.transition(old, new, 0.5, kind)
    check(f"{kind} keeps the frame's size and colours", mid.shape == old.shape and mid.dtype == np.uint8,
          (mid.shape, mid.dtype))
    check(f"{kind} is the same every time, and writes into the frame it's given",
          np.array_equal(mid, fx.transition(old, new, 0.5, kind)) and np.array_equal(
              fx.transition(old, new, 0.5, kind, out=np.empty_like(old)), mid))
    check(f"{kind} changes the picture in between", gap(fx.transition(old, new, 0.3, kind), old) > 1
          and gap(fx.transition(old, new, 0.7, kind), new) > 1)
    check(f"{kind}'s progress past either end is clamped", np.array_equal(fx.transition(old, new, -1, kind), old)
          and np.array_equal(fx.transition(old, new, 2, kind), new))

frame = np.random.default_rng(0).integers(0, 255, (120, 200, 3), np.uint8)
bw = fx.look(frame.copy(), 1.5, "bw")
check("black and white: the three colours are equal", np.array_equal(bw[..., 0], bw[..., 1])
      and np.array_equal(bw[..., 1], bw[..., 2]))
rain = fx.look(frame.copy(), 1.5, "rain")
check("rain changes the frame and is the same at the same time",
      not np.array_equal(rain, frame) and np.array_equal(rain, fx.look(frame.copy(), 1.5, "rain")))
check("rain moves with time", not np.array_equal(rain, fx.look(frame.copy(), 1.9, "rain")))
both = fx.look(frame.copy(), 1.5, "bw_rain")
check("black and white with rain: grey and streaked", np.array_equal(both[..., 0], both[..., 2]) and both.shape == frame.shape)
check("no look leaves the frame as it is", np.array_equal(fx.look(frame.copy(), 1.5, "none"), frame))

# ---- the transition plan ----
settings = {**store.DEFAULT_SETTINGS, "transition_seconds": 0.1}
plan = video.transition_plan({**settings, "transition_style": "mixed"}, 6)
check("mixed: ripple, whip, slice, dots in turn, each at least 0.3 s", [k for k, _ in plan[1:]]
      == ["ripple", "whip", "slice", "dots", "ripple"] and all(s >= 0.3 for _, s in plan[1:]), plan)
check("a crossfade keeps transition_seconds", video.transition_plan(settings, 3) == [("fade", 0.0), ("fade", 0.1),
                                                                               ("fade", 0.1)])
check("one picture has no change", video.transition_plan({**settings, "transition_style": "whip"}, 1) == [("fade", 0.0)])

# ---- the cinematic camera ----
PAN_V, PAN_H = (500, 1600), (1600, 500)  # (w, h) of a tall and a wide picture; the rest frame as cinematic


def clip(size, focus=None, duration=5.0, bg_alpha=0.2, value=255):
    w, h = size
    return video.Clip(np.full((h, w, 3), value, np.uint8), duration, 480, 270, True, focus=focus,
                      effect="cinematic", bg_alpha=bg_alpha)


TIMES = [0.0, 0.05, 0.2, 0.8, 1.6, 2.5, 3.2, 3.9, 4.6]
for label, size in (("a normal picture", (900, 600)), ("a tall picture", PAN_V), ("a wide picture", PAN_H)):
    c = clip(size)
    lows = [int(np.min(c.frame(t))) for t in TIMES]
    check(f"{label} covers the frame at every moment, never showing the sides behind it",
          min(lows) >= 200, (label, lows))
    check(f"{label}'s frame has the size asked for", c.frame(1.0).shape == (270, 480, 3))
c = clip((900, 600))
check("the same time gives the same frame", np.array_equal(c.frame(2.3), clip((900, 600)).frame(2.3)))
check("a picture with no subject aims at the upper third", c.subject == (0.5, 1 / 3), c.subject)

# the punch: each cut starts bigger and settles
scales = [c._cinematic(t)[0] for t in (0.0, 0.2, 0.8)]
check("each cut punches in, then settles", scales[0] > scales[1] > scales[2] and scales[0] / scales[2] > 1.1, scales)
# the framings cycle: wide, close, medium, extreme close (zoom bases 1.05, 1.45, 1.25, 1.55), settled
bases = [c._cinematic(i * video.CINE_CUT_SECONDS + 1.0)[0] for i in range(4)]
ratio = [b / bases[0] for b in bases]
check("the framings cycle wide, close, medium, extreme close", np.allclose(
    ratio, [1.0, 1.45 / 1.05, 1.25 / 1.05, 1.55 / 1.05], atol=0.02), ratio)
# a shot moves at a steady pace: equal steps, equal moves, once it has settled
xs = [c._cinematic(t)[1] for t in (0.9, 1.0, 1.1, 1.2, 1.3)]
steps = np.diff(xs)
check("a shot drifts at a steady pace, without easing to a stop",
      abs(steps[0]) > 0.5 and np.allclose(steps, steps[0], atol=0.05), steps)
# a close-up aims at the subject: the subject lands near the middle of the frame
sub = clip((900, 600), focus=[0.42, 0.4, 0.2, 0.2])  # (inside the reach of the frame: nearer the edge it stays put)
s, tx, ty = sub._cinematic(1.6 + 0.9)  # the close-up (zoom 1.45), settled
check("a close-up's subject lands near the middle of the frame",
      abs(tx + 0.42 * 900 * s - 480 / 2) < 0.12 * 480 and abs(ty + 0.4 * 600 * s - 270 / 2) < 0.12 * 270,
      (tx + 0.42 * 900 * s, ty + 0.4 * 600 * s))
tall = clip(PAN_V)
check("a tall picture is panned through with only the punch-in", tall.mode == "cine_pan_v"
      and tall._cinematic(0.0)[0] > tall._cinematic(4.0)[0] * 0.99 and tall._cinematic(4.0)[2] < tall._cinematic(0.5)[2],
      (tall.mode, tall._cinematic(0.0), tall._cinematic(4.0)))

# ---- the cache: a default setting keeps every piece's name; a change makes new ones ----
items = [{"type": "scene", "images": ["panel.png"], "narration": "", "effect": "cinematic"}]
base_sig = video.piece_signature(items, dict(store.DEFAULT_SETTINGS), video.CPU_ENCODER)
check("the default settings keep their pieces' names", video.piece_signature(
    items, {**store.DEFAULT_SETTINGS, "transition_style": "fade", "scene_look": "none"}, video.CPU_ENCODER) == base_sig)
check("a change of transition or look makes new pieces", video.piece_signature(
    items, {**store.DEFAULT_SETTINGS, "transition_style": "dots"}, video.CPU_ENCODER) != base_sig
      and video.piece_signature(items, {**store.DEFAULT_SETTINGS, "scene_look": "rain"}, video.CPU_ENCODER) != base_sig)
done()
