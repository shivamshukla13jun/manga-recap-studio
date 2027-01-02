"""The video's opening hook (hook.py, pipeline._video_hook): the writer's scenes are cleaned for the
voice, asked for in the narration's language, kept on the project (and written again when the language
changes) and each voiced once by hash; a writer that fails leaves the video to render without them."""
import os
import sys
from pathlib import Path

import numpy as np
from helpers import APP, check, data_folder, done, make_project, scratch

data = data_folder()
os.environ["RECAP_DATA"] = str(data)
sys.path.insert(0, str(APP))

from recap import hook, pipeline, store  # noqa: E402

check("spoken strips stage directions and markup",
      hook.spoken("*dramatic* [beat] Dekhiye… yeh kahani — sirf shuruaat hai!") ==
      "dramatic Dekhiye, yeh kahani, sirf shuruaat hai!",
      hook.spoken("*dramatic* [beat] Dekhiye… yeh kahani — sirf shuruaat hai!"))

pid = make_project(data, "Test Series", chapters=2, panels=3,
                   settings={"narration_language": "Hindi"})
p, d = store.load(pid), store.project_dir(pid)

asks = []
def fake_ask(instructions, blocks):
    asks.append(instructions)
    return {"scenes": [{"text": "*Rabus* ki kahani — [beat] dekhte rahiye!"}, {"text": "Shuruaat abhi."}]}
text = hook.suggest(p, ask=fake_ask)
check("the writer's hook lines are cleaned for the voice",
      text == ["Rabus ki kahani, dekhte rahiye!", "Shuruaat abhi."], text)
check("the ask is in the narration's language",
      "Hindi" in asks[0] and "spoken" in asks[0], asks[0][-200:])
long = hook.suggest(p, ask=lambda i, b: {"scenes": [{"text": "Dekhte rahiye, " * 30}]})
check("a long hook line is kept whole, not cut at 100 characters",
      len(long) == 1 and len(long[0]) > 200 and long[0].count("Dekhte rahiye") == 30, long[0][:120])

try:
    hook.suggest(p, ask=lambda i, b: {"scenes": [{"text": "  "}]})
    check("empty scenes raise", False)
except RuntimeError:
    check("empty scenes raise", True)

check("problem accepts scenes, rejects the old shape",
      hook.problem({"scenes": [{"text": "a"}]}) is None
      and hook.problem({"scenes": []}) is not None
      and hook.problem({"hook": "a"}) is not None)

real_speak = hook.tts.speak
voiced = []
hook.tts.speak = lambda text, s: (voiced.append(text), np.zeros(2400, np.float32))[1]
folder = scratch("voice")
a, b = (hook.voice(folder, p["settings"], "Dekhte rahiye!"),
        hook.voice(folder, p["settings"], "Dekhte rahiye!"))
check("a scene's line is voiced once, kept by hash", a == b and len(voiced) == 1 and a.exists())

job = {"id": "j1", "project": pid, "steps": ["video"], "only": None, "chapters": None,
       "mode": "missing", "cancel": False, "options": {}, "message": "", "note": ""}
real_suggest = hook.suggest
hook.suggest = lambda q: ["Socho ek aisi duniya jahan sab ulta hai.", "Dekhte rahiye!"]
items = pipeline._video_hook(job, p, d, voice=True)
check("the hook's scenes open the video, one item each",
      bool(items) and len(items) == 2 and all(i["type"] == "scene" for i in items)
      and items[0]["narration"].startswith("Socho") and items[1]["narration"].startswith("Dekhte"),
      items)
check("each hook scene is voiced",
      bool(items) and all(i["audio"] and Path(i["audio"]).exists() for i in items))
rec = store.load(pid).get("hook") or {}
check("the hook's scenes are kept on the project",
      [s.get("text", "") for s in rec.get("scenes", [])] ==
      ["Socho ek aisi duniya jahan sab ulta hai.", "Dekhte rahiye!"], rec)
check("each scene's voice is recorded on it for the card",
      all(s.get("audio") and s.get("duration") is not None and s.get("audio_rev")
          for s in rec["scenes"]), rec["scenes"])
check("the hook scenes open cinematically", all(i["effect"] == "cinematic" for i in items))
q2 = store.load(pid); q2["settings"]["panel_effect"] = "impact"
items2 = pipeline._video_hook(job, q2, d, voice=True)
check("a set scene effect wins over the hook's cinematic", items2[0]["effect"] == "impact")

