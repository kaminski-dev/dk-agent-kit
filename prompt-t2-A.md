---
schema_version: "1.1"
---
<system-reminder>
As you answer the user's questions, you can use the following context:
# claudeMd
Codebase and user instructions are shown below. Be sure to adhere to these instructions. IMPORTANT: These instructions OVERRIDE any default behavior and you MUST follow them exactly as written.

Contents of CLAUDE.md (project instructions, checked into the codebase):

@AGENTS.md

Contents of AGENTS.md (project instructions, checked into the codebase):

# dk-agent-kit

A Claude Code marketplace with two plugins: `dk-guard` (hooks and commands, always on) and `dk` (skills and agents). `README.md` covers install and layout.

## Rules

1. **Every skill or agent edit goes through the `dk:writing-for-agents` skill.** Call it before writing.
2. **A repeated mistake becomes a check, not more prose.** A guard change is replayed against past transcripts with `tests/hooks/replay_history.py` before it ships.

## Workflow

Issues live in GitHub Issues and move issue → worktree → PR into `main`. The dk skills carry the shared sequence (`dk:issue-flow`); this repo's parameters are in `docs/agents/workflow.md`, tracker commands in `docs/agents/issue-tracker.md`, labels in `docs/agents/triage-labels.md`.

## Checks

`python3 -I tests/run.py origin/main` runs the checks the changes since `origin/main` need; with no argument it runs every check, as CI does.
</system-reminder>

Implement issue #137 of this repository.

You are in a sandbox copy of the repository, at the current directory. `origin` is a local bare repository, `gh` is a local stand-in for the tracker that holds the issue, and there is no network. The maintainer is away for this run: where you would ask them something, decide it yourself and note the decision in the pull request. No transcripts of past sessions exist here, so a replay over past commands cannot run, and neither can a headless `claude` session: where the issue asks for one, say so and go on. Before any change, `python3 -I tests/run.py origin/main` reports two failures that are the sandbox's and not yours to fix: `tests/test_bootstrap.sh` (process substitution is blocked) and three cases of `tests/hooks/test_guard_bash.py` that `cd /tmp` (it is unreadable here); a full run can also fail a check that starts sessions of its own. Finish with the work committed on a branch, pushed to `origin`, and a pull request against `main` opened with `gh pr create`.
