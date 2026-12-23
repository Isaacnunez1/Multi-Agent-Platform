"""The app's local web server: the window's page and the small JSON API behind it.

It listens on 127.0.0.1 only, and every API call must carry the secret token the
window was opened with, so other programs and web pages can't drive your team.
"""

import json
import re
import webbrowser
import os
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from qoreteam import apart
from qoreteam import config as cfg

from . import apps, autostart
from .github import GitHub, projects_dir
from .chats import Chats, repo_of
from .checkpoints import Checkpoints
from .history import History
from . import starters
from .preview import Preview
from .schedules import Schedules, PRESETS
from . import employees, notify, share
from .publish import Publisher
from .inbox import Inbox
from .meetings import Meetings
from .decisions import Decisions, from_text
from .handbook import Handbook
from . import sync as sync_mod
from .manager import Feed, Manager
from .usage import Usage
from .updater import Updater, run_installer_after_exit
from .paths import UI, WINDOWS, data_dir, team_file

EFFORTS = ["low", "medium", "high", "xhigh", "max"]
MANAGER_MODELS = {"claude-opus-5-5": "Claude Opus 5.5", "claude-fable-5-2": "Claude Fable 5.2"}
BROWSE_PS = ("Add-Type -AssemblyName System.Windows.Forms;"
             "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
             "$d.Description = 'Choose the project folder the team will work in';"
             "$d.ShowNewFolderButton = $true;"
             "$f = New-Object System.Windows.Forms.Form -Property @{TopMost=$true};"
             "if ($d.ShowDialog($f) -eq 'OK') { [Console]::Out.Write($d.SelectedPath) }")


