"""QoreBit's newer parts: plan usage, saving to GitHub, hiring, and moving MixTeam's data."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from desktop import github, paths, usage
from mixteam import config as cfg


def test_claude_usage_is_read_from_the_get_usage_answer():
    data = {"subscription_type": "max_20x", "rate_limits": {
        "five_hour": {"utilization": 42, "utilization_precise": 41.6, "resets_at": "2026-12-15T18:00:00Z"},
        "seven_day": {"utilization": 9, "resets_at": "2026-12-20T00:00:00+00:00"},
        "seven_day_oauth_apps": None}}
    u = usage.parse_claude(data)
    assert u["ok"] and u["plan"] == "Max 20X"
    assert [(w["label"], w["used"]) for w in u["windows"]] == [("Next few hours", 41.6), ("This week", 9.0)]
    assert u["windows"][0]["resets"] == pytest.approx(1797357600.0)
    assert usage.parse_claude({"rate_limits": None}) == {"ok": False, "why": "no_plan", "plan": ""}


def test_chatgpt_usage_is_read_from_codex_rate_limits():
    result = {"rateLimits": {"planType": "pro", "primary": {"usedPercent": 73, "windowDurationMins": 300, "resetsAt": 1797357600},
                             "secondary": {"usedPercent": 20, "windowDurationMins": 10080, "resetsAt": None}}}
    u = usage.parse_codex(result)
    assert u["ok"] and u["plan"] == "Pro"
    assert [(w["label"], w["used"], w["resets"]) for w in u["windows"]] == [
        ("Next few hours", 73.0, 1797357600.0), ("This week", 20.0, None)]
    assert not usage.parse_codex({"rateLimits": {}})["ok"]


def test_github_addresses():
    assert github.web_url("https://github.com/me/my-app.git\n") == "https://github.com/me/my-app"
    assert github.web_url("git@github.com:me/my-app.git") == "https://github.com/me/my-app"
    assert github.web_url("https://gitlab.com/me/x.git") == ""
    assert github.repo_name(Path("C:/code/My Cool Project!")) == "My-Cool-Project"


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_saving_a_connected_project(tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
    project = tmp_path / "proj"
    project.mkdir()
    (project / "app.py").write_text("print('hi')\n")
    (project / ".env").write_text("SECRET=1\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(project)], check=True)
    for k, v in (("user.name", "Test"), ("user.email", "t@example.com"), ("remote.origin.url", str(remote))):
        subprocess.run(["git", "-C", str(project), "config", k, v], check=True)
    subprocess.run(["git", "-C", str(project), "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"], check=True)

    gh = github.GitHub()
    gh._first_commit(project)                       # adds a .gitignore that keeps .env out
    assert ".env" in (project / ".gitignore").read_text()
    out = gh._save(project, "First save")
    assert out["message"] in ("Saved to GitHub.", "Everything was already saved.")
    files = subprocess.run(["git", "--git-dir", str(remote), "ls-tree", "-r", "--name-only", "main"],
                           capture_output=True, text=True, check=True).stdout.split()
    assert "app.py" in files and ".env" not in files

    (project / "app.py").write_text("print('bye')\n")
    st = gh.project_status(project)
    assert st["is_repo"] and st["changes"] == 1
    assert gh.save_now_blocking(str(project), "QoreBit: change greeting") == "Saved to GitHub."
    log = subprocess.run(["git", "--git-dir", str(remote), "log", "-1", "--format=%s", "main"],
                         capture_output=True, text=True, check=True).stdout.strip()
    assert log == "QoreBit: change greeting"
    assert gh.save_now_blocking(str(project), "nothing new") == ""   # nothing to save: stays quiet


def test_new_hires_get_a_position_and_nobody_is_replaced(tmp_path):
    assert cfg.position_for("Independent reviewer: catches what the others miss") == "Reviewer"
    assert cfg.position_for("Writes features") == "Engineer"
    assert cfg.default_look("X") == cfg.default_look("X")

    home = tmp_path / "home"
    home.mkdir()
    (home / "team.toml").write_text('[[agents]]\nname = "Old"\nabout = "edits"\ncli = ["python3"]\nstdin = true\n')
    from desktop.server import App
    a = App(home)
    a.check_hires(a.team())                         # first start: everyone here is already on the team
    assert a.settings["hired"] == ["Old"] and not [e for e in a.feed.items if e["type"] == "hired"]

    (home / "team.toml").write_text('[[agents]]\nname = "Old"\nabout = "edits"\ncli = ["python3"]\nstdin = true\n'
                                    '[[agents]]\nname = "New"\nabout = "Reviews code"\ncli = ["python3"]\nstdin = true\n')
    team = a.team()
    assert sorted(e["name"] for e in team["employees"]) == ["New", "Old"]
    a.check_hires(team)
    hired = [e for e in a.feed.items if e["type"] == "hired"]
    assert [(e["name"], e["title"]) for e in hired] == [("New", "Reviewer")]
    a.check_hires(a.team())                         # announced once
    assert len([e for e in a.feed.items if e["type"] == "hired"]) == 1
    assert sorted(a.settings["hired"]) == ["New", "Old"]


def test_mixteam_data_moves_to_qorebit(tmp_path):
    old, new = tmp_path / "MixTeam", tmp_path / "QoreBit"
    (old / "runs").mkdir(parents=True)
    (old / "window").mkdir()
    (old / "settings.json").write_text(json.dumps({"project": "C:/x"}))
    paths.migrate(old, new)
    assert json.loads((new / "settings.json").read_text())["project"] == "C:/x"
    assert (new / "runs").is_dir() and not (new / "window").exists()
    (new / "settings.json").write_text("{}")
    paths.migrate(old, new)                         # only once
    assert (new / "settings.json").read_text() == "{}"


def test_every_ai_has_an_install_and_sign_in():
    from desktop import apps
    for name in apps.APPS:
        assert apps.install_steps(name) if os.name == "nt" or shutil.which("npm") or name in ("claude", "muse") else True
        assert apps.APPS[name]["title"] and apps.APPS[name]["who"]


FAKE_LOGIN = r'''
import sys, time
print("! First copy your one-time code: AB12-CD34", flush=True)
print("Open this URL to continue in your web browser: https://example.com/login/device", flush=True)
sys.stdout.write("Authenticate Git with your credentials? (Y/n) "); sys.stdout.flush()
a = sys.stdin.readline().strip()
sys.stdout.write("Press Enter to finish... "); sys.stdout.flush()
b = sys.stdin.readline()
print("answers:", repr(a), repr(b))
sys.exit(0 if a == "y" and b == "\n" else 3)
'''


def test_sign_in_runs_hidden_answers_questions_and_shows_the_code(tmp_path, monkeypatch):
    import sys
    import time as _time
    from desktop import apps
    opened = []
    monkeypatch.setattr(apps.webbrowser, "open", lambda url: opened.append(url))
    script = tmp_path / "fake_login.py"
    script.write_text(FAKE_LOGIN)
    s = apps.SignIns(tmp_path)
    monkeypatch.setattr(apps, "OPENS_URL_ITSELF", {"muse"})
    s.start("muse", [sys.executable, str(script)], "Muse")
    for _ in range(100):
        if s.snapshot()["muse"]["state"] != "running":
            break
        _time.sleep(0.1)
    job = s.snapshot()["muse"]
    assert job["state"] == "done", job["log"]
    assert job["code"] == "AB12-CD34" and job["url"] == "https://example.com/login/device"
    assert opened == ["https://example.com/login/device"]
    assert "muse" in apps.SignIns(tmp_path).done           # remembered across restarts
    assert apps.status.__defaults__ is not None


def test_firing_takes_people_off_the_team_and_rehiring_brings_them_back(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "team.toml").write_text('[[agents]]\nname = "Muse"\nabout = "ideas"\ncli = ["python3"]\nstdin = true\n'
                                    '[[agents]]\nname = "Coder"\nabout = "codes"\ncli = ["python3"]\nstdin = true\n')
    from desktop.server import App
    a = App(home)
    team = a.fire({"app": "python3", "fire": True})["team"]
    assert team["employees"] == [] and team["fired"] == ["Coder", "Muse"]
    team = a.fire({"name": "Coder", "fire": False})["team"]
    assert [e["name"] for e in team["employees"]] == ["Coder"] and team["fired"] == ["Muse"]
    a.settings["project"] = str(tmp_path)
    cmd = a.manager.command("claude", tmp_path)
    mcp = json.loads(Path(cmd[cmd.index("--mcp-config") + 1]).read_text())["mcpServers"]["team"]["args"]
    assert mcp[mcp.index("--bench") + 1] == "Muse"             # the manager never sees fired people
    with pytest.raises(ValueError):
        a.fire({"name": "Nobody"})


def test_update_installs_and_reports(tmp_path):
    from desktop import updater
    cmd = updater.installer_command(Path(r"C:\Temp\QoreBit-Setup-9.9.9.exe"), tmp_path / "update.log")
    assert "/VERYSILENT" in cmd and "/FORCECLOSEAPPLICATIONS" in cmd and cmd[-1].startswith("/LOG=")
    log = tmp_path / "update.log"
    log.write_text("line\nError: file in use\n")
    updater.note_pending(tmp_path, "0.1.7", "0.1.8", log)
    assert updater.pending_result(tmp_path, "0.1.7") == {"failed": "0.1.8", "log": "line\nError: file in use"}
    assert updater.pending_result(tmp_path, "0.1.7") == {}            # said once
    updater.note_pending(tmp_path, "0.1.7", "0.1.8", log)
    assert updater.pending_result(tmp_path, "0.1.8") == {"updated": "0.1.8"}


def test_start_with_windows_command():
    from desktop import autostart
    assert autostart.command().endswith('QoreBit.pyw" --startup')
    if not autostart.supported():
        assert autostart.apply(True) is False


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_undo_puts_the_folder_back(tmp_path):
    from desktop.checkpoints import Checkpoints
    project = tmp_path / "proj"
    project.mkdir()
    (project / "keep.txt").write_text("v1")
    (project / "gone.txt").write_text("I'll be deleted")
    (project / "node_modules").mkdir()
    (project / "node_modules" / "big.js").write_text("x")
    cp = Checkpoints(tmp_path / "home")
    before = cp.snapshot(str(project), "Before")
    (project / "keep.txt").write_text("v2\nmore")
    (project / "gone.txt").unlink()
    (project / "new.py").write_text("print(1)\n")
    after = cp.snapshot(str(project), "After")
    changes = {c["path"]: c["status"] for c in cp.changes(str(project), before, after)}
    assert changes == {"keep.txt": "changed", "gone.txt": "removed", "new.py": "added"}
    cp.restore(str(project), before, after)
    assert (project / "keep.txt").read_text() == "v1" and (project / "gone.txt").exists()
    assert not (project / "new.py").exists() and (project / "node_modules" / "big.js").exists()
    assert not (project / ".git").exists()          # the project's own folder isn't touched
    empty = tmp_path / "empty"
    empty.mkdir()
    before = cp.snapshot(str(empty), "Before")      # undo in a folder that started empty
    (empty / "a.txt").write_text("hi")
    after = cp.snapshot(str(empty), "After")
    cp.restore(str(empty), before, after)
    assert list(empty.iterdir()) == []


def test_stats_levels_milestones_and_report(tmp_path):
    from desktop.history import History, level_of
    assert [level_of(n) for n in (0, 3, 8, 15)] == [1, 2, 3, 4]
    h = History(tmp_path)
    for i in range(4):
        h.add("job", agent="Sonnet", ok=True, seconds=30, cost=3)
    h.add("job", agent="Opus", ok=False, seconds=300, cost=9)
    h.add("task", ok=True, project=str(tmp_path / "a"), text="Make a script")
    st = h.stats()
    assert st["Sonnet"]["jobs"] == 4 and st["Sonnet"]["rate"] == 100 and st["Sonnet"]["level"] == 2
    assert st["Sonnet"]["cost"] == 12 and "Most valuable this week" in st["Sonnet"]["badges"]
    assert st["Opus"]["rate"] == 0
    assert {m["key"] for m in h.new_milestones()} == {"first_task"}
    assert h.new_milestones() == []                 # announced once
    report = h.daily_report()
    assert report and report["tasks"] == 1 and report["by_person"] == {"Sonnet": 4}
    assert h.daily_report() is None                 # once a day


def test_templates_actions_and_attachments(tmp_path):
    import base64
    from desktop import starters
    for key, t in starters.TEMPLATES.items():
        assert t["title"] and ("{name}" in t["prompt"] or key == "blank")
    a = starters.new_folder(tmp_path, "My: Site!")
    (a / "x").write_text("1")
    b = starters.new_folder(tmp_path, "My: Site!")
    assert a.name == "My Site" and b.name == "My Site 2"
    (tmp_path / "p" / ".git" / "info").mkdir(parents=True)
    png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode()
    rel = starters.save_attachment(str(tmp_path / "p"), png)
    assert (tmp_path / "p" / rel).read_bytes().startswith(b"\x89PNG") and rel.startswith(".qorebit/attachments/")
    assert ".qorebit/" in (tmp_path / "p" / ".git" / "info" / "exclude").read_text()
    with pytest.raises(ValueError):
        starters.save_attachment(str(tmp_path / "p"), "data:text/html;base64,PGI+")
    assert "{repo}" in starters.ACTIONS["explore"]


def test_explore_understands_github_links(monkeypatch):
    from desktop import github
    calls = []
    g = github.GitHub()
    monkeypatch.setattr(g, "_start", lambda what, fn, repo: calls.append(repo))
    monkeypatch.setattr(github.shutil, "which", lambda x: "/usr/bin/git")
    for link in ("https://github.com/anthropics/claude-code", "https://github.com/a/b.git", "a/b",
                 "https://github.com/a/b/tree/main/src", "github.com/a/b?tab=readme#top"):
        g.explore(link)
    assert calls == ["anthropics/claude-code", "a/b", "a/b", "a/b", "a/b"]
    with pytest.raises(ValueError):
        g.explore("hello there")


def test_preview_finds_and_serves_the_page(tmp_path):
    from desktop.preview import Preview, find_page, find_runner
    site = tmp_path / "site"
    (site / "public").mkdir(parents=True)
    (site / "public" / "index.html").write_text("<h1>Hi</h1>")
    (site / ".git").mkdir()
    (site / ".git" / "config").write_text("secret")
    (tmp_path / "outside.txt").write_text("no")
    assert find_page(site) == "public/index.html" and find_runner(site) is None
    pv = Preview()
    info = pv.info(str(site))
    assert info["kind"] == "static" and info["url"] == f"/preview/{pv.key}/public/index.html"
    body, ctype = pv.file(str(site), pv.key, "public/index.html")
    assert body == b"<h1>Hi</h1>" and ctype.startswith("text/html")
    assert pv.file(str(site), "wrong", "public/index.html") is None
    assert pv.file(str(site), pv.key, "../outside.txt") is None
    assert pv.file(str(site), pv.key, ".git/config") is None
    app = tmp_path / "app"
    app.mkdir()
    (app / "index.html").write_text("<script src=/src/main.js></script>")
    (app / "package.json").write_text('{"scripts": {"dev": "vite"}}')
    if shutil.which("npm"):
        assert find_runner(app)[1] == "npm run dev" and pv.info(str(app))["kind"] == "server"


def test_custom_employees_survive_updates(tmp_path, monkeypatch):
    import tomllib
    from desktop import employees, paths
    bundled = tmp_path / "bundled.toml"
    bundled.write_text('[[agents]]\nname = "Sonnet"\ncost = 3\nplan = "Claude plan"\nabout = "x"\n'
                       'cli = ["claude", "-p"]\nstdin = true\n')
    monkeypatch.setattr(paths, "ROOT", tmp_path)
    (tmp_path / "team.toml").write_text(bundled.read_text())
    home = tmp_path / "home"
    home.mkdir()
    name = employees.create(home, {"brain": "Sonnet", "nickname": "Leo", "title": "Security expert",
                                   "about": "Finds security holes. A bit paranoid.", "personality": 'Says "hmm" a lot',
                                   "look": {"skin": "#f2c6a0", "hair": "spiky", "extras": ["goggles"]}})
    agents = {a["name"]: a for a in tomllib.loads(paths.team_file(home).read_text())["agents"]}
    assert name == "Leo" and agents["Leo"]["cli"] == ["claude", "-p"] and agents["Leo"]["look"]["hair"] == "spiky"
    assert employees.create(home, {"brain": "Sonnet", "nickname": "Leo", "about": "y"}) == "Leo 2"
    # the app's own team file changes in an update: Leo stays
    (tmp_path / "team.toml").write_text(bundled.read_text().replace("cost = 3", "cost = 4"))
    agents = {a["name"]: a for a in tomllib.loads(paths.team_file(home).read_text())["agents"]}
    assert agents["Sonnet"]["cost"] == 4 and "Leo" in agents
    employees.remove(home, "Leo")
    names = [a["name"] for a in tomllib.loads(paths.team_file(home).read_text())["agents"]]
    assert names == ["Sonnet", "Leo 2"]
    with pytest.raises(ValueError):
        employees.remove(home, "Sonnet")


def test_schedules_come_due(tmp_path):
    from datetime import datetime
    from desktop.schedules import Schedules, next_after
    job = {"often": "weekdays", "time": "02:30"}
    fri = datetime(2026, 12, 18, 10, 0)               # a Friday
    assert next_after(job, fri) == datetime(2026, 12, 21, 2, 30)   # Monday
    assert next_after({"often": "hourly", "time": "00:15"}, fri) == datetime(2026, 12, 18, 10, 15)
    assert next_after({"often": "weekly", "time": "09:00", "day": 2}, fri) == datetime(2026, 12, 23, 9, 0)
    s = Schedules(tmp_path)
    j = s.add({"preset": "bugs", "often": "daily", "time": "03:00"}, str(tmp_path))
    j_at = next_after(j, datetime.fromtimestamp(j["created"])).timestamp()
    assert s.due(j_at - 60) is None
    assert s.due(j_at + 60)["id"] == j["id"]
    assert s.due(j_at + 120) is None                   # once
    s.remove(j["id"])
    assert s.list() == []
    with pytest.raises(ValueError):
        s.add({"text": "x", "often": "sometimes"}, str(tmp_path))


def test_scheduled_job_runs_and_plans_balance(tmp_path, monkeypatch):
    from desktop.server import App
    from desktop import notify
    from desktop.schedules import next_after
    from datetime import datetime
    app = App(tmp_path / "home")
    project = tmp_path / "proj"
    project.mkdir()
    app.settings["project"] = str(project)
    sent = []
    monkeypatch.setattr(app.manager, "send", lambda text: sent.append(text))
    out = app.post("/api/schedules", {"action": "add", "preset": "bugs", "often": "daily", "time": "04:00"})
    job = out["schedules"][0]
    at = next_after(job, datetime.fromtimestamp(job["created"])).timestamp()
    assert app.run_due_job(at - 5) is None and not sent
    assert app.run_due_job(at + 5)["id"] == job["id"]
    assert "Check this project for bugs" in sent[0] and app.history.totals()
    # notifications go to the private channel only when turned on
    pinged = []
    monkeypatch.setattr(notify, "send", lambda *a, **k: pinged.append(a))
    app.notify_done("make a site", True, 3)
    assert not pinged
    app.post("/api/settings", {"notify_phone": True})
    assert app.settings["notify_topic"].startswith("qorebit-")
    app.notify_done("make a site", True, 3)
    assert pinged and pinged[0][2].startswith("make a site (3 files")
    # plan balancing
    usage = {"claude": {"ok": True, "windows": [{"used": 90}]}, "codex": {"ok": True, "windows": [{"used": 20}]}}
    monkeypatch.setattr(app.usage, "snapshot", lambda: usage)
    assert "prefer GPT" in app.plan_balance() and app.plan_bench() == ["Fable"]   # Fable rests near the limit
    usage["claude"]["windows"][0]["used"] = 50
    assert app.plan_bench() == []
    usage["codex"]["windows"][0]["used"] = 100
    resting = app.plan_bench()
    assert "Fable" not in resting
    assert resting and all(n in app.manager.mcp_args(project) for n in resting)
    assert all(e.get("plan_break") for e in app.team()["employees"] if e["name"] in resting)


def test_github_accounts_work_and_personal():
    from desktop.github import accounts_in
    two = """github.com
  ✓ Logged in to github.com account isaac-work (keyring)
  - Active account: true
  - Git operations protocol: https

  ✓ Logged in to github.com account isaac-home (keyring)
  - Active account: false
