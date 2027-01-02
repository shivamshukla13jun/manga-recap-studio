"""The part of a piece the video shows: the art between the bubbles, the writer's own boxes when they're good, yours
always, and each cut exactly where it was drawn, also on a picture with blank margins."""
import os
import sys

import cv2
import numpy as np
from helpers import APP, check, data_folder, done, make_project

data = data_folder()
os.environ["RECAP_DATA"] = str(data)
sys.path.insert(0, str(APP))
pid = make_project(data, "Framing", panels=4)

from recap import framing, pipeline, scenes, store, tall, trim  # noqa: E402


def piece(blank=255):
    """800x2000: a bubble on blank page, art from 600 to 1400, another bubble."""
    img = np.full((2000, 800, 3), blank, np.uint8)
    img[600:1400] = np.random.default_rng(1).integers(40, 200, (800, 800, 3), np.uint8)
    for y in (300, 1700):
        cv2.circle(img, (400, y), 180, (0, 0, 0) if blank else (255, 255, 255), 4 if blank else -1)
    return img


def near(a, b, by=0.03):
    return bool(a) and all(abs(x - y) <= by for x, y in zip(a, b))


ART = [0, 0.3, 1, 0.7]
for blank in (255, 0):
    check(f"the art between the bubbles is found on {'white' if blank else 'black'}", near(framing.art(piece(blank)), ART),
          framing.art(piece(blank)))
img = piece()
check("a whole-piece answer becomes the art", near(framing.choose(img, [[0, 0, 1, 1]]), ART))
check("no answer: the art", near(framing.choose(img, []), ART))
check("a box on the art is kept", near(framing.choose(img, [[0, 0.35, 1, 0.6]]), [0, 0.35, 1, 0.6]))
check("a box on a bubble isn't", near(framing.choose(img, [[0, 0.02, 1, 0.25]]), ART))
two = np.full((2000, 800, 3), 255, np.uint8)
two[100:900], two[1300:1800] = img[600:1400], img[600:1100]
check("a box on another panel than the biggest is kept", near(framing.choose(two, [[0, 0.65, 1, 0.9]]), [0, 0.65, 1, 0.9]))
check("several apart are kept", len(framing.choose(img, [[0, 0.3, 1, 0.45], [0, 0.5, 1, 0.7]])) == 2)
check("a piece that is all art isn't cut", framing.choose(img[600:1400], [[0, 0, 1, 1]]) is None)

d = store.project_dir(pid)
files = [x["file"] for x in store.load(pid)["panels"]]
for f in files:
    cv2.imwrite(str(d / "panels" / f), img)
mine = [0, 0.4, 1, 0.5]


def setup(p):
    for x in p["panels"]:
        x.update(enabled=True, joined=False, narration="", script_done=False)
    p["settings"].update(tall_picks={files[0]: mine, files[1]: [0, 0, 1, 1]}, ai_picks=[files[1]])


store.update(pid, setup)
p = store.load(pid)
job = {"id": "j", "project": pid, "cancel": False, "steps": ["script"], "step": "script", "only": None,
       "mode": "missing", "chapters": None, "pause": False, "status": "running"}
pipeline._api_chapter(job, p, p["chapters"][0], scenes.groups(p["panels"]), None, "Test",
                      lambda *a: ([(i, i, "x") for i in range(1, 5)], "sum", [(3, [0, 0.35, 1, 0.6])]))
s = store.load(pid)["settings"]
check("your part stays", s["tall_picks"][files[0]] == mine)
check("the writer's old one is replaced", near(s["tall_picks"].get(files[1]), ART), s["tall_picks"])
check("its new one is kept, and a piece it skipped gets the art", near(s["tall_picks"].get(files[2]), [0, 0.35, 1, 0.6])
      and near(s["tall_picks"].get(files[3]), ART), s["tall_picks"])
check("only the writer's are on the review list", sorted(s["ai_picks"]) == sorted(files[1:]), s["ai_picks"])

wide = np.full((1000, 1000, 3), 255, np.uint8)  # margins trim.py cuts: the art is 200..800 down
wide[200:800] = np.random.default_rng(2).integers(40, 200, (600, 1000, 3), np.uint8)
for f in files[:2]:
    cv2.imwrite(str(d / "panels" / f), wide)
settings = {"tall_picks": {files[0]: [0, 0.2, 1, 0.5]}}
items = [{"type": "scene", "images": [d / "panels" / f], "image_src": [f]} for f in files[:2]]
trim.attach(items, d, settings, compute=True)
tall.attach(items, d, (1920, 1080), settings, compute=True)
check("a drawn part is cut from the whole picture", tall.dims(items[0]["images"][0]) == (300, 1000),
      tall.dims(items[0]["images"][0]))
check("a picture without one still loses its margins", abs(tall.dims(items[1]["images"][0])[0] - 600) < 8,
      tall.dims(items[1]["images"][0]))

# joined parts ({"side": [rects]}): one shot, the crops side by side in the order kept
mode, pos = tall._choice({"tall_picks": {"x": [[0, 0, 1, 0.5], {"side": [[0, 0.5, 1, 0.75], [0, 0.75, 1, 1]]}]}}, "x")
check("a joined entry reads as a parts pick", mode == "parts" and pos[1]["side"] == [[0, 0.5, 1, 0.75], [0, 0.75, 1, 1]],
      (mode, pos))
check("a joined entry down to one part is just a part",
      tall._choice({"tall_picks": {"x": [{"side": [[0, 0, 1, 0.5]]}]}}, "x") == ("parts", [[0, 0, 1, 0.5]]))
joined = np.full((1200, 800, 3), 24, np.uint8)
joined[:600] = (30, 90, 200)
joined[600:] = (200, 120, 30)
cv2.imwrite(str(d / "panels" / "joined.png"), joined)
settings = {"tall_picks": {"joined.png": [[0, 0, 0.4, 0.5], {"side": [[0, 0.05, 1, 0.35], [0, 0.5, 1, 0.9]]}]}}
items = [{"type": "scene", "images": [d / "panels" / "joined.png"], "image_src": ["joined.png"]}]
tall.attach(items, d, (1920, 1080), settings, compute=True)
outs = items[0]["images"]
check("each shot is a picture of its own", len(outs) == 2, len(outs))
wh = tall.dims(outs[1])  # 360 tall: the top crop at its own height, the taller bottom one scaled to match
check("the joined shot is its crops side by side", wh == (360, 1406), wh)
got = cv2.imread(str(outs[1]))
check("each part's picture fills its side", got is not None and abs(int(got[150, 400, 0]) - 30) < 10
      and abs(int(got[150, 1000, 0]) - 200) < 10, got[150, [400, 1000], 0] if got is not None else None)
check("a dark gutter splits them", abs(int(got[150, 802, 0]) - 24) < 10 and abs(int(got[150, 802, 2]) - 24) < 10,
      got[150, 802])
done()
