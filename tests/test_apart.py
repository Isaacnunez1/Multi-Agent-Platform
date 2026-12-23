"""QoreBit on a work computer: its GitHub and Claude have nothing to do with the computer's own.

The computer is signed in to isaac-work (in use) and isaac-home. Git is real; GitHub is a folder.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from desktop import apps
from desktop.github import GitHub, gh_ready
from desktop.publish import Publisher
from desktop.server import App
from desktop.sync import Sync
from qoreteam import apart

FAKE = Path(__file__).with_name("fake_gh.py")
WORK_HOSTS = "github.com:\n    git_protocol: https\n    users:\n        isaac-work:\n        isaac-home:\n    user: isaac-work\n"


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """A work computer with GitHub's app on it."""
    bin_, user, data = tmp_path / "bin", tmp_path / "user", tmp_path / "QoreBit"
    for d in (bin_, user, tmp_path / "hub" / "isaac-work", tmp_path / "hub" / "isaac-home", tmp_path / "roaming" / "GitHub CLI"):
        d.mkdir(parents=True)
    (bin_ / "gh.cmd").write_text(f'@"{sys.executable}" "{FAKE}" %*\n')
    (bin_ / "gh").write_text(f"#!/bin/sh\nexec '{Path(sys.executable).as_posix()}' '{FAKE.as_posix()}' \"$@\"\n", newline="\n")
    (bin_ / "gh").chmod(0o755)
    (tmp_path / "vault.json").write_text(json.dumps({"isaac-work": "work-key", "isaac-home": "home-key", "last used": "isaac-work"}))
    (tmp_path / "version.txt").write_text("2.105.0")
    (tmp_path / "browser.txt").write_text("isaac-other")
    hosts = tmp_path / "roaming" / "GitHub CLI" / "hosts.yml"
    hosts.write_text(WORK_HOSTS)
    settings = user / ".gitconfig"
    settings.write_text('[user]\n\tname = Isaac At Work\n\temail = isaac@work.example\n[http]\n\tproxy = http://office:8080\n'
                        f'[url "{(tmp_path / "hub").as_uri()}/"]\n\tpushInsteadOf = https://github.com/\n[protocol "file"]\n\tallow = always\n'
                        '[credential "https://github.com"]\n\thelper =\n\thelper = !gh auth git-credential\n', newline="\n")
    for name in ("GH_CONFIG_DIR", "GIT_CONFIG_GLOBAL", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR", apart.ENV):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}", "FAKE_GH": tmp_path, "APPDATA": tmp_path / "roaming",
                        "HOME": user, "USERPROFILE": user, "PYTHONIOENCODING": "utf-8", "GIT_TERMINAL_PROMPT": "0",
                        "GH_TOKEN": "a-work-key-for-the-whole-computer"}.items():
        monkeypatch.setenv(name, str(value))
    if os.name != "nt":
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
        (tmp_path / "xdg").mkdir()
        (tmp_path / "xdg" / "gh").symlink_to(hosts.parent)
    before = (hosts.read_text(), settings.read_text())
    box = SimpleNamespace(tmp=tmp_path, data=data, hub=tmp_path / "hub", settings={"sync_account": "isaac-home",
                          "github_keep_out": ["Isaac-Work"]}, vault=lambda: json.loads((tmp_path / "vault.json").read_text()),
                          lose=lambda who: (tmp_path / "vault.json").write_text(json.dumps(
                              {k: v for k, v in json.loads((tmp_path / "vault.json").read_text()).items() if k != who})),
                          calls=lambda: (tmp_path / "calls.txt").read_text() if (tmp_path / "calls.txt").exists() else "",
                          browser=lambda who: (tmp_path / "browser.txt").write_text(who))
    monkeypatch.setattr(apps.webbrowser, "open", lambda url: None)
    yield box
    assert (hosts.read_text(), settings.read_text()) == before, "QoreBit changed this computer's own GitHub or git settings"
    assert "isaac-work" in box.vault(), "QoreBit threw away the computer's own key"
    assert not any((tmp_path / "hub" / "isaac-work").iterdir()) or getattr(box, "work_ok", False), "something landed on the work account"


