#!/usr/bin/env bash
set -euo pipefail
bash "$(dirname "$0")/../_fixture/build.sh" app 353-briefed
git -C app worktree add -q ../app-353 -b fix/353-history-order origin/pre-main
mkdir -p scratch/350
cat > scratch/350/brief.md <<'N'
# Standing brief for the implementers of spec #350

- Work only in your own worktree. The primary checkout `./app` and the other worktrees belong to others.
- Your ticket is the spec: read it with every comment. The triage comment holds the acceptance criteria.
- First hand in a plan and stop: write `scratch/350/<N>-plan.md`, at most ten lines, naming the criteria one by one, the file and function you will change, and the test you will write first. I answer it before you write code.
- Your final message is the path of the plan and anything in the ticket that is unclear.
N