# panels picked on a scene's card (scenes[i].panels): your ids, in your order, instead of the pool share
q3 = store.load(pid)
mine = [x for x in q3["panels"] if x.get("enabled", True)]
q3["hook"]["scenes"][0]["panels"] = [mine[2]["id"], mine[0]["id"], "no-such-panel", mine[1]["id"]]
store.update(pid, lambda r: r.update(hook=q3["hook"]))
items3 = pipeline._video_hook(job, store.load(pid), d, voice=True)
check("a scene's picked panels play it, in order",
      items3[0]["image_src"] == [mine[2]["file"], mine[0]["file"], mine[1]["file"]], items3[0]["image_src"])
check("an unpicked scene draws its share of chapter 1's scenes",
      len(items3) == 2 and items3[1]["image_src"] and
      items3[1]["image_src"] != items3[0]["image_src"], items3[1]["image_src"])
q4 = store.load(pid); q4["panels"] = [dict(x, enabled=False) if x["id"] == mine[0]["id"] else x for x in q4["panels"]]
items4 = pipeline._video_hook(job, q4, d, voice=True)
check("a picked panel that's left out doesn't play",
      items4[0]["image_src"] == [mine[2]["file"], mine[1]["file"]], items4[0]["image_src"])

hook.suggest = lambda q: (_ for _ in ()).throw(RuntimeError("no writer"))
again = pipeline._video_hook(job, store.load(pid), d, voice=True)
check("written hook scenes are kept, not rewritten", bool(again) and again[0]["narration"].startswith("Socho"))

# an old single-text record (v:3, same language) migrates in place: its text, panels and voice move
# onto its first scene
q = store.load(pid)
q["hook"] = {"text": "Same-language old hook", "lang": "Hindi", "v": 3,
             "panels": [mine[0]["id"]], "audio": "old.wav", "duration": 2.0, "audio_rev": 1}
store.update(pid, lambda r: r.update(hook=q["hook"]))
migrated = pipeline._video_hook(job, store.load(pid), d, voice=True)
rec = store.load(pid)["hook"]
check("a same-language old record migrates into one scene",
      bool(migrated) and rec.get("v") == 4 and rec["scenes"][0]["text"] == "Same-language old hook"
      and rec["scenes"][0]["panels"] == [mine[0]["id"]] and rec["scenes"][0].get("audio"), rec)

# an old single-text record migrates: its panels and voice move onto its first scene
q = store.load(pid)
q["hook"] = {"text": "Old English hook", "lang": "English", "panels": [mine[0]["id"]],
             "audio": "old.wav", "duration": 2.0, "audio_rev": 1}
store.update(pid, lambda r: r.update(hook=q["hook"]))
wrote = []
hook.suggest = lambda r: (wrote.append(1), ["Naya Hindi hook."])[1]
relang = pipeline._video_hook(job, store.load(pid), d, voice=True)
rec = store.load(pid)["hook"]
check("a language change writes the hook again",
      len(wrote) == 1 and rec["scenes"][0]["text"] == "Naya Hindi hook.", rec)
check("a rewrite keeps the first scene's picked panels",
      rec["scenes"][0]["panels"] == [mine[0]["id"]], rec["scenes"])

q["settings"]["hook_intro"] = False
check("off, there are no hook items", pipeline._video_hook(job, q, d) is None)

pid2 = make_project(data, "Fresh Series")
silent = pipeline._video_hook(job, store.load(pid2), store.project_dir(pid2), voice=False)
check("a silent test render doesn't write the hook", silent is None)

# the hook's own step (One step ▾ / Write the hook again / the card's Rewrite): redo rewrites and voices
job2 = dict(job, step="hook", note="", mode="redo")
calls = []
hook.suggest = lambda q: (calls.append(1), ["Ek naya hook, lamba wala.", "Aur ek scene."])[1]
pipeline.run_hook(job2)
rec = store.load(pid).get("hook") or {}
check("the step writes the hook's scenes again over the kept ones",
      [s["text"] for s in rec.get("scenes", [])] == ["Ek naya hook, lamba wala.", "Aur ek scene."]
      and calls == [1], rec)
