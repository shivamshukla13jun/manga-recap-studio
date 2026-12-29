"""A webtoon chapter's pieces made into scenes when its panels are detected (pipeline.run_panels), with no online
service: a conversation, or one moment, is one scene, and a piece that's only speech bubbles, a sound effect or a
nearly empty stretch is left out of the video. A left-out piece stays in its scene, so its words still reach the
script writer as text (scenes.left_out_text), without its picture being paid for.

Measured on 11 chapters sorted by hand (1,350 pieces, 363 of them left out). What tells the pieces left out is how
much drawing they have outside their bubbles, DRAWN; game-like system windows (quests, stats) have none either but
were always kept, and they are told by their coloured inside, WINDOW. The two agree with the hand on 97 pieces in
100, and left out 4 that were kept. Where scenes were parted is less certain: a change of palette and a wide gap make
a break likelier (WEIGHTS, fitted on the same chapters), weighed against scenes far from the usual length. 8 in 10
breaks fall within a piece of the hand's; it makes fewer, since a conversation cut in two is worse than a long scene. The script writer, which sees the pictures,
is shown these scenes and may move an edge that cuts a conversation (claude.GROUPING_SET)."""
import cv2
import numpy as np

WIDTH = 200     # pieces are measured this wide
DRAWN = 0.2     # least drawing outside the bubbles a piece in the video has, in squares of the strip's width
WINDOW = 0.1    # a coloured box at least this big is a system window, and stays
USUAL = 5       # pieces used in a scene, usually
MOST = 12       # and at most
SPREAD = 0.5    # how much a scene far from the usual length counts against it
WEIGHTS = {"bias": -1.5, "palette": 1.1, "around": 0.6, "gap": 0.5}


def measure(img: np.ndarray, finds) -> dict:
    """What grouping goes by in a piece (its rows of the strip, whole width). finds: the bubble finder's
    (bubbles.find) in its pixels."""
    scale = WIDTH / img.shape[1]
    im = cv2.resize(img, (WIDTH, max(4, round(img.shape[0] * scale))), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    said = np.zeros(gray.shape, bool)
    for x0, y0, x1, y1, _ in finds:
        said[max(0, int(y0 * scale) - 3):max(0, int(y1 * scale) + 3), max(0, int(x0 * scale) - 3):int(x1 * scale) + 3] = True
    lines = np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0)) + np.abs(cv2.Sobel(gray, cv2.CV_32F, 0, 1))
    busy = cv2.blur((lines > 40).astype(np.float32), (9, 9)) > 0.08
    even = cv2.blur(gray * gray, (7, 7)) - cv2.blur(gray, (7, 7)) ** 2 < 20
    white, black = even & (gray > 240), even & (gray < 14)
    art = ~said & ~white & ~black
    square = WIDTH * WIDTH
    colours = cv2.calcHist([hsv], [0, 1, 2], art.astype(np.uint8), [12, 4, 4], [0, 180, 0, 256, 0, 256]).ravel()
    return {"drawn": float((busy & art).sum()) / square,
            "window": float((said & (hsv[..., 1] > 90) & (hsv[..., 2] > 70)).sum()) / square,
            "colours": colours / max(1.0, colours.sum())}


def in_video(look: dict) -> bool:
    return look["drawn"] >= DRAWN or look["window"] >= WINDOW


def _apart(a: list[dict], b: list[dict]) -> float:
    """How different two runs of pieces are in colour, 0 to 1."""
    return 1 - float(np.minimum(np.mean([x["colours"] for x in a], 0), np.mean([x["colours"] for x in b], 0)).sum())


def cues(used: list[dict], i: int) -> dict:
    """What speaks for a break between pieces i-1 and i of those used."""
    a, b = used[i - 1], used[i]
    return {"bias": 1.0, "palette": _apart([a], [b]), "around": _apart(used[max(0, i - 3):i], used[i:i + 3]),
            "gap": min(3.0, max(0.0, b["y0"] - a["y1"]))}


def starts(pieces: list[dict]) -> list[int]:
    """Where scenes start among these pieces (indexes), each a measure() with "y0" and "y1" in strip widths and
    "used". The pieces left out between two scenes go to the nearer one, so a bubble stays with its picture."""
    at = [i for i, x in enumerate(pieces) if x["used"]]
    used = [pieces[i] for i in at]
    n = len(used)
    if not n:
        return [0] if pieces else []
    worth = [0.0] + [sum(WEIGHTS[k] * v for k, v in cues(used, i).items()) for i in range(1, n)]
    best, back = [0.0] + [-1e9] * n, [0] * (n + 1)
    for j in range(1, n + 1):
        for i in range(max(0, j - MOST), j):
            v = best[i] + worth[i] - SPREAD * float(np.log((j - i) / USUAL)) ** 2
            if v > best[j]:
                best[j], back[j] = v, i
    firsts, j = [], n
    while j:
        j = back[j]
        firsts.append(j)
    out = [0]
    for k in sorted(firsts)[1:]:
        a, b = at[k - 1], at[k]
        gaps = [pieces[m + 1]["y0"] - pieces[m]["y1"] for m in range(a, b)]
        # the widest space between the two pictures parts them (the first one, when they're all alike)
        out.append(a + 1 + max(range(len(gaps)), key=lambda m: (round(gaps[m], 2), -m)))
    return out


def group(pieces: list[dict], looks: list[dict], width: float, leave_out: bool = True) -> None:
    """Leave out the pieces with only words, and join the rest into scenes. pieces: a chapter's panels with their
    rows in the strip; looks: measure() of each; width: the strip's. A piece left out already stays left out. leave_out: False only
    joins (a strip that scrolls by is shown whole)."""
    rows = []
    for x, look in zip(pieces, looks):
        x["enabled"] = bool(x.get("enabled", True) and (not leave_out or in_video(look)))
        rows.append({**look, "used": x["enabled"], "y0": x["y0"] / width, "y1": x["y1"] / width})
    first = set(starts(rows))
    for i, x in enumerate(pieces):
        x["joined"] = i not in first
