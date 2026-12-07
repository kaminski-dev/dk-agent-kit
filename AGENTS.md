# dk-agent-kit

A Claude Code marketplace with one plugin, `dk-guard` (hooks and commands, always on). `README.md` covers install and layout.

## Rules

**A repeated mistake becomes a check, not more prose.** A guard change is replayed against past transcripts with `tests/hooks/replay_history.py` before it ships.

## Checks

`python3 -I tests/run.py origin/main` runs the checks the changes since `origin/main` need; with no argument it runs every check, as CI does.
