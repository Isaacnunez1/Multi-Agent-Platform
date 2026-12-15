"""One small adapter per API style, all with the same interface:

    model.user(text)            add a message from the user / the lead
    turn = model.step()         one model call -> Turn(text, calls)
    model.results([...])        hand tool results back (same order as turn.calls)

Each adapter keeps its conversation in its provider's own format, so nothing is lost
between turns (reasoning items, thinking blocks and so on are passed back unchanged).
"""

import json
from dataclasses import dataclass, field

import anthropic
import openai

from .config import Provider


@dataclass
class Call:
    id: str
    name: str
    args: object  # parsed JSON arguments (validated by the caller), or the raw text if unparsable


@dataclass
class Turn:
    text: str
    calls: list[Call] = field(default_factory=list)
    note: str = ""  # anything unusual (refusal, truncation) worth showing the user


@dataclass
class ToolSpec:
    name: str
    description: str
    schema: dict


def own_key(provider: Provider) -> str:
    """The provider's own key. Never let the OpenAI SDK fall back to OPENAI_API_KEY for
    another provider: that would send your OpenAI key to Google, xAI or Meta."""
    if not provider.key:
        raise RuntimeError(f"{provider.name}: set {provider.key_env}")
    return provider.key


def parse_args(raw: str) -> object:
    try:
        return json.loads(raw or "{}")
    except json.JSONDecodeError:
        return raw


# ------------------------------------------------------------------------- Claude
# Models that accept the server-side refusal fallback (a declined request is re-run on a
# fallback model inside the same call).
FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
INTERNAL_BLOCKS = {"thinking", "redacted_thinking", "tool_use", "server_tool_use"}


class ClaudeModel:
    def __init__(self, provider: Provider, model: str, system: str, tools: list[ToolSpec], effort: str | None):
        self.client = anthropic.Anthropic(api_key=provider.key, max_retries=4)  # None -> env / `ant auth login`
        self.model, self.system, self.effort = model, system, effort
        self.tools = [{"name": t.name, "description": t.description, "input_schema": t.schema,
                       "eager_input_streaming": True} for t in tools]
        self.messages: list[dict] = []

    def user(self, text: str) -> None:
        last = self.messages[-1] if self.messages else None
        if last and last["role"] == "user" and isinstance(last["content"], list):
            last["content"].append({"type": "text", "text": text})  # after tool results
        else:
            self.messages.append({"role": "user", "content": text})

    def results(self, outputs: list[tuple[Call, str, bool]]) -> None:
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": out, "is_error": err}
            for c, out, err in outputs
        ]})

    def _request(self) -> dict:
        kw = dict(model=self.model, max_tokens=64000, system=self.system, messages=self.messages,
                  cache_control={"type": "ephemeral"})
        if self.tools:
            kw["tools"] = self.tools
        if self.effort:
            kw["output_config"] = {"effort": self.effort}
        if self.model in FALLBACK_MODELS:
            kw["betas"] = ["server-side-fallback-2026-07-01"]
            kw["fallbacks"] = "default"
        return kw

    def step(self, retried: bool = False) -> Turn:
        for attempt in range(3):
            try:
                with self.client.beta.messages.stream(**self._request()) as stream:
                    msg = stream.get_final_message()
                break
            except ValueError:  # the model emitted tool input that is not JSON at all
                if attempt == 2:
                    raise
        content = list(msg.content)

        if msg.stop_reason == "refusal":
            # Never run tools from a refused turn; keep it out of the history.
            reason = getattr(msg.stop_details, "explanation", None) or "declined"
            return Turn("", [], f"Claude declined this request ({reason}).")
        if msg.stop_reason == "max_tokens" and any(b.type == "tool_use" for b in content) and not retried:
            # The last tool input was cut off: drop the turn and ask for smaller steps.
            self.user("Your last reply was cut off by the output limit before a tool call finished. "
                      "Take smaller steps: for example, write large files in several edits.")
            return self.step(retried=True)

        # After a mid-output fallback, blocks before the last `fallback` block that belong to
        # the declined model are not echoed back, and its tool calls are not run.
        last_fb = max((i for i, b in enumerate(content) if b.type == "fallback"), default=-1)
        if last_fb >= 0:
            content = [b for i, b in enumerate(content)
                       if i >= last_fb or b.type not in INTERNAL_BLOCKS]
        self.messages.append({"role": "assistant", "content": content})
        text = "\n".join(b.text for b in content if b.type == "text").strip()
        calls = [Call(b.id, b.name, b.input) for b in content if b.type == "tool_use"]
        return Turn(text, calls)


