# Workflow

This repo's parameters for the sequence in the `dk:issue-flow` skill. The kit differs from the client repos in one way: there is no `pre-main` and no deploy.

## Worktree

- Path and branch: `git worktree add ~/workspace/dk-agent-kit-<issue> -b <type>/<issue>-<slug> origin/main`, with `type` one of `fix`, `feat`, `docs`, `chore`. No install step.

## PRs and merge

- PRs target `main`; the maintainer merges. `Closes #N` closes the issue on merge, so there is no batch PR and no post-deploy check.
- A merged change reaches sessions through the primary checkout, which the plugins load from: `git pull` there, then `./bootstrap.sh --apply` when `settings/` changed, and `/reload-plugins` in open sessions and T3 Code threads when a `SKILL.md`, the skill list, an agent definition or a hook matcher changed (README, Install, has what needs no reload).

## Evidence

- A guard change shows the failing case from `tests/hooks/guard_bash_cases.json` before and after, and its replay against past transcripts. A replay or mutation sweep over a month of transcripts names its `timeout` (`dk:issue-flow` step 4).
- A push gate or `dk-gate` change shows its case in `tests/hooks/test_push_gate.py` or `tests/test_dk_gate.py` before and after, and a headless session (`claude -p --plugin-dir plugins/dk-guard`) with and without the change.
- A session hook change (`require-worktree`, `session-baseline`) shows its fixture case in `tests/hooks/test_require_worktree.py` or `tests/hooks/test_session_baseline.py` before and after, and a headless session (`claude -p --plugin-dir plugins/dk-guard`) with the change.
- A `pr-attribution` change shows its fixture case in `tests/hooks/test_pr_attribution.py` before and after, and a headless session (`claude -p --plugin-dir plugins/dk-guard`) with and without the change, calling a stand-in MCP server's `pull_request_create` so no PR opens.
- A `draft-lint` change shows its fixture case in `tests/hooks/test_draft_lint.py` before and after, and a headless session (`claude -p --plugin-dir plugins/dk-guard`, `DK_DRAFTS_DIR` set to a scratch folder) with and without the change.
- A `fork-guard` change shows its fixture case in `tests/hooks/test_fork_guard.py` before and after, its replay against past Agent calls (`tests/hooks/replay_history.py --agent`), and a headless session with and without the change.
- A skill, agent file or `AGENTS.md` change that alters behaviour shows the probe's table and verdict (`dk:writing-for-agents`, The probe), and one run of the skill on a real issue, or says why none was possible. An edit that owes no probe says which kind it is.
- A change to `dk:implement`, `dk:triage`, `dk:code-review`, `dk:verify` or `dk:ordering-check` also shows its eval run: `claude plugin eval plugins/dk --case '<skill>-*' --trust-plugin --scaffold --allow-tools Bash Write Edit --ablation none --no-publish --concurrency 6`. The cases make paid model calls, so CI does not run them.
- On Linux, the probe and `claude plugin eval` need `bubblewrap` and `socat` (`apt install bubblewrap socat`) and a `TMPDIR` outside `/tmp`, `/var/tmp` and `/dev/shm`, which the eval's sandbox makes read-only, and at most 50 bytes long with its links resolved, since the sandbox does not start under a longer one (#288): `mkdir -p ~/.cache/dk-eval`, then `TMPDIR=~/.cache/dk-eval` in front of the command. The probe checks the folder and the length and stops before the first session. `claude plugin eval` checks neither: its sessions run, their shell commands fail, and the result says nothing about the skill.

## Risk paths

A change that touches one of these paths is risky at any size (`dk:code-review`'s `tier` script). Each bullet's backticked globs match the repo-relative path without regard to case, and `*` crosses `/`.

- The guard, gates and their commands, which every session runs: `plugins/dk-guard/*`
- Install and settings: `bootstrap.sh`, `settings/*`, `*.claude-plugin/*`
- CI: `.github/workflows/*`

## Customer reply

None: the kit has no customer.
