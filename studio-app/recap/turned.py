"""Finding pieces the wrong way up (turned.py): a page scanned sideways or upside down keeps that turn
in every piece cut from it — and it shows in the video. Each picture's own lettering votes on the turn
it needs: RapidOCR's line classifier (its cls model — built even though use_cls is off for reading, so
no extra download) says which way a line of text really reads. Pages are checked first — a turned page
turns every piece cut from it — then the pieces on turned pages are looked at one by one, so a piece
already turned right by hand isn't flagged again.
"""
import cv2
import numpy as np

from . import ocr, panels, store

PAGE_LINES = 8   # a page's biggest text lines vote
PIECE_LINES = 4  # and a piece's
MIN_LINES = 2    # fewer detected than this can't call the turn
SHARE = 0.6      # the winning orientation needs this share of the votes cast
THRESH = 0.85    # a line's classification needs this score to vote
PAD = 4          # px of margin around a line's box in its crop
TURNS = (90, 180, 270)


def _crops(img, boxes, count) -> list:
    """The biggest text lines' pictures, each with a little margin."""
    h, w = img.shape[:2]
    out = []
    for box in sorted(boxes, key=lambda b: -((b[:, 0].max() - b[:, 0].min()) * (b[:, 1].max() - b[:, 1].min())))[:count]:
        xs, ys = box[:, 0], box[:, 1]
        x0, y0 = max(0, int(xs.min()) - PAD), max(0, int(ys.min()) - PAD)
        x1, y1 = min(w, int(xs.max()) + PAD), min(h, int(ys.max()) + PAD)
        if x1 - x0 >= 12 and y1 - y0 >= 8:
            out.append(img[y0:y1, x0:x1])
    return out


def _votes(cls, crops) -> list:
    """One vote per crop: the quarter-turn it needs to read right (0, 90, 180, 270 clockwise), or None
    when no orientation classifies confidently. Each crop is classified upright and turned three ways;
    a "0" at turn k means the crop needs k (a "180" at turn k means k+180)."""
    n = len(crops)
    cv2_turns = (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE)
    batch = crops + [cv2.rotate(c, t) for t in cv2_turns for c in crops]
    _, res, _ = cls(batch)
    votes = []
    for i in range(n):
        cands = []
        for j, deg in enumerate((0,) + TURNS):
            if i + n * j >= len(res):
                break
            label, score = res[i + n * j]
            if str(label) == "0" and score >= THRESH:
                cands.append((score, deg))
            elif str(label) == "180" and score >= THRESH:
                cands.append((score, (deg + 180) % 360))
        votes.append(max(cands, key=lambda c: c[0], default=(0, None))[1])
    return votes


def orientation(img, det, cls, lines=PIECE_LINES) -> int:
    """The quarter-turn the picture needs to read right: 0 — upright already; 90, 180 or 270 clockwise;
    -1 — its lettering can't call it (too few lines, or no winner)."""
    boxes, _ = det(img)
    if boxes is None:
        return -1
    crops = _crops(img, boxes, lines)
    if len(crops) < MIN_LINES:
        return -1
    votes = [v for v in _votes(cls, crops) if v is not None]
    if len(votes) < MIN_LINES:
        return -1
    best = max(set(votes), key=votes.count)
    if best == 0 or votes.count(best) < max(MIN_LINES, len(votes) * SHARE):
        return 0
    return best


def scan(project, d, progress=None) -> dict:
    """{piece id: the quarter-turn its picture needs} — pages read another way first, then the pieces on
    turned pages one by one: a piece whose own lines can't call it takes its page's verdict, and a piece
    already turned right by hand (its lines read fine) stays out. Pieces with too little text to judge —
    and pieces on pages with too little text — aren't flagged: there's no lettering to call them by."""
    eng = ocr._get()
    det, cls = eng.text_det, eng.text_cls
    out = {}
    total = len(project["pages"])
    for chapter in project["chapters"]:
        pages = [x for x in project["pages"] if x["chapter"] == chapter["id"]]
        mine = [x for x in project["panels"] if x["chapter"] == chapter["id"] and x.get("enabled", True)]
        for i, pg in enumerate(pages):
            img = panels.imread(store.page_path(project, pg))
            if img is None:
                continue
            need = orientation(img, det, cls, PAGE_LINES)
            if progress:
                progress()
            if need <= 0:
                continue
            for x in mine:
                if x.get("page") != i:
                    continue
                piece = panels.imread(d / "panels" / x["file"])
                if piece is None:
                    continue
                own = orientation(piece, det, cls)
                turn = own if own >= 0 else need
                if turn:
                    out[x["id"]] = turn
    return out
