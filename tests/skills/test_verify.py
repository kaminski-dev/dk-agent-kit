#!/usr/bin/env python3
"""Static checks on the dk:verify skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import os
import pathlib
import re
import socket
import subprocess
import tempfile

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
errors, skills = lib.errors, lib.skills

# A bug born on the branch passes at the base, so its control is the branch's last pre-fix commit (#112, CodeRabbit on #136).
control = re.search(r"^1\. \*\*Control\*\*.*$", skills["verify"].read_text(), re.M)
if not control or "the branch's last pre-fix commit when the bug came in on this branch" not in control.group(0):
    errors.append("skills/verify: step 4's control must be the branch's last pre-fix commit when the bug came in on this branch")
# CodeRabbit on #136, round 4 (#112): the parent of the commit that brought the bug in has no bug yet, so it would pass.
if control and not re.search(r"parent \(`<fix sha>\^`\) of the fix's first commit[^.]*still has the bug", control.group(0)):
    errors.append("skills/verify: step 4's control for a bug born on the branch must be the parent of the fix's "
                  "first commit, which still has the bug")

# A performance claim owes its spread, so "faster" inside the noise reads as inconclusive (#119).
owe = re.search(r"^## 1\..*?(?=^## 2\.)", skills["verify"].read_text(), re.M | re.S)
perf = re.search(r"^\| Performance claim .*$", owe.group(0) if owe else "", re.M)
perf = perf.group(0) if perf else ""
if not perf:
    errors.append("skills/verify: step 1's proof table has no Performance claim row")
# Its proof is a file of its own, since few changes make a claim and the skill is at its word cap (#279).
if perf and not re.search(r"\[performance\.md\]\(performance\.md\)[^|]*read before the first run", perf):
    errors.append("skills/verify: step 1's Performance claim row does not send its reader to performance.md before the first run")
claim = skills["verify"].parent / "performance.md"
claim = claim.read_text() if claim.is_file() else ""
for what, pattern in (
    ("the limiter", r"\blimiter\b"),
    ("the decision rule written before the first run", r"decision rule\*\*, written before the first run"),
    ("both sides run tuned", r"\btuned\b"),
    ("errors counted", r"errors.*counted"),
    # CodeRabbit on #136 (#112): a faster run with wrong outputs must still fail the claim.
    ("an error threshold in the decision rule that rejects the claim", r"error threshold[^.]*rejects the claim"),
    ("at least 5 alternating runs per side", r"[Aa]t least 5 runs per side, alternating"),
    ("the range reported", r"median and range"),
    # CodeRabbit on #136 (#112): the threshold is judged on errors both sides report.
    ("each side's error count reported beside the threshold", r"median and range, with each side's error count"),
    ("the work confirmed to have happened", r"work confirmed to have happened"),
    ("what spread and effect are, in one unit",
     r"[Ss]pread is the wider of the two sides' ranges \(max minus min\)[^|]*effect the absolute difference of the medians"
     r"[^|]*the metric's own unit"),
    ("the inconclusive verdict when the spread is larger than the effect",
     r"spread larger than the effect.*\*\*inconclusive\*\*"),
):
    if not re.search(pattern, claim):
        errors.append(f"skills/verify: performance.md does not name {what}")

# A fix with no correct test seam is proven by the control run (dk:diagnosing-bugs Phase 5), and a reader of dk:verify
# alone must tell when that holds, or it reports the proof missing or writes the shallow test Phase 5 warns against (#151).
bugfix = re.search(r"^\| Bug fix .*$", owe.group(0) if owe else "", re.M)
bugfix = bugfix.group(0) if bugfix else ""
if not bugfix:
    errors.append("skills/verify: step 1's proof table has no Bug fix row")
for what, pattern in (
    ("the regression test seen red before its green run", r"regression test seen \*\*red\*\*[^|]*before its green run counts"),
    # "Seen red" was self-reported: a fix that shared a commit with its test could only be stated red (#252).
    ("suite-score's branch mode as the red run",
     r"\*\*The red run\*\*: `python3 -I <base directory>/\.\./suite-score/suite-score branch <base> --test '<command>' --setup '<install>'`"),
    # Every worktree starts bare, so tests that need an install end the command before anything is undone (#252).
    ("where that run's install comes from", r"`<install>` the fresh-worktree setup from `workflow\.md`"),
    ("the test named in the red run's output", r"seen red once the `caught` list names it"),
    # Undoing the whole fix at once hides a part no test notices (#279).
    ("each part no test notices, which owes a test or the evidence's reason",
     r"undoes each part of a caught fix on its own: each `not caught: <file>:<lines>` \(exit 1\) owes a test[^|]*"
     r"or a line in the evidence that says why the part needs none"),
    ("the per-part lines in the evidence file", r"per-part lines[^|]*go into `\$RUN/evidence\.md`"),
    ("a mutation by hand when the undone fix does not build", r"`does not build`[^|]*mutate the fix by hand"),
    ("what makes a seam too shallow, without dk:diagnosing-bugs loaded", r"[Nn]o correct seam[^|]*shallower than the bug"),
    ("the control run on the original scenario in the test's place",
     r"control run \(step 4[^)]*\) on the original scenario[^|]*in the test's place"),
    ("the missing seam recorded in the report and the PR", r"report and the PR name the missing seam"),
    ("the regression test owed without that record", r"with no such record, the regression test is owed"),
    # Each fix brought a test file and seeder of its own, since no place said where the case goes (#249).
    ("the suite the case joins, as the verify doc names it",
     r"\*\*Where the case goes\*\*: [^|]*suite[^|]*verify doc names for the area[^|]*row of its table or a story in its harness"),
    ("when a new test file is right, and the PR's one line on it",
     r"new test file is right[^|]*no suite covers the area[^|]*the PR says so in one line"),
):
    if bugfix and not re.search(pattern, bugfix):
        errors.append(f"skills/verify: step 1's Bug fix row does not name {what}")

# A refactor claims no behaviour difference, so no row asked it for more than the tests that were already green (#224).
refactor = re.search(r"^\| Refactor .*$", owe.group(0) if owe else "", re.M)
refactor = refactor.group(0) if refactor else ""
if not refactor:
    errors.append("skills/verify: step 1's proof table has no Refactor row")
for what, pattern in (
    ("when it applies: the change claims no behaviour difference", r"claims no behaviour difference"),
    ("one scenario list covering every entry point the diff touches", r"scenarios?[^|]*every entry point the diff touches"),
    ("both sides driven with the same input", r"control \(step 4\) and on the change[^|]*same input"),
    ("the outputs compared, no difference being the proof", r"outputs compared[^|]*no difference is the proof"),
    ("one mutation of the refactored code that must change an output or turn a test red",
     r"[Oo]ne mutation of the refactored code[^|]*change an output or turn a test red"),
    ("a mutation nothing notices sending the scenarios back for rework", r"mutation nothing notices[^|]*rework"),
    ("a difference fixed, or named in the PR as intended and proved by its own row",
     r"[Aa] difference is a finding[^|]*fixed, or named in the PR as intended[^|]*row for its own kind of change"),
):
    if refactor and not re.search(pattern, refactor):
        errors.append(f"skills/verify: step 1's Refactor row does not name {what}")

# Every proof ran on rows seeded minutes earlier, so a list showed months-old rows after its deploy (#251).
for row, start, claims in (
    ("Read rule over stored rows", r"Read rule over stored rows \([^|]*list[^|]*count[^|]*notification[^|]*report[^|]*\)", (
        ("the old rule and the new one both run on production-shaped rows",
         r"old rule[^|]*and the new one both run on production-shaped rows"),
        ("where those rows come from: the verify doc's **History data**", r"\*\*History data\*\*"),
        ("the rows that differ in either direction listed in the PR, or that none do",
         r"the PR lists the rows that differ in either direction[^|]*or says none do"),
    )),
    ("Migration", r"Migration ", (
        ("the fresh database and the Down half", r"fresh database[^|]*so the Down half runs"),
        ("a database that holds rows written before the migration", r"run on a database that holds rows written before it"),
        ("a classifying column filled for existing rows, or the PR's reason",
         r"column that classifies existing rows is filled for them, or the PR says why old rows need no value"),
    )),
):
    found = re.search(rf"^\| {start}.*$", owe.group(0) if owe else "", re.M)
    if not found:
        errors.append(f"skills/verify: step 1's proof table has no {row} row")
    for what, pattern in claims if found else ():
        if not re.search(pattern, found.group(0)):
            errors.append(f"skills/verify: step 1's {row} row does not name {what}")

# Verify was 25% of a small PR's time; a small change owes a red/green test or one phone-width screenshot (#173).
tier = re.search(r"^\*\*Tier\.\*\*.*$", owe.group(0) if owe else "", re.M)
tier = tier.group(0) if tier else ""
for what, pattern in (
    ("the tier script, run from dk:code-review", r"`python3 -I <base directory>/\.\./code-review/tier <base>`"),
    ("the small tier's red/green test", r"`small` tier[^\n]*regression test seen red, then green"),
    ("the small tier's one phone-width screenshot for a visible change", r"visible change[^\n]*one screenshot at 390 × 844"),
    ("the small tier skipping the stack and the control run", r"no rest of the stack \(steps 2 and 3\) and no control run \(step 4\)"),
    # A small fix with no correct seam has only its control run for proof (#151).
    ("the control run kept for a fix with no correct seam", r"no control run \(step 4\) outside the Bug fix row's no-seam case"),
    ("the small tier's refactor proof: the covering tests unedited and green, and one caught mutation",
     r"`small` tier a refactor owes the existing tests that cover the touched code, unedited and green on the change, "
     r"and one caught mutation"),
    ("the Bug fix row as the place that says where the test goes",
     r"regression test seen red, then green, placed as the Bug fix row says"),
    ("the rows a line with tier's old-rows flag owes (#251)",
     r"line carries `old rows: <path>`[^\n]*Migration row or the Read rule over stored rows row"),
    # One green run hides a test that fails now and then (#280).
    ("the steady run a line with tier's timing flag owes, in every tier",
     r"carries `timing: <test files>`, in any tier[^\n]*`python3 -I <base directory>/\.\./suite-score/suite-score steady <base> "
     r"--test '<command>' --setup '<install>'`"),
    ("the narrowest command that runs the flagged tests", r"`<command>` the narrowest that runs them"),
    ("the steady run's last line, before the tests count as green",
     r"count as green once its last line is `steady: 20 of 20 runs green`"),
    ("the steady run's lines in the evidence file", r"first and last lines go into `\$RUN/evidence\.md`"),
    ("the other tiers owing the table in full", r"`standard` and `risky` tiers owe[^\n]*in full"),
):
    if not re.search(pattern, tier):
        errors.append(f"skills/verify: step 1's **Tier.** paragraph does not name {what}")

# The rule has one home; the tier paragraph, dk:issue-flow's commit step and the ledger's `fixed` outcome point at it (#249).
if lib.CASE_HOME.search(tier):
    errors.append("skills/verify: the **Tier.** paragraph says where the regression case goes; the Bug fix row owns that")
# The suites are a fact of the repo's, listed in its verify doc and by the skills that write and check that doc (#249).
facts = (skills["verify"].parent / "repo-doc.md").read_text()
if not re.search(r"^- \*\*Suites\*\*: per area, the suite a new case joins and how a case is added to it", facts, re.M):
    errors.append("skills/verify: the repo doc's facts need **Suites**: per area, the suite and how a case is added to it")
if not re.search(r"^- \*\*History data\*\*: where production-shaped rows come from \(a generator, an anonymised snapshot\) "
                 r"and how they reach the `dk-pg` database[^\n]*[Rr]aw production data is never", facts, re.M):
    errors.append("skills/verify: the repo doc's facts need **History data**: where production-shaped rows come from and "
                  "how they reach the dk-pg database, raw production data never being the source (#251)")

if not re.search(r"^- \*\*Suites\*\*: .*the command that runs it", facts, re.M):
    errors.append("skills/verify: the repo doc's **Suites** needs the command that runs each suite, which the red run takes (#252)")

# Step 2's port check runs as written. lsof shows a user only their own sockets, so a container's port read as free
# (#337); the lsof on PATH here answers as it does for another user's socket, and a listener of ours stands for theirs.
ports = re.search(r"^- \*\*Ports\*\*: [^`]*`([^`]*<port>[^`]*)`", skills["verify"].read_text(), re.M)
if not ports:
    errors.append("skills/verify: step 2 names no port check")
else:
    with tempfile.TemporaryDirectory() as bin_dir:
        blind = pathlib.Path(bin_dir, "lsof")
        blind.write_text("#!/bin/sh\nexit 1\n")
        blind.chmod(0o755)

        def port_check(port):
            env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
            return subprocess.run(["bash", "-c", ports.group(1).replace("<port>", str(port))], env=env,
                                  capture_output=True, timeout=30).returncode

        with socket.create_server(("127.0.0.1", 0)) as held:
            port = held.getsockname()[1]
            if port_check(port) != 0:
                errors.append("skills/verify: step 2's port check calls a port free that another user's process holds")
        if port_check(port) != 1:
            errors.append("skills/verify: step 2's port check does not exit 1 on a free port")

lib.finish("dk:verify")
