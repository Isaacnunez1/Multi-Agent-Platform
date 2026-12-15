"""Create the team once, or update it after you edit team.py.

    python setup_team.py

Stores the environment and agent IDs in team.json. Running it again updates the same
agents (a new version each time something changed) rather than creating new ones.
"""

import json
from pathlib import Path

import anthropic

import team

STATE = Path(__file__).with_name("team.json")


def load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, indent=2) + "\n")


def environment_config() -> dict:
    return {
        "type": "cloud",
        "networking": {
            "type": "limited",
            "allow_package_managers": True,  # pip, npm, cargo... so agents can install and test
            "allow_mcp_servers": True,
            "allowed_hosts": team.ALLOWED_HOSTS,
        },
    }


def upsert_agent(client: anthropic.Anthropic, agent_id: str | None, spec: dict, **extra):
    fields = dict(
        name=spec["name"],
        description=spec["description"],
        model=spec["model"],
        system=spec["system"],
        tools=spec["tools"],
        **extra,
    )
    if agent_id:
        current = client.beta.agents.retrieve(agent_id)
        agent = client.beta.agents.update(agent_id, version=current.version, **fields)
        action = "updated" if agent.version != current.version else "unchanged"
    else:
        agent = client.beta.agents.create(**fields)
        action = "created"
    print(f"  {spec['name']:<14} {action:<9} {agent.id} (v{agent.version})")
    return agent


def main() -> None:
    client = anthropic.Anthropic()
    state = load_state()

    if state.get("environment_id"):
        env = client.beta.environments.update(state["environment_id"], config=environment_config())
        print(f"Environment updated: {env.id}")
    else:
        env = client.beta.environments.create(name="multi-agent-platform", config=environment_config())
        print(f"Environment created: {env.id}")
    state["environment_id"] = env.id
    save_state(state)

    agents = state.setdefault("agents", {})
    print("Agents:")
    # Workers first: the lead's roster refers to them by ID.
    for spec in team.WORKERS:
        agents[spec["key"]] = upsert_agent(client, agents.get(spec["key"]), spec).id
        save_state(state)

    lead = upsert_agent(
        client, agents.get("lead"), team.LEAD, multiagent=team.multiagent(agents)
    )
    agents["lead"] = lead.id
    save_state(state)
    print(f"\nSaved to {STATE.name}. Start work with: python run.py --repo <github url> \"<task>\"")


if __name__ == "__main__":
    main()
