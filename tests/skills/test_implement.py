#!/usr/bin/env python3
"""Static checks on the dk:implement skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
errors, skills = lib.errors, lib.skills

implement = skills["implement"].read_text()


def answers_in_ledger(text):
    return "fix what it finds" not in text and re.search(r"by its \*\*Answer findings\*\* step[^\n]*ledger", text)


if not answers_in_ledger(implement):
    errors.append("skills/implement: must answer review findings through dk:code-review's **Answer findings** "
                  "ledger, not fix what the review finds")
# The check itself: the report's own mention of the ledger does not stand in for the review step's (#342).
if answers_in_ledger(re.sub(r"(by its \*\*Answer findings\*\* step)[^\n]*", r"\1.", implement)):
    errors.append("the ledger check passes a review step that drops the ledger")

# The self-pass lives in dk:code-review step 1, which a fanned-out implementer reaches too (#185).
if re.search(r"[Ss]elf-pass", implement):
    errors.append("skills/implement: carries its own self-pass; dk:code-review step 1 holds it (#185)")
if not re.search(r"call the Skill tool with `dk:verify`[^\n]*\n+[^\n]*call the Skill tool with `dk:code-review`",
                 implement):
    errors.append("skills/implement: the dk:code-review call does not follow the dk:verify call directly")

# An unattended run asks only for a closed list of reasons, through the question tool, and lists the rest as
# decisions it took (#126, tstack full-send's "Asking the user").
asking = re.search(r"^## Asking\n.*?(?=^## |\Z)", implement, re.M | re.S)
asking = asking.group(0) if asking else ""
if not asking:
    errors.append("skills/implement: has no ## Asking section")
for what, pattern in (
    ("no proof possible", r"^- [^\n]*no proof[^\n]*possible"),
    ("a ready gate that cannot pass", r"^- [^\n]*ready gate[^\n]*cannot pass"),
    ("a step outside the grant", r"^- [^\n]*outside the grant"),
    ("an ambiguous goal", r"^- [^\n]*goal is ambiguous"),
    ("another PR making this one obsolete", r"^- [^\n]*another PR makes this one obsolete"),
    ("AskUserQuestion with the recommendation first", r"AskUserQuestion.*recommendation first"),
    ("the final message opening with the question when there is no question tool",
     r"no question tool[^.]*open[^.]*final message with the question"),
    ("the Decisions taken list", r"\*\*Decisions taken\*\*"),
):
    if asking and not re.search(pattern, asking, re.M | re.S):
        errors.append(f"skills/implement: its ## Asking section does not name {what}")
report = re.search(r"^## Report\n.*?(?=^## |\Z)", implement, re.M | re.S)
report = report.group(0) if report else ""
if "**Decisions taken**" not in report or not re.search(r"ends with[^.]*verdict[^.]*`dk:issue-flow` step 6", report):
    errors.append("skills/implement: its ## Report must carry **Decisions taken** and end with the verdict "
                  "from `dk:issue-flow` step 6's **Ready gate.**")
# A run can stop before any PR exists, and the report carries the review's own report (#112, CodeRabbit on #136).
for what, pattern, text in (
    ("the PR link only when one exists, in the question", r"PR link when one exists", asking),
    ("a run stopped before any PR: where, the question, Decisions taken, no verdict",
     r"stopped before any PR[^.]*where it stopped[^.]*question[^.]*\*\*Decisions taken\*\*[^.]*no verdict", report),
    ("code-review's Answer findings report: rounds, shortstat, declined issue numbers",
     r"\*\*Answer findings\*\* report \(the rounds run[^)]*shortstat before and after[^)]*declined finding's issue number\)",
     report),
):
    if not re.search(pattern, text):
        errors.append(f"skills/implement: does not name {what}")

# A wave hands each PR over as its implementer returns, and the dry-merge comes in a later message, with a merge
# order for each conflicting pair (#175).
several = re.search(r"^## Several tickets\n.*?(?=^## |\Z)", implement, re.M | re.S)
several = several.group(0) if several else ""
for what, pattern in (
    ("implementers launched in the background, so each return wakes the orchestrator",
     r"in the background[^.]*each[^.]*return[^.]*wakes"),
    ("each PR handed over in its own message as its implementer returns",
     r"[Aa]s each implementer returns[^.]*own message[^.]*verdict"),
    ("the dry-merge in a later message, after the last implementer returns",
     r"last implementer returns[^.]*dry-merge|dry-merge[^.]*last implementer returns"),
    ("a message each for implementers that return together, all sent before the dry-merge starts (an eval run "
     "batched two handovers with the dry-merge)",
     r"return together[^.]*message each[^.]*dry-merge starts only after"),
    ("the merge order for a conflicting pair", r"merge order[^.]*merges first"),
    ("who rebases the later branch, and when", r"[Yy]ou rebase the later branch[^.]*once the first[^.]*merged"),
):
    if not re.search(pattern, several, re.S):
        errors.append(f"skills/implement: its ## Several tickets section does not name {what}")

# The tier sizes verify, review and the PR body; the report states it, so the maintainer sees which path ran (#173).
tier = re.search(r"^\*\*Tier\.\*\*.*$", implement, re.M)
tier = tier.group(0) if tier else ""
for what, pattern in (
    ("the tier script, run from dk:code-review", r"`python3 -I <base directory>/\.\./code-review/tier <base>`"),
    ("the skills that read it", r"`dk:verify`, `dk:code-review` and `dk:pr` each read it"),
):
    if not re.search(pattern, tier):
        errors.append(f"skills/implement: its **Tier.** paragraph does not name {what}")
if not re.search(r"report carries the PR link and its head, the tier line", report):
    errors.append("skills/implement: its ## Report does not state the tier line")

# One surface, one worktree and PR (#204).
surface = re.search(r"^\*\*Same surface\.\*\*[^\n]*", implement, re.M)
surface = surface.group(0) if surface else ""
for what, pattern, text in (
    ("the open ready-for-agent issues on the ticket's surface, by dk:issue-flow step 3's test",
     r"open `ready-for-agent` issues[^.]*surface[^.]*`dk:issue-flow` step 3", surface),
    ("blocked and started issues left where they are",
     r"unblocked, unstarted ones \(no open or merged PR, no worktree\)", surface),
    ("one worktree and one PR carrying each ticket's closing line",
     r"worktree and PR[^.]*each ticket's `Closes` or `Refs` line", surface),
    ("each ticket keeping its own commits and proof", r"own commits and its own proof", surface),
    ("the report naming the tickets taken along", r"report names", surface),
    ("the user's split winning", r"one PR per ticket", surface),
    ("a wave's tickets on one surface sharing an implementer", r"tickets on one surface share one implementer",
     several or ""),
):
    if not re.search(pattern, text):
        errors.append(f"skills/implement: does not name {what}")

lib.finish("dk:implement")