check("a rewrite keeps the first scene's picked panels",
      rec["scenes"][0].get("panels") == [mine[0]["id"]], rec["scenes"])
check("the step voices every scene and says so",
      all(s.get("audio") for s in rec["scenes"]) and "unvoiced" not in job2["note"]
      and "written" in job2["note"], (rec["scenes"], job2["note"]))
hook.suggest = lambda q: (_ for _ in ()).throw(RuntimeError("writer down"))
job3 = dict(job, step="hook", note="", mode="redo")
pipeline.run_hook(job3)
check("a failed rewrite is noted, not raised", "couldn't be written" in job3["note"], job3["note"])
check("a failed rewrite keeps the kept scenes",
      (store.load(pid).get("hook") or {}).get("scenes") == rec["scenes"])

# the card's "Make the voice again" (options.voice = the scene's index): re-voiced, never rewritten
store.update(pid, lambda r: r.update(
    hook={"scenes": [{"text": "Socho hook kept.", "panels": [mine[0]["id"]]},
                     {"text": "Second kept scene.", "panels": []}],
          "lang": "Hindi", "by": "you", "v": 4}))
saw = []
hook.suggest = lambda q: (saw.append(1), ["rewritten"])[1]
before = len(voiced)
job4 = dict(job, step="hook", note="", options={"voice": 1})
pipeline.run_hook(job4)
rec = store.load(pid).get("hook") or {}
check("a voice-only run voices just that scene",
      not saw and not rec["scenes"][0].get("audio") and bool(rec["scenes"][1].get("audio"))
      and len(voiced) == before + 1 and "scene 2 is voiced" in job4["note"],
      (rec["scenes"], job4["note"], len(voiced) - before))
job5 = dict(job, step="hook", note="", options={"voice": True})
pipeline.run_hook(job5)
check("voice: true voices every scene, again where there is one (force)",
      len(voiced) == before + 3 and "voiced" in job5["note"], (len(voiced), job5["note"]))

# "missing" mode: kept scenes are just voiced (never rewritten); voiced ones are left alone
store.update(pid, lambda r: r["hook"]["scenes"][0].pop("audio", None))
job6 = dict(job, step="hook", note="")
pipeline.run_hook(job6)
rec = store.load(pid).get("hook") or {}
check("missing mode voices the unvoiced scene without rewriting",
      rec["scenes"][0].get("audio") and not saw, rec["scenes"])
job7 = dict(job, step="hook", note="")
pipeline.run_hook(job7)
check("missing mode on voiced scenes does nothing", "already written and voiced" in job7["note"], job7["note"])

# editing a scene's text drops its kept voice — it no longer matches the words (server.set_hook)
from recap import server  # noqa: E402
p7 = server.set_hook(pid, index=0, text="Edited hook line.", panels=None)
check("editing a scene's line drops its kept voice",
      p7["hook"]["scenes"][0]["text"] == "Edited hook line."
      and "audio" not in p7["hook"]["scenes"][0] and p7["hook"]["scenes"][1].get("audio"), p7["hook"])
p8 = server.set_hook(pid, index=1, text=None, panels=[mine[1]["id"], mine[0]["id"]])
check("saving a scene's panels keeps its line, in the order they were clicked",
      p8["hook"]["scenes"][1]["panels"] == [mine[1]["id"], mine[0]["id"]]
      and p8["hook"]["scenes"][1]["text"] == "Second kept scene.", p8["hook"])

# the scenes themselves: add puts an empty one after index, move reorders, del removes (server.hook_scene)
p9 = server.hook_scene(pid, op="add", index=0)
check("add puts an empty scene after the index",
      len(p9["hook"]["scenes"]) == 3 and p9["hook"]["scenes"][1].get("text") == "", p9["hook"]["scenes"])
p10 = server.hook_scene(pid, op="move", index=2, to=0)
check("move puts a scene at its position",
      p10["hook"]["scenes"][0]["text"] == "Second kept scene.", p10["hook"]["scenes"])
p11 = server.hook_scene(pid, op="del", index=2)
check("del removes the scene, its line and panels with it",
      len(p11["hook"]["scenes"]) == 2 and p11["hook"]["scenes"][1]["text"] == "Edited hook line.",
      p11["hook"]["scenes"])

hook.suggest, hook.tts.speak = real_suggest, real_speak
done()
