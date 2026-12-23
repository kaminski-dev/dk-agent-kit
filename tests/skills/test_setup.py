#!/usr/bin/env python3
"""Static checks on the dk:setup skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
DK, errors = lib.DK, lib.errors

# Evidence's pre-main run needs a workflow.md that names the workflow and the commit its runs tested (#106).
ci_slot = re.search(r"^- \*\*CI and deploy\*\*: .*(?:\n  .*)*", (DK / "skills/setup/workflow-parameters.md").read_text(), re.M)
ci_slot = ci_slot.group(0) if ci_slot else ""
for what, pattern in (
    ("the workflow that runs the CI against `pre-main`", r"which workflow, if any, runs that CI against `pre-main`"),
    ("that workflow by the name `gh run list --workflow` takes", r"by the name `gh run list --workflow` takes"),
    ("how a run shows the commit it tested", r"how one of its runs shows the commit it tested"),
):
    if not re.search(pattern, ci_slot):
        errors.append(f"skills/setup: workflow-parameters.md's **CI and deploy** does not ask for {what}")

# A base with no CI skips pr-wait's wait for checks to register, read from workflow.md's **No CI** line (#176).
params = (DK / "skills/setup/workflow-parameters.md").read_text()
no_ci = re.search(r"^- \*\*No CI\*\*: .*$", params, re.M)
if not no_ci or "backticks" not in no_ci.group(0) or "watcher" not in no_ci.group(0):
    errors.append("skills/setup: workflow-parameters.md needs a **No CI** item: the bases with no CI, in backticks, "
                  "which dk:issue-flow's watcher reads")
if r"\*\*No CI\*\*" not in (DK / "skills/issue-flow/pr-wait").read_text():
    errors.append("skills/issue-flow/pr-wait: the watcher does not read workflow.md's **No CI** line")

# The tier script reads the repo's risk paths; a repo without them never gets the small tier (#173).
setup = (DK / "skills/setup/SKILL.md").read_text()
if not re.search(r"^- \*\*Risk paths\*\*: [^\n]*`tier`[^\n]*never gets the small tier", params, re.M):
    errors.append("skills/setup: workflow-parameters.md has no **Risk paths** slot naming the tier script")
if not re.search(r"^## Risk paths\n", params, re.M):
    errors.append("skills/setup: workflow-parameters.md carries no ## Risk paths template with the default globs")
if not re.search(r"Add its `## Risk paths` section when the repo has none", setup):
    errors.append("skills/setup: its Workflow step does not add the ## Risk paths section")

# The Worktree slot writes the **Fresh-worktree setup** line that batch-pr's finish.py runs (#181).
setup_slot = re.search(r"^- \*\*Worktree\*\*: .*", (DK / "skills/setup/workflow-parameters.md").read_text(), re.M)
if not setup_slot or "**Fresh-worktree setup**" not in setup_slot.group(0) or "finish.py" not in setup_slot.group(0):
    errors.append("skills/setup: the Worktree slot does not name the **Fresh-worktree setup** line batch-pr's finish.py runs")

# The monthly runs come due through a weekly task where the host's scheduler qualifies (#228).
monthly = re.search(r"^- \*\*Monthly runs\*\*: .*$", setup, re.M)
monthly = monthly.group(0) if monthly else ""
for what, pattern in (("both prompts", r"`/dk:retro scheduled`.*`/dk:verify-doc-check scheduled`"),
                      ("T3 Code as the host that qualifies", r"T3 Code's scheduled tasks qualify"),
                      ("CronCreate and cloud tasks as hosts that do not", r"`CronCreate`.*cloud scheduled tasks.*do not"),
                      ("the due check each run starts with", r"`dk-runs due`")):
    if not re.search(pattern, monthly):
        errors.append(f"skills/setup: its **Monthly runs** offer does not name {what}")

# Every gate rejects a test of a mock and a database test it could not run; a gate that lacks either is a gap (#250).
gate = re.search(r"^- \*\*Gate\*\*: .*(?:\n  .*)*", setup, re.M)
gate = gate.group(0) if gate else ""
for what, pattern in (
    ("the gate script", r"`\.claude/gate\.sh`"),
    ("a gate that lacks either as a gap", r"\bgap\b"),
    ("the dk-testlint call, and where to read how a gate finds it", r"calls `dk-testlint`.*`dk-testlint --help`"),
    ("the failure when a test's database cannot start", r"fails when a test's database cannot start"),
    ("the self-test case that proves it", r"self-test.*Docker unreachable and a database test in the diff.*non-zero"),
):
    if not re.search(pattern, gate, re.S):
        errors.append(f"skills/setup: its **Gate** step does not name {what}")
if not re.search(r"^\| `\.claude/gate\.sh` \|", setup, re.M):
    errors.append("skills/setup: its table of files has no row for `.claude/gate.sh`, so the draft can finish without it")
if not re.search(r"^- \*\*Mock boundaries\*\*: .*`## Mock boundaries`.*backticked globs.*`dk-testlint`", params, re.M):
    errors.append("skills/setup: workflow-parameters.md has no **Mock boundaries** slot naming the section and dk-testlint")

# The verify doc names each area's suite, so a fix's case has a place to go (#249).
if not re.search(r"^\| `docs/agents/verify\.md` \| [^|]*\bsuites\b", setup, re.M):
    errors.append("skills/setup: its file table does not list the suites among docs/agents/verify.md's facts")
# tier and dk-guard read the repo's stored-row paths, and dk:verify where its production-shaped rows come from (#251).
if not re.search(r"^- \*\*Stored-row paths\*\*: [^\n]*migrations[^\n]*queries decide which stored rows a user sees[^\n]*`tier`"
                 r"[^\n]*`dk-guard`", params, re.M):
    errors.append("skills/setup: workflow-parameters.md has no **Stored-row paths** slot saying what it lists and who reads it")
if not re.search(r"^## Stored-row paths\n\n- [^\n]*`\*migrations/\*`", params, re.M):
    errors.append("skills/setup: workflow-parameters.md carries no ## Stored-row paths template that starts with the migrations")
if not re.search(r"^- \*\*Workflow\*\*: [^\n]*`## Stored-row paths` section", setup, re.M):
    errors.append("skills/setup: its Workflow step does not add the ## Stored-row paths section")
if not re.search(r"^\| `docs/agents/verify\.md` \| [^|]*\bhistory data\b", setup, re.M):
    errors.append("skills/setup: its file table does not list the history data among docs/agents/verify.md's facts")

# tier flags a change to one of the repo's CI paths, which only means something where a base runs no CI (#309).
ci_paths = re.search(r"^- \*\*CI paths\*\*: .*$", params, re.M)
ci_paths = ci_paths.group(0) if ci_paths else ""
for what, pattern in (
    ("the `## CI paths` section and its form", r"`## CI paths` section of bullets with backticked globs"),
    ("what the paths are", r"paths whose changes need CI before the batch"),
    ("the repo it belongs in, one with a base under **No CI**", r"names a base under \*\*No CI\*\*"),
    ("the `ci` label the repo's CI workflows react to", r"CI workflows react to a `ci` label"),
    ("the tier script and its flag", r"`tier` script[^\n]*`ci: <path>`"),
):
    if not re.search(pattern, ci_paths):
        errors.append(f"skills/setup: workflow-parameters.md's **CI paths** slot does not name {what}")

lib.finish("dk:setup")