# ----------------------------------------------------------- OpenAI Responses API
# Used for OpenAI (ChatGPT models), xAI (Grok) and Meta (Muse), which all serve it.
class ResponsesModel:
    def __init__(self, provider: Provider, model: str, system: str, tools: list[ToolSpec], effort: str | None):
        self.client = openai.OpenAI(api_key=own_key(provider), base_url=provider.base_url, max_retries=4)
        self.model, self.system, self.effort = model, system, effort
        self.tools = [{"type": "function", "name": t.name, "description": t.description,
                       "parameters": t.schema, "strict": False} for t in tools]
        self.items: list[dict] = []

    def user(self, text: str) -> None:
        self.items.append({"role": "user", "content": text})

    def results(self, outputs: list[tuple[Call, str, bool]]) -> None:
        for c, out, err in outputs:
            self.items.append({"type": "function_call_output", "call_id": c.id,
                               "output": ("ERROR: " + out) if err else out})

    def step(self) -> Turn:
        kw = dict(model=self.model, instructions=self.system, input=self.items)
        if self.tools:
            kw["tools"] = self.tools
        if self.effort:
            kw["reasoning"] = {"effort": self.effort}
        resp = self.client.responses.create(**kw)
        # Pass every output item (reasoning, messages, calls) back on the next request.
        self.items += [item.model_dump(mode="json", exclude_none=True, by_alias=True) for item in resp.output]
        calls = [Call(i.call_id, i.name, parse_args(i.arguments))
                 for i in resp.output if i.type == "function_call"]
        note = ""
        if resp.status == "incomplete":
            note = f"Response incomplete: {getattr(resp.incomplete_details, 'reason', 'unknown')}"
        return Turn(resp.output_text.strip(), calls, note)


# ------------------------------------------------------- OpenAI Chat Completions
# Used for Gemini through Google's OpenAI-compatible endpoint (or any chat-only provider).
class ChatModel:
    def __init__(self, provider: Provider, model: str, system: str, tools: list[ToolSpec], effort: str | None):
        self.client = openai.OpenAI(api_key=own_key(provider), base_url=provider.base_url, max_retries=4)
        self.model, self.effort = model, effort
        self.tools = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                         "parameters": t.schema}} for t in tools]
        self.messages: list[dict] = [{"role": "system", "content": system}]

    def user(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})

    def results(self, outputs: list[tuple[Call, str, bool]]) -> None:
        for c, out, err in outputs:
            self.messages.append({"role": "tool", "tool_call_id": c.id,
                                  "content": ("ERROR: " + out) if err else out})

    def step(self) -> Turn:
        kw = dict(model=self.model, messages=self.messages)
        if self.tools:
            kw["tools"] = self.tools
        if self.effort:
            kw["reasoning_effort"] = self.effort
        choice = self.client.chat.completions.create(**kw).choices[0]
        msg = choice.message
        entry = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            entry["tool_calls"] = [{"id": tc.id, "type": "function", "function": {
                "name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in msg.tool_calls if tc.type == "function"]
        self.messages.append(entry)
        calls = [Call(tc.id, tc.function.name, parse_args(tc.function.arguments))
                 for tc in (msg.tool_calls or []) if tc.type == "function"]
        note = "Reply cut off at the output limit." if choice.finish_reason == "length" else ""
        return Turn((msg.content or "").strip(), calls, note)


ADAPTERS = {"anthropic": ClaudeModel, "responses": ResponsesModel, "chat": ChatModel}


def make_model(provider: Provider, model: str, system: str, tools: list[ToolSpec], effort: str | None):
    return ADAPTERS[provider.kind](provider, model, system, tools, effort)


def list_models(provider: Provider) -> list[str]:
    if provider.kind == "anthropic":
        return [m.id for m in anthropic.Anthropic(api_key=provider.key).models.list()]
    client = openai.OpenAI(api_key=own_key(provider), base_url=provider.base_url)
    return sorted(m.id.removeprefix("models/") for m in client.models.list())
