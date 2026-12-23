#!/usr/bin/env python3
"""Static checks on the dk:pr skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
errors, skills = lib.errors, lib.skills

# PR, spec and research diagrams follow one set of rules, kept in dk:pr (#116): labels and arrows from pstack
# statechart, the box and word limits from pstack ketchup, the build-up series from teach.
pr_skill = skills["pr"].read_text()
diagram_rules = re.search(r"^#### Diagram rules\n.*?(?=^#{1,4} )", pr_skill, re.M | re.S)
diagram_rules = diagram_rules.group(0) if diagram_rules else ""
for what, pattern in (
    ("states and boxes named by what the reader sees", r"what the reader sees"),
    ("arrows that say what happens", r"[Aa]rrow.*says? what happens"),
    ("about 20 arrows at most", r"about 20 arrows"),
    ("at most 6 boxes of at most 8 words", r"six boxes.*eight words"),
    ("status lists kept out of diagrams", r"status list"),
    ("every box connected", r"[Ee]very box connects"),
    ("each fact given once", r"[Ee]ach fact.*once"),
    ("plain-word labels", r"plain words"),
    ("a short build-up series for 3 or more parts", r"short build-up series.*three or more parts"),
):
    if not re.search(pattern, diagram_rules, re.S):
        errors.append(f"skills/pr: its **Diagram rules** under Summary do not name {what}")
for name in ("to-spec", "research-codebase"):
    if not re.search(r"\*\*Diagram rules\*\*[^\n]*`dk:pr`", skills[name].read_text()):
        errors.append(f"skills/{name}: does not point its diagrams at the **Diagram rules** in `dk:pr`")
# The PR opens with the problem, and its title says why the change matters (tstack file-pr).
if not re.search(r"^## Summary\n\n<[^>\n]*problem[^>\n]*>\n\n<diagram", pr_skill, re.M):
    errors.append("skills/pr: the template's Summary does not open with the problem sentence, before the visual")
summary = re.search(r"^### Summary\n.*?(?=^#{1,4} )", pr_skill, re.M | re.S)
if not summary or not re.search(r"one plain sentence on the problem.*before any visual", summary.group(0), re.S):
    errors.append("skills/pr: its Summary section does not open with one plain sentence on the problem, before any visual")
if not re.search(r"^### Title\n\n[^\n]*why the change matters", pr_skill, re.M):
    errors.append("skills/pr: no ### Title section saying the title tells why the change matters")

# #177: a PR on a repo the maintainer does not own goes to them as a draft first.
if not re.search(r"`dk:issue-flow`'s \*\*Ownership\.\*\*[^.]*draft", pr_skill):
    errors.append("skills/pr: must say that, where `dk:issue-flow`'s **Ownership.** finds the repo not the "
                  "maintainer's own, the body goes to the maintainer as a draft")

# #270: the title and body are unslopped before they are shown or posted.
if not re.search(r"Skill tool with `dk:unslop` on title and body before", pr_skill):
    errors.append("skills/pr: must call `dk:unslop` on the title and body before they are shown or posted")

# The body follows the tier, and states it, so the maintainer sees which path ran (#173).
template = re.search(r"```markdown\n.*?\n```", pr_skill, re.S)
if not re.search(r"^\*\*Tier:\*\* ", template.group(0) if template else "", re.M):
    errors.append("skills/pr: the template does not carry the **Tier:** line")
tier = re.search(r"^### Tier\n.*?(?=^#{1,3} )", pr_skill, re.M | re.S)
tier = tier.group(0) if tier else ""
for what, pattern in (
    ("the tier script, run from dk:code-review", r"`python3 -I <base directory>/\.\./code-review/tier <base>`"),
    ("the small body: one sentence, the evidence, the tier line, the closing line",
     r"^- \*\*Small\*\*: [^\n]*opening sentence, the Evidence, the \*\*Tier:\*\* line and the closing line"),
    ("the standard body: the template", r"^- \*\*Standard\*\*: the template"),
    ("the risky body: dk:blast-radius whatever the door", r"^- \*\*Risky\*\*: [^\n]*`dk:blast-radius`[^\n]*whatever the door"),
):
    if not re.search(pattern, tier, re.M):
        errors.append(f"skills/pr: its ### Tier section does not name {what}")
# The repo's CI paths decide the ci label, through tier's flag; the tier decided it before (#310).
if re.search(r"^- \*\*(?:Small|Standard|Risky)\*\*: [^\n]*`ci`", tier, re.M):
    errors.append("skills/pr: a tier's row decides the `ci` label, which follows the tier line's `ci: <path>` flag")
ci_label = re.search(r"^\*\*CI label\.\*\* .*$", tier, re.M)
ci_label = ci_label.group(0) if ci_label else ""
for what, pattern in (
    ("the tier line's flag as what sends the reader to ci-label.md",
     r"tier line carries `ci: <path>`, read \[ci-label\.md\]\(ci-label\.md\)"),
    ("no label without the flag, in the Risky tier too", r"[Ww]ithout the flag[^.]*no label[^.]*Risky"),
    ("a label that is never removed", r"[Nn]ever remove the label"),
):
    if not re.search(pattern, ci_label):
        errors.append(f"skills/pr: its **CI label.** rule under ### Tier does not name {what}")
ci_file = skills["pr"].parent / "ci-label.md"
ci_file = ci_file.read_text() if ci_file.exists() else ""
for what, pattern in (
    ("the base it needs, one on the **No CI** line", r"base is on the \*\*No CI\*\* line of `docs/agents/workflow\.md`"),
    ("the call, made once the PR exists", r"`gh pr edit <PR> --add-label ci` once the PR exists"),
    ("a push that brings the flag, at the body's rewrite", r"rewrite the body after a push that brought the flag"),
    ("no label on a base that runs CI", r"base that runs CI[^.]*no label"),
    ("why the label is never removed", r"[Nn]ever remove the label[^.]*maintainer[^.]*by hand"),
):
    if not re.search(pattern, ci_file):
        errors.append(f"skills/pr: ci-label.md does not name {what}")

# A refactor's proof is a before and after meant to be equal: the scenarios with both sides' result, and the caught
# mutation that shows the comparison could fail (#224).
evidence = re.search(r"^### Evidence\n.*?(?=^#{1,3} )", pr_skill, re.M | re.S)
evidence = evidence.group(0) if evidence else ""
for what, pattern in (
    ("a proof whose before and after are meant to be equal", r"before and after are meant to be equal"),
    ("the scenario list with both sides' result per scenario", r"scenario[^.]*both sides' result"),
    ("the mutation that was caught", r"mutation[^.]*caught"),
    # The small tier runs no control (dk:verify's Tier), so its refactor shows what that tier owes instead.
    ("a small-tier refactor's covering tests green and unedited, with the caught mutation",
     r"[Ii]n the `small` tier[^.]*covering[^.]*unedited[^.]*green[^.]*caught mutation"),
):
    if not re.search(pattern, evidence):
        errors.append(f"skills/pr: its ### Evidence section does not name {what}")
# A change that touches a stored-row path says what it does to rows older than it; dk-guard denies the PR else (#251).
if not re.search(r"^- \*\*Old rows:\*\* ", template.group(0) if template else "", re.M):
    errors.append("skills/pr: the template's Evidence does not carry the **Old rows:** line")
for what, pattern in (
    ("an **Old rows:** line whenever tier's line carries the flag",
     r"tier line carries `old rows: <path>`[^\n]*`\*\*Old rows:\*\*` line"),
    ("what the line says in a repo with no history data", r"no history data and what that leaves unproven"),
    ("the batch PR, which needs none", r"batch PR[^.\n]*needs none"),
):
    if not re.search(pattern, evidence):
        errors.append(f"skills/pr: its ### Evidence section does not name {what}")

lib.finish("dk:pr")
