"""What the script writer is sent, and what writing leaves alone: a left-out piece's words go with its scene (its
picture doesn't, nor do credits), a scene whose first piece is left out gets a line of its own, and the crops drawn
on pictures stay, also when a page with an old list of them saves another."""
import os
import sys

from helpers import APP, check, data_folder, done, make_project

data = data_folder()
os.environ["RECAP_DATA"] = str(data)
sys.path.insert(0, str(APP))
pid = make_project(data, "Pieces", panels=7)

from fastapi.testclient import TestClient  # noqa: E402

from recap import claude, pipeline, scenes, store  # noqa: E402
from recap.server import app  # noqa: E402

api = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))


# scene A: 0 + 1 (left out, a bubble); scene B: 2 (left out, its first piece) + 3; scene C: 4 + 5 (left out, credits); D: 6
def setup(p):
    for i, x in enumerate(p["panels"]):
        x.update(text=f"words {i}", narration="", audio=None, script_done=False,
                 joined=i in (1, 3, 5), enabled=i not in (1, 2, 5))
    p["panels"][5]["credits"] = True


store.update(pid, setup)
files = [x["file"] for x in store.load(pid)["panels"]]
ids = [x["id"] for x in store.load(pid)["panels"]]
url = f"/api/projects/{pid}"

for i in (0, 3):
    r = api.put(f"{url}/picks", json={"file": files[i], "tall": [0, 0.1, 1, 0.5]})
    check(f"a crop is saved on piece {i}", r.status_code == 200, r.text[:200])
check("both crops are there", set(store.load(pid)["settings"]["tall_picks"]) == {files[0], files[3]})
r = api.put(f"{url}/settings", json={"tall_picks": {}})
check("an old page's whole list is refused", r.status_code == 409, r.status_code)

sent = []


def narrate(where, flat, context, fixed, scroll):
    sent.append((flat, "\n".join(b.get("text", "") for b in claude._content(where, flat, context, fixed, scroll))))
    if fixed:
        return [(f["first"], f["last"], f"line {f['first']}" if f["write"] else f["narration"]) for f in fixed], "sum"
    return regroup, "sum"


def write(missing):
    p = store.load(pid)
    groups = scenes.groups(p["panels"])
    todo = [g for g in groups if not pipeline.script_done(g[0])] if missing else None
    job = {"id": "j", "project": pid, "cancel": False, "steps": ["script"], "step": "script", "only": None,
           "mode": "missing", "chapters": None, "pause": False, "status": "running"}
    pipeline._api_chapter(job, p, p["chapters"][0], groups, todo, "Test", narrate)


def lines():
    return [(scenes.line_of(g).get("narration") or "") for g in scenes.all_groups(store.load(pid)["panels"])
            if any(x.get("enabled", True) for x in g)]


regroup = [(1, 1, "a"), (2, 2, "b"), (3, 3, "c"), (4, 4, "d")]
write(False)
flat, text = sent[-1]
check("only the used pieces' pictures are sent", [x["id"] for x in flat] == [ids[i] for i in (0, 3, 4, 6)])
check("the left-out bubble's words are sent", "words 1" in text)
check("the left-out first piece's words are sent", "words 2" in text)
check("credits aren't sent", "words 5" not in text)
check("every scene shown has its own line", lines() == ["a", "b", "c", "d"], str(lines()))
check("the left-out pieces stay in their scenes", [bool(x.get("joined")) for x in store.load(pid)["panels"]]
      == [False, True, False, True, False, True, False])
check("the crops are still there", set(store.load(pid)["settings"]["tall_picks"]) == {files[0], files[3]})

store.update(pid, lambda p: p["panels"][3].update(narration="", script_done=True))
write(True)
check("a scene with its first piece left out is filled in", lines() == ["a", "line 2", "c", "d"], str(lines()))

regroup = [(1, 2, "ab"), (3, 4, "cd")]
write(False)
check("scenes made one across a left-out piece have one line", lines() == ["ab", "cd"], str(lines()))
check("and nothing left to write", all(pipeline.script_done(g[0]) for g in scenes.groups(store.load(pid)["panels"])))

r = api.put(f"{url}/picks", json={"file": files[0], "tall": "auto"})
check("undoing one crop leaves the other", list(r.json()["settings"]["tall_picks"]) == [files[3]], r.text[:100])
# ---- leaving pieces out and putting them back: the scene's line stays with the scene ----
def reset(p):
    for i, x in enumerate(p["panels"]):
        x.update(narration="", audio=None, script_done=False, joined=i in (1, 2, 4), enabled=True)
        x.pop("credits", None)
    p["panels"][0].update(narration="first", audio="a.wav", duration=2.0, script_done=True)
    p["panels"][3].update(narration="second", script_done=True)


def written():
    return [(g[0]["id"], g[0].get("narration")) for g in scenes.groups(store.load(pid)["panels"])][:2]


def use(i, on):
    return api.patch(f"{url}/panels/{ids[i]}", json={"enabled": on})


store.update(pid, reset)
use(0, False)
check("first piece left out: its line moves to the next one used", written() == [(ids[1], "first"), (ids[3], "second")], str(written()))
check("its voice too", store.load(pid)["panels"][1]["audio"] == "a.wav")
r = api.patch(f"{url}/panels/{ids[0]}", json={"narration": "edited"})
check("an edit by the left-out piece's id edits the scene's line", written()[0] == (ids[1], "edited"), str(written()))
use(0, True)
check("put back: the line is on it again", written()[0] == (ids[0], "edited"), str(written()))

