"""Team meetings: a room of their own, next to the chat.

Each meeting has its own conversation with Atlas (its own session, so the chat and the meeting
never mix), the minutes, and a memory file. The memory holds everything said in the meeting;
the team server hands it to every teammate who is consulted in that meeting, so each of them
remembers the discussion there, and only there. A meeting stays open until the user concludes it.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from pathlib import Path

KEEP_TYPES = ("you", "manager", "tool", "job_start", "job_done", "notice", "error")
MAX_MESSAGES = 600

START = """TEAM MEETING. You chair it; I'm in the room too.
The problem: {topic}
{goal}{people}
How this meeting works:
- Stay on this one problem. If the talk drifts, bring it back. Don't start other work.
- Don't change any files and don't delegate work, unless I explicitly ask for something to be done.
- Use consult to run the discussion. Round 1: each person's view in two or three plain sentences.
  Later rounds: tell them briefly what the others said and ask them to agree, push back or build on it.
- Everything said here is kept as the meeting's memory and given to each teammate you consult in
  this meeting, so you can refer to earlier points briefly instead of repeating them.
- After each round, answer me in exactly this shape, short:
  Where we are: <one or two sentences>
  Open question for you: <one question for me, or "none">
- Never give a final resolution and never end the meeting yourself: it stays open until I conclude it.
  I'll add thoughts and instructions as we go; treat them as part of the meeting.
Start with round 1 now."""

SAY = """(In the team meeting about: {topic})
I say: {text}
Take this into the meeting: consult the people in the room as needed (stay on the problem), then answer
in the "Where we are / Open question for you" shape. Don't conclude the meeting."""

CONCLUDE = """(In the team meeting about: {topic})
I'm concluding the meeting now.{text}
If it really helps, do one short last consult so everyone can give their final position. Then answer in
exactly this shape, nothing before or after it:
Resolution: <the decision, one sentence>
Why: <one sentence>
Next steps:
- <step>
- <step> (at most three)
Votes: <Name: agrees | Name: has a concern, a few words why> (one line, separated by ' · ')"""


def resolution_of(text: str) -> str:
    m = re.search(r"^[\s>*_#-]*resolution\**\s*:\**\s*(.+)$", text or "", re.I | re.M)
    return m.group(1).strip().strip("*").strip() if m else ""


