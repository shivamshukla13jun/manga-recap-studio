"""The Reels tab: scenes timed from the finished video's subtitles, a writer's picks kept inside one chapter and the
length asked for, the other writers' request, Gemini's with a sent video, and a reel made upright with a beat."""
import os
import sys

from helpers import APP, check, data_folder, done, make_project

data = data_folder()
os.environ["RECAP_DATA"] = str(data)
sys.path.insert(0, str(APP))
pid = make_project(data, "Reels", chapters=2, panels=5, seconds=4.0,
                   settings={"video_style": "scenes", "resolution": 360, "fps": 12, "video_encoder": "cpu", "video_workers": 1})

from recap import cloud, naming, pipeline, reels, store, tall, video  # noqa: E402

d = store.project_dir(pid)
p = store.load(pid)
said = [x["narration"] for x in p["panels"]]
clock = lambda s: f"00:{s // 60:02}:{s % 60:02},000"  # noqa: E731
(d / "output").mkdir(exist_ok=True)
(d / "output" / "v.srt").write_text("\n\n".join(
    f"{k + 1}\n{clock(k * 10)} --> {clock(k * 10 + 10)}\n{t}" for k, t in enumerate(said)) + "\n", encoding="utf-8")
(d / "output" / "v.mp4").write_bytes(b"x")
part = {"video": "output/v.mp4", "srt": "output/v.srt", "first": "Chapter 1", "last": "Chapter 2", "seconds": 100}
store.update(pid, lambda q: q.update(output={"video": part["video"], "srt": part["srt"], "parts": [part]}))
p = store.load(pid)
rows = reels.timeline(p, part)
check("every scene is timed", len(rows) == 10 and rows[6]["start"] == 60 and rows[6]["chapter"] == "c0002", rows)
p["panels"][2]["narration"] = "Changed since."
check("a line changed since is left out", len(reels.timeline(p, part)) == 9)


def pick(a, b, **more):
    return {"first_scene": a, "last_scene": b, "title": "T", "why": "w", "hashtags": ["#a b", "c"], **more}


got = reels.tidy({"moments": [pick(4, 8), pick(1, 3), pick(1, 1), pick(9, 99), pick(6, 10)]}, rows, 2, 30)
check("a moment stays in its chapter", [x[-1] for x in (m["scenes"] for m in got)][1] == rows[4]["id"], got)
check("one too long is cut to whole scenes", len(got[2]["scenes"]) == 3 and got[2]["seconds"] == 30, got)
check("no scene twice, nothing out of range", len(got) == 3 and got[0]["hashtags"] == ["#ab", "#c"], got)

asked = {}
real = naming._ask
naming._ask = lambda s, i, blocks, schema, name, task: asked.update(s=s, i=i, blocks=blocks) or {"moments": [pick(2, 3)]}
store.update(pid, lambda q: q["settings"].update(reels_provider="mistral"))
store.update(pid, lambda q: q.update(characters=[{"id": "x", "name": "Theo Ragnar",
                                                "description": "He is the protagonist of the story."}]))
job = {"id": "j", "project": pid, "cancel": False, "steps": ["reels"], "step": "reels", "only": None, "mode": "missing",
       "chapters": None, "pause": False, "status": "running", "options": {}, "message": "", "progress": 0}
pipeline.run_reels(job)
naming._ask = real
found = store.load(pid)["reels"]["moments"]
check("another writer gets the pictures, with its own model", asked["s"]["seo_model"] == "mistral-medium-latest"
      and any(b["type"] == "image" for b in asked["blocks"]) and len(found) == 1, found)
check("the lead's name goes to the picker for his badass moments",
      "Theo Ragnar" in asked["i"] and "MC badass" in asked["i"], asked["i"][:200])
check("a moment keeps the video it's in, for the card's Preview", found[0]["part"] == "output/v.mp4")
check("Reels is never part of Make the recap", "reels" in pipeline.EXTRA_STEPS and "reels" not in pipeline.STEPS)

calls = []


class Reply:
    def __init__(self, data, status=200, headers=None):
        self.data, self.status_code, self.headers, self.text = data, status, headers or {}, str(data)

    def json(self):
        return self.data


def post(url, **kw):
    calls.append((url, kw["headers"].get("x-goog-api-key")))
    if url.endswith("/upload/v1beta/files"):
        return Reply({}, headers={"X-Goog-Upload-URL": "http://up"})
    if url == "http://up":
        return Reply({"file": {"name": "files/1", "uri": "u", "state": "ACTIVE"}})
    if len([c for c in calls if c[0].endswith("interactions")]) == 1:
        return Reply({"error": {"message": "You exceeded your current quota"}}, 429)
    return Reply({"steps": [{"type": "thought"}, {"type": "model_output", "content": [
        {"type": "text", "text": '{"moments": []}'}]}]})


saved = (reels.requests.post, reels.requests.delete, reels._small_copy, cloud._keys)
reels.requests.post, reels.requests.delete = post, lambda url, **kw: calls.append((url, "deleted"))
reels._small_copy = lambda src, dst, c: (dst.parent.mkdir(parents=True, exist_ok=True), dst.write_bytes(b"v"))
cloud._keys = lambda provider: ["one", "two"]
answer = reels._ask_gemini(d / "output" / "v.mp4", d / "work", "i", "t", lambda t: None, lambda: False)
reels.requests.post, reels.requests.delete, reels._small_copy, cloud._keys = saved
check("Gemini: a used-up key gives way to the next, which gets the video itself", answer == {"moments": []}
      and [k for u, k in calls if u.endswith("/files")] == ["one", "two"], calls)
check("the sent videos are deleted, here and there", sum(k == "deleted" for _, k in calls) == 2
      and not list((d / "work").glob("*")), calls)

pipeline.run_reels({**job, "options": {"reels": [found[0]["id"]]}})
made = store.load(pid)["reels"]["moments"][0].get("video")
f = d / made["video"]
info = video.subprocess.run([video.find_ffmpeg(), "-hide_banner", "-i", str(f)], capture_output=True, text=True).stderr
check("a reel is made upright, with sound", "360x640" in info and "Audio:" in info and made["seconds"] > 7, info[-600:])
check("only the reel and its subtitles are left", sorted(x.suffix for x in f.parent.iterdir()) == [".mp4", ".srt"],
      list(f.parent.iterdir()))
check("the video's own files are as they were", (d / "output" / "v.mp4").read_bytes() == b"x")
done()
