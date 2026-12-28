"""Which part of a piece the video shows, when nobody has drawn it: the art, without the blank page and the speech
bubbles above and below it.

The rules follow about 400 parts drawn by hand on seven webtoon chapters: the art's whole width, from just under the
bubbles to just over the next ones, whatever shape that leaves. The script writer sees the picture and can do better
(script.CROPS asks it to), but some models answer "the whole piece" for every piece, or a box that is off: choose()
checks each answer against the art found here.
"""
import cv2
import numpy as np

SIZE = 160      # pictures are looked at this wide
WHITE = 250     # a pixel this light (every channel) is page or bubble...
BLACK = 8       # ...or this dark (between the panels of a night scene)
ROW = 0.6       # a row with this share of its pixels drawn is art
COLUMN = 0.35   # the same for a column, within the art's rows
GAP = 0.03      # blank stretches under this share of the height don't end the art
SMALLEST = 0.12 # art under this share of the height isn't trusted
WHOLE = 0.95    # a part this big is the whole piece: nothing to cut


def _drawn(img: np.ndarray) -> np.ndarray:
    """Which pixels are art, not blank page or the inside of a bubble."""
    return (img.min(axis=2) < WHITE) & (img.max(axis=2) > BLACK)


def art(img: np.ndarray) -> list[float]:
    """The biggest stretch of art in a picture, as [left, top, right, bottom] fractions; all of it if unsure."""
    whole = [0.0, 0.0, 1.0, 1.0]
    h, w = img.shape[:2]
    if h < 40 or w < 40:
        return whole
    img = cv2.resize(img, (SIZE, max(8, round(h * SIZE / w))), interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    drawn = _drawn(img)
    k = max(1, int(w * 0.04))
    rows = np.convolve(np.pad(drawn.mean(axis=1), k, mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), "valid") >= ROW
    edges = np.flatnonzero(np.diff(np.concatenate([[0], rows.astype(np.int8), [0]])))
    runs = []
    for a, b in edges.reshape(-1, 2).tolist():
        if runs and a - runs[-1][1] <= GAP * h:
            runs[-1][1] = b
        else:
            runs.append([a, b])
    if not runs:
        return whole
    top, bottom = max(runs, key=lambda r: r[1] - r[0])
    if bottom - top < SMALLEST * h:
        return whole
    columns = np.flatnonzero(drawn[top:bottom].mean(axis=0) >= COLUMN)
    left, right = (int(columns[0]), int(columns[-1]) + 1) if len(columns) else (0, w)
    if right - left < 0.4 * w:
        left, right = 0, w
    return [round(left / w, 4), round(top / h, 4), round(right / w, 4), round(bottom / h, 4)]


def _area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _shared(a, b) -> float:
    return _area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])


def _within(img: np.ndarray, box) -> list[float]:
    """The art inside a part of the picture, as fractions of the whole picture."""
    h, w = img.shape[:2]
    l, t, r, b = box
    a = art(img[round(t * h):round(b * h), round(l * w):round(r * w)])
    return [round(v, 4) for v in (l + a[0] * (r - l), t + a[1] * (b - t), l + a[2] * (r - l), t + a[3] * (b - t))]


def choose(img: np.ndarray, boxes: list) -> list | None:
    """The part to show of a picture, in tall_picks' form (one part, or a list of them shown in turn), or None for
    all of it. boxes: the writer's answer for it, may be empty. Several boxes are several panels in one piece, and
    are kept, less their blank edges; a single one is kept when it is mostly drawn and not a sliver of the art."""
    found = art(img)
    parts = [_within(img, b) for b in boxes]
    if len(parts) > 1:
        apart = all(_shared(a, b) <= 0.2 * min(_area(a), _area(b)) for i, a in enumerate(parts) for b in parts[:i])
        if apart and all(b[3] - b[1] >= 0.08 for b in parts):
            return parts
        parts = []
    if parts and _area(parts[0]) >= 0.3 * _area(found):
        h, w = img.shape[:2]
        l, t, r, b = parts[0]
        if _drawn(img[round(t * h):round(b * h), round(l * w):round(r * w)]).mean() >= ROW:
            found = parts[0]
    return None if _area(found) >= WHOLE else found
