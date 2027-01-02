"""The YouTube packaging (youtube.py, seo.py) and its thumbnails: only the chapters the video covers are told, the
writer edits its own draft and a failed second look leaves the draft, no chapter list unless it's asked for, the
corner badges, a picture of your own, and which thumbnail is used. Nothing reaches YouTube or a writer."""
import io
import os
import sys

from helpers import APP, check, data_folder, done, make_project

data = data_folder()
os.environ["RECAP_DATA"] = str(data)
sys.path.insert(0, str(APP))
pid = make_project(data, "Sword Clan", chapters=4, panels=3, settings={"narration_language": "Hindi", "layout": "webtoon"})

import requests  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from recap import pipeline, seo, store, youtube  # noqa: E402
from recap.server import app  # noqa: E402

api = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
url, d = f"/api/projects/{pid}", store.project_dir(pid)
youtube._heads = lambda img: []
youtube._text_lines = lambda img, s: []


class Reply:
    def __init__(self, q):
        self.q = q

    def raise_for_status(self):
        pass

    def json(self):
        return [self.q, [self.q, f"{self.q} full"]]


asked = []
seo.requests.get = lambda u, params, timeout: asked.append(params) or Reply(params["q"])

# ---- what the video covers ----
store.update(pid, lambda p: p.update(
    source={"title": "The Other Name"},
    output={"video": "output/v.mp4", "parts": [
        {"video": "output/v.mp4", "chapters": "output/times.txt", "first": "Chapter 1", "last": "Chapter 2", "seconds": 5400},
        {"video": "output/w.mp4", "chapters": "output/times.txt", "first": "Chapter 3", "last": "Chapter 3", "seconds": 60}]}))
(d / "output").mkdir(exist_ok=True)
(d / "output" / "times.txt").write_text("0:00 Chapter 1\n6:12 Chapter 2\n", encoding="utf-8")
p = store.load(pid)
check("the video's chapters, over all its parts", [c["name"] for c in youtube.covered(p)] == ["Chapter 1", "Chapter 2", "Chapter 3"])
check("not one narrated after it", "Chapter 4" not in youtube._story(p)
      and not any(x["chapter"] == "c0004" for x in youtube.candidates(p)))
check("the badge says them", youtube.chapter_range(p) == "CHAPTER 1-3", youtube.chapter_range(p))


def span(*names):
    q = {**p, "output": None, "chapters": [{"id": f"c{i + 1:04d}", "name": n} for i, n in enumerate(names)]}
    return youtube.chapter_range(q)


check("numbers in other names", span("Ep.01 Night", "Ep.12 Day") == "EPISODE 1-12" and span("Chapter 7.5") == "CHAPTER 7.5"
      and span("Chapter 1", "Chapter 125 - {S2 END}") == "CHAPTER 1-125" and span("Prologue", "Dawn") == "2 CHAPTERS",
      [span("Ep.01 Night", "Ep.12 Day"), span("Chapter 7.5"), span("Prologue", "Dawn")])


# ---- two passes, and no chapter list ----
def reply(title, **more):
    return {"title": title, "alternatives": ["A", "B", "C", "D", "E"], "pictures": [1, 2], "marks": [
        {"kind": "label", "picture": 1, "who": "x", "where": "left", "text": "MC"}], "thumbnail_text": "HE IS BACK",
        "description": "A hook.\n\nChapter list:\n{chapters}\n0:00 Chapter 1\n\n#manhwa", "tags": ["sword clan", "sword clan hindi"],
        "research": {"title": "Sword Clan Hindi", "concept": "c", "keywords": ["k"], "hashtags": ["#x"], "notes": "n"}, **more}


sent = []


def writer(instructions, blocks):
    sent.append((instructions, "\n".join(b.get("text", "") for b in blocks)))
    return reply("Draft" if len(sent) == 1 else "Edited")


