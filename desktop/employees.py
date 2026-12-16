"""Make your own employee: a name, a face, a personality and a specialty, on the brain you pick."""

import json
import re
import tomllib
from pathlib import Path

LOOK_KEYS = ("skin", "hair", "hair_color", "shirt", "bg", "extras", "outfit", "suit", "inner", "tie")


def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {_toml_value(x)}" for k, x in v.items()) + " }"
    return json.dumps(str(v), ensure_ascii=False)


def brains(team_file: Path) -> list[dict]:
    """The employees whose brain a new employee can use."""
    raw = tomllib.loads(team_file.read_text(encoding="utf-8"))
    return [{"name": a["name"], "cost": a.get("cost", 5), "plan": a.get("plan", ""), "about": a.get("about", ""),
             "app": a["cli"][0]} for a in raw.get("agents", []) if a.get("cli") and not a.get("custom")]


def create(home: Path, body: dict) -> str:
    from .paths import team_file as current
    team_file = current(home)
    raw = tomllib.loads(team_file.read_text(encoding="utf-8"))
    agents = raw.get("agents", [])
    base = next((a for a in agents if a["name"] == body.get("brain") and a.get("cli")), None)
    if not base:
        raise ValueError("Pick which AI they think with.")
    nickname = re.sub(r"[^\w .'-]", "", str(body.get("nickname", ""))).strip()[:30]
    if not nickname:
        raise ValueError("Give them a name.")
    title = str(body.get("title", "")).strip()[:40] or "Specialist"
    about = str(body.get("about", "")).strip()[:400]
    if not about:
        raise ValueError("Say what they're good at, so the manager knows when to pick them.")
    taken = {a["name"].lower() for a in agents}
    name, n = nickname, 2
    while name.lower() in taken:
        name, n = f"{nickname} {n}", n + 1
    look = {k: body["look"][k] for k in LOOK_KEYS if isinstance(body.get("look"), dict) and k in body["look"]}
    if "extras" in look:
        look["extras"] = [str(x) for x in look["extras"]][:4]
    fields = {"name": name, "nickname": nickname, "title": title, "about": about,
              "personality": str(body.get("personality", "")).strip()[:300], "cost": base.get("cost", 5),
              "plan": base.get("plan", ""), "cli": base["cli"], "stdin": bool(base.get("stdin", False)),
              "read_only": bool(base.get("read_only", False)), "custom": True, "look": look}
    if base.get("timeout"):
        fields["timeout"] = base["timeout"]
    block = "\n# Made in QoreBit (Hire, Create your own)\n[[agents]]\n" + "".join(
        f"{k} = {_toml_value(v)}\n" for k, v in fields.items() if v not in ("", {}, None))
    tomllib.loads(block)  # valid on its own
    custom = home / "custom_agents.toml"
    custom.write_text((custom.read_text(encoding="utf-8") if custom.exists() else "") + block, encoding="utf-8")
    team_file = current(home)            # an untouched team file picks it up by itself…
    if name not in {a["name"] for a in tomllib.loads(team_file.read_text(encoding="utf-8")).get("agents", [])}:
        team_file.write_text(team_file.read_text(encoding="utf-8").rstrip("\n") + "\n" + block, encoding="utf-8")  # …an edited one gets it added
    return name


def _drop(text: str, name: str) -> str:
    blocks = re.split(r"(?m)^(?=(?:# Made in QoreBit.*\n)?\[\[agents\]\])", text)
    keep = []
    for b in blocks:
        if "[[agents]]" in b and re.search(r"(?m)^custom = true$", b) and \
                re.search(rf'(?m)^name = {re.escape(json.dumps(name, ensure_ascii=False))}$', b):
            continue
        keep.append(b)
    return "".join(keep)


def remove(home: Path, name: str) -> None:
    """Deletes an employee you made (only those)."""
    from .paths import team_file as current
    custom = home / "custom_agents.toml"
    before = custom.read_text(encoding="utf-8") if custom.exists() else ""
    after = _drop(before, name)
    if after == before:
        raise ValueError("Only employees you made yourself can be deleted. Others can be fired instead.")
    team_file = current(home)
    custom.write_text(after, encoding="utf-8")
    edited = _drop(team_file.read_text(encoding="utf-8"), name)
    current(home)                        # an untouched team file follows by itself
    if name in {a["name"] for a in tomllib.loads(team_file.read_text(encoding="utf-8")).get("agents", [])}:
        team_file.write_text(edited, encoding="utf-8")
