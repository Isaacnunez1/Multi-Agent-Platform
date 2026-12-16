"""Subscription mode, offline: teammates are command-line apps (a fake one here), and the
lead reaches them through the MCP server, exactly as Claude Code or Codex would."""

import asyncio
import os
import stat
import sys
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from qoreteam import config as cfg
from qoreteam.cli import CliAgent

ROOT = Path(__file__).parent.parent
pytestmark = pytest.mark.skipif(os.name == "nt", reason="uses a POSIX shell wrapper for the fake app")


@pytest.fixture
def fake_app(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    app = bin_dir / "fakeai"
    app.write_text(f"#!/bin/sh\nexec {sys.executable} {ROOT / 'tests' / 'fake_ai.py'} \"$@\"\n")
    app.chmod(app.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return bin_dir


TEAM = """
[[agents]]
name = "Coder"
about = "codes"
cli = ["fakeai", "exec", "-o", "{output_file}", "-"]
stdin = true

[[agents]]
name = "Reviewer"
about = "reviews"
cli = ["fakeai", "-p", "{prompt}"]
read_only = true

[[agents]]
name = "Missing"
about = "not installed"
cli = ["no-such-ai-app", "-p", "{prompt}"]
"""


def test_cli_seats_and_skipping(tmp_path, fake_app):
    (tmp_path / "team.toml").write_text(TEAM)
    conf = cfg.load(tmp_path / "team.toml")
    assert [s.name for s in conf.workers] == ["Coder", "Reviewer"] and conf.lead is None
    assert "no-such-ai-app" in conf.skipped[0]
    ws = tmp_path / "ws"
    ws.mkdir()
    coder = CliAgent(conf.workers[0], ws, print)
    assert coder.run("add a flag") == "Coder did: add a flag"          # -o file preferred over stdout noise
    assert (ws / "note-Coder.txt").read_text() == "add a flag\n"
    reviewer = CliAgent(conf.workers[1], ws, print)
    assert reviewer.run("review app.py") == "Reviewer did: review app.py"
    assert not (ws / "note-Reviewer.txt").exists()                     # told it is read-only
    failed = coder.run("FAIL-PLEASE")
    assert "exited with code 3" in failed and "sign in" in failed


def test_mcp_server_end_to_end(tmp_path, fake_app):
    (tmp_path / "team.toml").write_text(TEAM)
    ws = tmp_path / "ws"
    ws.mkdir()
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(ROOT / "mcp_server.py"), "--workspace", str(ws), "--team", str(tmp_path / "team.toml")],
        env={**os.environ},
    )

    async def scenario() -> dict:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                text = lambda r: r.content[0].text
                members = text(await session.call_tool("team_members", {}))
                started = [text(await session.call_tool("delegate", {"agent": "Coder", "task": f"piece {i}"}))
                           for i in (1, 2)]
                asked = text(await session.call_tool("consult", {"agents": ["Reviewer"], "question": "ok?"}))
                bad = text(await session.call_tool("delegate", {"agent": "Nobody", "task": "x"}))
                done = text(await session.call_tool("results", {"job_ids": ["job-1", "job-2", "job-3"], "wait_seconds": 60}))
                own = text(await session.call_tool("check_work", {"checker": "Coder", "task": "t", "summary": "s",
                                                                    "done_means": ["it works"]}))
                chk = text(await session.call_tool("check_work", {"checker": "Reviewer", "task": "t", "summary": "s",
                                                                    "done_means": ["it works"]}))
                card = text(await session.call_tool("results", {"job_ids": ["job-4"], "wait_seconds": 60}))
                return dict(tools=tools, members=members, started=started, asked=asked, bad=bad, done=done,
                            own=own, chk=chk, card=card)

    r = asyncio.run(scenario())
    assert r["tools"] == {"team_members", "delegate", "consult", "results", "check_work"}
    assert "Coder, position: Engineer (cost 5; fakeai app; can edit files)" in r["members"] and "Unavailable: Missing" in r["members"]
    assert "Started job-1" in r["started"][0] and "Started job-2" in r["started"][1]
    assert "Unknown teammate" in r["bad"]
    assert "Coder did: piece 1" in r["done"] and "Coder did: piece 2" in r["done"]
    assert "Reviewer did:" in r["done"] and "Still running" not in r["done"]
    assert (ws / "note-Coder.txt").exists()
    assert "can't check it" in r["own"] and "job-4" in r["chk"]                 # a builder never checks their own work
    assert "Checked by" in r["card"] and "COULDN'T CHECK: it works" in r["card"]  # no proof, no pass
    assert list((ROOT / "runs").glob("*/log.jsonl"))


def test_real_team_file_lists_cheapest_first(fake_app, monkeypatch):
    # Pretend every app is installed, then check the manager sees the company cheapest first.
    monkeypatch.setattr(cfg.shutil, "which", lambda name: "/usr/bin/" + name)
    conf = cfg.load(ROOT / "team.toml")
    costs = [s.cost for s in conf.workers]
    assert costs == sorted(costs) and conf.workers[0].name.startswith("Haiku")
    assert {s.plan for s in conf.workers} >= {"Claude plan", "ChatGPT plan"}
    from qoreteam.team import roster_lines
    assert roster_lines(conf.workers)[0].startswith('Haiku Clerk "Margaret", position: Operations associate (cost 1; uses Claude plan; claude app')
    # Everyone has a name, a face and a personality, and benched employees sit out.
    assert all(s.nickname and s.personality and s.look.get("skin") for s in conf.workers)
    benched = cfg.load(ROOT / "team.toml", bench=["Opus"])
    assert "Opus" not in [s.name for s in benched.workers] and "Opus (on a break)" in benched.skipped
    gpt = next(s for s in conf.workers if s.name == "GPT Extra High")
    assert 'model_reasoning_effort="xhigh"' in gpt.cli and gpt.stdin
