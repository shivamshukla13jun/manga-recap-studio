"""Each chapter's own folder after a render: its video, subtitles, narration, script, voice lines and pictures; an
unchanged chapter left alone, a changed one made again, your own files kept, a test render making none."""
import json
import os
import subprocess
import sys

from helpers import APP, check, data_folder, done, make_project


def main():
    data = data_folder()
    os.environ["RECAP_DATA"] = str(data)
    sys.path.insert(0, str(APP))
    pid = make_project(data, "Folders", chapters=2, panels=3, seconds=2.0,
                       settings={"video_style": "scenes", "resolution": 360, "fps": 12, "video_encoder": "cpu", "video_workers": 1,
                                 "intro_card": False, "background_music": False, "captions": False})

    from recap import chapterfiles, pipeline, store, video  # noqa: E402

    d = store.project_dir(pid)
    root = d / "output" / "chapters"


    def render(**options):
        job = {"id": "j", "project": pid, "cancel": False, "steps": ["video"], "step": "video", "only": None, "mode": "missing",
               "chapters": None, "pause": False, "status": "running", "options": options, "message": "", "progress": 0}
        pipeline.run_video(job)
        return job


    render(preview=True)
    check("a test render makes no chapter folders", not root.exists())
    render()
    names = [c["name"] for c in store.load(pid)["chapters"]]
    check("a folder for each chapter", sorted(x.name for x in root.iterdir()) == sorted(names), list(root.iterdir()))
    one, two = root / names[0], root / names[1]
    rec = json.loads((one / "chapter.json").read_text(encoding="utf-8"))
    check("its video, subtitles, narration and script", all((one / f).is_file() for f in
          (f"{names[0]}.mp4", f"{names[0]}.srt", f"{names[0]}.wav", "script.txt")), rec["files"])
    check("each line's voice and picture", all((one / f"voice/{n:03}.wav").is_file() and list(one.glob(f"pictures/{n:03}-1.*"))
                                               for n in (1, 2, 3)), rec["files"])
    panels = store.load(pid)["panels"]
    script = (one / "script.txt").read_text(encoding="utf-8")
    check("the script is all of that chapter's", all(x["narration"] in script for x in panels[:3]), script)
    probe = subprocess.run([video.find_ffmpeg(), "-i", str(one / f"{names[0]}.mp4")], capture_output=True, text=True).stderr
    check("its video has picture and sound", "Video:" in probe and "Audio:" in probe, probe[-300:])
    check("the whole video is still made", (d / store.load(pid)["output"]["video"]).is_file())

    (one / "mine.txt").write_text("keep")
    stamp = lambda f: (f / "chapter.json").stat().st_mtime_ns  # noqa: E731
    was = stamp(one), stamp(two)
    render()
    check("unchanged chapters are left alone", (stamp(one), stamp(two)) == was)
    store.update(pid, lambda q: q["panels"][0].update(narration="A new line."))
    render()
    check("only the changed chapter is made again", stamp(one) != was[0] and stamp(two) == was[1])
    check("with its new script, your own file kept", "A new line." in (one / "script.txt").read_text(encoding="utf-8")
          and (one / "mine.txt").read_text() == "keep")

    lines = chapterfiles._lines([{"type": "intro", "narration": "Chapter 1"}, {"type": "scene", "images": ["a", "a", "b"]},
                                 {"type": "scene", "images": ["c"]}])
    check("the title card is line 0, the scenes count from 1, a picture once",
          [(n, x) for n, _, x in lines] == [(0, []), (1, ["a", "b"]), (2, ["c"])], lines)
    got = chapterfiles.folder_names(["Ch: 1?", "Ch_ 1_", "...", "Ch: 1?"])
    check("names Windows takes, none the same", got == ["Ch_ 1_", "Ch_ 1_ (2)", "Chapter 3", "Ch_ 1_ (3)"], got)


    def full(*a, **k):
        raise OSError("disk full")


    real, chapterfiles.save = chapterfiles.save, full
    job = render()
    chapterfiles.save = real
    check("a full disk is said, and the video is kept", "disk full" in str(job.get("note"))
          and (d / store.load(pid)["output"]["video"]).is_file(), job.get("note"))
    done()


if __name__ == "__main__":  # (the drawing processes read this file again)
    main()
