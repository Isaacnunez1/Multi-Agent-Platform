"""Sync: the same chats, handbook and decisions on two computers (GitHub played by a local folder)."""
import os
import subprocess
from pathlib import Path

import pytest

from desktop import sync as sync_mod
from desktop.server import App


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def project(folder: Path, repo: str = "") -> str:
    folder.mkdir(parents=True)
    if repo:
        git("init", "-q", cwd=folder)
        git("remote", "add", "origin", f"https://github.com/{repo}.git", cwd=folder)
    return str(folder)


@pytest.fixture
def computers(tmp_path, monkeypatch):
    hub = tmp_path / "github" / "qorebit-sync.git"
    git("init", "-q", "--bare", "-b", "main", str(hub))
    monkeypatch.setattr(sync_mod.Sync, "_env", lambda self: {**os.environ, "GIT_TERMINAL_PROMPT": "0"})

    def ensure(self, env):
        if not (self.dir / ".git").is_dir():
            git("clone", "-q", str(hub), str(self.dir))
    monkeypatch.setattr(sync_mod.Sync, "_ensure_copy", ensure)
    monkeypatch.setattr(sync_mod, "projects_dir", lambda: tmp_path / "nowhere")
    apps = []
    for name in ("work", "home"):
        a = App(tmp_path / name / "data")
        a.sync.me["name"] = name.upper() + "-PC"
        a.settings["sync_account"] = "me"
        apps.append(a)
    return apps[0], apps[1], tmp_path


def say(app, you, atlas, session):
    app.feed.add("you", text=you)
    app.feed.add("manager", text=atlas)
    app.manager.session_id = session
    app.chats.stash(app.settings["project"], app.manager)


def test_chats_and_rules_follow_you_to_your_other_computer(computers):
    work, home, tmp = computers
    site_w = project(tmp / "work" / "code" / "site", "me/site")
    notes_w = project(tmp / "work" / "notes")                       # not on GitHub
    work.set_project(site_w)
    say(work, "Make the header gold", "Done, Sunny made it gold.", "sess-work-1")
    work.handbook.add("Always write tests")
    work.decisions.add(site_w, "Use SQLite", "one file")
    work.set_project(notes_w)
    say(work, "Tidy my notes", "Dot tidied them.", "sess-work-2")
    assert work.sync.run_once(), work.sync.state
    os.rename(notes_w, notes_w + "-elsewhere")                      # (both "computers" share this disk)

    site_h = project(tmp / "home" / "Documents" / "site", "me/site")   # same project, different folder
    home.set_project(site_h)
    assert home.sync.run_once(), home.sync.state
    chats = {c["title"]: c for c in home.chats.listing()}
    assert chats["Make the header gold"]["project"] == site_h and not chats["Make the header gold"]["away"]
    assert chats["Tidy my notes"]["away"]
    assert [r["text"] for r in home.handbook.rules] == ["Always write tests"]
    assert [d["decision"] for d in home.decisions.listing(site_h)] == ["Use SQLite"]

    # Atlas's memory of the chat is on the work computer: here he gets a recap instead
    home.open_chat(chats["Make the header gold"]["id"])
    assert home.manager.session_id is None and "Make the header gold" in home.manager.recap
    # a project only on the other computer can't be opened here
    with pytest.raises(ValueError, match="WORK-PC"):
        home.open_chat(chats["Tidy my notes"]["id"])
    assert [p["name"] for p in home.sync.snapshot()["away_projects"]] == ["notes"]

    # deleting here deletes there too; a reply here shows there
    home.chats.delete(chats["Tidy my notes"]["id"])
    home.open_chat(chats["Make the header gold"]["id"])
    say(home, "Now make it bigger", "Bigger now.", "sess-home-1")
    assert home.sync.run_once(), home.sync.state
    work.set_project(site_w)
    assert work.sync.run_once(), work.sync.state
    titles = [c["title"] for c in work.chats.listing()]
    assert titles == ["Make the header gold"]
    texts = [m["text"] for m in work.chats.chats[chats["Make the header gold"]["id"]]["messages"]]
    assert texts[-2:] == ["Now make it bigger", "Bigger now."]
    assert "Now make it bigger" in [e.get("text") for e in work.feed.items]    # the open chat was refreshed


def test_a_chat_whose_project_is_on_github_offers_to_download_it(computers):
    work, home, tmp = computers
    work.set_project(project(tmp / "work" / "shop", "me/shop"))
    say(work, "Add a cart", "Cart added.", "s1")
    work.sync.run_once()
    home.sync.run_once()
    cid = home.chats.listing()[0]["id"]
    got = home.open_chat(cid)
    assert got["need_repo"] == "me/shop"
    shop = project(tmp / "nowhere" / "shop", "me/shop")          # what Get it from GitHub does
    home.set_project(shop)
    assert home.open_chat(cid)["project"] == shop