# ---- joining and splitting with first pieces left out ----
use(3, False)
r = api.post(f"{url}/panels/{ids[3]}/join", json={"joined": True})
check("a scene whose first piece is left out joins the one above", r.status_code == 200
      and written()[0] == (ids[0], "edited second"), str(written()))
r = api.post(f"{url}/panels/{ids[3]}/join", json={"joined": False})
check("and splits off again at that piece", r.status_code == 200 and written()[1][0] == ids[4], str(written()))

# ---- Rewrite this scene, asked by its left-out first piece ----
asked = {}
real = pipeline.submit
pipeline.submit = lambda pid, steps, only, *a, **k: asked.update(only=only) or real(pid, ["title"], None, None, "missing")
api.post(f"{url}/run", json={"steps": ["script"], "only": [ids[3]]})
pipeline.submit = real
check("Rewrite reaches the piece used", ids[4] in (asked.get("only") or []), str(asked))
job = pipeline.latest_for(pid)
if job:  # the pipeline's worker doesn't run in this test — let it go so the endpoints below answer
    job["status"] = "done"

# ---- turning pieces upright (turned.py, the rotate and turn endpoints) ----
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from recap import ocr as ocr_mod, panels as panelio, turned  # noqa: E402

mark = np.zeros((40, 100, 3), np.uint8)
mark[0:8, 0:8] = 255  # the "lettering": a bright block at its top-left, unmistakable turned


def fake_det(img):
    ys, xs = np.where(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) > 200)
    if not len(ys):
        return None, 0.0
    b = np.array([[xs.min(), ys.min()], [xs.max() + 1, ys.min()],
                  [xs.max() + 1, ys.max() + 1], [xs.min(), ys.max() + 1]], np.float32)
    return np.stack([b, b]), 0.0


def fake_cls(batch):
    res = []
    for c in batch:
        g = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY) if c.ndim == 3 else c
        if g[:5, :5].mean() > 200:
            res.append(["0", 0.95])
        elif g[-5:, -5:].mean() > 200:
            res.append(["180", 0.95])
        else:
            res.append(["0", 0.4])
    return batch, res, 0.0


check("an upright picture needs no turn", turned.orientation(mark, fake_det, fake_cls) == 0)
check("an upside-down picture is flagged for a half-turn",
      turned.orientation(cv2.rotate(mark, cv2.ROTATE_180), fake_det, fake_cls) == 180)
check("a picture turned right is flagged for a turn back left",
      turned.orientation(cv2.rotate(mark, cv2.ROTATE_90_CLOCKWISE), fake_det, fake_cls) == 270)
check("and one turned left, for a turn right",
      turned.orientation(cv2.rotate(mark, cv2.ROTATE_90_COUNTERCLOCKWISE), fake_det, fake_cls) == 90)
check("a picture with no lettering can't be called",
      turned.orientation(np.zeros((40, 100, 3), np.uint8), fake_det, fake_cls) == -1)

d = store.project_dir(pid)
r = api.put(f"{url}/picks", json={"file": files[0], "tall": [0.1, 0.2, 0.6, 0.8]})
store.update(pid, lambda p: p["panels"][0].update(
    bubbles=[{"box": [10, 20, 60, 40], "lines": [[10, 20, 60, 40]], "vertical": False, "text": "hi"}],
    cover=[{"box": [0.1, 0.2, 0.6, 0.8], "by": "you"}]))
h0, w0 = panelio.imread(d / "panels" / files[0]).shape[:2]
r = api.post(f"{url}/panels/{ids[0]}/rotate", json={"degrees": 90})
check("a turn saves", r.status_code == 200, r.text[:200])
p = store.load(pid)
check("the picture file turned", panelio.imread(d / "panels" / files[0]).shape[:2] == (w0, h0))
check("the drawn part turned with it", p["settings"]["tall_picks"][files[0]] == [0.2, 0.1, 0.8, 0.6],
      str(p["settings"]["tall_picks"].get(files[0])))
check("the black box turned with it", p["panels"][0]["cover"][0]["box"] == [0.2, 0.1, 0.8, 0.6],
      str(p["panels"][0]["cover"]))
check("the text box turned with it",
      p["panels"][0]["bubbles"][0]["box"] == [h0 - 40, 10, h0 - 20, 60], str(p["panels"][0]["bubbles"]))
check("and the line flipped to vertical", p["panels"][0]["bubbles"][0]["vertical"] is True)

r = api.post(f"{url}/panels/turn", json={"turns": {ids[1]: 180, ids[2]: 90}})
check("a bulk turn saves", r.json().get("turned") == 2 and not r.json().get("skipped"), str(r.json()))

# the scan: a turned page's pieces are flagged, each with the turn its own lettering calls for
down = cv2.rotate(mark, cv2.ROTATE_180)
cv2.imwrite(str(d / "pages" / p["pages"][0]["file"]), down)           # the page is upside down
cv2.imwrite(str(d / "panels" / files[3]), down)                      # turns with its page
cv2.imwrite(str(d / "panels" / files[4]), mark)                      # already turned right by hand — stays out
cv2.imwrite(str(d / "panels" / files[5]), np.zeros((40, 100, 3), np.uint8))  # no lettering: takes its page's verdict
store.update(pid, lambda p: [x.update(enabled=i in (3, 4, 5)) for i, x in enumerate(p["panels"])])
real_get = ocr_mod._get
ocr_mod._get = lambda *a, **k: SimpleNamespace(text_det=fake_det, text_cls=fake_cls)
try:
    r = api.post(f"{url}/panels/turned")
finally:
    ocr_mod._get = real_get
check("the scan flags the turned pieces with the turn each needs",
      r.json().get("turns") == {ids[3]: 180, ids[5]: 180}, str(r.json()))
done()
