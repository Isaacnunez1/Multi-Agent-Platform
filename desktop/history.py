"""What the team has done over time: every task and every job, kept on this PC.

Feeds the employee stats (jobs, success rate, average time, plan cost), their levels and
badges, your milestones and the daily report.
"""

import json
import math
import threading
import time
from pathlib import Path

DAY = 86400

MILESTONES = [
    ("first_task", "First task", "Your team finished its first task.", lambda s: s["tasks"] >= 1),
    ("tasks_10", "Ten tasks", "Ten tasks done. The team's getting into its stride.", lambda s: s["tasks"] >= 10),
    ("tasks_50", "Fifty tasks", "Fifty tasks. That's a real track record.", lambda s: s["tasks"] >= 50),
    ("tasks_100", "One hundred tasks", "A hundred tasks done. Take a bow.", lambda s: s["tasks"] >= 100),
    ("jobs_25", "Busy team", "Your employees have done 25 jobs.", lambda s: s["jobs"] >= 25),
    ("first_save", "Safe and sound", "The first save to GitHub.", lambda s: s["saves"] >= 1),
    ("first_undo", "Second thoughts", "You undid a change. Nothing is ever lost.", lambda s: s["undos"] >= 1),
    ("first_night", "Night shift", "The team worked while you were away.", lambda s: s["scheduled"] >= 1),
    ("first_publish", "Live on the web", "You published your first site.", lambda s: s["publishes"] >= 1),
    ("five_projects", "Portfolio", "Five different projects.", lambda s: s["projects"] >= 5),
    ("team_of_10", "Growing company", "Ten people have done work for you.", lambda s: s["people"] >= 10),
]


def level_of(jobs: int) -> int:
    """1 at the start; 2 after 3 jobs, 3 after 8, 4 after 15, 5 after 24…"""
    return math.isqrt(max(0, jobs) + 1)


class History:
    def __init__(self, home: Path):
        self.file = home / "history.jsonl"
        self.state_file = home / "history_state.json"
        self.lock = threading.Lock()
        try:
            self.state = json.loads(self.state_file.read_text(encoding="utf-8")) if self.state_file.exists() else {}
        except (OSError, ValueError):
            self.state = {}

    def add(self, kind: str, **fields) -> dict:
        rec = {"kind": kind, "t": time.time(), **fields}
        with self.lock:
            try:
                with self.file.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")
            except OSError:
                pass
        return rec

    def records(self, since: float = 0) -> list[dict]:
        out = []
        try:
            with self.file.open(encoding="utf-8") as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if rec.get("t", 0) >= since:
                        out.append(rec)
        except OSError:
            pass
        return out

    def _save_state(self) -> None:
        try:
            self.state_file.write_text(json.dumps(self.state), encoding="utf-8")
        except OSError:
            pass

    # -- employees ------------------------------------------------------------------------
    def stats(self, costs: dict[str, int] | None = None) -> dict:
        """Per employee: jobs, done, success rate, average time, plan cost, level, badges."""
        costs = costs or {}
        recs = [r for r in self.records() if r["kind"] == "job"]
        week = time.time() - 7 * DAY
        people: dict[str, dict] = {}
        for r in recs:
            p = people.setdefault(r.get("agent", "?"), {"jobs": 0, "done": 0, "seconds": 0.0, "cost": 0, "week": 0, "last": 0})
            p["jobs"] += 1
            p["done"] += 1 if r.get("ok") else 0
            p["seconds"] += float(r.get("seconds") or 0)
            p["cost"] += int(costs.get(r.get("agent"), r.get("cost") or 0))
            p["week"] += 1 if r.get("ok") and r["t"] >= week else 0
            p["last"] = max(p["last"], r["t"])
        best = max(people.items(), key=lambda kv: (kv[1]["week"], kv[1]["done"]), default=(None, None))[0]
        out = {}
        for name, p in people.items():
            badges = []
            if name == best and people[name]["week"] >= 2:
                badges.append("Most valuable this week")
            if p["jobs"] >= 10 and p["done"] / p["jobs"] >= 0.95:
                badges.append("Rock solid")
            if p["jobs"] >= 5 and p["seconds"] / p["jobs"] < 60:
                badges.append("Speedy")
            out[name] = {"jobs": p["jobs"], "done": p["done"], "rate": round(100 * p["done"] / p["jobs"]),
                         "avg_seconds": round(p["seconds"] / p["jobs"]), "cost": p["cost"], "week": p["week"],
                         "level": level_of(p["done"]), "next_level_at": (level_of(p["done"]) + 1) ** 2 - 1,
                         "badges": badges, "last": p["last"]}
        return out

    # -- milestones -------------------------------------------------------------------------
    def totals(self) -> dict:
        recs = self.records()
        kinds = lambda k: [r for r in recs if r["kind"] == k]  # noqa: E731
        return {"tasks": sum(1 for r in kinds("task") if r.get("ok")), "jobs": len(kinds("job")),
                "saves": len(kinds("save")), "undos": len(kinds("undo")), "scheduled": len(kinds("scheduled")),
                "publishes": len(kinds("publish")), "projects": len({r.get("project") for r in kinds("task")}),
                "people": len({r.get("agent") for r in kinds("job") if r.get("ok")})}

    def new_milestones(self) -> list[dict]:
        """Milestones reached since last asked (each is announced once)."""
        totals, seen, new = self.totals(), set(self.state.get("milestones", [])), []
        for key, title, text, reached in MILESTONES:
            if key not in seen and reached(totals):
                seen.add(key)
                new.append({"key": key, "title": title, "text": text})
        if new:
            self.state["milestones"] = sorted(seen)
            self._save_state()
        return new

    def milestones(self) -> list[dict]:
        seen = set(self.state.get("milestones", []))
        return [{"key": k, "title": t, "text": x, "reached": k in seen} for k, t, x, _ in MILESTONES]

    # -- the daily report ---------------------------------------------------------------------
    def daily_report(self, force: bool = False) -> dict | None:
        """Once a day, on the first open: what happened since the last report."""
        today = time.strftime("%Y-%m-%d")
        if not force and self.state.get("report_day") == today:
            return None
        since = float(self.state.get("report_t") or (time.time() - DAY))
        recs = self.records(since)
        self.state.update(report_day=today, report_t=time.time())
        self._save_state()
        tasks = [r for r in recs if r["kind"] == "task"]
        jobs = [r for r in recs if r["kind"] == "job"]
        if not tasks and not jobs:
            return None
        by_person: dict[str, int] = {}
        for j in jobs:
            if j.get("ok"):
                by_person[j.get("agent", "?")] = by_person.get(j.get("agent", "?"), 0) + 1
        return {"since": since, "tasks": len([t for t in tasks if t.get("ok")]), "failed": len([t for t in tasks if not t.get("ok")]),
                "jobs": len(jobs), "by_person": by_person, "saves": sum(1 for r in recs if r["kind"] == "save"),
                "asks": [t.get("text", "")[:120] for t in tasks if t.get("ok")][-5:],
                "projects": sorted({Path(t.get("project", "")).name for t in tasks if t.get("project")})}
