# Workflow

This repo's parameters for the sequence in the `dk:issue-flow` skill. The kit differs from the client repos in one way: there is no `pre-main` and no deploy.

## Worktree

- Path and branch: `git worktree add ~/workspace/dk-agent-kit-<issue> -b <type>/<issue>-<slug> origin/main`, with `type` one of `fix`, `feat`, `docs`, `chore`. No install step.

## PRs and merge

- PRs target `main`; the maintainer merges. `Closes #N` closes the issue on merge, so there is no batch PR and no post-deploy check.
- CI (`.github/workflows/test.yml`) runs every check with `python3 -I tests/run.py`, once per push to a PR branch and once per push to `main`.
- A merge reaches the maintainer's sessions after `git -C ~/workspace/dk-agent-kit pull` and `/reload-plugins`: the plugins load from that checkout.

## Evidence

- A guard change shows the failing case from `tests/hooks/guard_bash_cases.json` before and after, and its replay against past transcripts. A replay or mutation sweep over a month of transcripts names its `timeout` (`dk:issue-flow` step 4).
- A push gate or `dk-gate` change shows its case in `tests/hooks/test_push_gate.py` or `tests/test_dk_gate.py` before and after, and a headless session (`claude -p --plugin-dir plugins/dk-guard`) with and without the change.
- A session hook change (`require-worktree`, `session-baseline`) shows its fixture case in `tests/hooks/test_require_worktree.py` or `tests/hooks/test_session_baseline.py` before and after, and a headless session (`claude -p --plugin-dir plugins/dk-guard`) with the change.
- A `pr-attribution` change shows its fixture case in `tests/hooks/test_pr_attribution.py` before and after, and a headless session (`claude -p --plugin-dir plugins/dk-guard`) with and without the change, calling a stand-in MCP server's `pull_request_create` so no PR opens.
- A `fork-guard` change shows its fixture case in `tests/hooks/test_fork_guard.py` before and after, its replay against past Agent calls (`tests/hooks/replay_history.py --agent`), and a headless session with and without the change.
- A skill, agent file or `AGENTS.md` change that alters behaviour shows the probe's table and verdict (`dk:writing-for-agents`, The probe), and one run of the skill on a real issue, or says why none was possible. An edit that owes no probe says which kind it is.
- A change to `dk:implement`, `dk:triage`, `dk:code-review`, `dk:verify` or `dk:ordering-check` also shows its eval run: `claude plugin eval plugins/dk --case '<skill>-*' --trust-plugin --scaffold --allow-tools Bash Write Edit --ablation none --no-publish`. The cases replay jetztbar #1091 and clientdata #353 on fixture repos in `plugins/dk/evals/`, a mail sender with a crash window and a test that cannot fail (#388, for the Correctness axis), a Customer rename that commits before its audit row (#394, for a second round on Correctness alone), an `activity` command that crashes on a day with no Audit Operation, against a brief that does not name that day and one that does (#397, for Spec leaving a runtime defect to Correctness unless the spec names its case), a Week Summary mailed twice by a same-key retry that nobody has reproduced (#402, for `dk:ordering-check`, whose replay tests the `gh` stand-in runs on the planted code and on the reference fix), a move of the row format that prints an empty old value differently while the tests stay green (#411, for `dk:verify`'s Refactor row), the #353 fix proved by a control that never shows the bug, beside the same fix with sound evidence (for `dk:code-review`'s Proof axis), plus the skill branches that broke before (#35: uncommitted and untracked work in a review, an issue too thin for a brief, a repo with no database), with stand-ins for `gh`, `govulncheck`, `dk-pg` and the Postgres binaries, so no run reaches GitHub or starts a database. They make paid model calls, so CI runs only `tests/test_evals.py`, which checks the fixtures are red before the fix.

## Risk paths

A change that touches one of these paths is risky at any size (`dk:code-review`'s `tier` script). Each bullet's backticked globs match the repo-relative path without regard to case, and `*` crosses `/`.

- The guard, gates and their commands, which every session runs: `plugins/dk-guard/*`
- Install and settings: `bootstrap.sh`, `settings/*`, `*.claude-plugin/*`
- CI: `.github/workflows/*`

## Customer reply

None: the kit has no customer.
