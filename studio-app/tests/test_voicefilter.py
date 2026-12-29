"""The voice filter: every preset's chain runs through ffmpeg, the filtered copy is made once and
remade when the line is re-voiced, render items get the filtered copies while your own recordings are
passed over, and the piece signature follows the choice."""
import os
import sys

from helpers import APP, check, data_folder, done, make_project

data = data_folder()
os.environ["RECAP_DATA"] = str(data)
sys.path.insert(0, str(APP))
pid = make_project(data, "Voice filter", panels=2, seconds=3.0)

from recap import pipeline, store, video, voicefilter  # noqa: E402
import soundfile as sf  # noqa: E402

d = store.project_dir(pid)
src = d / "audio" / store.load(pid)["panels"][0]["audio"]
ffmpeg = video.find_ffmpeg()

check("off and an unknown name mean no filter", not voicefilter.wanted({}) and not voicefilter.wanted({"voice_filter": "off"})
      and not voicefilter.wanted({"voice_filter": "bogus"}) and voicefilter.wanted({"voice_filter": "warm"}) == "warm")

for name, (label, chain) in voicefilter.PRESETS.items():
    if name == "off":
        continue
    out = voicefilter.filtered(src, name, d, ffmpeg)
    a, rate = sf.read(out)
    same = voicefilter.filtered(src, name, d, ffmpeg)
    check(f"{label}: filtered copy made once, mono 44.1k", same == out and rate == 44100 and a.ndim == 1
          and out.name == f"{src.stem}@{name}.wav" and abs(len(a) / rate - 3.0) < 0.5, (rate, a.shape))
    when = out.stat().st_mtime
    os.utime(src)  # a re-voiced line: its copy is older, so it filters again
    again = voicefilter.filtered(src, name, d, ffmpeg)
    check(f"{label}: a newer line filters again", again.stat().st_mtime >= src.stat().st_mtime and again.stat().st_mtime > when)

raw, warm = d / "audio" / "line.wav", None
sf.write(raw, sf.read(src)[0], 44100, subtype="PCM_16")
items = [{"type": "scene", "audio": raw},                       # a generated line: filtered
         {"type": "scene", "audio": raw, "recorded": True},     # your recording: left alone
         {"type": "scene", "audio": None},                      # a silent scene
         {"type": "strip", "scenes": [{"audio": raw, "recorded": True}, {"audio": raw}]}]
n = voicefilter.apply(items, {"voice_filter": "warm"}, d)
check("generated lines get the copy, recordings and silence keep theirs",
      n == 2 and items[0]["audio"].name == "line@warm.wav" and items[1]["audio"] == raw
      and items[3]["scenes"][0]["audio"] == raw and items[3]["scenes"][1]["audio"].name == "line@warm.wav", items)
check("off leaves every path as it was", voicefilter.apply(items, {}, d) == 0)

store.update(pid, lambda q: q["panels"][0].update(audio_source="recording"))
p = store.load(pid)
g = [x for x in p["panels"] if x["chapter"] == "c0001"]
it = pipeline._scene_item(p, d, g)
check("a scene item knows when its line is your recording", it["recorded"] is True, it)
store.update(pid, lambda q: q["panels"][0].pop("audio_source", None))
p = store.load(pid)
g = [x for x in p["panels"] if x["chapter"] == "c0001"]
it = pipeline._scene_item(p, d, g)
check("a generated line is not flagged", it["recorded"] is False)

sig_a = video.piece_signature([it], {**p["settings"], "voice_filter": "off"}, [])
store.update(pid, lambda q: q["settings"].update(voice_filter="warm"))
p = store.load(pid)
items = [pipeline._scene_item(p, d, g)]
voicefilter.apply(items, p["settings"], d)
sig_b = video.piece_signature(items, p["settings"], [])
check("the piece's signature changes with the filter", sig_a != sig_b and items[0]["audio"].name.endswith("@warm.wav"))
done()
