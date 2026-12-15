"""Reads team.toml."""

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .tools import WORKSPACE_TOOLS

KINDS = ("anthropic", "responses", "chat")


@dataclass
class Provider:
    name: str
    kind: str
    key_env: str
    base_url: str | None = None

    @property
    def key(self) -> str | None:
        return os.environ.get(self.key_env) or None

    def available(self) -> bool:
        # Claude also works with no key after `ant auth login`; the SDK finds that profile.
        return bool(self.key) or self.kind == "anthropic"


@dataclass
class Seat:
    name: str
    provider: Provider
    model: str
    tools: list[str]
    about: str
    role: str = "worker"
    effort: str | None = None


@dataclass
class TeamConfig:
    commands: str
    max_steps: int
    providers: dict[str, Provider]
    lead: Seat
    workers: list[Seat] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def load(path: str | Path = "team.toml") -> TeamConfig:
    raw = tomllib.loads(Path(path).read_text())
    run = raw.get("run", {})
    providers = {}
    for name, p in raw.get("providers", {}).items():
        if p.get("kind") not in KINDS:
            raise ValueError(f"providers.{name}.kind must be one of {KINDS}")
        providers[name] = Provider(name, p["kind"], p["key_env"], p.get("base_url"))

    lead, workers, skipped, names = None, [], [], set()
    for a in raw.get("agents", []):
        if a["name"] in names:
            raise ValueError(f"Two agents are named {a['name']!r}")
        names.add(a["name"])
        if a["provider"] not in providers:
            raise ValueError(f"Agent {a['name']} uses unknown provider {a['provider']!r}")
        tools = list(WORKSPACE_TOOLS) if a.get("tools", "all") == "all" else list(a["tools"])
        unknown = set(tools) - set(WORKSPACE_TOOLS)
        if unknown:
            raise ValueError(f"Agent {a['name']} has unknown tools {sorted(unknown)}")
        seat = Seat(a["name"], providers[a["provider"]], a["model"], tools,
                    a.get("about", ""), a.get("role", "worker"), a.get("effort"))
        if seat.role == "lead":
            if lead:
                raise ValueError("Only one agent can have role = \"lead\"")
            lead = seat
        elif seat.provider.available():
            workers.append(seat)
        else:
            skipped.append(f"{seat.name} ({seat.provider.name}: set {seat.provider.key_env})")
    if not lead:
        raise ValueError('team.toml needs one agent with role = "lead"')
    if not lead.provider.available():
        raise ValueError(f"The lead's provider has no key: set {lead.provider.key_env}")
    commands = run.get("commands", "ask")
    if commands not in ("ask", "auto"):
        raise ValueError('run.commands must be "ask" or "auto"')
    return TeamConfig(commands, int(run.get("max_steps", 60)), providers, lead, workers, skipped)
