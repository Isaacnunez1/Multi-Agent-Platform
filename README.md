# Multi-Agent Platform

A software team of Claude agents that works on your GitHub repos together:

| Agent | Model | Does | Tools |
|---|---|---|---|
| **Lead Engineer** | Claude Opus 5.5 | Plans, delegates, checks every report against the code, pushes a branch, writes the summary | All built-in tools |
| **Coder** | Claude Sonnet 5.5 | Makes one well-scoped change | All built-in tools |
| **Reviewer** | Claude Sonnet 5.5 | Read-only review with `file:line` findings | read, glob, grep |
| **Tester** | Claude Sonnet 5.5 | Writes and runs tests, edits test files only | All built-in tools |

All four share one sandbox container with the repo cloned under `/workspace`; each runs in its
own thread with its own context, and they talk through the Lead. For big jobs (a whole-codebase
review or migration) the Lead can start a **workflow run** that hands each file or module to its
own Coder or Reviewer in parallel.

It is built on **Claude Managed Agents** (beta): Anthropic runs the agent loop and the sandbox,
so there is no server for you to host. You pay for tokens plus session runtime, and session
history is kept until you delete it.

## Setup

```bash
pip install -r requirements.txt
```

Sign in to the Claude API (a Claude Console account; no key to copy):

```bash
ant auth login
```

Or set `ANTHROPIC_API_KEY` instead. Then create the team once:

```bash
python setup_team.py
```

This makes the sandbox environment and the four agents and saves their IDs in `team.json`.
After you edit `team.py`, run it again: it updates the same agents in place.

## Give the team a task

The agents push to GitHub with a token you provide. Make a fine-grained token with
**Contents: Read and write** on the repo(s), then:

```bash
export GITHUB_TOKEN=github_pat_...
```

```bash
python run.py --repo https://github.com/you/your-project "Add a --dry-run flag to the CLI, with tests"
```

What happens:

1. The task goes in as an **outcome** with a definition of done (`RUBRIC` in `run.py`): a
   separate grader checks the result and sends the team back to work until it passes (max 3 rounds).
2. You watch hand-offs live in the terminal, color-coded per agent. Every session also has a
   Console link with the full transcript, including each agent's own thread.
3. If a tool call needs your OK, the terminal asks `Allow? [y/N]`.
4. The Lead pushes a `claude/<topic>` branch (never main) and writes `summary.md`, which is
   downloaded to `outputs/<session id>/`.
5. Type a follow-up to keep going in the same session, or press Enter to stop. Resume later with
   `python run.py --session sesn_... "next thing"`.

Options: `--budget 20` (hard USD cap per session, default $20), `--chat` (plain conversation, no
grader), `--unattended` (deny held tool calls instead of asking), `--repo` repeatable for
several repos.

## Cost controls

- Every session has a hard budget; at the cap it pauses (not lost) until you raise it.
- Workers run on Sonnet 5.5; only the Lead uses Opus 5.5.
- Workflow runs are **on**: they start many agents at once, which is fast but uses more tokens.
  To turn them off, set `"workflows": {"type": "disabled"}` in `team.multiagent()` and rerun
  `setup_team.py`.
- Async tools are on: agents keep working while long commands run.

## Customizing

- **Roles and prompts**: `team.py`. Add an agent to `WORKERS` and to the roster in `multiagent()`
  (up to 20).
- **Web access**: off. Set `WEB = True` and list sites in `ALLOWED_HOSTS` in `team.py`.
- **Opening pull requests**: the agents push branches; to have them open PRs too, add the GitHub
  MCP server and a vault credential (see the Managed Agents docs on MCP servers and vaults).
