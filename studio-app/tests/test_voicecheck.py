"""The voice check (pipeline.run_voicecheck, voicecheck.py): a line's long silence at the end is cut off, a line that
doesn't sound like its script is made again and checked again, a line from your own recording is left alone, lines
already checked aren't listened to again, and a changed line changes its chapter's video piece (so Render video draws
it again instead of reusing the old one). Without a recognizer for the narration (Hinglish in Latin letters here), the
check goes by the voice's pace; the speech recognizers themselves aren't needed."""
import os
import sys

import numpy as np
import soundfile as sf

from helpers import APP, check, data_folder, done, make_project

data = data_folder()
os.environ["RECAP_DATA"] = str(data)
sys.path.insert(0, str(APP))
pid = make_project(data, "Voice check", panels=10, settings={"narration_language": "Hinglish"})

from recap import pipeline, store, tts, video  # noqa: E402

d = store.project_dir(pid)
RATE = 24000


def tone(seconds, silence=0.0, rate=RATE):
    t = np.arange(int(rate * seconds)) / rate
    return np.concatenate([0.2 * np.sin(2 * np.pi * 400 * t), np.zeros(int(rate * silence))]).astype(np.float32)


ids = [x["id"] for x in store.load(pid)["panels"]]
sf.write(d / "audio" / f"{ids[1]}.wav", tone(1.0, silence=2.0), RATE)  # runs on silent: cut
sf.write(d / "audio" / f"{ids[2]}.wav", tone(10.0), RATE)               # ten times too long: made again
sf.write(d / "audio" / f"{ids[3]}.wav", tone(10.0), RATE)               # the same, but your own recording


def setup(p):
    for x in p["panels"]:
        x["duration"] = sf.info(d / "audio" / x["audio"]).duration
        x["audio_rev"] = 1
    p["panels"][3]["audio_source"] = "recording"


store.update(pid, setup)
made = []
tts.speak = lambda text, s: made.append(text) or tone(1.0, rate=tts.SAMPLE_RATE)


def job(mode="missing", only=None):
    return {"id": "j", "project": pid, "cancel": False, "steps": ["voicecheck"], "step": "voicecheck", "only": only,
            "mode": mode, "chapters": None, "pause": False, "status": "running", "options": {}, "message": ""}


def signature():
    p = store.load(pid)
    items, _ = pipeline.video_items(p, d, p["chapters"][0])
    return video.piece_signature(items, p["settings"], video.chapter_encoder(p["settings"]))


before = signature()
j = job()
pipeline.run_voicecheck(j)
p = store.load(pid)
by = {x["id"]: x for x in p["panels"]}
check("the step is part of Make the recap, after Voice", pipeline.STEPS.index("voicecheck") == pipeline.STEPS.index("audio") + 1)
check("every generated line is checked", all(pipeline.voice_checked(by[i]) for i in ids if i != ids[3]), j.get("note"))
check("the silence after a line is cut off", 1.0 < sf.info(d / "audio" / f"{ids[1]}.wav").duration < 1.6,
      sf.info(d / "audio" / f"{ids[1]}.wav").duration)
check("its new length is saved", abs(by[ids[1]]["duration"] - sf.info(d / "audio" / f"{ids[1]}.wav").duration) < 0.01)
check("a cut line passes", by[ids[1]]["voice_check"]["ok"] and by[ids[1]]["voice_check"]["takes"] == 1)
check("a line that doesn't match is made again, once", made == [by[ids[2]]["narration"]], made)
check("the new take is kept and passes", by[ids[2]]["voice_check"]["ok"] and by[ids[2]]["voice_check"]["takes"] == 2
      and sf.info(d / "audio" / f"{ids[2]}.wav").duration < 1.5, by[ids[2]]["voice_check"])
check("your own recording is left alone", "voice_check" not in by[ids[3]]
      and sf.info(d / "audio" / f"{ids[3]}.wav").duration > 9)
check("a good line keeps its file", by[ids[0]]["audio_rev"] == 1 and by[ids[0]]["voice_check"]["ok"])
check("the chapter's video piece changes, so it's rendered again", signature() != before)
check("the job says what it did", "2 trimmed" not in j["note"] and "1 trimmed" in j["note"] and "1 made again" in j["note"],
      j["note"])

