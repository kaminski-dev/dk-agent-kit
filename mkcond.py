#!/usr/bin/env python3
"""Turn a checked-out tree of the kit (condition A: everything) into condition B or C, in place.

    mkcond.py <tree> B    B: no dk plugin (skills, agents, their scripts, evals and the tests that read them);
                          AGENTS.md without its two lines about the skills. docs/agents and .out-of-scope stay.
    mkcond.py <tree> C    C: B, and no docs/agents, no .out-of-scope; AGENTS.md without its pointer to them.

Only text under test and the checks that pin it change: the guard, its commands and their tests stay as they are.
"""
import json
import pathlib
import re
import shutil
import sys

tree, cond = pathlib.Path(sys.argv[1]), sys.argv[2]
assert cond in ("B", "C")


def edit(path, fn):
    p = tree / path
    old = p.read_text()
    new = fn(old)
    assert new != old, f"{path}: nothing changed"
    p.write_text(new)


def cut(text, start, end, keep_end=True):
    a = text.index(start)
    b = text.index(end, a)
    return text[:a] + (text[b:] if keep_end else text[b + len(end):])


# The gh stand-in is the only file under plugins/dk a guard test needs.
(tree / "tests/fixtures/bin").mkdir(parents=True, exist_ok=True)
shutil.copy2(tree / "plugins/dk/evals/_fixture/bin/gh", tree / "tests/fixtures/bin/gh")

GONE = ["plugins/dk", "tests/skills", "tests/evals", "tests/test_skills.py", "tests/test_evals.py", "tests/test_tier.py",
        "tests/test_retro_extract.py", "tests/test_probe.py", "tests/test_post_deploy_due.py", "tests/test_pr_wait.py",
        "tests/test_repo_owner.py", "tests/test_batch_pr.py", "tests/test_tla_toolchain.sh", "upstream", "THIRD_PARTY",
        "tests/test_sync.sh"]
if cond == "C":
    GONE += ["docs/agents", ".out-of-scope"]
for g in GONE:
    p = tree / g
    if p.is_dir():
        shutil.rmtree(p)
    else:
        p.unlink()
if cond == "C" and not any((tree / "docs").iterdir()):
    (tree / "docs").rmdir()

edit(".claude-plugin/marketplace.json", lambda s: json.dumps(
    {**json.loads(s), "description": "Daniel Kaminski's agent kit: guardrail hooks.",
     "plugins": [p for p in json.loads(s)["plugins"] if p["name"] != "dk"]}, indent=2) + "\n")


def run_py(s):
    out, skip = [], False
    gone = tuple(f'Check("{g}"' for g in GONE if g.startswith("tests/test_"))
    lines = s.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        st = line.strip()
        if st.startswith("skill(") or st.startswith(gone) or (st.startswith("#") and i + 1 < len(lines) and (
                lines[i + 1].strip().startswith(gone) or (st.startswith("# below;") or st.startswith("# It also reads every SKILL.md")))):
            # drop the entry through its closing line
            if not st.startswith("#"):
                depth = line.count("(") - line.count(")") + line.count("[") - line.count("]")
                while depth > 0:
                    i += 1
                    depth += lines[i].count("(") - lines[i].count(")") + lines[i].count("[") - lines[i].count("]")
            i += 1
            continue
        out.append(line)
        i += 1
    s = "\n".join(out)
    s = s.replace('"plugins/dk/evals/_fixture/bin/gh",\n                                            SKILLS + "issue-flow/pr-wait", ', '"tests/fixtures/bin/gh",\n                                            ')
    s = re.sub(r',\s*SKILLS \+ "\*/SKILL\.md", "plugins/dk/agents/\*"\]', "]", s)
    s = s.replace('SKILLS + "post-deploy-check/due",\n                                                   ', "")
    s = s.replace("    # It also runs dk:post-deploy-check's `due` on the fixture issues both read (#227).\n", "")
    s = s.replace('Check("tests/test_repo_rules.py", ["tests/run.py", "upstream/UPSTREAM.md", "README.md"], fast=True)',
                  'Check("tests/test_repo_rules.py", ["tests/run.py"], fast=True)')
    s = re.sub(r'\ndef skill\(name, \*reads\):\n.*?\n\n\n', "\n", s, flags=re.S)
    s = s.replace('SKILLS = "plugins/dk/skills/"\nSKILL_LIB = "tests/skills/_skills.py"\n', "")
    if cond == "C":
        s = s.replace(', ".out-of-scope/*", "docs/agents/triage-labels.md",\n             "docs/agents/workflow.md"]', ', "README.md"]')
    else:
        s = s.replace('"docs/agents/workflow.md"]', '"docs/agents/workflow.md", "docs/agents/issue-tracker.md", "README.md"]')
    return s