def git(*args, cwd=None, **more):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", **more).stdout.strip()


def signs_in_as(cwd, *flags):
    out = git(*flags, "credential", "fill", cwd=cwd, input="protocol=https\nhost=github.com\n\n")
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line).get("username")


def make(folder: Path, **files) -> Path:
    folder.mkdir(parents=True)
    for name, text in files.items():
        (folder / name.replace("_", ".")).write_text(text)
    return folder


def wait_for(signins):
    for _ in range(200):
        if signins.snapshot()["github"]["state"] != "running":
            break
        time.sleep(0.05)
    return signins.snapshot()["github"]


def test_first_start_keeps_the_sync_account_and_never_takes_the_computers(pc):
    assert GitHub(pc.data, pc.settings).status(None)["accounts"] == [{"user": "isaac-home", "active": True}]
    apart._computer.clear()
    other = GitHub(pc.tmp / "someone-new", {})
    assert apart.accounts() == ([], "") and not other.status(None)["signed_in"]
    assert sorted(apart.computer_accounts()) == ["isaac-home", "isaac-work"]


def test_a_new_project_and_its_website_land_on_qorebits_account_only(pc):
    gh = GitHub(pc.data, pc.settings)
    shop = make(pc.tmp / "Desktop" / "Shop", index_html="<h1>hi</h1>", app_py="x = 1")
    assert gh._connect(shop, "Shop", private=True)["url"] == "https://github.com/isaac-home/Shop"
    assert sorted(os.listdir(pc.hub / "isaac-home")) == ["Shop.git"]
    (shop / "index.html").write_text("<h1>hello</h1>")
    assert gh._save(shop, "Made it friendlier")["message"] == "Saved to GitHub."
    home = "isaac-home <111+isaac-home@users.noreply.github.com>"
    log = ("--git-dir", str(pc.hub / "isaac-home" / "Shop.git"), "log", "--format=%an <%ae>|%cn <%ce>", "main")
    assert git(*log).splitlines() == [f"{home}|{home}"] * 2
    Publisher(pc.data, gh)._publish(shop, {})
    assert sorted(os.listdir(pc.hub / "isaac-home")) == ["Shop-site.git", "Shop.git"]
    assert all(line.startswith("isaac-home: ") for line in pc.calls().splitlines() if "repo create" in line)


def test_everything_qorebit_starts_gets_its_sign_in(pc):
    folder = make(pc.tmp / "work" / "report", a_txt="x")
    assert signs_in_as(folder) == "isaac-work" and git("config", "user.email", cwd=folder) == "isaac@work.example"   # the computer
    GitHub(pc.data, pc.settings)._introduce()
    assert "GH_TOKEN" not in os.environ
    assert signs_in_as(folder) == "isaac-home"
    assert git("config", "user.email", cwd=folder) == "111+isaac-home@users.noreply.github.com"
    assert git("config", "http.proxy", cwd=folder) == "http://office:8080"      # the computer's other settings still count
    child = ("import sys; sys.path.insert(0, sys.argv[1]); from qoreteam import apart; from pathlib import Path; "
             "apart.use(Path(sys.argv[2])); print(apart.accounts()[1], *apart.computer_accounts())")
    root = str(Path(__file__).resolve().parent.parent)
    for env in (os.environ, {k: v for k, v in os.environ.items() if k not in (apart.ENV, "GH_CONFIG_DIR", "GIT_CONFIG_GLOBAL")}):
        out = subprocess.run([sys.executable, "-c", child, root, str(pc.data)], env=env, capture_output=True, text=True)
        assert out.stdout.split() == ["isaac-home", "isaac-work", "isaac-home"], out.stderr
    assert (pc.data / "github" / "gitconfig").read_text().count("[include]") == 2
    git("init", "-q", cwd=folder)       # even a folder with a work sign-in of its own can't make QoreBit use it
    git("config", "credential.https://github.com.helper", "!echo username=isaac-work; echo password=x; :", cwd=folder)
    assert signs_in_as(folder, *apart.git_flags()) == "isaac-home"


