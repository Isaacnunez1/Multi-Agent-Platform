"""A stand-in for Claude Code in print mode, used by the desktop app's tests.

Understands the flags the app passes (-p, --output-format stream-json, --mcp-config,
--resume), connects to the real team server like Claude Code would, delegates the
prompt to the first employee, waits for the report and prints stream-json events.
"""
import asyncio
import json
import sys

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("9.9.9 (Fake Claude)")
    sys.exit(0)
if args[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": True}))
    sys.exit(0)


def out(obj):
    print(json.dumps(obj), flush=True)


prompt = sys.stdin.read()
resumed = args[args.index("--resume") + 1] if "--resume" in args else None
session = resumed or "sess-1"
assert "stream-json" in args and "-p" in args and "--strict-mcp-config" in args
assert "mcp__team__delegate" in args[args.index("--allowedTools") + 1]
out({"type": "system", "subtype": "init", "session_id": session,
     "mcp_servers": [{"name": "team", "status": "connected"}]})
if "FAIL" in prompt:
    print("API Error: usage limit reached for your plan", file=sys.stderr)
    sys.exit(1)
team = json.load(open(args[args.index("--mcp-config") + 1]))["mcpServers"]["team"]


async def main():
    params = StdioServerParameters(command=team["command"], args=team["args"])
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        members = (await s.call_tool("team_members", {})).content[0].text
        first = members.split("\n")[0].removeprefix("- ").split(" (")[0]
        out({"type": "assistant", "session_id": session, "message": {"content": [
            {"type": "text", "text": f"I'll give this to **{first}**."},
            {"type": "tool_use", "name": "mcp__team__delegate", "input": {"agent": first, "task": prompt}}]}})
        started = (await s.call_tool("delegate", {"agent": first, "task": prompt})).content[0].text
        job = started.split()[1]
        report = (await s.call_tool("results", {"job_ids": [job], "wait_seconds": 30})).content[0].text
        text = f"Done. {report.splitlines()[-1]}" + (f" (resumed {resumed})" if resumed else "")
        out({"type": "assistant", "session_id": session, "message": {"content": [{"type": "text", "text": text}]}})
        out({"type": "result", "subtype": "success", "is_error": False, "result": text, "session_id": session})

asyncio.run(main())