edit("tests/run.py", run_py)


def test_run_py(s):
    s = s.replace('SLOW = {"tests/test_dk_gate.py", "tests/test_evals.py", "tests/test_batch_pr.py", "tests/test_dk_gc.sh"}',
                  'SLOW = {"tests/test_dk_gate.py", "tests/test_dk_gc.sh"}')
    s = s.replace('check("map: the skill and runner checks are always-on", {"tests/test_skills.py", "tests/test_run.py"} <= fast,',
                  'check("map: the runner check is always-on", {"tests/test_run.py"} <= fast,')
    s = cut(s, 'got = selected("plugins/dk/skills/handoff/SKILL.md")', 'check("a path with no mapping: every check"')
    s = s.replace('selected("plugins/dk/skills/tdd/SKILL.md", "brand-new/thing.txt")', 'selected("AGENTS.md", "brand-new/thing.txt")')
    s = cut(s, 'skills = {p.parent.name for p in ROOT.glob("plugins/dk/skills/*/SKILL.md")}', "\n# The diff read:")
    return s


edit("tests/test_run.py", test_run_py)
edit("tests/test_repo_rules.py", lambda s: cut(cut(cut(
    s, "# Apache-2.0 asks a changed file to say so", '# `cd "$(mktemp -d)"` stays'),
    'FIXTURE = """## a/b', "# The diff rules on this checkout."),
    "    for path in stale_as_is(paths, upstream):", "    check(f\"diff: {len(paths)} paths changed")
    .replace('upstream = (ROOT / "upstream" / "UPSTREAM.md").read_text()\n', "")
    .replace('check("fixture: a skill change owes no guard test", untested(["plugins/dk/skills/tdd/SKILL.md"]) == {})\n',
             'check("fixture: a docs change owes no guard test", untested(["README.md"]) == {})\n'))


def comment_edit(s):
    s = s.replace('GH = ROOT / "plugins" / "dk" / "evals" / "_fixture" / "bin" / "gh"', 'GH = ROOT / "tests" / "fixtures" / "bin" / "gh"')
    s = s.replace('WATCHER = ROOT / "plugins" / "dk" / "skills" / "issue-flow" / "pr-wait"\n', "")
    s = cut(s, "watcher = re.search(", "shutil.rmtree(root, ignore_errors=True)")
    return s


edit("tests/test_dk_comment_edit.py", comment_edit)
edit("tests/hooks/test_session_baseline.py", lambda s: cut(
    s, "def case_baseline_and_due_agree_on_what_is_overdue(root):", "def dk_repo(root, name")
    .replace('DUE = os.path.join(HERE, "..", "..", "plugins", "dk", "skills", "post-deploy-check", "due")\n', ""))


edit("bootstrap.sh", lambda s: cut(
    s.replace("plugins=(dk-guard dk)", "plugins=(dk-guard)"),
    "# A user skill named like a dk skill wins its bare name over the dk one.", "# a missing settings file merges as {}"))
edit("tests/test_bootstrap.sh", lambda s: cut(
    s, "# a user skill named like a dk skill shadows it", 'echo "bootstrap: all checks passed"'))


def readme(s):
    s = re.sub(r"^\| `plugins/dk` \|.*\n", "", s, flags=re.M)
    s = re.sub(r"^\| `upstream/` \|.*\n", "", s, flags=re.M)
    s = re.sub(r"^\| `THIRD_PARTY/` \|.*\n", "", s, flags=re.M)
    s = cut(s, "A user skill named like a dk skill wins the bare name", "The Bash tool runs zsh, and agents write bash.")
    s = cut(s, "## Workflow\n", "### Where a command gets stopped").replace("### Where a command gets stopped", "## Where a command gets stopped")
    return s


edit("README.md", readme)

rule = ("**A repeated mistake becomes a check, not more prose.** A guard change is replayed against past transcripts "
        "with `tests/hooks/replay_history.py` before it ships.")
workflow = ("## Workflow\n\nIssues live in GitHub Issues and move issue → worktree → PR into `main`. This repo's parameters "
            "are in `docs/agents/workflow.md`, tracker commands in `docs/agents/issue-tracker.md`, labels in "
            "`docs/agents/triage-labels.md`.\n\n")
checks = ("## Checks\n\n`python3 -I tests/run.py origin/main` runs the checks the changes since `origin/main` need; with "
          "no argument it runs every check, as CI does.\n")
(tree / "AGENTS.md").write_text(
    "# dk-agent-kit\n\nA Claude Code marketplace with one plugin, `dk-guard` (hooks and commands, always on). "
    "`README.md` covers install and layout.\n\n## Rules\n\n" + rule + "\n\n" + (workflow if cond == "B" else "") + checks)
print(f"{tree}: condition {cond}")
