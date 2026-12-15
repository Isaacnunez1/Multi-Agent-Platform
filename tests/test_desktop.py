"""The desktop app, offline: a fake Claude Code manager drives the real team server,
which hands work to a fake employee app; the window's API shows it all."""

import json
import os
import stat
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
pytestmark = pytest.mark.skipif(os.name == "nt", reason="uses POSIX shell wrappers for the fake apps")

TEAM = """
[[agents]]
name = "Clerk"
about = "cheap edits"
cost = 1
plan = "Claude plan"
cli = ["fakeai", "exec", "-o", "{output_file}", "-"]
stdin = true
"""


@pytest.fixture
def app(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, script in (("fakeai", "fake_ai.py"), ("claude", "fake_claude.py")):
        exe = bin_dir / name
        exe.write_text(f"#!/bin/sh\nexec {sys.executable} {ROOT / 'tests' / script} \"$@\"\n")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    home = tmp_path / "home"
    home.mkdir()
    (home / "team.toml").write_text(TEAM)
    from desktop.server import App, serve_in_background
    a = App(home)
    server, url = serve_in_background(a)
    yield a, url.split("#")[0], a.token, tmp_path
    a.manager.stop()
    server.shutdown()


def call(base, token, path, body=None, host=None):
    headers = {"X-Token": token, "Content-Type": "application/json"}
    if host:
        headers["Host"] = host
    req = urllib.request.Request(base + path.lstrip("/"), headers=headers,
                                 data=None if body is None else json.dumps(body).encode())
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def wait_turn(base, token, since=0, timeout=60):
    deadline, events = time.time() + timeout, []
    while time.time() < deadline:
        new = call(base, token, f"/api/events?since={since + len(events)}")["events"]
        events += new
        if any(e["type"] == "turn_done" for e in new):
            time.sleep(1)  # let the job log tailer catch up
            return events + call(base, token, f"/api/events?since={since + len(events)}")["events"]
        time.sleep(0.2)
    raise AssertionError(f"turn did not finish: {events}")


def test_guarded_api(app):
    _, base, token, _ = app
    assert urllib.request.urlopen(base, timeout=10).status == 200          # the page itself is public
    for kwargs in ({"token": "wrong"}, {"token": token, "host": "evil.example:80"}):
        with pytest.raises(urllib.error.HTTPError) as e:
            call(base, kwargs["token"], "/api/state", host=kwargs.get("host"))
        assert e.value.code == 403


def test_state_setup_and_a_full_turn(app):
    a, base, token, tmp = app
    state = call(base, token, "/api/state")
    assert state["apps"]["claude"]["installed"] and state["apps"]["claude"]["signed_in"]
    assert [e["name"] for e in state["team"]["employees"]] == ["Clerk"]

    with pytest.raises(urllib.error.HTTPError):                         # no project yet
        call(base, token, "/api/chat", {"text": "hi"})
    project = tmp / "project"
    project.mkdir()
    assert call(base, token, "/api/project", {"path": str(project)})["project"] == str(project.resolve())
    assert json.loads((a.home / "settings.json").read_text())["project"] == str(project.resolve())

    call(base, token, "/api/chat", {"text": "write the readme"})
    events = wait_turn(base, token)
    kinds = [e["type"] for e in events]
    assert kinds[0] == "you" and "manager" in kinds and "tool" in kinds, kinds
    start = next(e for e in events if e["type"] == "job_start")
    done = next(e for e in events if e["type"] == "job_done")
    assert start["agent"] == "Clerk" and start["brief"] == "write the readme"
    assert done["ok"] and done["report"] == "Clerk did: write the readme"
    assert (project / "note-Clerk.txt").read_text() == "write the readme\n"   # the employee really worked
    assert next(e for e in events if e["type"] == "turn_done")["ok"]
    assert not any(e["type"] == "error" for e in events), events

    # The next message continues the same conversation.
    n = len(call(base, token, "/api/events?since=0")["events"])
    call(base, token, "/api/chat", {"text": "now the tests"})
    events = wait_turn(base, token, since=n)
    assert any("resumed sess-1" in e.get("text", "") for e in events if e["type"] == "manager")


def test_failure_is_explained(app):
    _, base, token, tmp = app
    call(base, token, "/api/project", {"path": str(tmp)})
    call(base, token, "/api/chat", {"text": "FAIL please"})
    events = wait_turn(base, token)
    error = next(e for e in events if e["type"] == "error")
    assert "out of usage" in error["text"]
    assert not next(e for e in events if e["type"] == "turn_done")["ok"]


def test_selftest_runs():
    import subprocess
    env = dict(os.environ, QOREBIT_HOME=str(Path(os.environ.get("TMPDIR", "/tmp")) / "qorebit-selftest"))
    out = subprocess.run([sys.executable, str(ROOT / "QoreBit.pyw"), "--selftest"], capture_output=True,
                         text=True, timeout=120, env=env)
    assert out.returncode == 0 and "SELFTEST OK" in out.stdout, out.stdout + out.stderr


def test_claude_sign_in_check_tolerates_extra_output():
    from desktop.apps import claude_logged_in
    assert claude_logged_in('{"loggedIn": true, "authMethod": "claude.ai"}') is True
    assert claude_logged_in('Update available: 2.2.0\n{\n  "loggedIn": true\n}\n') is True
    assert claude_logged_in('{"loggedIn": false}') is False
    assert claude_logged_in("Not logged in. Run claude auth login") is False
    assert claude_logged_in("Login method: Claude Max account") is True
    assert claude_logged_in("something unexpected") is None


def test_manager_may_name_employees_any_way(app):
    """Claude may write 'Haiku Clerk "Dot"' or just 'Dot': both reach the same employee."""
    import asyncio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    a, _, _, tmp = app
    (a.home / "team.toml").write_text(TEAM.replace('cost = 1', 'cost = 1\nnickname = "Dot"'))

    async def go():
        params = StdioServerParameters(command=sys.executable, args=[
            str(ROOT / "mcp_server.py"), "--workspace", str(tmp), "--team", str(a.home / "team.toml"),
            "--log-dir", str(tmp / "log")])
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            return [(await s.call_tool("delegate", {"agent": who, "task": "x"})).content[0].text
                    for who in ('Clerk "Dot"', "Dot", "dot", "Nobody")]

    answers = asyncio.run(go())
    assert all(t.startswith("Started job-") for t in answers[:3]), answers
    assert answers[3].startswith("Unknown teammate")


OUT_OF_USAGE_CLAUDE = r'''import json, sys
sys.stdin.read()
print(json.dumps({"type": "result", "is_error": True, "result": "Claude AI usage limit reached|1900000000"}))
sys.exit(1)
'''

STANDIN_CODEX = r'''import json, sys
args = sys.argv[1:]
prompt = sys.stdin.read()
assert "standing in for" in prompt and "THE USER NOW SAYS" in prompt, prompt
team = next(a for a in args if a.startswith("mcp_servers.team.args="))
benched = json.loads(team.split("=", 1)[1])
print(json.dumps({"type": "thread.started", "thread_id": "t1"}))
print(json.dumps({"type": "item.started", "item": {"type": "mcp_tool_call", "server": "team", "tool": "team_members", "arguments": {}}}))
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "Nova here. benched=" + ",".join(benched[i + 1] for i, a in enumerate(benched) if a == "--bench")}}))
print(json.dumps({"type": "turn.completed", "usage": {}}))
'''


def test_standin_manager_when_claude_runs_out(app, monkeypatch):
    a, base, token, tmp = app
    bin_dir = tmp / "bin"
    for name, code in (("claude", OUT_OF_USAGE_CLAUDE), ("codex", STANDIN_CODEX)):
        (tmp / f"{name}_fake.py").write_text(code)
        exe = bin_dir / name
        exe.write_text(f"#!/bin/sh\nexec {sys.executable} {tmp / (name + '_fake.py')} \"$@\"\n")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    (a.home / "team.toml").write_text(TEAM.replace('cli = ["fakeai"', 'cli = ["claude"', 1))
    a._claude_resets = lambda: None
    a.manager.reset_hint = lambda: 2_000_000_000.0
    project = tmp / "proj"
    project.mkdir()
    call(base, token, "/api/project", {"path": str(project)})
    call(base, token, "/api/chat", {"text": "hello"})
    events = wait_turn(base, token)
    kinds = [e["type"] for e in events]
    assert "handover" in kinds and "error" not in kinds, events
    said = [e for e in events if e["type"] == "manager"]
    assert said and said[-1].get("backup") and said[-1]["text"].startswith("Nova here.") and "Clerk" in said[-1]["text"]  # Claude people rest
    assert a.settings["claude_break_until"] == 2_000_000_000.0
    team = call(base, token, "/api/state")["team"]
    assert team["leader"] == "codex"
    # the next turn goes straight to the stand-in
    since = len(call(base, token, "/api/events?since=0")["events"])
    call(base, token, "/api/chat", {"text": "and again"})
    events = wait_turn(base, token, since)
    assert "handover" not in [e["type"] for e in events]
    assert call(base, token, "/api/manager/back", {})["team"]["leader"] == "claude"
