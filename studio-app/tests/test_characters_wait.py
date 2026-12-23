"""Scan and Suggest names while the project's job is paused (2026-12-02: Claude Code's login ran out during Make the
recap's names, which it took for a failed agent, so it went on to the script and paused there for the login, with
Suggest names and Start scan greyed out). Make the recap waiting for the characters' review does them itself and
waits again; a job paused for anything else is stopped first when asked to (stop), and refused without; and
Claude Code's "Failed to authenticate ... claude auth login" counts as not logged in."""
import json

from helpers import App, check, data_folder, done, make_project, until

data = data_folder()
pid = make_project(data, "Waiting Room", chapters=2, panels=3)
d = data / "projects" / pid
p = json.loads((d / "project.json").read_text(encoding="utf-8"))
for x in p["panels"]:  # nothing written yet, so Finding characters has a script to wait in front of
    x.update(script_done=False, narration="")
p["settings"].update(find_characters=True, characters_review="check")
group = lambda gid, size: {"id": gid, "status": "open", "size": size, "pieces": size,  # noqa: E731
                           "chapters": ["Chapter 1"], "snapshots": [], "traits": []}
p["scan"] = {"id": "s1", "chapters": ["c0001"], "seen": 9, "groups": [group("g1", 5), group("g2", 4)]}
(d / "project.json").write_text(json.dumps(p), encoding="utf-8")
app = App(data)
from recap import claude_code, pipeline  # noqa: E402 (after App: the app's import path)

calls = []


def fake_names(job, proj):
    calls.append(("names", job["id"]))

    def apply(q):
        for g in q["scan"]["groups"]:
            if g["status"] == "open":
                g["suggestion"] = {"name": f"Name {g['id']}", "character": None, "extra": False, "by": "A test writer"}
    app.store.update(proj["id"], apply)
    return 2, 2, "A test writer"


def fake_scan(job, proj, chapters):
    calls.append(("scan", tuple(chapters)))
    record = {"id": "s2", "chapters": list(chapters), "seen": 6, "groups": [group("g1", 3), group("g2", 3)]}

    def apply(q):
        q["scan"] = record
    app.store.update(proj["id"], apply)
    return record


def failing_names(job, proj):
    calls.append(("names failed", job["id"]))
    raise RuntimeError("a test failure")


pipeline._suggest_names, pipeline._scan = fake_names, fake_scan
job = lambda: pipeline.latest_for(pid) or {}  # noqa: E731
waiting = lambda: job().get("status") == "paused" and job().get("waiting_for") == "characters"  # noqa: E731
run = lambda body: app.post(f"/api/projects/{pid}/run", json=body)  # noqa: E731

# ---- Make the recap's Finding characters, waiting for the review ----
first = run({"steps": ["characters"]}).json()
check("Finding characters waits for the review", until(waiting, 30), pipeline.public(job()))

r = run({"steps": ["names"]})
check("Suggest names while it waits: taken by the waiting job", r.status_code == 200 and r.json()["id"] == first["id"],
      r.text[:300])
check("which suggests the names and waits again", until(lambda: calls == [("names", first["id"])] and waiting(), 15),
      (calls, pipeline.public(job())))
groups = app.store.load(pid)["scan"]["groups"]
check("the suggestions are on the groups", all((g.get("suggestion") or {}).get("name") for g in groups), groups)
check("its pause says what was suggested", "A test writer suggested names for 2 of 2" in (job().get("message") or ""),
      job().get("message"))
check("no other job was made", job()["id"] == first["id"] and len(pipeline.jobs) == 1, list(pipeline.jobs))

r = run({"steps": ["scan", "names"], "chapters": ["c0002"]})
check("Scan again (then names) while it waits: taken too", r.status_code == 200 and r.json()["id"] == first["id"],
      r.text[:300])
check("it scans the chapters asked for, then names, and waits again",
      until(lambda: calls[1:] == [("scan", ("c0002",)), ("names", first["id"])] and waiting(), 15),
      (calls, pipeline.public(job())))
check("the new scan replaced the old", app.store.load(pid)["scan"]["id"] == "s2", app.store.load(pid)["scan"]["id"])

pipeline._suggest_names = failing_names
run({"steps": ["names"]})
check("names failing: it says so and goes on waiting",
      until(lambda: ("names failed", first["id"]) in calls and waiting(), 15)
      and "Suggesting names failed: a test failure" in (job().get("message") or ""), pipeline.public(job()))
r = run({"steps": ["script"]})
check("anything else is still refused while it waits", r.status_code == 409, r.status_code)

for g in ("g1", "g2"):
    app.post(f"/api/projects/{pid}/scan/groups/{g}/ignore")
check("each one ignored: it carries on", until(lambda: job().get("status") == "done", 30), pipeline.public(job()))
check("and isn't held for this scan again", app.store.load(pid)["scan"].get("held") is True, app.store.load(pid)["scan"])

# ---- a job paused for something else (Claude Code's login, say): stopped first, only when asked ----
pipeline._suggest_names = fake_names
pipeline.register_step("test_login", "Waiting for a login",
                       lambda j: pipeline.pause_for(j, "Paused: Claude Code isn't logged in (a test)."))
paused = run({"steps": ["test_login"]}).json()
check("a job paused for a login", until(lambda: job().get("id") == paused.get("id") and job()["status"] == "paused", 15),
      (paused, pipeline.public(job())))
check("Suggest names without stop: refused", run({"steps": ["names"]}).status_code == 409)
check("other steps with stop: refused", run({"steps": ["script"], "stop": True}).status_code == 409)
check("and the paused job still waits", job()["id"] == paused["id"] and job()["status"] == "paused", pipeline.public(job()))
r = run({"steps": ["names"], "stop": True})
check("Suggest names with stop: a job of its own", r.status_code == 200 and r.json()["id"] != paused["id"], r.text[:300])
check("the paused job was cancelled", pipeline.jobs[paused["id"]]["status"] == "cancelled",
      pipeline.public(pipeline.jobs[paused["id"]]))
check("and the names are suggested", until(lambda: job().get("status") == "done", 30) and calls[-1][0] == "names",
      (pipeline.public(job()), calls[-1:]))

# ---- Claude Code's words for a sign-in that ran out ----
said = ("Failed to authenticate: this login reached its time limit and cannot be renewed. Run `claude auth login` to "
        "sign in again, or use `claude setup-token` and set CLAUDE_CODE_OAUTH_TOKEN for unattended jobs")
check("an expired sign-in is a login to fix, not a failed agent",
      next((k for k, rx in claude_code.TROUBLE.items() if rx.search(said)), None) == "login")
check("the usage limit is still the usage limit",
      next((k for k, rx in claude_code.TROUBLE.items() if rx.search("You've hit your limit · resets 5pm")), None)
      == "limit")
done()