def test_signed_out_means_nobody_not_the_computers_account(pc):
    """GitHub's app hands over whoever signed in last on the computer when it has nobody of its own."""
    gh, folder = GitHub(pc.data, {"github_keep_out": ["isaac-work"]}), make(pc.tmp / "New", a_txt="x")
    fresh = {**os.environ, "GH_CONFIG_DIR": str(pc.tmp / "none")}
    out = subprocess.run([shutil.which("gh"), "auth", "git-credential", "get"], env=fresh, capture_output=True, text=True)
    assert "username=isaac-work" in out.stdout                                      # the trap is there
    assert signs_in_as(folder) is None and signs_in_as(folder, *apart.git_flags()) is None
    with pytest.raises(RuntimeError, match="Sign in to GitHub"):
        gh._connect(folder, "New", True)


def test_a_lost_sign_in_never_becomes_the_computers_account(pc):
    gh, folder = GitHub(pc.data, pc.settings), make(pc.tmp / "New", index_html="x")
    assert signs_in_as(folder) == "isaac-home"
    pc.lose("isaac-home")
    assert signs_in_as(folder) is None and apart.accounts()[1] == "isaac-home"      # git: nothing, right away
    for step in (gh.me, gh.repos, lambda: gh._connect(folder, "New", True), lambda: Publisher(pc.data, gh)._publish(folder, {})):
        apart.set_accounts(["isaac-home"], "isaac-home")
        with pytest.raises((RuntimeError, ValueError)):
            step()
        assert apart.accounts() == ([], "")
    assert not gh.status(None)["signed_in"] and "isaac-work: api user" not in pc.calls()
    apart._computer.clear()
    GitHub(pc.tmp / "second-computer", pc.settings)     # the sync account isn't signed in on this computer
    assert apart.accounts() == ([], "")
    apart.set_accounts(["isaac-home"], "isaac-home")    # and the team is checked before every turn
    app = App(pc.data)
    apart.set_accounts(["isaac-home"], "isaac-home")
    app._before_turn("hello")
    assert apart.accounts() == ([], "")


def test_a_work_project_is_never_saved(pc):
    gh = GitHub(pc.data, pc.settings)
    job = make(pc.tmp / "job", plan_txt="secret")
    git("init", "-q", "-b", "main", cwd=job)
    git("remote", "add", "origin", "https://github.com/isaac-work/job.git", cwd=job)
    for step in (lambda: gh._save(job, "x"), lambda: gh._connect(job, "job", True)):
        with pytest.raises(RuntimeError, match="belongs to isaac-work"):
            step()
    assert git("log", "--oneline", cwd=job) == ""
    assert "kept out of QoreBit" in gh.save_now_blocking(str(job), "x")


def test_the_work_account_is_refused_when_the_browser_picks_it(pc):
    gh, signins = GitHub(pc.data, pc.settings), apps.SignIns(pc.data)
    pc.browser("isaac-work")
    gh.sign_in(signins)
    job = wait_for(signins)
    assert job["state"] == "failed" and "isaac-work" in job["message"] and "nothing changed" in job["message"]
    assert apart.accounts() == (["isaac-home"], "isaac-home") and signs_in_as(pc.tmp) == "isaac-home"
    assert "github" not in signins.done
    gh.was, gh.refused = "isaac-home", ""       # the window looks at the very moment the sign-in lands
    apart.set_accounts(["isaac-home", "isaac-work"], "isaac-work")
    assert gh.status(None)["user"] == "isaac-home" and "isaac-work" in gh._signed_in()
    with pytest.raises(ValueError, match="kept out"):
        gh.switch("isaac-work")
    with pytest.raises(ValueError, match="kept out"):
        Sync.turn_on(SimpleNamespace(app=SimpleNamespace(github=gh, settings={})), "isaac-work")