"""
    assert accounts_in(two) == [{"user": "isaac-work", "active": True}, {"user": "isaac-home", "active": False}]
    assert accounts_in("  ✓ Logged in to github.com as olduser (oauth_token)\n") == [{"user": "olduser", "active": True}]
    assert accounts_in("You are not logged into any GitHub hosts.") == []


def test_publish_sends_only_the_website(tmp_path):
    from desktop.publish import web_files, site_folder
    p = tmp_path / "site"
    (p / "img").mkdir(parents=True)
    (p / "index.html").write_text("<h1>hi</h1>")
    (p / "style.css").write_text("h1{}")
    (p / "img" / "logo.png").write_bytes(b"png")
    (p / ".env").write_text("TOKEN=x")
    (p / "server.js").write_text("listen()")
    (p / "notes.py").write_text("x")
    (p / "node_modules" / "x").mkdir(parents=True)
    (p / "node_modules" / "x" / "a.js").write_text("")
    assert site_folder(p) == p
    names = sorted(str(f.relative_to(p)).replace("\\", "/") for f in web_files(p))
    assert names == ["img/logo.png", "index.html", "style.css"]
    (p / "app.js").write_text('const key = "sk-' + "a" * 30 + '"')
    with pytest.raises(ValueError, match="secret"):
        web_files(p)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="no website"):
        site_folder(empty)


def test_share_page_and_inbox(tmp_path):
    from desktop import share
    from desktop.inbox import Inbox
    import json, os, time
    team = {"employees": [{"name": "Haiku Scout", "nickname": "Pip", "title": "Scout", "look": {}}],
            "manager": {"nickname": "Atlas", "title": "Manager"}}
    recs = [{"kind": "job", "agent": "Haiku Scout", "ok": True, "project": "/p/Shop", "t": time.time()},
            {"kind": "task", "ok": True, "project": "/p/Shop", "text": "secret plan <b>", "t": time.time()}]
    page = share.build("/p/Shop", team, recs, "https://me.github.io/Shop-site/")
    assert "Shop" in page and "Pip" in page and "secret plan" not in page and "me.github.io" in page
    assert "secret plan &lt;b&gt;" in share.build("/p/Shop", team, recs, include_requests=True)
    box = Inbox(tmp_path)
    assert box.next() is None
    (box.inbox / "a.json").write_text(json.dumps({"text": "add a dark mode", "from": "Noctera", "project": "/x"}))
    (box.inbox / "b.txt").write_text("fix the footer")
    old = time.time() - 10
    os.utime(box.inbox / "a.json", (old, old))
    os.utime(box.inbox / "b.txt", (old + 1, old + 1))
    t = box.next()
    assert t["text"] == "add a dark mode" and t["from"] == "Noctera" and t["project"] == "/x"
    box.finish(t, True, "Done: dark mode added.", 3)
    out = json.loads((box.outbox / "a.json").read_text())
    assert out["ok"] and out["answer"].startswith("Done") and out["files_changed"] == 3
    assert box.next()["text"] == "fix the footer" and box.next() is None


def test_inbox_task_runs_and_answers(tmp_path, monkeypatch):
    from desktop.server import App
    import json, os, time
    app = App(tmp_path / "home")
    project = tmp_path / "proj"
    project.mkdir()
    app.settings["project"] = str(project)
    sent = []
    monkeypatch.setattr(app.manager, "send", lambda text: sent.append(text))
    f = app.inbox.inbox / "job1.txt"
    f.write_text("make the logo bigger")
    os.utime(f, (time.time() - 5, time.time() - 5))
    assert app.run_inbox()["text"] == "make the logo bigger" and "make the logo bigger" in sent[0]
    app.feed.add("manager", text="Made the logo 20% bigger.")
    app._after_turn("make the logo bigger", True)
    out = json.loads((app.inbox.outbox / "job1.json").read_text())
    assert out["answer"] == "Made the logo 20% bigger." and out["ok"]
    r = app.post("/api/share", {})
    assert r["url"].endswith(app.share_key) and "proj" in app.share_html


def test_gpt_employees_use_codex_default_model(tmp_path, monkeypatch):
    import tomllib
    from desktop import paths
    from desktop.manager import Manager, Feed
    bundled = tomllib.loads((paths.ROOT / "team.toml").read_text(encoding="utf-8"))
    gpt = [a for a in bundled["agents"] if a.get("cli", [""])[0] == "codex"]
    assert gpt and all("-m" not in a["cli"] for a in gpt)
    # an older, edited copy and an employee made on a GPT brain get fixed too
    home = tmp_path / "home"
    home.mkdir()
    old = '[[agents]]\nname = "GPT Medium"\ncost = 3\nabout = "x"\ncli = ["codex", "exec", "-m", "gpt-6-astra", "-c", "x", "-"]\n'
    (home / "team.toml").write_text(old)
    (home / "team.toml.base").write_text("edited")
    (home / "custom_agents.toml").write_text(old.replace("GPT Medium", "Leo").replace("[[agents]]", "[[agents]]\ncustom = true"))
    f = paths.team_file(home)
    assert "gpt-6-astra" not in f.read_text() and "gpt-6-astra" not in (home / "custom_agents.toml").read_text()
    m = Manager(Feed(), {}, f, tmp_path / "runs")
    assert m.backup_model() == ""


def test_fable_is_a_reserve_specialist(tmp_path):
    import tomllib
    from desktop import paths
    from mixteam import config as cfg
    agents = {a["name"]: a for a in tomllib.loads((paths.ROOT / "team.toml").read_text(encoding="utf-8"))["agents"]}
    fable = agents["Fable"]
    assert "claude-fable-5-2" in fable["cli"] and fable["cost"] > max(a["cost"] for n, a in agents.items() if n != "Fable")
    assert "reserve" in fable["about"]
    assert cfg.personas()["Fable"]["nickname"] == "Orion"
    from desktop.server import App
    app = App(tmp_path / "home")
    assert app.settings["model"] == "claude-opus-5-5"          # Atlas stays on Opus by default
    app.post("/api/settings", {"model": "claude-fable-5-2"})
    assert app.settings["model"] == "claude-fable-5-2"
    app.post("/api/settings", {"model": "gpt-who-knows"})
    assert app.settings["model"] == "claude-fable-5-2"
    assert "Fable (Orion)" in app.manager.extra_rules()


def test_chat_history_keeps_every_chat(tmp_path, monkeypatch):
    from desktop.server import App
    from desktop.chats import Chats
    import json
    home = tmp_path / "home"
    home.mkdir()
    a_dir, b_dir = tmp_path / "A", tmp_path / "B"
    a_dir.mkdir(), b_dir.mkdir()
    # an older chats.json (one chat per project) is carried over
    (home / "chats.json").write_text(json.dumps({str(a_dir): {"session_id": "s-old", "t": 1,
                                                 "messages": [{"type": "you", "text": "make a logo", "t": 1}]}}))
    app = App(home)
    app.settings["project"] = str(a_dir)
    lst = app.chat_list()["list"]
    assert [c["title"] for c in lst] == ["make a logo"] and app.chat_list()["current"] == lst[0]["id"]
    first = lst[0]["id"]
    # New chat keeps the old one
    app.post("/api/new", {})
    assert app.manager.session_id is None and app.chat_list()["current"] == ""
    app.manager.feed.add("you", text="(Scheduled job, nobody is watching) fix the footer")
    app.manager.feed.add("manager", text="Fixed.")
    app.manager.session_id = "s-two"
    app.chats.stash(str(a_dir), app.manager)
    titles = [c["title"] for c in app.chat_list()["list"]]
    assert titles == ["fix the footer", "make a logo"]
    # open the old one again: its memory comes back
    app.post("/api/chat/open", {"id": first})
    assert app.manager.session_id == "s-old"
    texts = [e.get("text") for e in app.manager.feed.since(app.manager.chat_start)]
    assert texts == ["make a logo"]
    # a chat in another project switches project too
    app.post("/api/new", {})
    app.set_project(str(b_dir))
    app.manager.feed.add("you", text="hello B")
    app.chats.stash(str(b_dir), app.manager)
    b_chat = app.chat_list()["current"]
    app.post("/api/chat/open", {"id": first})
    assert app.settings["project"] == str(a_dir)
    app.post("/api/chat/open", {"id": b_chat})
    assert app.settings["project"] == str(b_dir) and app.manager.feed.since(app.manager.chat_start)[0]["text"] == "hello B"
    app.post("/api/chat/rename", {"id": first, "title": "Logo work"})
    assert any(c["title"] == "Logo work" for c in app.chat_list()["list"])
    app.post("/api/chat/delete", {"id": first})
    assert first not in [c["id"] for c in app.chat_list()["list"]]
    # survives a restart
    assert [c["title"] for c in Chats(home / "chats.json").listing()][0] == "hello B"


def test_update_closes_the_old_window(tmp_path):
    """Edge hands QoreBit's window to a background process, so closing for an update has to close
    every window of QoreBit's own Edge profile, not just the process QoreBit started."""
    from desktop.server import close_windows_command
    cmd = close_windows_command(tmp_path / "Isaac's data")
    script = cmd[-1]
    assert cmd[0] == "powershell.exe" and "msedge.exe" in script and "Stop-Process" in script
    assert script.index("CloseMainWindow") < script.index("Stop-Process")      # politely first, force last
    import importlib.machinery, json as _json
    main = importlib.machinery.SourceFileLoader("qorebit_main", str(Path(__file__).resolve().parents[1] / "QoreBit.pyw")).load_module()
    prefs = tmp_path / "window" / "Default" / "Preferences"
    prefs.parent.mkdir(parents=True)
    prefs.write_text(_json.dumps({"profile": {"exit_type": "Crashed", "exited_cleanly": False}, "other": 1}))
    main.mark_clean_exit(tmp_path / "window")       # Edge won't say it crashed after an update
    data = _json.loads(prefs.read_text())
    assert data["profile"] == {"exit_type": "Normal", "exited_cleanly": True} and data["other"] == 1
    assert str(tmp_path / "Isaac''s data" / "window").lower() in script   # quoted for PowerShell
    page = (Path(__file__).resolve().parents[1] / "desktop" / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'u.state === "installing"' in page and "window.close()" in page


def test_meeting_room_and_live_office():
    """The meeting room and the office's live conversation are in the window."""
    page = (Path(__file__).resolve().parents[1] / "desktop" / "ui" / "index.html").read_text(encoding="utf-8")
    for part in ('id="meeting"', "function parseResolution", 'id="olive"', "function fly(", "function liveAdd(",
                 "data-meet-conclude", "/api/meeting/say", 'id="meetNew"'):
        assert part in page


def test_meetings_are_rooms_of_their_own(tmp_path):
    """A meeting has its own conversation and memory, stays open until concluded, and never
    spills into the chat."""
    import time as _t
    from desktop.server import App
    from mcp_server import with_memory
    home, proj = tmp_path / "home", tmp_path / "proj"
    proj.mkdir()
    app = App(home)
    app.settings["project"] = str(proj)
    app.manager.session_id = "chat-session"
    app.manager.feed.add("you", text="build the footer")
    seen = []

    def fake_turn(text, project):
        m = app.manager
        seen.append({"text": text, "session": m.session_id, "args": m.mcp_args(project)})
        n = len(seen)
        m.session_id = m.session_id or "meeting-session"
        m.feed.add("tool", name="consult", args={"agents": ["Haiku Scout"], "question": "Q?"})
        m.feed.add("job_done", job=f"j{n}", agent="Haiku Scout", ok=True, report=f"Summary: Pip's view number {n}.")
        m.feed.add("manager", text=("Resolution: Ship it.\nWhy: Fast.\nNext steps:\n- Do it\nVotes: Pip: agrees"
                                    if "concluding" in text else "Where we are: thinking.\nOpen question for you: none"))
        m.feed.add("turn_done", ok=True)

    app.manager._one_turn = fake_turn
    wait = lambda: [_t.sleep(.05) for _ in range(100) if app.manager.busy]
    r = app.post("/api/meeting/start", {"topic": "Checkout is slow", "goal": "one fix", "people": ["Haiku Scout"]})
    wait()
    mid = r["meeting"]["id"]
    assert "Checkout is slow" in seen[0]["text"] and "never end the meeting yourself" in seen[0]["text"]
    assert seen[0]["session"] is None                                  # a conversation of its own
    notes = app.meetings.notes_path(mid)
    assert seen[0]["args"][-2:] == ["--meeting-notes", str(notes)]     # the team gets the meeting's memory
    assert app.manager.session_id == "chat-session"                   # the chat is untouched
    app.post("/api/meeting/say", {"text": "What about caching?"})
    wait()
    assert seen[1]["session"] == "meeting-session" and "What about caching?" in seen[1]["text"]
    m = app.meetings.get(mid)
    assert m["status"] == "open" and m["session_id"] == "meeting-session"
    memory = notes.read_text(encoding="utf-8")
    assert "The user: What about caching?" in memory and "Pip's view number 2" in memory and "(manager)" in memory
    # meeting talk stays out of the chat
    app.chats.stash(str(proj), app.manager)
    chat = app.chats.chats[app.chats.current(str(proj))]
    assert [x["text"] for x in chat["messages"]] == ["build the footer"]
    # it stays open until concluded
    app.post("/api/meeting/conclude", {"text": ""})
    wait()
    m = app.meetings.get(mid)
    assert m["status"] == "concluded" and m["resolution"] == "Ship it."
    assert [x["type"] for x in m["messages"]].count("you") == 3
    # teammates in the meeting are handed the memory, outside it they aren't
    assert "Pip's view number" in with_memory(notes, "Haiku Scout", "Your view?") and with_memory(None, "x", "hi") == "hi"
    assert app.post("/api/meetings", {})["meetings"][0]["resolution"] == "Ship it."
    # once concluded the room empties (back to the lobby) and the meeting lives on as a report
    state = app.post("/api/meetings", {})
    assert state["meeting"] is None and state["meetings"][0]["status"] == "concluded"
    assert "Haiku Scout" in state["meetings"][0]["attendees"]
    opened = app.post("/api/meeting/open", {"id": mid})["meeting"]
    assert opened["id"] == mid and opened["status"] == "concluded"            # reading the report
    from desktop.meetings import Meetings
    assert Meetings(app.home).current(str(proj)) is None                     # after a restart: the empty table again
    title, text = app.meetings.report(mid, app.team_names())
    assert text.startswith("# Meeting report:") and "Resolution: Ship it." in text and "**You:** build the footer" not in text
    assert "## The discussion" in text and "Pip's view number" in text
    ui = (Path(__file__).parent.parent / "desktop" / "ui" / "index.html").read_text(encoding="utf-8")
    assert "function emptyRoom" in ui and "function renderReport" in ui and "concludeWalkOut" in ui and "Meeting reports" in ui
    assert 'id="oroom"' in ui and "function syncRoom" in ui and "function walk(" in ui and "In the meeting room" in ui


def test_pinned_chats_and_folders(tmp_path):
    """Pinned works like Claude's: pin chats, group them in folders you name, reorder, unpin."""
    from desktop.chats import Chats
    from desktop.server import App
    app = App(tmp_path / "home")
    for i, title in enumerate(["alpha", "beta", "gamma"]):
        app.chats.chats[f"c{i}"] = {"id": f"c{i}", "project": str(tmp_path), "title": title, "t": i, "messages": []}
    app.post("/api/chat/pin", {"id": "c0", "folder": ""})
    r = app.post("/api/folder/new", {"name": "Client work", "chat": "c1"})
    fid = r["folder"]["id"]
    app.post("/api/chat/pin", {"id": "c2", "folder": fid, "before": "c1"})     # dropped above beta
    lst = {c["id"]: c for c in app.chat_list()["list"]}
    assert lst["c0"]["pin"] == "" and lst["c1"]["pin"] == fid and lst["c2"]["pin_order"] < lst["c1"]["pin_order"]
    app.post("/api/folder/rename", {"id": fid, "name": "  Acme   site "})
    assert app.chat_list()["folders"] == [{"id": fid, "name": "Acme site"}]
    second = app.post("/api/folder/new", {"name": "Ideas"})["folder"]["id"]
    app.post("/api/folder/move", {"id": second, "before": fid})
    assert [f["name"] for f in app.chat_list()["folders"]] == ["Ideas", "Acme site"]
    app.post("/api/chat/pin", {"id": "c0", "folder": None})                     # back to Recents
    app.post("/api/folder/delete", {"id": fid})                                 # its chats stay pinned
    lst = {c["id"]: c for c in Chats(app.home / "chats.json").listing()}        # and it all survives a restart
    assert lst["c0"]["pin"] is None and lst["c1"]["pin"] == "" and lst["c2"]["pin"] == ""
    with pytest.raises(ValueError):
        app.post("/api/chat/pin", {"id": "c1", "folder": "nope"})


def test_handoff_notes_are_saved_and_passed_on(tmp_path):
    """Every finished assignment ends with a handoff note; the next employee in the project is handed the latest ones."""
    import mcp_server
    from mixteam import cli
    assert "Handoff:" in cli.HANDOFF and "{handoff}" in cli.WORKER_RULES
    report = "Summary: Built the login page.\nFiles: login.py\n\n**Handoff:**\n- Done: login form\n- Left: password reset\n- Watch out: tests need the DB"
    note = mcp_server.parse_handoff(report)
    assert note.startswith("- Done: login form") and "password reset" in note
    assert mcp_server.parse_handoff("Summary: no note here") == ""
    for i in range(7):
        mcp_server.save_handoff(tmp_path, "Sunny", f"task {i}", f"- Done: step {i}")
    brief = mcp_server.with_handoffs(tmp_path, "ASSIGNMENT")
    assert brief.endswith("ASSIGNMENT") and "step 6" in brief and "step 1" not in brief   # only the latest five
    assert mcp_server.with_handoffs(tmp_path / "empty", "ASSIGNMENT") == "ASSIGNMENT"
    ui = (Path(__file__).parent.parent / "desktop" / "ui" / "index.html").read_text(encoding="utf-8")
    assert "Handoff note" in ui and "ev.handoff" in ui


def test_quality_check_setting_and_rules(tmp_path):
    from desktop.server import App
    app = App(tmp_path / "home")
    assert app.settings["quality_check"] is True
    assert "QUALITY CHECK" in app.manager.extra_rules() and "Quality check:" in app.manager.extra_rules()
    app.post("/api/settings", {"quality_check": False})
    assert app.settings["quality_check"] is False and "QUALITY CHECK" not in app.manager.extra_rules()
    ui = (Path(__file__).parent.parent / "desktop" / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'id="qualityCheck"' in ui and "function qcHtml" in ui


def test_decision_history(tmp_path):
    """Decisions come from meetings, from Atlas's "Decision:" lines and from the user; Atlas is reminded of them."""
    from desktop.decisions import Decisions, from_text
    from desktop.server import App
    assert from_text("Done.\n**Decision:** Use SQLite — Why: one file, no server") == [("Use SQLite", "one file, no server")]
    assert from_text("Decision: keep the footer\nWhy: users like it") == [("keep the footer", "users like it")]
    assert from_text("nothing decided") == []
    app = App(tmp_path / "home")
    proj = tmp_path / "proj"; proj.mkdir()
    app.settings["project"] = str(proj)
    app.manager.feed.add("manager", text="All set.\nDecision: Use Stripe for payments — Why: the client already uses it")
    app.manager.feed.add("manager", text="Decision: Use Stripe for payments — Why: again")       # not twice
    r = app.post("/api/decision/add", {"decision": "No accounts in v1", "why": "keep it small"})
    got = r["decisions"]
    assert [d["decision"] for d in got] == ["No accounts in v1", "Use Stripe for payments"]
    assert got[1]["source"] == "chat" and got[1]["why"] == "the client already uses it" and got[0]["source"] == "you"
    rules = app.manager.extra_rules()
    assert "DECISIONS ALREADY MADE" in rules and "Use Stripe for payments" in rules and "Decision: <the choice>" in rules
    app.post("/api/decision/delete", {"id": got[0]["id"]})
    assert [d["decision"] for d in Decisions(app.home).listing(str(proj))] == ["Use Stripe for payments"]   # survives a restart
    with pytest.raises(ValueError):
        app.post("/api/decision/add", {"decision": "  "})


def test_meeting_resolution_becomes_a_decision(tmp_path):
    from desktop.server import App
    app = App(tmp_path / "home")
    proj = tmp_path / "proj"; proj.mkdir()
    app.settings["project"] = str(proj)
    m = app.meetings.start(str(proj), "Payments", "", [])
    app.meetings.set_status(m["id"], "concluding")
    app.manager.feed.extra = {"meeting": m["id"]}
    app.manager.feed.add("manager", text="Resolution: Go with Stripe.\nWhy: Cheapest to run.\nNext steps:\n- Sign up")
    app.manager.feed.extra = {}
    d = app.decisions.listing(str(proj))
    assert len(d) == 1 and d[0]["decision"] == "Go with Stripe." and d[0]["why"] == "Cheapest to run." and d[0]["source"] == "meeting"


def test_chat_export_writes_a_readable_file(tmp_path, monkeypatch):
    from desktop.server import App
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    (tmp_path / "Downloads").mkdir()
    app = App(tmp_path / "home")
    app.chats.chats["c1"] = {"id": "c1", "project": str(tmp_path), "title": "Fix: the footer?", "t": 1, "messages": [
        {"type": "you", "text": "fix the footer"}, {"type": "manager", "text": "Done, it's fixed."}]}
    app.post("/api/chat/export", {"id": "c1"})
    out = (tmp_path / "Downloads" / "Fix the footer - QoreBit chat.md").read_text(encoding="utf-8")
    assert out.startswith("# Fix: the footer?") and "**You:**" in out and "Done, it's fixed." in out
    ui = (Path(__file__).parent.parent / "desktop" / "ui" / "index.html").read_text(encoding="utf-8")
    assert "function chatMenu" in ui and "contextmenu" in ui


def test_checker_needs_real_proof(tmp_path):
    """A line passes only when QoreBit itself ran a real command; the checker's word isn't enough."""
    import json as _json
    import sys as _sys
    from mixteam import checker
    py = f'"{_sys.executable}"'
    plan = [{"line": 1, "command": f"{py} -c \"print('12 passed')\""},
            {"line": 2, "command": f"{py} -c \"import sys; print('1 failed'); sys.exit(1)\""},
            {"line": 3, "command": "echo all good"},
            {"line": 4, "command": "git push origin main"},
            {"line": 5, "command": None, "why": "only a person can judge the colours"}]
    judged = [{"line": n, "result": "pass", "note": "looks fine"} for n in range(1, 6)]   # the checker says pass to all
    judged[1] = {"line": 2, "result": "fail", "note": "1 test failed"}
    prompts = []

    def call(prompt):
        prompts.append(prompt)
        return "Here you go:\n```json\n" + _json.dumps(plan if len(prompts) == 1 else judged) + "\n```"

    card = checker.check(call, "Pip", tmp_path, "add tests", "added tests", ["tests pass", "nothing fails", "it's good",
                                                                             "it's pushed", "colours are right"])
    res = [l["result"] for l in card["lines"]]
    assert res == ["pass", "fail", "couldn't check", "couldn't check", "couldn't check"]
    assert card["lines"][0]["proof"]["output"] == "12 passed" and card["lines"][0]["proof"]["exit"] == 0
    assert card["lines"][3]["proof"]["output"].startswith("Not run")            # never pushes or deletes
    assert card["lines"][2]["proof"] is None and "proves nothing" in card["lines"][2]["note"]
    assert "colours" in card["lines"][4]["note"]
    assert "12 passed" in prompts[1] and "fresh eyes" in prompts[0]             # the judge sees QoreBit's real output
    assert card["counts"] == {"pass": 1, "fail": 1, "couldn't check": 3}
    assert "1 pass, 1 fail, 3 couldn't check" in checker.report(card, "Pip")
    assert checker.parse_list("no json here") == []
    with pytest.raises(ValueError):
        checker.check(call, "Pip", tmp_path, "t", "s", [" "])
    from desktop.manager import TEAM_TOOLS
    assert "mcp__team__check_work" in TEAM_TOOLS                                # Atlas is allowed to use it


def test_team_handbook(tmp_path):
    """Your rules, kept by QoreBit, given to Atlas and written into each AI app's own instruction file."""
    from desktop.server import App
    app = App(tmp_path / "home")
    proj = tmp_path / "proj"; proj.mkdir()
    (proj / "AGENTS.md").write_text("# House notes\nkeep me\n", encoding="utf-8")
    app.settings["project"] = str(proj)
    app.post("/api/rule/add", {"text": "Always write tests", "scope": "all"})
    r = app.post("/api/rule/add", {"text": "Keep the design dark and gold", "scope": "project"})
    assert [(x["text"], x["scope"]) for x in r["rules"]] == [("Always write tests", "all"), ("Keep the design dark and gold", "project")]
    claude_md, agents_md = (proj / "CLAUDE.md").read_text(encoding="utf-8"), (proj / "AGENTS.md").read_text(encoding="utf-8")
    assert "- Always write tests" in claude_md and "Keep the design dark and gold" in agents_md and "keep me" in agents_md
    assert "HANDBOOK RULES" in app.manager.extra_rules() and "Always write tests" in app.manager.extra_rules()
    with pytest.raises(ValueError):
        app.post("/api/rule/add", {"text": "always write tests", "scope": "all"})       # no duplicates
    other = tmp_path / "other"; other.mkdir()
    app.settings["project"] = str(other)
    assert [x["text"] for x in app.handbook_state()["rules"]] == ["Always write tests"]   # project rules stay home
    app.settings["project"] = str(proj)
    gone = app.post("/api/rule/delete", {"id": r["rules"][0]["id"]})["removed"]
    assert "Always write tests" not in (proj / "CLAUDE.md").read_text(encoding="utf-8")
    app.post("/api/rule/restore", {"rule": gone})                                        # undo
    assert [x["text"] for x in app.handbook_state()["rules"]][0] == "Always write tests"
    for x in app.handbook_state()["rules"]:
        app.post("/api/rule/delete", {"id": x["id"]})
    assert not (proj / "CLAUDE.md").exists()                                             # QoreBit made it, QoreBit tidies it
    assert (proj / "AGENTS.md").read_text(encoding="utf-8") == "# House notes\nkeep me\n"
    ui = (Path(__file__).parent.parent / "desktop" / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'data-quick="handbook"' in ui and "function renderHandbook" in ui and 'case "check"' in ui
