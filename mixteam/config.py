"""Reads team.toml.

A seat runs either on an AI's own command-line app, signed in with your subscription
(`cli = [...]`: no API credits), or on a provider's API with a key (`provider` + `model`).
"""

import os
import shutil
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
    about: str
    role: str = "worker"
    # API seats
    provider: Provider | None = None
    model: str = ""
    tools: list[str] = field(default_factory=list)
    effort: str | None = None
    # Subscription (command-line app) seats
    cli: list[str] = field(default_factory=list)
    stdin: bool = False          # send the prompt on standard input instead of in {prompt}
    read_only: bool = False      # told not to change files (set the app's own read-only flags too)
    timeout: int = 1800
    # How the manager chooses
    cost: int = 5                # relative cost per assignment, 1 = cheapest
    plan: str = ""               # which subscription/account it draws from
    # Who they are (mixteam/personas.toml, or the same keys in team.toml)
    nickname: str = ""
    title: str = ""
    personality: str = ""
    look: dict = field(default_factory=dict)

    @property
    def display(self) -> str:
        return self.nickname or self.name

    @property
    def engine(self) -> str:
        return self.cli[0] if self.cli else f"{self.provider.name} {self.model}"

    def available(self) -> bool:
        if self.cli:
            return shutil.which(self.cli[0]) is not None
        return self.provider.available()

    def missing(self) -> str:
        if self.cli:
            return f"install the {self.cli[0]!r} app and sign in once"
        return f"set {self.provider.key_env}"


@dataclass
class TeamConfig:
    commands: str
    max_steps: int
    providers: dict[str, Provider]
    lead: Seat | None
    workers: list[Seat] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


PERSONAS_FILE = Path(__file__).with_name("personas.toml")
PERSONA_KEYS = ("nickname", "title", "personality", "look")


def personas() -> dict:
    """Names, titles, personalities and looks of the employees (and "manager")."""
    try:
        return tomllib.loads(PERSONAS_FILE.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def load(path: str | Path = "team.toml", bench: list[str] | tuple = ()) -> TeamConfig:
    """Reads the team. Employees named in `bench` are on a break: left out of the team."""
    raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    people = personas()
    run = raw.get("run", {})
    providers = {}
    for name, p in raw.get("providers", {}).items():
        if p.get("kind") not in KINDS:
            raise ValueError(f"providers.{name}.kind must be one of {KINDS}")
        providers[name] = Provider(name, p["kind"], p["key_env"], p.get("base_url"))

    lead, workers, skipped, names = None, [], [], set()
    for a in raw.get("agents", []):
        name = a["name"]
        if name in names:
            raise ValueError(f"Two agents are named {name!r}")
        names.add(name)
        seat = Seat(name, a.get("about", ""), a.get("role", "worker"))
        seat.cost, seat.plan = int(a.get("cost", 5)), a.get("plan", "")
        persona = {**people.get(name, {}), **{k: a[k] for k in PERSONA_KEYS if k in a}}
        seat.nickname, seat.title = str(persona.get("nickname", "")), str(persona.get("title", ""))
        seat.personality, seat.look = str(persona.get("personality", "")), dict(persona.get("look", {}))
        if "cli" in a:
            seat.cli = list(a["cli"])
            seat.stdin = bool(a.get("stdin", False))
            seat.read_only = bool(a.get("read_only", False))
            seat.timeout = int(a.get("timeout", 1800))
            if not seat.stdin and "{prompt}" not in seat.cli:
                raise ValueError(f"Agent {name}: put {{prompt}} in cli, or set stdin = true")
            if seat.role == "lead":
                raise ValueError(f"Agent {name}: the lead of `run.py task` must use an API provider; "
                                 "with subscriptions, the app you chat with is the lead (see README)")
        else:
            if a.get("provider") not in providers:
                raise ValueError(f"Agent {name} uses unknown provider {a.get('provider')!r}")
            seat.provider, seat.model, seat.effort = providers[a["provider"]], a["model"], a.get("effort")
            seat.tools = list(WORKSPACE_TOOLS) if a.get("tools", "all") == "all" else list(a["tools"])
            unknown = set(seat.tools) - set(WORKSPACE_TOOLS)
            if unknown:
                raise ValueError(f"Agent {name} has unknown tools {sorted(unknown)}")
        if seat.role == "lead":
            if lead:
                raise ValueError("Only one agent can have role = \"lead\"")
            lead = seat
        elif name in bench:
            skipped.append(f"{name} (on a break)")
        elif seat.available():
            workers.append(seat)
        else:
            skipped.append(f"{name} ({seat.missing()})")
    commands = run.get("commands", "ask")
    if commands not in ("ask", "auto"):
        raise ValueError('run.commands must be "ask" or "auto"')
    workers.sort(key=lambda s: (s.cost, s.name))  # cheapest first: that is how the manager reads the list
    return TeamConfig(commands, int(run.get("max_steps", 60)), providers, lead, workers, skipped)