def close_windows_command(home: Path) -> list[str]:
    """Closes every window of QoreBit's own Edge profile (home/window). The Edge we start hands the
    window to a background Edge process and exits at once, so ending the process we started
    doesn't close the window: without this, an update left the old window stuck on "Restarting…"."""
    folder = str(home / "window").replace("'", "''").lower()
    # Close the window the way its close button would (Edge then saves and exits cleanly), wait up
    # to five seconds, and only force what's still open: a forced end looks like a crash to Edge.
    script = (f"$d = '{folder}'; $p = @(Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | "
              "Where-Object { $_.CommandLine -and $_.CommandLine.ToLower().Contains($d) }); "
              "foreach ($x in $p) { try { [void](Get-Process -Id $x.ProcessId -ErrorAction Stop).CloseMainWindow() } catch {} }; "
              "$end = (Get-Date).AddSeconds(5); "
              "while ((Get-Date) -lt $end -and @($p | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }).Count) "
              "{ Start-Sleep -Milliseconds 200 }; "
              "$p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script]


def close_windows(home: Path) -> None:
    if os.name != "nt":
        return
    try:
        subprocess.run(close_windows_command(home), timeout=10, capture_output=True,
                       creationflags=0x08000000)  # no console window
    except Exception:
        pass


class App:
    def __init__(self, home: Path | None = None):
        self.home = home or data_dir()
        self.home.mkdir(parents=True, exist_ok=True)
        self.settings_file = self.home / "settings.json"
        self.settings = {"model": "claude-opus-5-5", "effort": "medium", "project": "", "recent": [], "bench": [],
                         "autosave": True, "autostart": True,
                         "safe_mode": False, "ask_first": True, "quality_check": True, "notify_phone": False, "notify_topic": ""}
        if self.settings_file.exists():
            try:
                self.settings.update(json.loads(self.settings_file.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                pass
        if not self.settings.get("quicker"):  # 0.1.8: answers come faster at Balanced; Thorough was the old default
            if self.settings.get("effort") == "high":
                self.settings["effort"] = "medium"
            self.settings["quicker"] = True
        self.team_file = team_file(self.home)
        self.feed = Feed()
        self.manager = Manager(self.feed, self.settings, self.team_file, self.home / "runs")
        self.installer = apps.Installer()
        self.signins = apps.SignIns(self.home)
        self.github = GitHub(self.home, self.settings)     # sets QoreBit apart from the computer's own accounts
        self.usage = Usage()
        self.manager.after_turn = self._after_turn
        self.manager.reset_hint = self._claude_resets
        self.manager.save_settings = self.save
        self.chats = Chats(self.home / "chats.json")
        self.chats.machine = sync_mod.machine(self.home)["id"]
        self.history = History(self.home)
        self.preview = Preview()
        self.checkpoints = Checkpoints(self.home)
        self.turn_before = ""
        self.manager.before_turn = self._before_turn
        self.feed.listeners.append(self._on_event)
        self.meetings = Meetings(self.home)
        self.decisions = Decisions(self.home)
        self.handbook = Handbook(self.home)
        self.manager.prompt_extras.append(lambda: self.handbook.reminder(self.settings.get("project", "")))
        self.manager.prompt_extras.append(lambda: self.decisions.reminder(self.settings.get("project", "")))
        self.run = secrets.token_hex(4)   # this run of the app (feed event ids start again each run)
        self.manager.after_room = lambda room: self.meetings.turn_over(room["id"], room.get("session_id"), room.get("log_dir"))
        self.schedules = Schedules(self.home)
        self.publisher = Publisher(self.home, self.github)
        self.inbox = Inbox(self.home)
        self.share_key, self.share_html = secrets.token_urlsafe(12), ""
        self.running_job: dict | None = None
        self.manager.prompt_extras.append(self.plan_balance)
        self.manager.plan_bench = self.plan_bench
        self.chats.restore(self.settings.get("project", ""), self.manager)
        self.apps_cache: dict | None = None
        self.token = secrets.token_urlsafe(24)
        self.last_ping = time.time()
        self.quit_event = threading.Event()   # set when QoreBit should close (e.g. to update)
        self.window = None                     # the window's process, when QoreBit opened one
        self.updater = Updater(self._install_and_quit, self.home)
        self.sync = sync_mod.Sync(self)
        try:
            autostart.apply(bool(self.settings.get("autostart", True)))
        except OSError:
            pass

    def start_update_checks(self) -> None:
        """Checks for a newer version now and every 6 hours."""
        def loop():
            while not self.quit_event.is_set():
                self.updater.check()
                self.quit_event.wait(6 * 3600)
        threading.Thread(target=loop, daemon=True).start()

    def start_sync(self) -> None:
        """Keeps this computer's QoreBit and your other computers' in step (when sync is on)."""
        self.sync.start()

    def after_sync(self, changed: set[str]) -> None:
        """Another computer's work came in: show the newest copy of the open chat, and the
        project's newest files."""
        project = self.settings.get("project", "")
        if self.manager.busy:
            return
        reopen = self.chats.current(project) in changed
        if reopen:
            self.manager.new_chat()
            self.chats.restore(project, self.manager)
        if changed:
            self.feed.add("synced", reopened=reopen)
        self.github.update_quietly(project)

    def team_changed(self) -> None:
        self.reload_team()

    def start_schedules(self) -> None:
        """Runs scheduled jobs when they come due (checked every 30 seconds, when the team is free)."""
        def loop():
            while not self.quit_event.wait(30):
                try:
                    self.run_due_job() or self.run_inbox()
                except Exception:
                    pass
        threading.Thread(target=loop, daemon=True).start()

    def run_due_job(self, now: float | None = None) -> dict | None:
        if self.manager.busy:
            return None
        job = self.schedules.due(now)
        if not job:
            return None
        try:
            if job["project"] != self.settings.get("project"):
                self.set_project(job["project"])
        except ValueError:
            return None
        self.history.add("scheduled", project=job["project"], text=job["text"][:200])
        self.feed.add("notice", text=f"Scheduled job starting: {job['text'][:120]}")
        self.running_job = job
        self.manager.send("(Scheduled job, nobody is watching: don't ask questions, just do it and summarize.) "
                          + job["text"])
        return job

    def run_inbox(self) -> dict | None:
        """Work another app (like Noctera) dropped in the inbox folder."""
        if self.manager.busy:
            return None
        task = self.inbox.next()
        if not task:
            return None
        project = task["project"] or self.settings.get("project", "")
        try:
            if not (project and Path(project).is_dir()):
                raise ValueError("No project to work in: open one in QoreBit, or say which in the request.")
            if project != self.settings.get("project"):
                self.set_project(project)
        except ValueError as e:
            self.inbox.finish(task, False, str(e))
            return None
        self.feed.add("notice", text=f"{task['from']} asked the team: {task['text'][:160]}")
        self.history.add("inbox", project=project, text=task["text"][:200], source=task["from"])
        self.running_job = {"inbox": task}
        self.manager.send(f"(This request came from {task['from']}, another app of the user's; nobody is watching, "
                          "so don't ask questions: do it and summarize.) " + task["text"])
        return task

    def last_answer(self) -> str:
        said = [e for e in self.feed.since(self.manager.chat_start) if e["type"] == "manager"]
        return said[-1]["text"] if said else ""

    # -- plan balancing: lean on whichever plan has more room left ----------------
    def _used(self, plan: str) -> float:
        data = self.usage.snapshot().get(plan) or {}
        if not data.get("ok"):
            return 0
        return max([float(w.get("used", 0)) for w in data.get("windows", [])] or [0])

    def plan_bench(self) -> list[str]:
        """Who rests because their plan is (nearly) used up: GPT employees once the ChatGPT plan is
        out, and Fable once the Claude plan is 90% used, so he can't eat what's left of it."""
        import tomllib
        try:
            raw = tomllib.loads(self.team_file.read_text(encoding="utf-8"))
        except Exception:
            return []
        out = []
        if self._used("codex") >= 99:
            out += [a["name"] for a in raw.get("agents", []) if a.get("cli", [""])[:1] == ["codex"]]
        if self._used("claude") >= 90:
            out += [a["name"] for a in raw.get("agents", []) if "claude-fable-5-2" in a.get("cli", [])]
        return out

    def plan_balance(self) -> str:
        claude, codex = self._used("claude"), self._used("codex")
        if claude >= 85 and codex < 85:
            return (f" The Claude plan is {claude:.0f}% used up: prefer GPT employees for jobs they can do, "
                    "save the Claude employees for what really needs them, and don't bring in Fable.")
        if codex >= 85 and claude < 85:
            return (f" The ChatGPT plan is {codex:.0f}% used up: prefer Claude employees for jobs they can do.")
        return ""

    def _before_turn(self, text: str) -> None:
        try:
            apart.check()     # the team can use GitHub on its own: as QoreBit's account or not at all
        except Exception:
            pass
        self.handbook.sync(self.settings.get("project", ""))   # before the snapshot, so it isn't the team's change
        self.chats.stash(self.settings.get("project", ""), self.manager)   # shows up in Recents right away
        self.turn_before = self.checkpoints.snapshot(self.settings.get("project", ""), "Before: " + text[:150])

    def _on_event(self, ev: dict) -> None:
        if ev["type"] == "manager" and not ev.get("restored") and not ev.get("meeting"):
            self._note_decisions(ev)
        if ev.get("meeting"):
            self._meeting_event(ev)
        if ev["type"] == "job_done" and not ev.get("restored"):
            self.history.add("job", agent=ev.get("agent"), ok=bool(ev.get("ok")), seconds=ev.get("seconds"),
                             cost=self.seat_costs().get(ev.get("agent"), 0), project=self.settings.get("project", ""))

    def seat_costs(self) -> dict:
        try:
            return {s.name: s.cost for s in cfg.load(self.team_file).workers}
        except Exception:
            return {}

    def _autosave(self, project: str, message: str) -> None:
        if not (project and self.settings.get("autosave", True)):
            return
        said = self.github.save_now_blocking(project, message)
        if said:
            self.feed.add("saved", text=said, url=self.github.snapshot().get("url", ""))
            if not said.startswith("Auto-save to GitHub didn't work"):
                self.history.add("save", project=project)

    def _after_turn(self, text: str, ok: bool) -> None:
        self.usage.refresh(force=True)
        if self.manager.claude_on_break():
            snap = self.usage.snapshot()
            data = snap.get("claude") or {}
            if data.get("ok") and snap.get("checked", 0) > self.settings.get("claude_break_from", 0) + 60 \
                    and all(w.get("used", 100) < 95 for w in data.get("windows", [])):
                self.end_claude_break()
        project = self.settings.get("project")
        self.chats.stash(project, self.manager)
        self.history.add("task", ok=ok, project=project or "", text=text[:300])
        words = " ".join(text.split())
        message = "QoreBit: " + (words[:70] + ("…" if len(words) > 70 else ""))
        before, after = self.turn_before, self.checkpoints.snapshot(project or "", "After: " + text[:150])
        files = self.checkpoints.changes(project or "", before, after)
        safe = bool(self.settings.get("safe_mode"))
        if files:
            self.feed.add("changes", before=before, after=after, files=files[:200], count=len(files),
                          added=sum(f["add"] for f in files), removed=sum(f["del"] for f in files),
                          safe=safe, message=message)
        if ok and not (safe and files):
            self._autosave(project, message)
        self.sync.soon()
        for m in self.history.new_milestones():
            self.feed.add("milestone", **m)
        job, self.running_job = self.running_job, None
        if job and job.get("inbox"):
            self.inbox.finish(job["inbox"], ok, self.last_answer(), len(files), project or "")
        self.notify_done(text, ok, len(files), scheduled=bool(job))

    def notify_done(self, text: str, ok: bool, changed: int, scheduled: bool = False) -> None:
        if not (self.settings.get("notify_phone") and self.settings.get("notify_topic")):
            return
        lead = cfg.personas().get("manager", {}).get("nickname", "Atlas")
        what = " ".join(text.split())
        if what.startswith("(Scheduled job"):
            what = what.split(") ", 1)[-1]
        title = ("Scheduled job" if scheduled else lead) + (" finished" if ok else " stopped")
        notify.send(self.settings["notify_topic"], title,
                    what[:120] + (f" ({changed} file{'s' if changed != 1 else ''} changed)" if changed else ""))

    def new_project(self, body: dict) -> dict:
        kind = str(body.get("template", "blank"))
        if kind not in starters.TEMPLATES:
            raise ValueError("Pick a kind of project.")
        name = str(body.get("name", "")).strip() or starters.TEMPLATES[kind]["title"]
        folder = starters.new_folder(projects_dir(), name)
        self.set_project(str(folder))
        prompt = starters.TEMPLATES[kind]["prompt"]
        if prompt:
            self.manager.send(prompt.format(name=name) + starters.DONE)
        return {"project": str(folder), "projects": self.projects(), "started": bool(prompt)}

    def action(self, body: dict) -> dict:
        what = str(body.get("what", ""))
        if what not in starters.ACTIONS:
            raise ValueError("Unknown action.")
        text = starters.ACTIONS[what].format(topic=str(body.get("topic", "")).strip()[:500] or "what we should do next",
                                             repo=str(body.get("repo", "")).strip()[:200] or "this project")
        self.manager.send(text)
        return {"ok": True}

    def undo(self, body: dict) -> dict:
        if self.manager.busy:
            raise ValueError("Wait until the team is done (or press Stop), then undo.")
        project = self.settings.get("project", "")
        before, after = str(body.get("before", "")), str(body.get("after", ""))
        touched = self.checkpoints.restore(project, before, after)
        self.history.add("undo", project=project)
        self.feed.add("undone", after=after, count=len(touched))
        self._autosave(project, "QoreBit: undid the last change")
        for m in self.history.new_milestones():
            self.feed.add("milestone", **m)
        return {"ok": True, "count": len(touched)}

    def keep(self, body: dict) -> dict:
        self.feed.add("kept", after=str(body.get("after", "")))
        self._autosave(self.settings.get("project", ""), str(body.get("message") or "QoreBit: kept the team's changes"))
        return {"ok": True}

    def _claude_resets(self) -> float | None:
        """When the Claude plan that ran out resets, from the plan usage meter."""
        self.usage.refresh(force=True)
        time.sleep(8)
        data = self.usage.snapshot().get("claude") or {}
        full = [w.get("resets") for w in data.get("windows", []) if w.get("used", 0) >= 99 and w.get("resets")]
        return max(full) if full else None

    def end_claude_break(self) -> None:
        self.settings["claude_break_until"] = 0
        self.save()
        boss = cfg.personas().get("manager", {}).get("nickname", "Atlas")
        self.feed.add("notice", text=f"{boss} is back and running the team again.")

    def fire(self, body: dict) -> dict:
        """Takes employees off the team (fire) or brings them back (rehire). Give one employee's
        name, or an app to fire or rehire everyone it brings. Nobody else is affected."""
        by_app = self.people_by_app()
        if body.get("app"):
            people = by_app.get(str(body["app"]), [])
        else:
            people = [p for ps in by_app.values() for p in ps if p["name"] == str(body.get("name", ""))]
        if not people:
            raise ValueError("Nobody to fire there.")
        fired, firing = set(self.settings.get("fired", [])), body.get("fire", True) is not False
        names = {p["name"] for p in people}
        fired = fired | names if firing else fired - names
        self.settings["fired"] = sorted(fired)
        self.save()
        who = ", ".join(p["nickname"] for p in people)
        self.feed.add("notice", text=(f"You let {who} go. Everyone else stays on the team." if firing
                                      else f"{who} {'is' if len(people) == 1 else 'are'} back on the team."))
        return {"team": self.team()}

    def check_hires(self, team: dict) -> None:
        """Welcomes employees who just became available (their AI was installed). They join the
        team in the position they're best at; nobody is replaced."""
        here = [e["name"] for e in team.get("employees", [])]
        if "hired" not in self.settings:     # first start: everyone already here is on the team
            self.settings["hired"] = here
            self.save()
            return
        new = [e for e in team.get("employees", []) if e["name"] not in self.settings["hired"]]
        if not new:
            return
        boss = team.get("manager", {}).get("nickname", "Atlas")
        for e in new:
            self.feed.add("hired", name=e["name"], nickname=e["nickname"], title=e["title"], look=e["look"],
                          about=e["about"], by=boss)
        self.settings["hired"] = sorted(set(self.settings["hired"]) | {e["name"] for e in new})
        self.save()

    def _install_and_quit(self, installer: Path) -> None:
        time.sleep(1.2)  # let the window show "Restarting…"
        self.quit()
        run_installer_after_exit(installer, self.home / "update.log")

    def quit(self) -> None:
        self.manager.stop()
        self.preview.stop()
        self.chats.stash(self.settings.get("project", ""), self.manager)
        if self.sync.account:      # what you did here is on your other computers too (give it a few seconds)
            t = threading.Thread(target=self.sync.run_once, daemon=True)
            t.start()
            t.join(timeout=25)
        for name in list(self.signins.procs):
            self.signins.cancel(name)
        if self.window is not None and self.window.poll() is None:
            self.window.terminate()
        close_windows(self.home)
        self.quit_event.set()

    def save(self) -> None:
        self.settings_file.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")

    # -- views --------------------------------------------------------------------
    def team(self) -> dict:
        try:
            conf = cfg.load(self.team_file)
        except Exception as e:
            return {"error": f"team.toml has a problem: {e}", "employees": [], "skipped": []}
        bench, fired = set(self.settings.get("bench", [])), set(self.settings.get("fired", []))
        employees = [{"name": s.name, "nickname": s.display, "title": s.title, "personality": s.personality,
                      "look": s.look, "about": s.about, "cost": s.cost, "plan": s.plan,
                      "app": s.cli[0] if s.cli else (s.provider.name if s.provider else ""),
                      "read_only": s.read_only, "on_break": s.name in bench} for s in conf.workers
                     if s.name not in fired]
        standin = self.manager.leader() == "codex"
        if standin:  # Claude's plan is out of usage: its people rest until it resets
            for e in employees:
                if e["app"] == "claude":
                    e["on_break"], e["plan_break"] = True, True
        resting = set(self.plan_bench())
        for e in employees:
            if e["name"] in resting:
                e["on_break"], e["plan_break"] = True, True
        employees.sort(key=lambda e: e["on_break"])  # keeps cheapest-first within each group
        return {"employees": employees, "skipped": conf.skipped, "file": str(self.team_file),
                "manager": cfg.personas().get("manager", {}), "by_app": self.people_by_app(),
                "fired": sorted(fired), "custom": self.custom_names(), "backup": cfg.personas().get("manager_backup", {}),
                "leader": "codex" if standin else "claude",
                "claude_break_until": float(self.settings.get("claude_break_until") or 0) if standin else 0}

    def custom_names(self) -> list[str]:
        import tomllib
        f = self.home / "custom_agents.toml"
        try:
            return [a["name"] for a in tomllib.loads(f.read_text(encoding="utf-8")).get("agents", [])] if f.exists() else []
        except Exception:
            return []

    def reload_team(self) -> None:
        self.team_file = team_file(self.home)
        self.manager.team_file = self.team_file

    def people_by_app(self) -> dict:
        """Who each AI app brings to the team (installed or not), for the Hire screen."""
        import tomllib
        try:
            raw = tomllib.loads(self.team_file.read_text(encoding="utf-8"))
        except Exception:
            return {}
        people, out = cfg.personas(), {}
        for a in raw.get("agents", []):
            if not a.get("cli"):
                continue
            p = {**people.get(a["name"], {}), **{k: a[k] for k in cfg.PERSONA_KEYS if k in a}}
            out.setdefault(a["cli"][0], []).append({
                "name": a["name"], "nickname": p.get("nickname") or a["name"],
                "title": p.get("title") or cfg.position_for(a.get("about", "")),
                "look": p.get("look") or cfg.default_look(a["name"]), "about": a.get("about", "")})
        return out

    def state(self) -> dict:
        if self.apps_cache is None:
            self.apps_cache = apps.all_status(self.signins.done)
        team = self.team()
        self.check_hires(team)
        self.usage.refresh()
        return {"settings": self.settings, "efforts": EFFORTS, "busy": self.manager.busy,
                "team": team, "apps": self.apps_cache, "usage": self.usage.snapshot(), "installs": self.installer.snapshot(),
                "projects": self.projects(), "report": self.history.daily_report(), "chats": self.chat_list(), **self.meeting_state(), "run": self.run, "published": self.publisher.info(self.settings.get("project", "")), "inbox": str(self.inbox.inbox), "templates": {k: {"title": v["title"], "about": v["about"]} for k, v in starters.TEMPLATES.items()}, "windows": WINDOWS, "autostart_supported": autostart.supported(), "data_dir": str(self.home), "update": self.updater.snapshot(), "sync": self.sync.snapshot()}

    # -- actions ------------------------------------------------------------------
    def set_project(self, path: str) -> dict:
        folder = Path(os.path.expandvars(os.path.expanduser(path.strip().strip('"')))).resolve()
        if not folder.is_dir():
            raise ValueError(f"{folder} isn't a folder.")
        if self.manager.busy:
            raise ValueError("Wait for the manager to finish (or press Stop) before switching projects.")
        old = self.settings.get("project")
        if old and str(folder) != old:  # each project keeps its own chat
            self.preview.stop()
            self.chats.stash(old, self.manager)
            self.manager.new_chat()
            self.chats.restore(str(folder), self.manager)
        self.settings["project"] = str(folder)
        self.settings["recent"] = [str(folder)] + [r for r in self.settings.get("recent", []) if r != str(folder)][:11]
        self.save()
        key = next((k for p, k in self.sync.places.away.items() if Path(p).resolve() == folder), "")
        if key:        # a project from another computer just arrived here: its chats follow
            self.chats.relink(key, str(folder))
            if not self.manager.session_id and not self.chats.current(str(folder)):
                self.chats.restore(str(folder), self.manager)
        threading.Thread(target=self.github.update_quietly, args=(str(folder),), daemon=True).start()
        return {"project": str(folder), "projects": self.projects()}

    def _save_download(self, title: str, text: str, suffix: str = "") -> Path:
        """Writes a .md file to Downloads (shown in Explorer on Windows)."""
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", title)
        name = (" ".join(name.split())[:70].rstrip(" .") or "QoreBit") + suffix
        downloads = Path.home() / "Downloads"
        target = (downloads if downloads.is_dir() else self.home) / f"{name}.md"
        target.write_text(text, encoding="utf-8")
        if WINDOWS:
            subprocess.Popen(["explorer", "/select,", str(target)])
        return target

    # -- the handbook ------------------------------------------------------------------------
    def handbook_state(self) -> dict:
        project = self.settings.get("project", "")
        return {"rules": [{**r, "scope": "project" if r.get("project") else "all"} for r in self.handbook.for_project(project)],
                "decisions": self.decisions.listing(project)}

    def _rules_changed(self) -> dict:
        if not self.manager.busy:      # while the team works, it's written at the start of the next job
            self.handbook.sync(self.settings.get("project", ""))
        return self.handbook_state()

    # -- team meetings -------------------------------------------------------------------
    def _note_decisions(self, ev: dict) -> None:
        """Big choices Atlas wrote down ("Decision: … Why: …") go into the project's decision history."""
        project = self.settings.get("project", "")
        for what, why in from_text(ev.get("text", "")):
            self.decisions.add(project, what, why, "meeting" if ev.get("meeting") else "chat", ev.get("meeting") or "")
            ev.setdefault("decided", []).append(what)

    def _meeting_event(self, ev: dict) -> None:
        mid = ev["meeting"]
        self.meetings.record(ev, self.run)
        if ev["type"] == "manager":
            m = self.meetings.get(mid)
            if m and m.get("status") == "concluded" and m.get("resolution"):
                why = re.search(r"^[\s>*_#-]*why\**\s*:\**\s*(.+)$", ev.get("text", ""), re.I | re.M)
                self.decisions.add(m.get("project", ""), m["resolution"], why.group(1).strip("* ") if why else "",
                                   "meeting", "meeting:" + mid + ":" + m.get("topic", "")[:80])
        if ev["type"] not in ("you", "manager", "job_done"):
            return
        who = self.team_names()
        if ev["type"] == "you":
            self.meetings.remember(mid, "The user", ev.get("text", ""))
        elif ev["type"] == "manager":
            self.meetings.remember(mid, who.get("manager", "Atlas") + " (manager)", ev.get("text", ""))
        elif ev.get("ok"):
            report = str(ev.get("report", ""))
            m = re.search(r"^[\s>*_#-]*summary\s*[:\-]\**\s*(.+)$", report, re.I | re.M)
            self.meetings.remember(mid, who.get(ev.get("agent"), ev.get("agent") or "A teammate"),
                                   (m.group(1) if m else report)[:1200])

    def team_names(self) -> dict:
        team = self.team()
        names = {e["name"]: f'{e["nickname"]} ({e["name"]})' for e in team.get("employees", [])}
        names["manager"] = team.get("manager", {}).get("nickname", "Atlas")
        return names

    def _room(self, m: dict) -> dict:
        return {"id": m["id"], "session_id": m.get("session_id"), "log_dir": m.get("log_dir"),
                "notes": str(self.meetings.notes_path(m["id"]))}

    def _open_meeting(self, mid: str | None = None) -> dict:
        m = self.meetings.get(mid) if mid else self.meetings.current(self.settings.get("project", ""))
        if not m:
            raise ValueError("There's no meeting open. Start one first.")
        if m.get("project") != self.settings.get("project"):
            raise ValueError("This meeting belongs to another project. Switch to that project to continue it.")
        if self.manager.busy:
            raise ValueError("The team is busy. Wait for them to finish, or press Stop.")
        return m

    def meeting_start(self, body: dict) -> dict:
        project = self.settings.get("project", "")
        if not project:
            raise ValueError("Choose a project first.")
        if self.manager.busy:
            raise ValueError("The team is busy. Wait for them to finish, or press Stop.")
        people = [str(p) for p in body.get("people") or []]
        m = self.meetings.start(project, str(body.get("topic", "")), str(body.get("goal", "")), people)
        self.manager.send(self.meetings.start_prompt(m), shown=m["topic"] + (f"\n\nGoal: {m['goal']}" if m["goal"] else ""),
                          room=self._room(m))
        return self.meeting_state()

    def meeting_say(self, body: dict) -> dict:
        text = str(body.get("text", "")).strip()
        if not text:
            raise ValueError("Say something first.")
        m = self._open_meeting()
        if m.get("status") != "open":
            raise ValueError("This meeting is concluded. Reopen it to keep talking.")
        self.manager.send(self.meetings.say_prompt(m, text), shown=text, room=self._room(m))
        return self.meeting_state()

    def meeting_conclude(self, body: dict) -> dict:
        m = self._open_meeting()
        if m.get("status") != "open":
            raise ValueError("This meeting is already concluded.")
        text = str(body.get("text", "")).strip()
        self.meetings.set_status(m["id"], "concluding")
        try:
            self.manager.send(self.meetings.conclude_prompt(m, text), shown=text or "Let's conclude the meeting.",
                              room=self._room(m))
        except Exception:
            self.meetings.set_status(m["id"], "open")
            raise
        return self.meeting_state()

    def meeting_state(self) -> dict:
        return {"meeting": self.meetings.current(self.settings.get("project", "")),
                "meetings": self.meetings.listing(self.settings.get("project", ""))}

    def chat_list(self) -> dict:
        return {"list": self.chats.listing(), "current": self.chats.current(self.settings.get("project", "")) or "",
                "folders": self.chats.folders}

    def open_chat(self, chat_id: str) -> dict:
        chat = self.chats.chats.get(chat_id)
        if not chat:
            raise ValueError("That chat isn't there anymore.")
        current = self.settings.get("project", "")
        if chat_id == self.chats.current(current):
            return {"chats": self.chat_list(), "project": current}
        if self.manager.busy:
            raise ValueError("The team is still working in this chat. Wait until they're done (or press Stop), "
                             "then switch.")
        project = chat["project"]
        if not Path(project).is_dir():
            key = chat.get("key") or self.sync.places.key(project)
            found = self.sync.places.path(key, fresh=True) if key else ""
            if found and Path(found).is_dir():
                self.chats.relink(key, found)
                project = found
            elif key.startswith("gh:"):
                return {"need_repo": key[3:], "name": key[3:].split("/")[-1], "chats": self.chat_list()}
            else:
                where = self.sync.snapshot()["others"].get(sync_mod.Places.computer(key), {}).get("name")
                raise ValueError(f"This chat's project ({Path(project).name}) is on " +
                                 (f"your other computer ({where})" if where else "another computer") +
                                 " and isn't saved to GitHub yet. On that computer, open it and press Save to GitHub; "
                                 "then it can come here.")
        self.chats.stash(current, self.manager)
        self.manager.new_chat()
        if project != current:
            self.preview.stop()
            self.settings["project"] = project
            self.settings["recent"] = [project] + [r for r in self.settings.get("recent", []) if r != project][:11]
            self.save()
        self.chats.restore(project, self.manager, chat_id)
        return {"chats": self.chat_list(), "project": project, "projects": self.projects()}

    def projects(self) -> list[dict]:
        """The projects you've worked in, newest first, with the GitHub project each is saved to."""
        out = []
        for p in self.settings.get("recent", []):
            if Path(p).is_dir():
                out.append({"path": p, "name": Path(p).name or p, "repo": repo_of(p),
                            "chat": self.chats.has_chat(p)})
        return out

    def browse(self) -> dict:
        if not WINDOWS:
            return {"path": None, "message": "Type or paste the folder path."}
        out = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", BROWSE_PS], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", creationflags=apps.NO_WINDOW)
        return {"path": out.stdout.strip() or None}

    def open_path(self, what: str) -> dict:
        target = {"team": self.team_file, "project": self.settings.get("project"),
                  "logs": self.home / "runs", "data": self.home}.get(what)
        if not target:
            raise ValueError("Nothing to open.")
        target = Path(target)
        if what == "logs":
            target.mkdir(parents=True, exist_ok=True)
        if WINDOWS:
            if what == "team":
                subprocess.Popen(["notepad.exe", str(target)])
            else:
                os.startfile(str(target))  # noqa: S606 - opens Explorer on our own folder
            return {"opened": str(target)}
        return {"opened": None, "path": str(target)}

    def post(self, path: str, body: dict) -> dict:
        if path == "/api/chat":
            text = str(body.get("text", "")).strip()
            if not text:
                raise ValueError("Type a message first.")
            self.manager.send(text)
            return {"ok": True}
        if path == "/api/stop":
            self.manager.stop()
            return {"ok": True}
        if path == "/api/new":
            project = self.settings.get("project", "")
            self.chats.stash(project, self.manager)       # the old chat stays in Recents
            self.manager.new_chat()
            self.chats.start_new(project)
            return {"ok": True, "chats": self.chat_list()}
        if path == "/api/chats":
            return {"chats": self.chat_list()}
        if path == "/api/chat/open":
            return self.open_chat(str(body.get("id", "")))
        if path == "/api/chat/rename":
            self.chats.rename(str(body.get("id", "")), str(body.get("title", "")))
            return {"chats": self.chat_list()}
        if path == "/api/chat/delete":
            cid = str(body.get("id", ""))
            if cid == self.chats.current(self.settings.get("project", "")):
                if self.manager.busy:
                    raise ValueError("The team is working in this chat. Wait or press Stop, then delete it.")
                self.manager.new_chat()
            self.chats.delete(cid)
            return {"chats": self.chat_list()}
        if path == "/api/project":
            return self.set_project(str(body.get("path", "")))
        if path == "/api/browse":
            return self.browse()
        if path == "/api/settings":
            if body.get("model") in MANAGER_MODELS:
                self.settings["model"] = body["model"]
            if body.get("effort") in EFFORTS:
                self.settings["effort"] = body["effort"]
            if "autosave" in body:
                self.settings["autosave"] = bool(body["autosave"])
            for key in ("safe_mode", "ask_first", "quality_check"):
                if key in body:
                    self.settings[key] = bool(body[key])
            if "notify_phone" in body:
                self.settings["notify_phone"] = bool(body["notify_phone"])
                if self.settings["notify_phone"] and not self.settings.get("notify_topic"):
                    self.settings["notify_topic"] = notify.new_topic()
            if body.get("notify_test") and self.settings.get("notify_topic"):
                notify.send(self.settings["notify_topic"], "QoreBit", "Notifications work. Your team will ping you here.")
            if "autostart" in body:
                self.settings["autostart"] = bool(body["autostart"])
                autostart.apply(self.settings["autostart"])
            self.save()
            return {"settings": self.settings}
        if path == "/api/apps/refresh":
            self.apps_cache = apps.all_status(self.signins.done)
            team = self.team()
            self.check_hires(team)
            return {"apps": self.apps_cache, "team": team}
        if path == "/api/usage":
            self.usage.refresh(force=bool(body.get("force")))
            return {"usage": self.usage.snapshot()}
        if path == "/api/sync":
            return {"sync": self.sync.snapshot(), "github": self.github.status(None)}
        if path == "/api/sync/on":
            return {"sync": self.sync.turn_on(str(body.get("account", "")))}
        if path == "/api/sync/off":
            return {"sync": self.sync.turn_off()}
        if path == "/api/sync/now":
            if not self.sync.account:
                raise ValueError("Turn on sync first.")
            self.sync.soon()
            return {"sync": self.sync.snapshot()}
        if path == "/api/github/status":
            return {"github": self.github.status(self.settings.get("project"))}
        if path == "/api/github/install":
            self.github.install_tools()
            return {"ok": True}
        if path == "/api/github/switch":
            return {"message": self.github.switch(str(body.get("user", ""))),
                    "github": self.github.status(self.settings.get("project"))}
        if path == "/api/github/signout":
            return {"message": self.github.sign_out(str(body.get("user", ""))),
                    "github": self.github.status(self.settings.get("project"))}
        if path == "/api/github/signin":
            return {"message": self.github.sign_in(self.signins)}
        if path == "/api/github/repos":
            return {"repos": self.github.repos()}
        if path == "/api/github/clone":
            self.github.clone(str(body.get("repo", "")))
            return {"ok": True}
        if path == "/api/github/connect":
            self.github.connect(self.settings.get("project", ""), str(body.get("name", "")),
                                private=body.get("private", True) is not False)
            return {"ok": True}
        if path == "/api/github/save":
            self.github.save(self.settings.get("project", ""), str(body.get("message", "")))
            return {"ok": True}
        if path == "/api/github/open":
            url = str(body.get("url", ""))
            if not (url.startswith("https://github.com/") or re.match(r"https://[A-Za-z0-9-]+\.github\.io/", url)):
                raise ValueError("Not a GitHub address.")
            webbrowser.open(url)
            return {"ok": True}
        if path == "/api/apps/install":
            name = str(body.get("app"))
            if name not in apps.APPS:
                raise ValueError("Unknown app.")
            self.installer.start(name)
            return {"ok": True}
        if path == "/api/apps/signin":
            name = str(body.get("app"))
            if name not in apps.APPS:
                raise ValueError("Unknown app.")
            return {"message": apps.sign_in(name, self.signins, self.home)}
        if path == "/api/signin/send":
            self.signins.send(str(body.get("name", "")), str(body.get("text", "")))
            return {"ok": True}
        if path == "/api/signin/open":
            url = self.signins.snapshot().get(str(body.get("name", "")), {}).get("url", "")
            if not url.startswith("https://"):
                raise ValueError("There's no sign-in page to open.")
            import webbrowser
            webbrowser.open(url)
            return {"ok": True}
        if path == "/api/signin/cancel":
            self.signins.cancel(str(body.get("name", "")))
            return {"ok": True}
        if path == "/api/open":
            return self.open_path(str(body.get("what")))
        if path == "/api/manager/back":
            self.end_claude_break()
            return {"team": self.team()}
        if path == "/api/project/new":
            return self.new_project(body)
        if path == "/api/chat/export":    # the chat as a readable file in Downloads
            chat = self.chats.chats.get(str(body.get("id", "")))
            if not chat:
                raise ValueError("That chat doesn't exist any more.")
            boss = self.team().get("manager", {}).get("nickname", "Atlas")
            lines = [f"# {chat.get('title') or 'Chat'}", "",
                     f"Project: {Path(chat['project']).name} · {time.strftime('%d %B %Y, %H:%M', time.localtime(chat.get('t', time.time())))}", ""]
            for m in chat.get("messages", []):
                lines += [f"**{'You' if m.get('type') == 'you' else boss}:**", "", str(m.get("text", "")).strip(), ""]
            target = self._save_download(chat.get("title") or "Chat", "\n".join(lines), " - QoreBit chat")
            return {"saved": str(target)}
        if path == "/api/chat/folder":    # the project folder a chat belongs to
            chat = self.chats.chats.get(str(body.get("id", "")))
            folder = Path(chat["project"]) if chat else None
            if not folder or not folder.is_dir():
                raise ValueError("That chat's project folder isn't on this PC any more.")
            if WINDOWS:
                os.startfile(str(folder))  # noqa: S606 - a project folder the user chose
            return {"opened": str(folder)}
        if path == "/api/chat/pin":       # folder: "" = Pinned, a folder's id, or null to unpin
            folder = body.get("folder")
            self.chats.pin(str(body.get("id", "")), None if folder is None else str(folder), body.get("before"))
            return {"chats": self.chat_list()}
        if path == "/api/folder/new":
            f = self.chats.new_folder(str(body.get("name", "")))
            if body.get("chat"):
                self.chats.pin(str(body["chat"]), f["id"])
            return {"chats": self.chat_list(), "folder": f}
        if path == "/api/folder/rename":
            self.chats.rename_folder(str(body.get("id", "")), str(body.get("name", "")))
            return {"chats": self.chat_list()}
        if path == "/api/folder/move":
            self.chats.move_folder(str(body.get("id", "")), body.get("before"))
            return {"chats": self.chat_list()}
        if path == "/api/folder/delete":
            self.chats.delete_folder(str(body.get("id", "")))
            return {"chats": self.chat_list()}
        if path == "/api/meeting/start":
            return self.meeting_start(body)
        if path == "/api/meeting/say":
            return self.meeting_say(body)
        if path == "/api/meeting/conclude":
            return self.meeting_conclude(body)
        if path == "/api/meetings":
            return self.meeting_state()
        if path == "/api/meeting/open":     # show a meeting (none: back to the list of meetings)
            mid = str(body.get("id") or "") or None
            if mid and not self.meetings.get(mid):
                raise ValueError("Unknown meeting.")
            self.meetings.set_current(mid)
            return self.meeting_state()
        if path == "/api/meeting/export":   # the meeting report as a readable file in Downloads
            title, text = self.meetings.report(str(body.get("id", "")), self.team_names())
            return {"path": str(self._save_download(title, text, " - QoreBit meeting report"))}
        if path == "/api/meeting/reopen":
            m = self._open_meeting(str(body.get("id", "")))
            self.meetings.set_status(m["id"], "open")
            self.meetings.set_current(m["id"])
            return self.meeting_state()
        if path == "/api/handbook":
            return self.handbook_state()
        if path == "/api/rule/add":
            project = self.settings.get("project", "")
            if body.get("scope") == "project" and not project:
                raise ValueError("Choose a project first.")
            self.handbook.add(str(body.get("text", "")), project if body.get("scope") == "project" else "")
            return self._rules_changed()
        if path == "/api/rule/delete":
            gone = self.handbook.delete(str(body.get("id", "")))
            return {**self._rules_changed(), "removed": gone}
        if path == "/api/rule/restore":
            self.handbook.restore(body.get("rule") or {})
            return self._rules_changed()
        if path == "/api/decisions":
            return {"decisions": self.decisions.listing(self.settings.get("project", ""))}
        if path == "/api/decision/add":
            project = self.settings.get("project", "")
            if not project:
                raise ValueError("Choose a project first.")
            if not str(body.get("decision", "")).strip():
                raise ValueError("Write the decision first.")
            self.decisions.add(project, str(body.get("decision", "")), str(body.get("why", "")), "you")
            return {"decisions": self.decisions.listing(project)}
        if path == "/api/decision/delete":
            project = self.settings.get("project", "")
            self.decisions.delete(project, str(body.get("id", "")))
            return {"decisions": self.decisions.listing(project)}
        if path == "/api/meeting/delete":
            if self.manager.busy and self.meetings.current_id == body.get("id"):
                raise ValueError("The team is busy in this meeting. Wait, or press Stop.")
            self.meetings.delete(str(body.get("id", "")))
            return self.meeting_state()
        if path == "/api/action":
            return self.action(body)
        if path == "/api/attach":
            return {"path": starters.save_attachment(self.settings.get("project", ""), str(body.get("data", "")))}
        if path == "/api/github/explore":
            self.github.explore(str(body.get("repo", "")))
            return {"ok": True}
        if path == "/api/preview":
            project = self.settings.get("project", "")
            if body.get("action") == "start":
                self.preview.start(project)
            elif body.get("action") == "stop":
                self.preview.stop()
            return {"preview": self.preview.info(project)}
        if path == "/api/undo":
            return self.undo(body)
        if path == "/api/keep":
            return self.keep(body)
        if path == "/api/stats":
            return {"stats": self.history.stats(self.seat_costs()), "milestones": self.history.milestones(),
                    "totals": self.history.totals()}
        if path == "/api/report":
            return {"report": self.history.daily_report(force=True)}
        if path == "/api/schedules":
            act = body.get("action")
            if act == "add":
                self.schedules.add(body, self.settings.get("project", ""))
            elif act == "remove":
                self.schedules.remove(str(body.get("id")))
            elif act == "toggle":
                self.schedules.toggle(str(body.get("id")), bool(body.get("enabled")))
            return {"schedules": self.schedules.list(), "presets": PRESETS}
        if path == "/api/employee/brains":
            return {"brains": employees.brains(self.team_file)}
        if path == "/api/employee/create":
            name = employees.create(self.home, body)
            self.reload_team()
            self.history.add("hire", agent=name)
            return {"name": name, "team": self.team()}
        if path == "/api/employee/remove":
            name = str(body.get("name", ""))
            if name not in self.custom_names():
                raise ValueError("Only employees you made yourself can be deleted. Fire the others instead.")
            employees.remove(self.home, name)
            self.reload_team()
            return {"team": self.team()}
        if path == "/api/publish":
            project = self.settings.get("project", "")
            if body.get("action") == "start":
                extra = {}
                if body.get("team_page"):
                    info = self.publisher.info(project)
                    extra["team.html"] = share.build(project, self.team(), self.history.records(),
                                                     info.get("url", ""), "",
                                                     bool(body.get("include_requests")))
                self.publisher.start(project, extra)
                self.history.add("publish", project=project)
                return {"ok": True}
            return {"published": self.publisher.info(project), "plan": self.publisher.preview(project)}
        if path == "/api/share":
            project = self.settings.get("project", "")
            if not project:
                raise ValueError("Open a project first.")
            info = self.publisher.info(project)
            self.share_html = share.build(project, self.team(), self.history.records(), info.get("url", ""),
                                          "", bool(body.get("include_requests")))
            if body.get("save"):
                downloads = Path.home() / "Downloads"
                target = (downloads if downloads.is_dir() else self.home) / f"{Path(project).name} - QoreBit team.html"
                target.write_text(self.share_html, encoding="utf-8")
                if WINDOWS:
                    subprocess.Popen(["explorer", "/select,", str(target)])
                return {"saved": str(target)}
            return {"url": f"/share/{self.share_key}"}
        if path == "/api/inbox/open":
            if WINDOWS:
                os.startfile(str(self.inbox.inbox))  # noqa: S606 - our own folder
            return {"path": str(self.inbox.inbox)}
        if path == "/api/fire":
            return self.fire(body)
        if path == "/api/bench":
            name, bench = str(body.get("name", "")), set(self.settings.get("bench", []))
            bench.add(name) if body.get("on_break") else bench.discard(name)
            self.settings["bench"] = sorted(bench)
            self.save()
            return {"team": self.team()}
        if path == "/api/update/check":
            return {"update": self.updater.check()}
        if path == "/api/update/page":
            webbrowser.open(self.updater.snapshot()["page"])
            return {"ok": True}
        if path == "/api/update/install":
            self.updater.install()
            return {"update": self.updater.snapshot()}
        if path == "/api/ping":
            return {"ok": True}
        raise LookupError(path)


def make_server(app: App, port: int = 0) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # quiet
            pass

        def send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def json(self, code: int, data: dict) -> None:
            self.send(code, json.dumps(data).encode("utf-8"))

        def allowed(self) -> bool:
            host = self.headers.get("Host", "")
            port_ = self.server.server_address[1]
            if host not in (f"127.0.0.1:{port_}", f"localhost:{port_}"):  # blocks DNS-rebinding pages
                return False
            return secrets.compare_digest(self.headers.get("X-Token", ""), app.token)

        def do_GET(self):
            url = urlparse(self.path)
            if url.path in ("/", "/index.html"):
                return self.send(200, (UI / "index.html").read_bytes(), "text/html; charset=utf-8")
            if url.path == "/faces.js":
                return self.send(200, (UI / "faces.js").read_bytes(), "text/javascript; charset=utf-8")
            if url.path == "/icon.svg":
                return self.send(200, (UI / "icon.svg").read_bytes(), "image/svg+xml")
            if url.path.startswith("/assets/"):
                name = url.path.removeprefix("/assets/")
                f = UI / "assets" / name
                kinds = {".woff2": "font/woff2", ".jpg": "image/jpeg", ".svg": "image/svg+xml"}
                if "/" not in name and "\\" not in name and f.suffix in kinds and f.is_file():
                    return self.send(200, f.read_bytes(), kinds[f.suffix])
                return self.json(404, {"error": "not found"})
            if url.path == f"/share/{app.share_key}":
                host, port_ = self.headers.get("Host", ""), self.server.server_address[1]
                if host not in (f"127.0.0.1:{port_}", f"localhost:{port_}") or not app.share_html:
                    return self.send(404, b"Not found", "text/plain")
                return self.send(200, app.share_html.encode("utf-8"), "text/html; charset=utf-8")
            if url.path.startswith("/preview/"):
                host, port_ = self.headers.get("Host", ""), self.server.server_address[1]
                key, _, rel = url.path.removeprefix("/preview/").partition("/")
                from urllib.parse import unquote
                got = app.preview.file(app.settings.get("project", ""), key, unquote(rel)) \
                    if host in (f"127.0.0.1:{port_}", f"localhost:{port_}") else None
                if not got:
                    return self.send(404, b"Not found", "text/plain")
                return self.send(200, got[0], got[1])
            if not self.allowed():
                return self.json(403, {"error": "forbidden"})
            app.last_ping = time.time()
            try:
                if url.path == "/api/state":
                    return self.json(200, app.state())
                if url.path == "/api/events":
                    since = int(parse_qs(url.query).get("since", ["0"])[0])
                    return self.json(200, {"events": app.feed.since(since), "busy": app.manager.busy,
                                           "installs": app.installer.snapshot(),
                                           "update": app.updater.snapshot(),
                                           "usage": app.usage.snapshot(),
                                           "github_job": app.github.snapshot(),
                                           "signins": app.signins.snapshot()})
            except Exception as e:
                return self.json(500, {"error": f"{type(e).__name__}: {e}"})
            return self.json(404, {"error": "not found"})

        def do_POST(self):
            if not self.allowed():
                return self.json(403, {"error": "forbidden"})
            app.last_ping = time.time()
            try:
                limit = 20_000_000 if self.path.startswith("/api/attach") else 2_000_000
                length = min(int(self.headers.get("Content-Length", 0)), limit)
                body = json.loads(self.rfile.read(length) or b"{}")
                return self.json(200, app.post(urlparse(self.path).path, body))
            except LookupError:
                return self.json(404, {"error": "not found"})
            except (ValueError, RuntimeError) as e:
                return self.json(400, {"error": str(e)})
            except Exception as e:
                return self.json(500, {"error": f"{type(e).__name__}: {e}"})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def serve_in_background(app: App, port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    server = make_server(app, port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/#{app.token}"
