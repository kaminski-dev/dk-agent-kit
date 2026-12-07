# dk-agent-kit

A Claude Code marketplace with two plugins: `dk-guard` (hooks and commands, always on) and `dk` (skills and agents). `README.md` covers install and layout.

## Rules

1. **Every skill or agent edit goes through the `dk:writing-for-agents` skill.** Call it before writing.
2. **A repeated mistake becomes a check, not more prose.** A guard change is replayed against past transcripts with `tests/hooks/replay_history.py` before it ships.

## Workflow

Issues live in GitHub Issues and move issue → worktree → PR into `main`. The dk skills carry the shared sequence (`dk:issue-flow`); this repo's parameters are in `docs/agents/workflow.md`, tracker commands in `docs/agents/issue-tracker.md`, labels in `docs/agents/triage-labels.md`.

## Checks

`python3 -I tests/run.py origin/main` runs the checks the changes since `origin/main` need; with no argument it runs every check, as CI does.