api.put(f"{url}/settings", json={"thumb_note": "Season 1 explained"})
found = youtube.suggest(store.load(pid), ask=writer)
check("the writer edits its draft", len(sent) == 2 and found["title"] == "Edited" and found["seo"]["reviewed"]
      and "Draft" in sent[1][1] and "toughest editor" in sent[1][0] and "toughest editor" not in sent[0][0])
check("told what it covers, its length, its other name and your words", all(x in sent[0][1] for x in (
    "Chapter 1 to Chapter 3 (3 chapters)", "1 h 31 min", "The Other Name", "Season 1 explained", "CHAPTER 1-3")), sent[0][1][:900])
check("told what people type, in the narration's language", "the other name hindi full" in sent[0][1]
      and asked[0]["hl"] == "hi" and found["seo"]["searches"])
check("no chapter list asked for, nor kept", "{chapters}" not in sent[0][0] and "Don't list the chapters" in sent[0][0]
      and all("hapter list" not in x and "0:00" not in x for x in (found["description"], found["seo"]["description"]))
      and "#manhwa" in found["description"], found["description"])
n = []
found = youtube.suggest(store.load(pid), ask=lambda i, b: n.append(1) or (reply("Draft") if len(n) == 1 else {}))
check("a failed second look leaves the draft", found["title"] == "Draft" and not found["seo"]["reviewed"]
      and found["seo"]["review_problem"])


def stop(i, b):
    n.append(1)
    if len(n) == 2:
        raise pipeline.Cancelled()
    return reply("Draft")


n = []
try:
    youtube.suggest(store.load(pid), ask=stop)
    check("Cancel in the second look cancels", False)
except pipeline.Cancelled:
    check("Cancel in the second look cancels", True)
api.put(f"{url}/settings", json={"deep_research": False})
n = []
youtube.suggest(store.load(pid), ask=lambda i, b: n.append(1) or reply("One"))
check("one request when it isn't thorough", len(n) == 1)


def gone(*a, **k):
    raise requests.ConnectionError("offline")


seo.requests.get = gone
check("without YouTube's suggestions it goes on", youtube.suggest(store.load(pid), ask=lambda i, b: reply("One"))["seo"]["searches"] == [])

# ---- the job, the badges and the thumbnails ----
pipeline.naming._ask = lambda *a, **k: reply("The Title")
job = {"project": pid, "steps": ["title"], "mode": "redo", "options": {}, "cancel": False}
pipeline.run_title(job)
yt = store.load(pid)["youtube"]
check("drawn, with both badges in the top corners", (d / yt["file"]).is_file() and (d / yt["plain"]).is_file()
      and [b["text"] for b in yt["badges"]] == ["CHAPTER 1-3", "SEASON 1 EXPLAINED"]
      and all(0 <= b["box"][0] < b["box"][2] <= 1280 and b["box"][3] < 180 for b in yt["badges"])
      and yt["badges"][0]["box"][2] < yt["badges"][1]["box"][0], yt["badges"])
face = [[0, 0, 300, 300]]
one = [{"kind": "note", "text": "HI"}]
check("a lone badge goes to the corner without the face", youtube.place_badges(one, face)[0]["corner"] == "top right")
check("below, when faces fill the top; not over the hook words", youtube.place_badges(one, [[0, 0, 1280, 300]])[0]["corner"] ==
      "bottom left" and youtube.place_badges(one, [[0, 0, 1280, 300]], top=True)[0]["corner"].startswith("top"))
longest = youtube.place_badges([{"kind": "chapters", "text": "CHAPTER 1000-1999.5"}, {"kind": "note", "text": "W" * 32}], [])
check("the longest two don't touch", longest[0]["box"][2] < longest[1]["box"][0], longest)

buf = io.BytesIO()
Image.new("RGB", (1000, 1000), (0, 200, 0)).save(buf, "PNG")
r = api.post(f"{url}/youtube/custom", files={"file": ("mine.png", buf.getvalue(), "image/png")})
mine = r.json().get("youtube", {})
check("your own picture is used, fitted", r.status_code == 200 and mine["file"] == youtube.CUSTOM and mine["custom"]["cropped"]
      and Image.open(d / youtube.CUSTOM).size == (1280, 720), r.text[:200])
