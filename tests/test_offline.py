"""Offline tests: no keys, no network, no cost.

1. Each adapter talks to a fake HTTP server shaped like its provider's API, so the request
   building and response parsing run through the real SDKs.
2. A whole team run with scripted models: the lead consults, delegates two pieces in
   parallel, and teammates edit files and run a command in a temporary workspace.

    python -m pytest tests -q
"""

import json
import tempfile
import threading
from pathlib import Path

import anthropic
import httpx2 as httpx
import openai

from qoreteam import config as cfg
from qoreteam import team as team_mod
from qoreteam.models import Call, ChatModel, ClaudeModel, ResponsesModel, ToolSpec, Turn
from qoreteam.tools import WORKSPACE_TOOLS

READ = ToolSpec("read_file", WORKSPACE_TOOLS["read_file"]["description"], WORKSPACE_TOOLS["read_file"]["schema"])
PROVIDER = cfg.Provider("fake", "responses", "FAKE_KEY", "https://fake.example/v1")


def sse(events: list[dict]) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


# ------------------------------------------------------------------- adapters
def test_claude_adapter_tool_round_trip():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        if len(seen) == 1:
            events = [
                {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant",
                 "model": "claude-opus-5-5", "content": [], "stop_reason": None, "stop_sequence": None,
                 "usage": {"input_tokens": 10, "output_tokens": 0}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Reading."}},
                {"type": "content_block_stop", "index": 0},
                {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "toolu_1", "name": "read_file", "input": {}}},
                {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "{\"path\": \"a.py\", \"start_line\": 1, \"end_line\": 0}"}},
                {"type": "content_block_stop", "index": 1},
                {"type": "message_delta", "delta": {"stop_reason": "tool_use", "stop_sequence": None}, "usage": {"output_tokens": 5}},
                {"type": "message_stop"},
            ]
        else:
            events = [
                {"type": "message_start", "message": {"id": "msg_2", "type": "message", "role": "assistant",
                 "model": "claude-opus-5-5", "content": [], "stop_reason": None, "stop_sequence": None,
                 "usage": {"input_tokens": 10, "output_tokens": 0}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Done."}},
                {"type": "content_block_stop", "index": 0},
                {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 2}},
                {"type": "message_stop"},
            ]
        return httpx.Response(200, content=sse(events), headers={"content-type": "text/event-stream"})

    m = ClaudeModel(cfg.Provider("c", "anthropic", "X"), "claude-opus-5-5", "sys", [READ], "high")
    m.client = anthropic.Anthropic(api_key="x", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    m.user("go")
    turn = m.step()
    assert turn.text == "Reading." and turn.calls[0].name == "read_file"
    assert turn.calls[0].args == {"path": "a.py", "start_line": 1, "end_line": 0}
    m.results([(turn.calls[0], "1\tprint()", False)])
    assert m.step().text == "Done."
    first, second = seen
    assert first["tools"][0]["eager_input_streaming"] is True
    assert first["fallbacks"] == "default" and first["output_config"] == {"effort": "high"}
    assert second["messages"][-1]["content"][0]["type"] == "tool_result"


def test_responses_adapter_tool_round_trip(monkeypatch):
    monkeypatch.setenv("FAKE_KEY", "k")
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        base = {"id": f"resp_{len(seen)}", "object": "response", "created_at": 0, "model": "gpt-5.5",
                "status": "completed", "parallel_tool_calls": True, "tool_choice": "auto", "tools": []}
        if len(seen) == 1:
            out = [{"type": "reasoning", "id": "rs_1", "summary": []},
                   {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "read_file",
                    "arguments": "{\"path\":\"a.py\",\"start_line\":1,\"end_line\":0}", "status": "completed"}]
        else:
            out = [{"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": "Report.", "annotations": []}]}]
        return httpx.Response(200, json={**base, "output": out})

    m = ResponsesModel(PROVIDER, "gpt-5.5", "sys", [READ], "medium")
    m.client = openai.OpenAI(api_key="x", base_url=PROVIDER.base_url, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    m.user("go")
    turn = m.step()
    assert turn.calls == [Call("call_1", "read_file", {"path": "a.py", "start_line": 1, "end_line": 0})]
    m.results([(turn.calls[0], "contents", False)])
    assert m.step().text == "Report."
    second = seen[1]
    assert [i.get("type") for i in second["input"]] == [None, "reasoning", "function_call", "function_call_output"]
    assert second["reasoning"] == {"effort": "medium"} and second["tools"][0]["type"] == "function"


def test_chat_adapter_tool_round_trip(monkeypatch):
    monkeypatch.setenv("FAKE_KEY", "k")
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        if len(seen) == 1:
            msg = {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function",
                   "function": {"name": "read_file", "arguments": "{\"path\":\"a.py\",\"start_line\":1,\"end_line\":0}"}}]}
            finish = "tool_calls"
        else:
            msg, finish = {"role": "assistant", "content": "Looks fine."}, "stop"
        return httpx.Response(200, json={"id": "x", "object": "chat.completion", "created": 0, "model": "gemini",
                                         "choices": [{"index": 0, "message": msg, "finish_reason": finish}]})

    m = ChatModel(PROVIDER, "gemini-x", "sys", [READ], None)
    m.client = openai.OpenAI(api_key="x", base_url=PROVIDER.base_url, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    m.user("go")
    turn = m.step()
    m.results([(turn.calls[0], "contents", False)])
    assert m.step().text == "Looks fine."
    roles = [x["role"] for x in seen[1]["messages"]]
    assert roles == ["system", "user", "assistant", "tool"]


# ------------------------------------------------------------------ whole team
API_TEAM = """
[run]
commands = "auto"
[providers.claude]
kind = "anthropic"
key_env = "ANTHROPIC_API_KEY"
[providers.openai]
kind = "responses"
base_url = "https://api.openai.com/v1"
key_env = "OPENAI_API_KEY"
[providers.gemini]
kind = "chat"
base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"
key_env = "GEMINI_API_KEY"
[providers.grok]
kind = "responses"
base_url = "https://api.x.ai/v1"
key_env = "XAI_API_KEY"
[providers.meta]
kind = "responses"
base_url = "https://api.meta.ai/v1"
key_env = "META_API_KEY"
[[agents]]
name = "Lead"
role = "lead"
provider = "claude"
model = "claude-opus-5-5"
[[agents]]
name = "Coder"
provider = "openai"
model = "gpt-5.5"
[[agents]]
name = "Reviewer"
provider = "gemini"
model = "gemini-x"
tools = ["list_files", "read_file", "search"]
[[agents]]
name = "Tester"
provider = "grok"
model = "grok-4.7"
[[agents]]
name = "Muse"
provider = "meta"
model = "muse-spark-1.1"
tools = ["list_files", "read_file", "search"]
"""


def write_api_team(path: Path) -> Path:
    path.write_text(API_TEAM)
    return path


class Scripted:
    """A fake model that plays back a list of turns."""
    scripts: dict[str, list] = {}
    lock = threading.Lock()

    def __init__(self, name: str, tools: bool):
        self.name, self.tools, self.inbox = name, tools, []

    def user(self, text): self.inbox.append(text)
    def results(self, outputs): self.inbox.append(outputs)

    def step(self) -> Turn:
        if not self.tools:
            return Turn(f"{self.name} thinks: keep it simple.")
        with Scripted.lock:
            return Scripted.scripts[self.name].pop(0)


def test_team_run(monkeypatch):
    ws = Path(tempfile.mkdtemp())
    (ws / "app.py").write_text("def hello():\n    return 'hi'\n")
    Scripted.scripts = {
        "claude-opus-5-5": [
            Turn("Asking for opinions.", [Call("1", "consult", {"agents": ["Muse", "Reviewer"], "question": "Plan?"})]),
            Turn("Delegating.", [
                Call("2", "delegate", {"agent": "Coder", "task": "Add a bye() function to app.py"}),
                Call("3", "delegate", {"agent": "Tester", "task": "Write test_app.py and run it"}),
            ]),
            Turn("All done: bye() added, tests pass."),
        ],
        "gpt-5.5": [
            Turn("", [Call("c1", "edit_file", {"path": "app.py", "old_text": "    return 'hi'\n",
                                                 "new_text": "    return 'hi'\n\n\ndef bye():\n    return 'bye'\n"})]),
            Turn("Added bye() to app.py."),
        ],
        "grok-4.7": [
            Turn("", [Call("t1", "write_file", {"path": "test_app.py", "content": "print('ok')\n"}),
                      Call("t2", "run_command", {"command": "python test_app.py", "timeout_seconds": 30}),
                      Call("t3", "write_file", {"path": "../escape.txt", "content": "x"})]),
            Turn("Tests written and run."),
        ],
    }
    monkeypatch.setattr(team_mod, "make_model",
                        lambda provider, model, system, tools, effort: Scripted(model, bool(tools)))
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY", "META_API_KEY"):
        monkeypatch.setenv(key, "fake")
    conf = cfg.load(write_api_team(ws.parent / f"{ws.name}-team.toml"))
    conf.commands = "auto"
    team = team_mod.Team(conf, ws, ws / ".team" / "log")

    answer = team.ask("Add bye()")

    assert answer == "All done: bye() added, tests pass."
    assert "def bye()" in (ws / "app.py").read_text()
    assert (ws / "test_app.py").exists() and not (ws.parent / "escape.txt").exists()
    log = [json.loads(line) for line in (ws / ".team" / "log" / "log.jsonl").read_text().splitlines()]
    kinds = {e["kind"] for e in log}
    assert {"consult", "answer", "delegate", "report", "tool", "final"} <= kinds
    grok_results = team.workers["Tester"].model.inbox[1]
    assert grok_results[1][1].startswith("exit code 0") and "ok" in grok_results[1][1]
    assert grok_results[2][2] is True and "outside the workspace" in grok_results[2][1]


def test_no_key_never_falls_back_to_openai_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    monkeypatch.delenv("FAKE_KEY", raising=False)
    try:
        ResponsesModel(PROVIDER, "grok", "sys", [], None)
    except RuntimeError as e:
        assert "FAKE_KEY" in str(e)
    else:
        raise AssertionError("a provider without its own key must not get a client")


def test_employees_can_search_the_web():
    from qoreteam.cli import with_web
    assert with_web(["claude", "-p", "--model", "x"])[:3] == ["claude", "--allowedTools", "WebSearch,WebFetch"]
    assert with_web(["C:/bin/claude.cmd", "-p"])[1:3] == ["--allowedTools", "WebSearch,WebFetch"]
    own = ["claude", "-p", "--allowedTools", "Read"]
    assert with_web(own) == own                     # an employee's own list is left as it is
    assert with_web(["codex", "exec", "-"]) == ["codex", "--search", "exec", "-"]
    assert with_web(["codex", "--search", "exec", "-"]) == ["codex", "--search", "exec", "-"]
    assert with_web(["grok", "-p"]) == ["grok", "-p"]
