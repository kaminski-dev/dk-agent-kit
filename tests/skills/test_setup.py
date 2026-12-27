#!/usr/bin/env python3
import pathlib
import re
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _skills import DK, errors, finish, names, part

# Evidence's pre-main run needs a workflow.md that names the workflow and the commit its runs tested (#106).
ci_slot = part(r"^- \*\*CI and deploy\*\*: .*(?:\n  .*)*", (DK / "skills/setup/workflow-parameters.md").read_text(), re.M)
names("skills/setup: workflow-parameters.md's **CI and deploy** does not ask for", ci_slot, (
    ("the workflow that runs the CI against `pre-main`", r"which workflow, if any, runs that CI against `pre-main`"),
    ("that workflow by the name `gh run list --workflow` takes", r"by the name `gh run list --workflow` takes"),
    ("how a run shows the commit it tested", r"how one of its runs shows the commit it tested"),
))

params = (DK / "skills/setup/workflow-parameters.md").read_text()
setup = (DK / "skills/setup/SKILL.md").read_text()
if not re.search(r"Add its `## Risk paths` section when the repo has none", setup):
    errors.append("skills/setup: its Workflow step does not add the ## Risk paths section")

# Each slot keeps the words its reader depends on: pr-wait reads backticked bases (#176), batch-pr's finish.py the setup
# line (#181), dk-testlint the mock boundaries (#250), and tier the three kinds of paths (#173, #251, #309).
SLOTS = {
    "No CI": ("backticks", "watcher"),
    "Risk paths": ("`tier`", "never gets the small tier"),
    "Worktree": ("**Fresh-worktree setup**", "finish.py"),
    "Mock boundaries": ("`## Mock boundaries`", "backticked globs", "`dk-testlint`"),
    "Stored-row paths": ("migrations", "queries decide which stored rows a user sees", "`tier`", "`dk-guard`"),
    "CI paths": ("`## CI paths` section of bullets with backticked globs", "paths whose changes need CI before the batch",
                 "names a base under **No CI**", "CI workflows react to a `ci` label", "`tier` script", "`ci: <path>`"),
}
for slot, phrases in SLOTS.items():
    line = part(rf"^- \*\*{slot}\*\*: .*$", params, re.M)
    errors.extend(f"skills/setup: the **{slot}** slot does not say {p!r}" for p in phrases if p not in line)

# The monthly runs come due through a weekly task where the host's scheduler qualifies (#228).
monthly = part(r"^- \*\*Monthly runs\*\*: .*$", setup, re.M)
names("skills/setup: its **Monthly runs** offer does not name", monthly, (
    ("both prompts", r"`/dk:retro scheduled`.*`/dk:verify-doc-check scheduled`"),
    ("the due check each run starts with", r"`dk-runs due`"),
))

# Every gate rejects a test of a mock and a database test it could not run; a gate that lacks either is a gap (#250).
gate = part(r"^- \*\*Gate\*\*: .*(?:\n  .*)*", setup, re.M)
names("skills/setup: its **Gate** step does not name", gate, (
    ("the gate script", r"`\.claude/gate\.sh`"),
    ("the dk-testlint call, and where to read how a gate finds it", r"calls `dk-testlint`.*`dk-testlint --help`"),
    ("the failure when a test's database cannot start", r"fails when a test's database cannot start"),
    ("the self-test case that proves it", r"self-test.*Docker unreachable and a database test in the diff.*non-zero"),
), re.S)
if not re.search(r"^\| `\.claude/gate\.sh` \|", setup, re.M):
    errors.append("skills/setup: its table of files has no row for `.claude/gate.sh`, so the draft can finish without it")

if not re.search(r"^## Stored-row paths\n\n- [^\n]*`\*migrations/\*`", params, re.M):
    errors.append("skills/setup: workflow-parameters.md carries no ## Stored-row paths template that starts with the migrations")
if not re.search(r"^- \*\*Workflow\*\*: [^\n]*`## Stored-row paths` section", setup, re.M):
    errors.append("skills/setup: its Workflow step does not add the ## Stored-row paths section")

finish("dk:setup")