check("the upload sheet names it", "Thumbnail: thumbnail_custom.jpg" in youtube.upload_notes(store.load(pid), {}))
check("not a picture: refused", api.post(f"{url}/youtube/custom", files={"file": ("x.png", b"nope", "image/png")}).status_code == 400)
pipeline.run_title(job)
yt = store.load(pid)["youtube"]
check("a new suggestion leaves it in use", yt["file"] == youtube.CUSTOM and yt["drawn"] == youtube.DRAWN)
r = api.post(f"{url}/youtube/thumbnail", json={"text": "NEW WORDS"})
check("so does drawing the other again", r.json()["youtube"]["file"] == youtube.CUSTOM)
r = api.post(f"{url}/youtube/use", json={"which": "drawn"})
check("the drawn one picked", r.json()["youtube"]["file"] == youtube.DRAWN)
check("one that isn't there: refused", api.post(f"{url}/youtube/use", json={"which": "ai"}).status_code == 404)
yt = api.delete(f"{url}/youtube/custom").json()["youtube"]
check("taken off", "custom" not in yt and yt["file"] == youtube.DRAWN and not (d / youtube.CUSTOM).exists())
old = {"file": "output/thumbnail.jpg", "ai": {"file": youtube.AI}}
check("a suggestion from before the choice keeps its drawn one", youtube.settle(old)["drawn"] == youtube.DRAWN
      and old["file"] == youtube.AI)

# ---- the AI's version carries the app's own badges ----
told = {}


def paint(provider, model, prompt, images):
    told.update(prompt=prompt, source=Image.open(io.BytesIO(images[0])).convert("RGB"))
    out = io.BytesIO()
    Image.new("RGB", (1280, 720), (10, 10, 10)).save(out, "PNG")
    return out.getvalue()


youtube.redraw_setup = lambda s: ("gemini", "m")
youtube._redraw_request = paint
yt = api.post(f"{url}/youtube/redraw").json()["youtube"]
x0, y0, x1, y1 = yt["badges"][0]["box"]
spot = (int(x0) + 12, int((y0 + y1) / 2))
plate, before = Image.open(d / youtube.AI).convert("RGB").getpixel(spot), told["source"].getpixel(spot)
yellow = lambda c: c[0] > 200 and c[1] > 180 and c[2] < 90  # noqa: E731
check("repainted without badges, which the app then adds", yellow(plate) and not yellow(before)
      and "top left and the top right" in told["prompt"], (plate, before))
check("and it's the one in use", yt["file"] == youtube.AI)

# ---- a render of other chapters, and the chapter list when it's wanted ----
check("the same chapters: not drawn again", youtube.refresh_badges(store.load(pid)) is None)
store.update(pid, lambda p: p["output"]["parts"][1].update(last="Chapter 4"))
check("other chapters: drawn again", youtube.refresh_badges(store.load(pid))["badges"][0]["text"] == "CHAPTER 1-4")
part = store.load(pid)["output"]["parts"][0]
store.update(pid, lambda p: p["youtube"].update(description="A hook.\n\nChapter list:\n{chapters}\n\n#manhwa"))
text = youtube.upload_text(store.load(pid), part)["description"]
check("an older suggestion goes up without its chapter list", "hapter list" not in text and "6:12" not in text
      and text.startswith("A hook.\n\n#manhwa"), text[:200])
api.put(f"{url}/settings", json={"youtube_chapters": True})
check("with it when it's ticked", "Chapter list:\n0:00 Chapter 1\n6:12 Chapter 2" in
      youtube.upload_text(store.load(pid), part)["description"])
api.put(f"{url}/settings", json={"thumb_chapters": False, "thumb_note": ""})
check("no badges when neither is wanted", youtube.badges(store.load(pid)) == [])
done()