j = job()
pipeline.run_voicecheck(j)
check("lines already checked aren't listened to again", j.get("idle") and len(made) == 1, j.get("message"))

sf.write(d / "audio" / f"{ids[4]}.wav", tone(10.0), RATE)  # a line voiced again after its check
store.update(pid, lambda p: next(x for x in p["panels"] if x["id"] == ids[4]).update(audio_rev=5))
j = job()
pipeline.run_voicecheck(j)
check("a line voiced again is checked again (and fixed)", len(made) == 2
      and store.load(pid)["panels"][4]["voice_check"]["takes"] == 2, j.get("note"))

tts.speak = lambda text, s: made.append(text) or tone(10.0, rate=tts.SAMPLE_RATE)  # every take is bad
sf.write(d / "audio" / f"{ids[5]}.wav", tone(10.0), RATE)
store.update(pid, lambda p: next(x for x in p["panels"] if x["id"] == ids[5]).update(audio_rev=7))
j = job()
pipeline.run_voicecheck(j)
x = store.load(pid)["panels"][5]
check("a line no take fixes gets 2 more tries, then is flagged", len(made) == 4 and not x["voice_check"]["ok"]
      and x["voice_check"]["takes"] == 3 and x["voice_check"]["why"], x["voice_check"])
check("the job says a line needs a listen", "1 still need a listen" in j["note"], j["note"])

j = job(mode="redo")
pipeline.run_voicecheck(j)
check("Redo listens to every line again", "9 lines checked" in j["note"], j["note"])

# chapter 0's lines ride with chapter 1: a check covering it listens to the hook scenes' voices too —
# they keep their audio (and their verdict) on the hook record, not a panel (pipeline.run_voicecheck)
from recap import hook  # noqa: E402
sf.write(d / "audio" / "hook-scene-0.wav", tone(1.0, silence=3.0), RATE)  # runs on silent: cut
store.update(pid, lambda p: p.update(hook={
    "scenes": [{"text": "What if the weakest hunter became the strongest?", "panels": [],
                "audio": "hook-scene-0.wav", "duration": 4.0, "audio_rev": 9},
               {"text": "A second hook scene, still unvoiced.", "panels": []}],
    "lang": "Hinglish", "by": "you", "v": 4}))
j = job()
pipeline.run_voicecheck(j)
hsc = store.load(pid)["hook"]["scenes"]
check("a hook scene's line is checked with chapter 1",
      pipeline.voice_checked(hsc[0]) and hsc[0]["voice_check"]["ok"], hsc[0].get("voice_check"))
check("its trailing silence is cut and the new length saved on the scene",
      hsc[0]["duration"] < 1.6 and sf.info(d / "audio" / "hook-scene-0.wav").duration < 1.6, hsc[0]["duration"])
check("an unvoiced hook scene isn't a target", "voice_check" not in hsc[1])
check("the count covers the hook's line too", "1 line checked" in j["note"], j["note"])

sf.write(d / "audio" / "hook-scene-2.wav", tone(1.0), RATE)
store.update(pid, lambda p: p["hook"]["scenes"].append(
    {"text": "A third hook scene.", "panels": [], "audio": "hook-scene-2.wav", "duration": 1.0, "audio_rev": 3}))
j = job(only=[ids[0]])
pipeline.run_voicecheck(j)
check("picking one line listens to it again, and leaves the hook's out",
      "1 line checked" in j["note"] and "voice_check" not in store.load(pid)["hook"]["scenes"][2],
      j.get("note"))

j = job()  # nothing picked: the unchecked hook scene is listened to
pipeline.run_voicecheck(j)
check("a fresh hook scene is checked on the next run",
      pipeline.voice_checked(store.load(pid)["hook"]["scenes"][2]))

store.update(pid, lambda p: p["settings"].update(hook_intro=False))
sf.write(d / "audio" / "hook-scene-3.wav", tone(1.0), RATE)
store.update(pid, lambda p: p["hook"]["scenes"].append(
    {"text": "A fourth hook scene.", "panels": [], "audio": "hook-scene-3.wav", "duration": 1.0, "audio_rev": 5}))
j = job()
pipeline.run_voicecheck(j)
check("the hook off in Video settings leaves its lines out",
      j.get("idle") and "voice_check" not in store.load(pid)["hook"]["scenes"][3], j.get("note"))
done()
