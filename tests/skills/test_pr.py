#!/usr/bin/env python3
import pathlib
import re
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _skills import errors, finish, names, part, section, skills

# PR, spec and research diagrams follow one set of rules, kept in dk:pr (#116); dk:ordering-check repeats the cap.
pr_skill = skills["pr"].read_text()
if "about 20 arrows" not in section(pr_skill, "Diagram rules", 4):
    errors.append("skills/pr: no #### Diagram rules section with the cap of about 20 arrows")
for name in ("to-spec", "research-codebase"):
    if not re.search(r"\*\*Diagram rules\*\*[^\n]*`dk:pr`", skills[name].read_text()):
        errors.append(f"skills/{name}: does not point its diagrams at the **Diagram rules** in `dk:pr`")

if not re.search(r"`dk:issue-flow`'s \*\*Ownership\.\*\*[^.]*draft", pr_skill):
    errors.append("skills/pr: must say that, where `dk:issue-flow`'s **Ownership.** finds the repo not the "
                  "maintainer's own, the body goes to the maintainer as a draft")

if not re.search(r"Skill tool with `dk:unslop` on title and body before", pr_skill):
    errors.append("skills/pr: must call `dk:unslop` on the title and body before they are shown or posted")

# The body follows the tier, and states it, so the maintainer sees which path ran (#173).
template = part(r"```markdown\n.*?\n```", pr_skill, re.S)
if not re.search(r"^\*\*Tier:\*\* ", template, re.M):
    errors.append("skills/pr: the template does not carry the **Tier:** line")
tier = section(pr_skill, "Tier", 3)
names("skills/pr: its ### Tier section does not name", tier, (
    ("the tier script, run from dk:code-review", r"`python3 -I <base directory>/\.\./code-review/tier <base>`"),
    ("the small body: one sentence, the evidence, the tier line, the closing line",
     r"^- \*\*Small\*\*: [^\n]*opening sentence, the Evidence, the \*\*Tier:\*\* line and the closing line"),
    ("the standard body: the template", r"^- \*\*Standard\*\*: the template"),
    ("the risky body: dk:blast-radius whatever the door", r"^- \*\*Risky\*\*: [^\n]*`dk:blast-radius`[^\n]*whatever the door"),
), re.M)
# The repo's CI paths decide the ci label, through tier's flag (#310).
if re.search(r"^- \*\*(?:Small|Standard|Risky)\*\*: [^\n]*`ci`", tier, re.M):
    errors.append("skills/pr: a tier's row decides the `ci` label, which follows the tier line's `ci: <path>` flag")
ci_label = part(r"^\*\*CI label\.\*\* .*$", tier, re.M)
names("skills/pr: its **CI label.** rule under ### Tier does not name", ci_label, (
    ("the tier line's flag as what sends the reader to ci-label.md",
     r"tier line carries `ci: <path>`, read \[ci-label\.md\]\(ci-label\.md\)"),
    ("no label without the flag, in the Risky tier too", r"[Ww]ithout the flag[^.]*no label[^.]*Risky"),
    ("a label that is never removed, and why", r"[Nn]ever remove the label[^.]*maintainer[^.]*by hand"),
))
ci_file = skills["pr"].parent / "ci-label.md"
ci_file = ci_file.read_text() if ci_file.exists() else ""
names("skills/pr: ci-label.md does not name", ci_file, (
    ("the base it needs, one on the **No CI** line", r"base is on the \*\*No CI\*\* line of `docs/agents/workflow\.md`"),
    ("the call, made once the PR exists", r"`gh pr edit <PR> --add-label ci` once the PR exists"),
    ("a push that brings the flag, at the body's rewrite", r"rewrite the body after a push that brought the flag"),
    ("no label on a base that runs CI", r"base that runs CI[^.]*no label"),
))

evidence = section(pr_skill, "Evidence", 3)
# A change that touches a stored-row path says what it does to rows older than it; dk-guard denies the PR else (#251).
if not re.search(r"^- \*\*Old rows:\*\* ", template, re.M):
    errors.append("skills/pr: the template's Evidence does not carry the **Old rows:** line")
names("skills/pr: its ### Evidence section does not name", evidence, (
    ("an **Old rows:** line whenever tier's line carries the flag",
     r"tier line carries `old rows: <path>`[^\n]*`\*\*Old rows:\*\*` line"),
))

finish("dk:pr")
