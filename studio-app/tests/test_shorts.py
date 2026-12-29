"""Shorts, always in portrait: from a landscape video, asked for on their own and with the video, with and without
sound, the video's own files left as they are; a portrait project's cut without drawing anything again."""
import os
import re
import subprocess
import sys

from helpers import APP, check, data_folder, done, make_project

data = data_folder()
os.environ["RECAP_DATA"] = str(data)
sys.path.insert(0, str(APP))


def main():
    from recap import pipeline, store, video
    pid = make_project(data, "Shorts", chapters=2, panels=3, seconds=4.0,
                       settings={"video_style": "scenes", "resolution": 360, "fps": 12, "video_encoder": "cpu", "video_workers": 1,
                                 "intro_card": False, "background_music": False, "captions": False, "shorts": 0})
    d = store.project_dir(pid)

    def run(step, mode="missing"):
        job = {"id": "j", "project": pid, "cancel": False, "steps": [step], "step": step, "only": None, "mode": mode,
               "chapters": None, "pause": False, "status": "running", "options": {}, "message": "", "progress": 0}
        pipeline.RUNNERS[step](job)
        return job

    def looks(f):
        said = subprocess.run([video.find_ffmpeg(), "-i", str(d / f)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace").stderr
        size = re.search(r"Video:.*?, (\d+)x(\d+)", said)
        h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", said).groups()
        return (int(size[1]), int(size[2])), "Audio:" in said, int(h) * 3600 + int(m) * 60 + float(s)

    try:
        run("shorts")
        check("without a video it says so", False)
    except RuntimeError as e:
        check("without a video it says so", "Make the video first" in str(e), e)
    run("video")
    out = store.load(pid)["output"]
    check("the video is landscape, with no Shorts unless asked", looks(out["video"])[0] == (640, 360) and not out.get("shorts"), out)
    was = {f.name: f.stat().st_mtime_ns for f in [*(d / "output").glob("*.*"), *(d / "render").glob("*.*")]}
    store.update(pid, lambda q: q["settings"].update(shorts=15))
    job = run("shorts")
    out = store.load(pid)["output"]
    seen = [looks(f) for f in out["shorts"]]
    check("a landscape video's Shorts are portrait, with sound", len(seen) >= 2 and all(s == (360, 640) and a for s, a, _ in seen), seen)
    check("each within the length", all(t <= 15.3 for *_, t in seen), seen)
    check("together the whole video", abs(sum(t for *_, t in seen) - looks(out["video"])[2]) < 1, (seen, looks(out["video"])))
    check("marked as portrait, and named after the video", out["shorts_portrait"] and all(
        f.startswith("output/shorts/" + os.path.splitext(os.path.basename(out["video"]))[0]) for f in out["shorts"]), out)
    check("the video and its pieces are untouched", was == {f.name: f.stat().st_mtime_ns for f in
          [*(d / "output").glob("*.*"), *(d / "render").glob("*.*")]})
    check("nothing half-made is left", not list((d / "render" / "shorts" / "whole").iterdir()), job)

    pieces = {f: f.stat().st_mtime_ns for f in (d / "render" / "shorts").glob("*.mp4")}
    store.update(pid, lambda q: q["settings"].update(shorts_sound="silent"))
    run("shorts")
    seen = [looks(f) for f in store.load(pid)["output"]["shorts"]]
    check("silent ones have no sound", seen and not any(a for _, a, _ in seen), seen)
    check("chapters drawn upright are kept for the next time", pieces and pieces == {f: f.stat().st_mtime_ns for f in pieces})

    store.update(pid, lambda q: q["settings"].update(orientation="portrait", shorts_sound="full"))
    run("video")
    out = store.load(pid)["output"]
    check("made with the video when asked", out["shorts"] and all(looks(f)[0] == (360, 640) for f in out["shorts"]), out)
    check("a portrait video isn't drawn twice", pieces == {f: f.stat().st_mtime_ns for f in (d / "render" / "shorts").glob("*.mp4")}
          and len(list((d / "render").glob("*.mp4"))) == 2)
    done()


if __name__ == "__main__":  # (the drawing processes read this file again)
    main()
