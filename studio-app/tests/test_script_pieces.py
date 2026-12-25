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
done()