class Meetings:
    def __init__(self, home: Path):
        self.dir = home / "meetings"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.current_id: str | None = None
        try:
            self.current_id = json.loads((self.dir / "current.json").read_text(encoding="utf-8")).get("id")
        except (OSError, ValueError):
            pass
        # A concluded meeting is a report, not a room: the Meetings tab opens on the empty table again.
        # (Also tidies meetings concluded before QoreBit cleared them by itself.)
        m = self.get(self.current_id)
        if self.current_id and (not m or m.get("status") == "concluded"):
            self.set_current(None)

    # -- storage ---------------------------------------------------------------
    def _file(self, mid: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{10}", mid or ""):
            raise ValueError("Unknown meeting.")
        return self.dir / mid / "meeting.json"

    def notes_path(self, mid: str) -> Path:
        return self._file(mid).parent / "memory.md"

    def get(self, mid: str | None) -> dict | None:
        if not mid:
            return None
        try:
            return json.loads(self._file(mid).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def save(self, m: dict) -> None:
        f = self._file(m["id"])
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(m, indent=1), encoding="utf-8")
        tmp.replace(f)

    def set_current(self, mid: str | None) -> None:
        self.current_id = mid
        (self.dir / "current.json").write_text(json.dumps({"id": mid}), encoding="utf-8")

    def current(self, project: str) -> dict | None:
        m = self.get(self.current_id)
        return m if m and m.get("project") == project else None

    def listing(self, project: str) -> list[dict]:
        out = []
        for f in self.dir.glob("*/meeting.json"):
            try:
                m = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if m.get("project") == project:
                row = {k: m.get(k) for k in ("id", "topic", "goal", "status", "created", "t", "resolution", "people")}
                spoke = [e.get("agent") for e in m.get("messages") or [] if e.get("type") == "job_done" and e.get("agent")]
                row["attendees"] = list(dict.fromkeys((m.get("people") or []) + spoke))
                out.append(row)
        return sorted(out, key=lambda m: -(m.get("t") or 0))

    # -- a meeting's life ---------------------------------------------------------------
    def start(self, project: str, topic: str, goal: str = "", people: list[str] | None = None) -> dict:
        topic = " ".join(str(topic).split())[:500]
        if not topic:
            raise ValueError("Say which problem the meeting is about.")
        m = {"id": secrets.token_hex(5), "project": project, "topic": topic, "goal": " ".join(str(goal).split())[:500],
             "people": [str(p) for p in (people or [])][:8], "status": "open", "created": time.time(), "t": time.time(),
             "session_id": None, "log_dir": None, "resolution": "", "messages": []}
        with self.lock:
            self.save(m)
            self.notes_path(m["id"]).write_text(
                f"# Team meeting: {topic}\n" + (f"Goal: {m['goal']}\n" if m["goal"] else "") + "\n", encoding="utf-8")
            self.set_current(m["id"])
        return m

    def start_prompt(self, m: dict) -> str:
        goal = f"What a good outcome looks like: {m['goal']}\n" if m.get("goal") else ""
        people = (f"People in the room (consult these): {', '.join(m['people'])}\n" if m.get("people")
                  else "Pick three or four people with different strengths for the room (cheap and middle tiers "
                       "are fine; never Fable unless I ask), and keep consulting the same people.\n")
        return START.format(topic=m["topic"], goal=goal, people=people)

    def say_prompt(self, m: dict, text: str) -> str:
        return SAY.format(topic=m["topic"], text=text)

    def conclude_prompt(self, m: dict, text: str = "") -> str:
        return CONCLUDE.format(topic=m["topic"], text=f" My last words: {text}" if text.strip() else "")

    def remember(self, mid: str, who: str, text: str) -> None:
        """Adds a line to the meeting's memory (what the team is given in this meeting)."""
        text = " ".join(str(text).split())
        if not text:
            return
        with self.lock:
            with self.notes_path(mid).open("a", encoding="utf-8") as f:
                f.write(f"- {who}: {text[:1500]}\n")

    def record(self, ev: dict, run: str = "") -> None:
        """Keeps a meeting's events (from the feed) so the room can be shown again later."""
        mid = ev.get("meeting")
        if not mid or ev.get("type") not in KEEP_TYPES:
            return
        with self.lock:
            m = self.get(mid)
            if not m:
                return
            keep = {k: v for k, v in ev.items() if k in ("type", "t", "text", "shown", "name", "args", "job", "agent",
                                                         "mode", "ok", "report", "seconds", "backup",
                                                         "handoff")}
            keep["fid"], keep["run"] = ev.get("id"), run
            if isinstance(keep.get("report"), str):
                keep["report"] = keep["report"][:4000]
            m["messages"] = (m.get("messages") or [])[-MAX_MESSAGES + 1:] + [keep]
            m["t"] = time.time()
            if ev["type"] == "manager" and m.get("status") == "concluding":
                res = resolution_of(ev.get("text", ""))
                if res:
                    m["resolution"], m["status"] = res, "concluded"
            self.save(m)

    def report(self, mid: str, names: dict) -> tuple[str, str]:
        """The meeting as a readable document: (title, markdown)."""
        m = self.get(mid)
        if not m:
            raise ValueError("Unknown meeting.")
        who = lambda n: names.get(n, n or "A teammate")
        out = [f"# Meeting report: {m.get('topic', '')}", ""]
        out += [f"{time.strftime('%d %B %Y, %H:%M', time.localtime(m.get('created') or m.get('t') or time.time()))}"
                f" · {'Concluded' if m.get('status') == 'concluded' else 'Still open'}", ""]
        if m.get("goal"):
            out += [f"**Goal:** {m['goal']}", ""]
        final = next((e.get("text", "") for e in reversed(m.get("messages") or [])
                      if e.get("type") == "manager" and resolution_of(e.get("text", ""))), "")
        if final:
            out += ["## Outcome", "", final.strip(), ""]
        out += ["## The discussion", ""]
        for e in m.get("messages") or []:
            t = e.get("type")
            if t == "you":
                out += [f"**You:** {str(e.get('text', '')).strip()}", ""]
            elif t == "manager":
                out += [f"**{who('manager')}:** {str(e.get('text', '')).strip()}", ""]
            elif t == "job_done" and e.get("ok"):
                out += [f"**{who(e.get('agent'))}:** {str(e.get('report', '')).strip()}", ""]
        return m.get("topic") or "Meeting", "\n".join(out)

    def turn_over(self, mid: str, session_id: str | None, log_dir: str | None) -> None:
        with self.lock:
            m = self.get(mid)
            if not m:
                return
            m["session_id"], m["log_dir"] = session_id, log_dir
            if m.get("status") == "concluding":     # concluded without a clear resolution: still concluded
                m["status"] = "concluded"
            self.save(m)
            if m.get("status") == "concluded" and self.current_id == mid:
                self.set_current(None)     # the room empties; the meeting lives on as a report

    def set_status(self, mid: str, status: str) -> dict:
        with self.lock:
            m = self.get(mid)
            if not m:
                raise ValueError("Unknown meeting.")
            m["status"], m["t"] = status, time.time()
            self.save(m)
            return m

    def delete(self, mid: str) -> None:
        import shutil
        with self.lock:
            shutil.rmtree(self._file(mid).parent, ignore_errors=True)
            if self.current_id == mid:
                self.set_current(None)
