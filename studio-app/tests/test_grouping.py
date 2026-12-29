"""Scenes made at detection: bare speech bubbles left out, system windows kept, a bubble with the nearer picture, a
change of place parting scenes; chapters detected before get it once, never over a script or a choice made by hand."""
import os
import sys

import cv2
import numpy as np

from helpers import APP, check, data_folder, done, make_project

data = data_folder()
os.environ["RECAP_DATA"] = str(data)
sys.path.insert(0, str(APP))
from recap import bubbles, claude, grouping, panels, pipeline, scenes, store  # noqa: E402

W = 600
rng = np.random.default_rng(1)


def art(colour, h=500):
    img = np.full((h, W, 3), colour, np.uint8)
    for _ in range(150):
        x, y = int(rng.integers(0, W)), int(rng.integers(0, h))
        cv2.line(img, (x, y), (x + 60, y + 40), [int(c) // 3 for c in colour], 4)
    return img


def box(fill, h=260):
    img = np.full((h, W, 3), 255, np.uint8)
    cv2.rectangle(img, (120, 30), (480, h - 30), fill, -1)
    cv2.putText(img, "WORDS", (180, h // 2), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 6)
    return img, [(120, 30, 480, h - 30, bubbles.BUBBLE)]


bubble, window = box((255, 255, 255)), box((220, 120, 20))
check("a bare bubble isn't in the video", not grouping.in_video(grouping.measure(*bubble)))
check("a system window is", grouping.in_video(grouping.measure(*window)))
check("a picture is", grouping.in_video(grouping.measure(art((40, 90, 200)), [])))
check("an empty piece isn't", not grouping.in_video(grouping.measure(np.full((200, W, 3), 255, np.uint8), [])))

# one page: a talk in a red place (with bare bubbles), then one in a green place; the last bubble before the break
# is close to the red pictures
parts = [(art((40, 60, 210)), 40), (bubble[0], 40), (art((40, 60, 210)), 40), (art((40, 60, 210)), 40), (bubble[0], 1500),
         (art((60, 200, 60)), 40), (window[0], 40), (art((60, 200, 60)), 40), (art((60, 200, 60)), 40)]
strip, rows, finds, y = [], [], [], 0
for img, gap in parts:
    rows.append((y, y + len(img)))
    if len(img) == 260:
        finds.append((120, y + 30, 480, y + 230, bubbles.BUBBLE))
    strip += [img, np.full((gap, W, 3), 255, np.uint8)]
    y += len(img) + gap
page = np.vstack(strip)
pid = make_project(data, "Grouping", chapters=1, panels=len(parts),
                   settings={"layout": "webtoon", "webtoon_video": "scenes", "leave_out_credits": False})
d = store.project_dir(pid)
panels.imwrite(d / "pages" / "c0001_0000.png", page)


def detected(q):
    q["pages"][0].update(w=W, h=len(page))
    q["chapters"][0].update(cut_around_bubbles=True)
    q["chapters"][0].pop("grouped", None)
    for x, (a, b) in zip(q["panels"], rows):
        x.update(y0=a, y1=b, narration="", audio=None, enabled=True, joined=False)


bubbles.installed = lambda: True


def zones(pages, cancelled=None, into=None):
    if into is not None:
        into.extend(finds)
    n = sum(len(x) for x in pages)
    return np.zeros(n, bool), np.zeros(n, bool)


bubbles.zones = zones
job = {"id": "j", "project": pid, "cancel": False, "steps": ["panels"], "step": "panels", "only": None, "mode": "missing",
       "chapters": None, "pause": False, "status": "running", "options": {}, "message": "", "progress": 0}
store.update(pid, detected)
store.update(pid, lambda q: q["panels"][8].update(enabled=False))  # left out by hand
pipeline.run_panels(job)
p = store.load(pid)
used = [x["enabled"] for x in p["panels"]]
check("bare bubbles are left out, the window stays, a choice by hand stands",
      used == [True, False, True, True, False, True, True, True, False], used)
groups = [len(g) for g in scenes.all_groups(p["panels"])]
check("two places, two scenes, the bubble with the nearer pictures", groups == [5, 4], groups)
check("what a left-out bubble says still goes to the writer",
      "Line 1 of chapter 1." in sum(scenes.left_out_text(p["panels"]).values(), []))

store.update(pid, lambda q: q["panels"][1].update(enabled=True))
pipeline.run_panels(job)
check("it's done once: a bubble put back stays", store.load(pid)["panels"][1]["enabled"])
store.update(pid, detected)
store.update(pid, lambda q: q["panels"][0].update(narration="Written."))
pipeline.run_panels(job)
check("a chapter with a script is left alone", all(x["enabled"] for x in store.load(pid)["panels"]))
store.update(pid, detected)
store.update(pid, lambda q: q["settings"].update(group_scenes=False))
pipeline.run_panels(job)
check("and any chapter with the setting off", all(x["enabled"] for x in store.load(pid)["panels"]))

flat = [{"img": art((9, 9, 200), 80), "text": "", "starts": k in (0, 3)} for k in range(5)]
said = claude._content("Chapter 1", flat, "", None)[-1]["text"]
check("the writer is shown the scenes and the rule", "The scenes, by piece: 1-3, 4-5." in said
      and "One conversation is one scene" in said, said[-300:])
check("a chapter detected before is asked as it was", claude.GROUPING in claude._content(
    "Chapter 1", [{**x, "starts": None} for x in flat], "", None)[-1]["text"])
done()
