"""Scheduled jobs: the team works by itself at set times ("every night, check for bugs").

QoreBit opens when your computer starts, so jobs run whenever the PC is on. A job that was
missed while the PC was off runs once when QoreBit next opens (if it's less than 12 hours late).
"""

import json
import secrets
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

PRESETS = {
    "bugs": "Check this project for bugs: run it and its tests, fix anything that's broken (with a test), and give me a short summary.",
    "deps": "Update this project's dependencies to their latest safe versions, run the tests, and undo any update that breaks something. Short summary please.",
    "tidy": "Tidy up this project: small, safe improvements to the code's readability and structure, no changes in behaviour. Run the tests. Short summary please.",
    "summary": "Write a short progress summary of this project: what changed recently (git log), what's unfinished, and what you'd do next. Don't change any files.",
}
OFTEN = ("daily", "weekdays", "weekly", "hourly")
GRACE = 12 * 3600


def next_after(job: dict, after: datetime) -> datetime:
    """The first time this job is due after `after`."""
    hh, mm = (int(x) for x in str(job.get("time", "02:00")).split(":")[:2])
    if job["often"] == "hourly":
        t = after.replace(minute=mm, second=0, microsecond=0)
        return t if t > after else t + timedelta(hours=1)
    t = after.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if t <= after:
        t += timedelta(days=1)
    for _ in range(8):
        if job["often"] == "daily" or (job["often"] == "weekdays" and t.weekday() < 5) \
                or (job["often"] == "weekly" and t.weekday() == int(job.get("day", 0))):
            return t
        t += timedelta(days=1)
    return t


class Schedules:
    def __init__(self, home: Path):
        self.file = home / "schedules.json"
        self.lock = threading.Lock()
        try:
            self.jobs: list[dict] = json.loads(self.file.read_text(encoding="utf-8")) if self.file.exists() else []
        except (OSError, ValueError):
            self.jobs = []

    def _save(self) -> None:
        self.file.write_text(json.dumps(self.jobs, indent=2), encoding="utf-8")

    def list(self) -> list[dict]:
        now = datetime.now()
        with self.lock:
            return [{**j, "next": next_after(j, now).timestamp()} for j in self.jobs]

    def add(self, body: dict, project: str) -> dict:
        text = str(body.get("text") or PRESETS.get(str(body.get("preset")), "")).strip()
        often = str(body.get("often", "daily"))
        when = str(body.get("time", "02:00"))
        if not text:
            raise ValueError("Say what the team should do.")
        if often not in OFTEN:
            raise ValueError("Pick how often.")
        try:
            hh, mm = (int(x) for x in when.split(":")[:2])
            assert 0 <= hh < 24 and 0 <= mm < 60
        except (ValueError, AssertionError):
            raise ValueError("Pick a time, like 02:00.")
        if not (project and Path(project).is_dir()):
            raise ValueError("Pick a project first: scheduled jobs run in the project that's open now.")
        job = {"id": secrets.token_hex(4), "text": text[:2000], "often": often, "time": f"{hh:02d}:{mm:02d}",
               "day": int(body.get("day", 0)) % 7, "project": project, "enabled": True,
               "created": time.time(), "last_run": time.time()}
        with self.lock:
            self.jobs.append(job)
            self._save()
        return job

    def remove(self, job_id: str) -> None:
        with self.lock:
            self.jobs = [j for j in self.jobs if j["id"] != job_id]
            self._save()

    def toggle(self, job_id: str, enabled: bool) -> None:
        with self.lock:
            for j in self.jobs:
                if j["id"] == job_id:
                    j["enabled"] = enabled
                    j["last_run"] = time.time() if enabled else j["last_run"]
            self._save()

    def due(self, now: float | None = None) -> dict | None:
        """The job that should run now, if any (and marks it as run)."""
        now = now or time.time()
        with self.lock:
            for j in self.jobs:
                if not j.get("enabled", True):
                    continue
                at = next_after(j, datetime.fromtimestamp(j.get("last_run", j["created"]))).timestamp()
                if at <= now:
                    j["last_run"] = now
                    self._save()
                    if now - at <= GRACE and Path(j["project"]).is_dir():
                        return j
        return None