def test_signing_in_switching_and_out_stay_inside_qorebit(pc):
    gh, signins = GitHub(pc.data, pc.settings), apps.SignIns(pc.data)
    gh.sign_in(signins)
    assert wait_for(signins)["state"] == "done"
    assert gh.status(None)["user"] == "isaac-other" and signs_in_as(pc.tmp) == "isaac-other"
    assert git("config", "user.name", cwd=pc.tmp) == "isaac-other"
    gh.switch("isaac-home")
    assert gh.status(None)["user"] == "isaac-home" and git("config", "user.name", cwd=pc.tmp) == "isaac-home"
    gh.sign_out("isaac-other")
    assert "isaac-other" not in pc.vault()            # only QoreBit used it: the key is gone too
    gh.sign_out("isaac-home")
    assert "isaac-home" in pc.vault()                 # the computer uses it as well: QoreBit just lets go
    assert not gh.status(None)["signed_in"] and git("config", "user.name", cwd=pc.tmp) == "QoreBit"
    apart._computer.clear()
    assert GitHub(pc.data, pc.settings) and apart.accounts() == ([], "")     # signed out stays signed out


def test_it_stops_when_github_answers_as_someone_else(pc):
    gh = GitHub(pc.data, {**pc.settings, "github_keep_out": []})
    apart.set_accounts(["isaac-home"], "isaac-home")
    hosts = pc.data / "github" / "hosts.yml"
    wrong = pc.tmp / "wrong"
    wrong.mkdir()
    (wrong / "hosts.yml").write_text(hosts.read_text().replace("isaac-home", "isaac-work"))
    os.environ["GH_CONFIG_DIR"] = str(wrong)
    with pytest.raises(RuntimeError, match="answered as isaac-work"):
        gh._connect(make(pc.tmp / "New", a_txt="x"), "New", True)
    assert not (pc.tmp / "New" / ".git").exists()


def test_an_old_github_app_is_updated_first(pc):
    assert gh_ready()
    (pc.tmp / "version.txt").write_text("2.72.0")
    os.utime(pc.tmp / "bin" / ("gh.cmd" if os.name == "nt" else "gh"), (1, 1))
    assert not gh_ready() and not GitHub(pc.data, pc.settings).status(None)["gh"]


def test_reads_the_github_apps_own_list(tmp_path):
    (tmp_path / "hosts.yml").write_text("ghe.work.example:\n    users:\n        boss:\n            oauth_token: x\n    user: boss\n"
                                        "github.com:\n    git_protocol: https\n    users:\n        \"one\":\n            oauth_token: x\n"
                                        "        two: {}\n    oauth_token: x\n    user: two\n")
    assert apart.accounts(tmp_path) == (["one", "two"], "two")
    (tmp_path / "hosts.yml").write_text("github.com:\n    user: solo\n    oauth_token: x\n")
    assert apart.accounts(tmp_path) == (["solo"], "solo")
    (tmp_path / "hosts.yml").write_text("{}\n")
    assert apart.accounts(tmp_path) == ([], "") and apart.accounts(tmp_path / "none") == ([], "")


def test_claude_leaves_out_the_computers_personal_setup(pc):
    ask = ["claude", "-p", "--model", "claude-haiku-5-5"]
    assert apart.claude(ask) == ask                    # the team run by hand, outside the app: as it was
    app = App(pc.data)
    project = make(pc.tmp / "game", a_txt="x")
    app.manager.log_dir = make(pc.tmp / "log")
    cmd = app.manager.command(r"C:\Users\me\.local\bin\claude.exe" if os.name == "nt" else "/usr/bin/claude", project)
    assert cmd[1:4] == ["--setting-sources", "project,local", "--settings"] and cmd[5] == "-p"
    assert cmd.count("--strict-mcp-config") == 1 and apart.claude(ask)[5] == "--strict-mcp-config"
    setup = json.loads(Path(cmd[4]).read_text())
    assert setup["autoMemoryEnabled"] is False and setup["claudeMdExcludes"] == [
        (pc.tmp / "user" / ".claude" / "CLAUDE.md").as_posix(), (pc.tmp / "user" / ".claude" / "rules").as_posix() + "/**"]
    args = app.manager.mcp_args(project)
    assert args[args.index("--apart") + 1] == str(pc.data)
    assert apart.claude(["codex", "exec"]) == ["codex", "exec"] and apart.claude(apart.claude(ask)) == apart.claude(ask)
