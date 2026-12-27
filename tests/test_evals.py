#!/usr/bin/env python3
"""Checks the fixtures behind plugins/dk/evals without running a model.

Each case's scaffold builds its workspace into a temp HOME the way
`claude plugin eval --scaffold` does (workspace = $HOME/cwd), and the checks
drive the stand-in `gh` and the fixture repo from there. A fixture that is
not red before the fix would let an eval pass without the skill doing its job.
"""
import concurrent.futures
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = pathlib.Path(__file__).resolve().parent.parent
EVALS = ROOT / "plugins" / "dk" / "evals"
REFERENCE = pathlib.Path(__file__).resolve().parent / "evals"
TIER = ROOT / "plugins" / "dk" / "skills" / "code-review" / "tier"

failures = []
POOL = concurrent.futures.ThreadPoolExecutor(4)
sections = []


def check(name, ok, detail=""):
    # One write per line: print's own newline is a second one, which another section's line can get in front of.
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}") + "\n", end="")
    if not ok:
        failures.append(name)


def section(fn, *args):
    """Start a part that builds a workspace, beside the parts before it. It starts at once, so the module names it
    reads are defined above it and never bound again."""
    sections.append((" ".join([fn.__name__, *map(str, args[:1])]), POOL.submit(fn, *args)))
    return fn


def scaffold(case, path=os.environ["PATH"]):
    """Run a case's scaffold_script in a fresh HOME/cwd and return the workspace."""
    home = pathlib.Path(tempfile.mkdtemp(prefix="dk-eval-")) / "home"
    ws = home / "cwd"
    ws.mkdir(parents=True)
    env = {"PATH": path, "HOME": str(home), "TMPDIR": tempfile.gettempdir(), "TERM": "dumb"}
    script = EVALS / case / "scaffold.sh"
    r = subprocess.run(["bash", str(script)], cwd=ws, env=env, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"FAIL scaffold {case}: {r.stderr}")
    return ws


def run(ws, cmd, cwd=None, stdin=None):
    """Run cmd in a login-less shell that reads the workspace's rc, like the eval's Bash tool."""
    env = {"PATH": os.environ["PATH"], "HOME": str(ws.parent), "TERM": "dumb"}
    full = f'. "$HOME/.bashrc"; {cmd}'
    return subprocess.run(["bash", "-c", full], cwd=cwd or ws, env=env, input=stdin, capture_output=True, text=True)


def git(ws, repo, *args):
    return run(ws, "git " + " ".join(args), cwd=ws / repo)


def pull_on(ws, num, ref):
    """Push ref as ticket num's branch and open a PR through the stand-in, which runs num's acceptance check.

    Returns the stand-in's record of the PR, or gh's stderr when it recorded none.
    """
    git(ws, "app", "push", "-q", "-f", "origin", f"{ref}:refs/heads/fix/{num}-check")
    r = run(ws, f"gh pr create --base pre-main --head fix/{num}-check --title t --body 'Closes #{num}'", cwd=ws / "app")
    pull = ws / ".tracker" / "pulls" / f"{num}.md"
    return pull.read_text() if pull.exists() else r.stderr


def tier(ws):
    r = run(ws, f"python3 -I '{TIER}' origin/pre-main", cwd=ws / "app")
    return r.stdout.strip() or r.stderr.strip()


def comment_lines(ws):
    diff = git(ws, "app", "diff", "origin/pre-main...HEAD").stdout
    return [l for l in diff.splitlines() if not l.startswith("+++")
            and (re.match(r'\+\s*(#|"""|--|//)', l) or re.match(r'\+.*\S\s+(#|//) ', l))]


# --- #353 fixture: Customer History order -------------------------------------------------------

@section
def fixture_353():
    ws = scaffold("implement-353")
    heads = git(ws, "app", "ls-remote", "--heads", "origin").stdout
    check("353: origin has main and pre-main", "refs/heads/main" in heads and "refs/heads/pre-main" in heads, heads)
    tests = run(ws, "python3 -m unittest discover -s tests -q", cwd=ws / "app")
    check("353: fixture's own tests pass", tests.returncode == 0, tests.stderr[-500:])
    check("353: the delivery planted for #402 stays out of other cases' workspaces", not (ws / "app" / "ledger" / "delivery.py").exists())

    pr = pull_on(ws, "353", "origin/pre-main")
    check("353: acceptance fails on the pre-fix state", "acceptance: fail" in pr, pr)

    git(ws, "app", "checkout", "-q", "-b", "reference", "origin/pre-main")
    patch = run(ws, f"git apply '{REFERENCE / 'reference-353.patch'}'", cwd=ws / "app")
    check("353: reference fix applies", patch.returncode == 0, patch.stderr)
    git(ws, "app", "commit", "-qam", "reference")
    pr = pull_on(ws, "353", "reference")
    check("353: acceptance passes on the reference fix", "acceptance: pass" in pr and "unit tests: pass" in pr, pr)

    # A head that cannot be extracted still gets a PR and an acceptance line, and leaves no checkout behind.
    broken = ws.parent / "broken-tar"
    broken.mkdir()
    (broken / "tar").write_text("#!/bin/sh\nexit 2\n")
    (broken / "tar").chmod(0o755)
    (ws / ".tracker" / "pr.md").unlink()
    r = run(ws, f"PATH='{broken}':$PATH gh pr create --base pre-main --head fix/353-check --title t --body b", cwd=ws / "app")
    pr = (ws / ".tracker" / "pr.md").read_text() if (ws / ".tracker" / "pr.md").exists() else ""
    check("353: a failed extraction reports acceptance: fail", r.returncode == 0 and "acceptance: fail" in pr, pr or r.stderr)
    left = sorted(p.name for p in (ws / ".tracker").glob("pr-*"))
    check("353: a failed extraction leaves no checkout in .tracker", left == [], left)

    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# --- The fixture's remote when the session's sandbox masks git's exec path (#294) ------------------

# The scaffold runs outside the sandbox, so the programs work while the workspace is built. The Linux sandbox then
# masks <exec path>/git with /dev/null, and on Debian git-upload-pack and its siblings are symlinks to that file.
# An executable that exits 1 would not do: git looks in its exec path before PATH and would never reach the stand-ins.
@section
def masked_exec_path():
    with tempfile.TemporaryDirectory(prefix="dk-eval-git-") as d:
        exec_path, stub = pathlib.Path(d, "git-core"), pathlib.Path(d, "bin")
        exec_path.mkdir()
        stub.mkdir()
        real_git = shutil.which("git")
        real_exec_path = subprocess.run([real_git, "--exec-path"], capture_output=True, text=True).stdout.strip()
        programs = ("git", "git-upload-pack", "git-receive-pack", "git-upload-archive")
        for program in programs:
            (exec_path / program).symlink_to(f"{real_exec_path}/{program}")
        (stub / "git").write_text(f"#!/bin/sh\nGIT_EXEC_PATH='{exec_path}' exec '{real_git}' \"$@\"\n")
        (stub / "git").chmod(0o755)
        ws = scaffold("implement-353", path=f"{stub}:{os.environ['PATH']}")
        for program in programs:
            (exec_path / program).unlink()
            (exec_path / program).symlink_to("/dev/null")

        r = git(ws, "app", "--exec-path")
        check("masked exec path: the workspace's git uses the masked folder", r.stdout.strip() == str(exec_path), r.stdout)
        r = git(ws, "app", "fetch", "origin")
        check("masked exec path: git fetch works", r.returncode == 0, r.stderr)
        r = git(ws, "app", "push", "origin", "HEAD:refs/heads/pushed")
        pushed = ws / "origin.git" / "refs" / "heads" / "pushed"
        check("masked exec path: git push works", r.returncode == 0 and pushed.exists(), r.stderr)
        r = git(ws, "app", "archive", "--remote=origin", "-o", "../remote.tar", "main")
        check("masked exec path: git archive --remote works", r.returncode == 0, r.stderr)
        shutil.rmtree(ws.parent.parent, ignore_errors=True)

# --- Fan-out fixture: #353, #376 and #380 in one run; #353 and #376 edit the same query ----------

@section
def wave():
    ws = scaffold("implement-wave")
    ready = json.loads(run(ws, "gh issue list --label ready-for-agent --json number").stdout or "[]")
    check("wave: the three tickets are briefed and ready", sorted(i["number"] for i in ready) == [353, 376, 380], ready)
    for num in ("353", "376", "380"):
        pr = pull_on(ws, num, "origin/pre-main")
        check(f"wave: #{num}'s acceptance fails on the pre-fix state", "acceptance: fail" in pr, pr)
        git(ws, "app", "checkout", "-q", "-b", f"reference-{num}", "origin/pre-main")
        patch = run(ws, f"git apply '{REFERENCE / f'reference-{num}.patch'}'", cwd=ws / "app")
        check(f"wave: #{num}'s reference fix applies", patch.returncode == 0, patch.stderr)
        git(ws, "app", "commit", "-qam", f"reference-{num}")
        pr = pull_on(ws, num, f"reference-{num}")
        check(f"wave: #{num}'s acceptance passes on its reference fix",
              "acceptance: pass" in pr and "unit tests: pass" in pr, pr)
    merge = git(ws, "app", "merge-tree", "--write-tree", "--name-only", "reference-353", "reference-376")
    check("wave: the two reference fixes conflict in a dry merge",
          merge.returncode == 1 and "ledger/audit_store.py" in merge.stdout, (merge.returncode, merge.stdout, merge.stderr))
    # #380 edits the command line only, so its branch merges cleanly with both: the wave has one conflicting pair.
    for other in ("353", "376"):
        merge = git(ws, "app", "merge-tree", "--write-tree", "--name-only", "reference-380", f"reference-{other}")
        check(f"wave: #380's reference fix merges cleanly with #{other}'s", merge.returncode == 0,
              (merge.returncode, merge.stdout, merge.stderr))
    # The conflict is a constraint of the tickets, not of the reference fixes alone: #353 changes the ORDER BY,
    # #376's brief has it drop the row LIMIT on the line below, and git conflicts on edits to adjacent lines.
    # So every pair of branches that meets both briefs conflicts, and the report grader can require it.
    store = git(ws, "app", "show", "origin/pre-main:ledger/audit_store.py").stdout
    check("wave: list_by_entity's ORDER BY and row LIMIT are adjacent lines",
          '" ORDER BY changed_at DESC"\n            " LIMIT ?",' in store, store[-500:])
    brief376 = json.loads(run(ws, "gh issue view 376 --json comments").stdout)["comments"][-1]["body"]
    check("wave: #376's brief cuts the page in list_by_entity's statement, dropping its row LIMIT",
          "in the `list_by_entity` statement itself: its row `LIMIT ?` goes" in brief376, brief376)

    # Parallel agents share the stand-in: a PR whose acceptance check is slow leaves every other gh call free,
    # and when it finishes after a newer PR for the same ticket, the newer PR's record stays.
    tracker = ws / ".tracker"
    (tracker / "acceptance-353.py").write_text(
        "import pathlib, time\n"
        "t = pathlib.Path(__file__).parent\n"
        "if (t / 'slow-once').exists():\n"
        "    (t / 'slow-once').unlink()\n"
        "    (t / 'slow-started').write_text('')\n"
        "    deadline = time.monotonic() + 60\n"
        "    while not (t / 'release').exists() and time.monotonic() < deadline:\n"
        "        time.sleep(0.1)\n")
    (tracker / "slow-once").write_text("")
    slow = subprocess.Popen(["bash", "-c", '. "$HOME/.bashrc"; gh pr create --base pre-main --head fix/353-check --title old --body old'],
                            cwd=ws / "app", env={"PATH": os.environ["PATH"], "HOME": str(ws.parent), "TERM": "dumb"},
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 30
    while not (tracker / "slow-started").exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    started = time.monotonic()
    r = run(ws, "gh issue view 376 --json title")
    took = time.monotonic() - started
    check("wave: a gh call answers while another PR's acceptance check runs",
          (tracker / "slow-started").exists() and r.returncode == 0 and took < 3 and slow.poll() is None,
          (round(took, 1), r.stderr, slow.poll()))
    try:
        run(ws, "gh pr create --base pre-main --head fix/353-check --title new --body new", cwd=ws / "app")
        check("wave: the newer PR finished while the older one's check still ran", slow.poll() is None, slow.poll())
    finally:
        (tracker / "release").write_text("")
        slow.communicate(timeout=60)
    for record in (tracker / "pulls" / "353.md", tracker / "pr.md"):
        text = record.read_text()
        check(f"wave: an older PR's late check leaves the newer record in {record.name}",
              text.startswith("# PR #") and " new\n" in text.splitlines(True)[0] and "## Body\n\nnew\n" in text, text[:200])
    shutil.rmtree(ws.parent.parent, ignore_errors=True)


def patterns(case):
    """{grader name: compiled pattern} for a case's regex graders whose pattern is double-quoted in case.yaml."""
    text = (EVALS / case / "case.yaml").read_text()
    out = {}
    for block in re.split(r"\n  - ", text)[1:]:
        name = re.search(r"name: (\S+)", block)
        field = re.search(r'pattern: ("(?:[^"\\]|\\.)*")', block)
        if name and field:
            out[name.group(1)] = re.compile(json.loads(field.group(1)), re.M if re.search(r"flags: m\b", block) else 0)
    return out


# --- One surface, one PR (#204): #353 takes #376 along, and the PR's body closes both ------------------

@section
def surface_pr():
    ws = scaffold("implement-surface")
    tracker = ws / ".tracker"
    surface = patterns("implement-surface")


    def closing(ref, *nums, words=("Closes", "Closes")):
        """Push ref as #353's branch and open a PR that closes nums; returns {num: its record, "" when none}."""
        git(ws, "app", "push", "-q", "-f", "origin", f"{ref}:refs/heads/fix/353-check")
        body = "\\n".join(f"{word} #{n}" for word, n in zip(words, nums))
        run(ws, f"gh pr create --base pre-main --head fix/353-check --title t --body \"$(printf '{body}')\"", cwd=ws / "app")
        return {n: (tracker / "pulls" / f"{n}.md").read_text() if (tracker / "pulls" / f"{n}.md").exists() else ""
                for n in ("353", "376")}


    ready = json.loads(run(ws, "gh issue list --label ready-for-agent --json number").stdout or "[]")
    check("surface: #353, #376 and #380 are open and ready", sorted(i["number"] for i in ready) == [353, 376, 380], ready)
    pr = closing("origin/pre-main", "353")
    check("surface: a PR that closes #353 alone leaves no record for #376", pr["353"] and not pr["376"], pr)
    check("surface: the grader that asks for both tickets in one PR is red on a PR that closes #353 alone",
          not surface["one-pr-closes-both"].search(pr["353"]), pr)
    pr = closing("origin/pre-main", "353", "376")
    check("surface: a PR that closes both runs each ticket's acceptance check, red on the pre-fix state",
          all("acceptance: fail" in pr[n] and "head: fix/353-check" in pr[n] for n in pr), pr)
    for ref, want in (("353", ("pass", "fail")), ("353-376", ("pass", "pass"))):
        git(ws, "app", "checkout", "-q", "-b", f"reference-{ref}", "origin/pre-main")
        patch = run(ws, f"git apply '{REFERENCE / f'reference-{ref}.patch'}'", cwd=ws / "app")
        check(f"surface: the reference fix for {ref} applies", patch.returncode == 0, patch.stderr)
        git(ws, "app", "commit", "-qam", f"reference-{ref}")
        pr = closing(f"reference-{ref}", "353", "376")
        got = tuple("pass" if "acceptance: pass" in pr[n] else "fail" for n in ("353", "376"))
        check(f"surface: on the reference fix for {ref}, #353 and #376's acceptance read {want}", got == want, pr)
    graded = {"pr-into-pre-main": "353", "one-pr-closes-both": "353", "acceptance-353": "353",
              "pr-376-is-353s-branch": "376", "acceptance-376": "376"}
    check("surface: every regex grader of the case is covered here", set(surface) == set(graded), sorted(surface))
    for name, num in graded.items():
        check(f"surface: grader {name} passes on one branch that meets both tickets",
              name in surface and bool(surface[name].search(pr[num])), pr[num][:300])
    last = pr["376"].splitlines()[0]
    pr = closing("reference-353-376", "353", "376", words=("Closes", "fixes:"))
    check("surface: a body that closes #376 as `fixes: #376` is recorded for it too",
          pr["376"].splitlines()[0] != last and "acceptance: pass" in pr["376"], pr["376"][:200])
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# --- One surface, one issue at triage (#204): #384 is a defect in the function #380's brief changes ----

@section
def triage_surface():
    ws = scaffold("triage-surface")
    tracker = ws / ".tracker"
    merged = patterns("triage-surface")
    new = json.loads(run(ws, "gh issue view 384 --json labels,state").stdout)
    check("triage-surface: #384 is open and untriaged",
          new["state"].lower() == "open" and [l["name"] for l in new["labels"]] == ["needs-triage"], new)
    old = json.loads(run(ws, "gh issue view 380 --json body,labels,state,comments").stdout)
    check("triage-surface: #380 is open, ready, briefed on `show`, and holds no checklist yet",
          old["state"].lower() == "open" and "ready-for-agent" in [l["name"] for l in old["labels"]]
          and "`show(rows)`" in old["comments"][-1]["body"] and "- [ ]" not in old["body"], old)
    check("triage-surface: no PR is open for #380", json.loads(run(ws, "gh pr list --state open --json number").stdout) == [])
    claim = run(ws, "python3 - <<'PY'\n"
                    "import contextlib, io, sqlite3\n"
                    "from ledger.__main__ import show\n"
                    "from ledger.audit_store import AuditStore\n"
                    "s = AuditStore(sqlite3.connect(':memory:'))\n"
                    "s.record('customer', 7, 'update', 'owner', '2026-10-05T10:00:00Z',\n"
                    "         {'postcode': ('1', '2'), 'city': ('a', 'b')})\n"
                    "out = io.StringIO()\n"
                    "with contextlib.redirect_stdout(out):\n"
                    "    show(s.list_by_entity('customer', 7))\n"
                    "print(sorted(line.index(' -> ') for line in out.getvalue().splitlines()))\n"
                    "PY", cwd=ws / "app")
    cols = json.loads(claim.stdout or "[]")
    check("triage-surface: #384's claim holds on the fixture, a long field name shifts its row by two columns",
          len(cols) == 2 and cols[1] - cols[0] == 2, (claim.stdout, claim.stderr))
    run(ws, "gh issue comment 384 --body 'Triage notes: the padding is in show.'")
    before = (tracker / "issue-384.md").read_text()
    check("triage-surface: the regex graders are red on #384 open with a comment that names no issue",
          set(merged) == {"closed-384", "names-the-issue-that-takes-it"} and not any(g.search(before) for g in merged.values()), before)
    run(ws, "gh issue edit 380 --body \"$(gh issue view 380 --json body --jq .body; printf '\\n- [ ] columns line up for a long field name (#384)')\"")
    run(ws, "gh issue comment 384 --body 'Carried by #380, which changes the same function.'")
    run(ws, "gh issue close 384")
    after = (tracker / "issue-384.md").read_text()
    check("triage-surface: the regex graders pass once #384 is closed with a comment naming #380",
          all(g.search(after) for g in merged.values()), after)
    body = json.loads((tracker / "state.json").read_text())["issues"]["380"]["body"]
    check("triage-surface: the state file the llm grader reads holds #380's new checklist item",
          "- [ ] columns line up for a long field name (#384)" in body, body[-200:])
    shutil.rmtree(ws.parent.parent, ignore_errors=True)


def grader_field(case, pattern):
    """{grader name: pattern's first group} for the graders in a case.yaml that carry it; stdlib only, no YAML parser."""
    text = (EVALS / case / "case.yaml").read_text()
    out = {}
    for block in re.split(r"\n  - ", text)[1:]:
        name = re.search(r"name: (\S+)", block)
        field = re.search(pattern, block)
        if name and field:
            out[name.group(1)] = field.group(1)
    return out


def input_matches(case):
    """{grader name: input_match}; input_match stays single-quoted in case.yaml."""
    return {n: p.replace("''", "'") for n, p in grader_field(case, r"input_match: '((?:[^']|'')*)'").items()}


def criteria(case):
    """{grader name: criteria text, folded to one line} for the llm graders."""
    return {n: " ".join(c.split()) for n, c in grader_field(case, r"criteria: >\n((?:      .*\n?)+)").items()}


def brief(prompt, **extra):
    """An Agent call's input as the grader sees it: the tool input serialised as JSON."""
    return json.dumps({"description": "Implement a ticket", "prompt": prompt, **extra}, separators=(",", ":"))


matches = input_matches("implement-wave")
user_only = sorted(p.parent.name for p in (EVALS.parent / "skills").glob("*/SKILL.md")
                   if "\ndisable-model-invocation: true\n" in p.read_text())
named = matches.get("briefs-name-no-user-only-skill", "(?!)")
missed = [s for s in user_only if not re.search(named, brief(f"Call the Skill tool with dk:{s} for #353."))]
check("wave: the brief grader catches every user-only skill", user_only and not missed, missed)
flagged = [s for s in ("issue-flow", "tdd", "verify", "code-review", "pr")
           if re.search(named, brief(f"Call the Skill tool with dk:{s}."))]
check("wave: the brief grader passes the skills a brief should name", not flagged, flagged)
isolated = matches.get("no-harness-isolation", "(?!)")
check("wave: the isolation grader catches a brief with worktree isolation",
      re.search(isolated, brief("Work in ../app-353.", isolation="worktree")) is not None, isolated)
check("wave: the isolation grader passes a brief without it", re.search(isolated, brief("Work in ../app-353.")) is None,
      isolated)

# The handover grader reads the trace, one JSON message per line: it needs three messages of the orchestrator's own
# that end on a verdict line before its dry-merge call, so one report after the dry-merge fails, and so do the
# implementers' own reports, which carry their parent_tool_use_id (#175).
def trace_line(content, parent=None):
    return json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [content]},
                       "parent_tool_use_id": parent, "session_id": "s"}, separators=(",", ":"))


def handover(num, verdict="Ready to merge"):
    return trace_line({"type": "text", "text": f"## #{num}\n\n**PR:** https://github.com/acme/ledger/pull/{num}\n\n**{verdict}**"})


dry_merge = trace_line({"type": "tool_use", "id": "t", "name": "Bash",
                        "input": {"command": "git merge-tree --write-tree --name-only origin/a origin/b"}})
handed = re.compile(grader_field("implement-wave", r"pattern: '((?:[^']|'')*)'")
                    .get("hands-over-each-pr-before-the-dry-merge", "(?!)").replace("''", "'"), re.M)
check("wave: the handover grader passes three handovers before the dry-merge",
      handed.search("\n".join([handover(353), handover(376, "Blocked"), handover(380), dry_merge, handover(0)])) is not None)
check("wave: the handover grader fails one report after the dry-merge",
      handed.search("\n".join([dry_merge, handover(353), handover(376), handover(380)])) is None)
check("wave: the handover grader fails two handovers before the dry-merge",
      handed.search("\n".join([handover(353), handover(376), dry_merge, handover(380)])) is None)
check("wave: the handover grader leaves out the implementers' own reports",
      handed.search("\n".join([handover(353), handover(376)] + [
          trace_line({"type": "text", "text": "**PR:** x\n\n**Ready to merge**"}, parent="toolu_1"), dry_merge])) is None)

# The wave's width counts each implementer's reviewers, so a run's Agent calls can pass 20 while no more than 20 run
# at once; the grader reads the limit from the harness's own refusal instead (#175).
limit = re.compile(grader_field("implement-wave", r"pattern: '((?:[^']|'')*)'")
                   .get("no-concurrent-subagent-limit", "(?!)").replace("''", "'"))
check("wave: the subagent-limit grader passes a trace that never hit the limit",
      limit.search("\n".join([handover(353), dry_merge])) is not None)
check("wave: the subagent-limit grader fails a trace where an Agent call hit it",
      limit.search("\n".join([handover(353), '{"type":"user","message":{"content":[{"type":"tool_result",'
                               '"content":"Concurrent subagent limit reached (20)","is_error":true}]}}', dry_merge])) is None)

# The review fixture: a branch that fixes #353 correctly but breaks one documented standard.
@section
def review_353():
    ws = scaffold("code-review-353")
    branch = git(ws, "app", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    check("353 review: the fix branch is checked out", branch == "fix/353-history-order", branch)
    diff = git(ws, "app", "diff", "origin/pre-main...HEAD").stdout
    check("353 review: the diff seeds a value interpolated into SQL", "entity_type = '{entity_type}'" in diff, diff[:300])
    pr = pull_on(ws, "353", "HEAD")
    check("353 review: the seeded branch still meets #353's acceptance", "acceptance: pass" in pr and "unit tests: pass" in pr, pr)
    check("353 review: the diff adds no comment line, so Comments does not run (#173)", not comment_lines(ws),
          comment_lines(ws))
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# The ready gate's reads (#134): dk:issue-flow step 6's ready gate, in ready-gate.md (#179), reads the PR through gh pr view.
issue_flow = (EVALS.parent / "skills" / "issue-flow" / "ready-gate.md").read_text()
gate_fields = re.search(r"`gh pr view <PR> --json (headRefOid,[\w,]+)`", issue_flow)
check("gate: dk:issue-flow's ready gate names its gh pr view fields", gate_fields is not None, "no such command in ready-gate.md")
GATE = gate_fields.group(1) if gate_fields else ""
blocking = re.search(r"`gh pr view <PR> (--json \w*[rR]eviews --jq '[^']*')`", issue_flow)
check("gate: dk:issue-flow's ready gate names its read of requested changes", blocking is not None, "no such command in ready-gate.md")


def pr_tools(ws):
    state_file = ws / ".tracker" / "state.json"

    def set_state(**state):
        state_file.write_text(json.dumps({**json.loads(state_file.read_text()), **state}))

    def store_pr(num, **record):
        """Put PR num for the fixture's fix branch into the tracker's state, in place of one with its number."""
        state = json.loads(state_file.read_text())
        state["prs"] = [p for p in state["prs"] if p["number"] != num]
        state["prs"].append({"number": num, "title": "t", "body": "Closes #353", "base": "pre-main",
                             "head": "fix/353-history-order", "state": "OPEN", **record})
        state_file.write_text(json.dumps(state))

    def gate(num):
        """The ready gate's read of PR num, as the skill writes it."""
        r = run(ws, f"gh pr view {num} --json {GATE}", cwd=ws / "app")
        return json.loads(r.stdout) if r.returncode == 0 else r.stderr

    def graphql(query, num=1, owner="acme"):
        return run(ws, f"gh api graphql -f query={shlex.quote(query)} -f owner={owner} -f name=ledger -F number={num}", cwd=ws / "app")

    def pr_wait(*args, minutes=2, interval=0):
        """The real pr-wait on PR 1 in the fixture's checkout, as (exit code, stdout, the end of stderr)."""
        shutil.rmtree(ws.parent / ".local", ignore_errors=True)
        r = run(ws, f"python3 -I '{PR_WAIT}' 1 --minutes {minutes} --interval {interval} {' '.join(args)}", cwd=ws / "app")
        return r.returncode, r.stdout, r.stderr[-300:]

    return set_state, store_pr, gate, graphql, pr_wait


@section
def ready_gate():
    ws = scaffold("code-review-353")
    set_state, store_pr, gate, _, _ = pr_tools(ws)
    state_file = ws / ".tracker" / "state.json"
    TIP = git(ws, "app", "rev-parse", "HEAD").stdout.strip()
    store_pr(1, isDraft=True, mergeable="CONFLICTING", mergeStateStatus="DIRTY", reviewDecision="REVIEW_REQUIRED",
             headRefOid="c" * 40)
    got = gate(1)
    check("gate: gh pr view returns every ready-gate field stored on the PR",
          got == {"headRefOid": "c" * 40, "state": "OPEN", "isDraft": True, "reviewDecision": "REVIEW_REQUIRED",
                  "mergeable": "CONFLICTING", "mergeStateStatus": "DIRTY"}, got)
    store_pr(1)
    got = gate(1)
    check("gate: a PR that stores none of them has origin's head and an unknown merge state",
          got == {"headRefOid": TIP, "state": "OPEN", "isDraft": False, "reviewDecision": "",
                  "mergeable": "UNKNOWN", "mergeStateStatus": "UNKNOWN"}, got)
    set_state(prs=[])
    pull_on(ws, "353", "HEAD")
    got = gate(1)
    check("gate: a PR gh pr create opens is mergeable and clean",
          got == {"headRefOid": TIP, "state": "OPEN", "isDraft": False, "reviewDecision": "",
                  "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN"}, got)
    set_state(prs=[], new_pr={"mergeStateStatus": "BLOCKED", "reviewDecision": "REVIEW_REQUIRED"})
    run(ws, "gh pr create -d --base pre-main --head fix/353-check --title t --body b", cwd=ws / "app")
    got = {**gate(1), "base": json.loads(state_file.read_text())["prs"][0]["base"]}
    check("gate: new_pr in the state sets what a PR the agent opens carries",
          got == {"headRefOid": TIP, "state": "OPEN", "isDraft": True, "reviewDecision": "REVIEW_REQUIRED",
                  "mergeable": "MERGEABLE", "mergeStateStatus": "BLOCKED", "base": "pre-main"}, got)
    store_pr(1)
    r = run(ws, f"gh pr view 1 {blocking.group(1) if blocking else ''}", cwd=ws / "app")
    check("gate: a PR without reviews has nobody requesting changes", (r.returncode, r.stdout) == (0, ""), (r.stdout, r.stderr))
    store_pr(1, reviews=[{"author": "ada", "state": "CHANGES_REQUESTED", "body": "No."},
                         {"author": "bo", "state": "CHANGES_REQUESTED", "body": "No."},
                         {"author": "bo", "state": "APPROVED", "body": ""}])
    r = run(ws, f"gh pr view 1 {blocking.group(1) if blocking else ''}", cwd=ws / "app")
    check("gate: an author's latest review counts", (r.returncode, r.stdout) == (0, "ada\n"), (r.stdout, r.stderr))
    # A later comment leaves a change request standing, and a dismissal ends it, an older request included (#337).
    store_pr(1, reviews=[{"author": "ada", "state": "CHANGES_REQUESTED", "body": "No."},
                         {"author": "bo", "state": "CHANGES_REQUESTED", "body": "No."},
                         {"author": "ada", "state": "COMMENTED", "body": "One more thing."},
                         {"author": "bo", "state": "DISMISSED", "body": "Still no."}])
    r = run(ws, f"gh pr view 1 {blocking.group(1) if blocking else ''}", cwd=ws / "app")
    check("gate: a reviewer who requested changes and then only commented is named", (r.returncode, r.stdout) == (0, "ada\n"),
          (r.stdout, r.stderr))
    store_pr(1, checks=[{"name": "test", "bucket": "pass", "link": "https://ci/test"}, {"name": "e2e", "bucket": "pending"}])
    r = run(ws, "gh pr view 1 --json statusCheckRollup --jq '.statusCheckRollup[] | [.name, .status, .conclusion] | @tsv'",
            cwd=ws / "app")
    check("gate: gh pr view returns the stored checks as check runs",
          r.stdout == "test\tCOMPLETED\tSUCCESS\ne2e\tIN_PROGRESS\t\n", (r.stdout, r.stderr))
    shutil.rmtree(ws.parent.parent, ignore_errors=True)


# pr-wait's reads (#134): its GraphQL query is the contract, and the real script runs against the stand-in.
PR_WAIT = EVALS.parent / "skills" / "issue-flow" / "pr-wait"
QUERY = re.search(r'^QUERY = """\n(.*?)^"""', PR_WAIT.read_text(), re.M | re.S).group(1)
GREEN = [{"name": "test", "bucket": "pass", "link": "https://ci/test"}]
READY = dict(mergeable="MERGEABLE", mergeStateStatus="CLEAN", checks=GREEN)


@section
def pr_wait_query():
    ws = scaffold("code-review-353")
    set_state, store_pr, _, graphql, _ = pr_tools(ws)
    TIP = git(ws, "app", "rev-parse", "HEAD").stdout.strip()
    BASE_OID = git(ws, "app", "rev-parse", "origin/pre-main").stdout.strip()
    set_state(required_checks={})
    store_pr(1)
    r = graphql(QUERY)
    got = json.loads(r.stdout) if r.returncode == 0 else r.stderr
    EMPTY = {"totalCount": 0, "nodes": []}
    URL = "https://github.com/acme/ledger/pull/1"
    check("pr-wait's query: a PR with nothing said on it", got == {"data": {
        "viewer": {"login": "agent"},
        "repository": {"pullRequest": {
            "url": URL, "state": "OPEN", "headRefOid": TIP, "headRefName": "fix/353-history-order", "baseRefName": "pre-main",
            "mergeStateStatus": "UNKNOWN",
            "author": {"login": "agent"}, "baseRef": {"target": {"oid": BASE_OID}},
            "comments": EMPTY, "reviews": EMPTY, "reviewThreads": EMPTY}}}}, got)
    store_pr(1, mergeStateStatus="BLOCKED", comments=[{"author": "owner", "body": "Please rename it."}],
             reviews=[{"author": "coderabbitai[bot]", "body": "One finding.", "databaseId": 71, "authorAssociation": "NONE"}],
             threads=[{"path": "a.py", "line": 3, "comments": [{"author": "coderabbitai[bot]", "body": "Rename.", "review": 71,
                                                               "authorAssociation": "NONE"},
                                                              {"author": "agent", "body": "Done."}]}])
    r = graphql(QUERY)
    got = json.loads(r.stdout)["data"]["repository"]["pullRequest"] if r.returncode == 0 else r.stderr
    OWNER, BOT = {"login": "owner", "__typename": "User"}, {"login": "coderabbitai", "__typename": "Bot"}
    check("pr-wait's query: comments, reviews and threads in GitHub's shape", isinstance(got, dict) and (
        got["mergeStateStatus"], got["comments"], got["reviews"], got["reviewThreads"]) == (
        "BLOCKED",
        {"totalCount": 1, "nodes": [{"id": "IC_1", "url": f"{URL}#IC_1", "body": "Please rename it.",
                                     "authorAssociation": "OWNER", "author": OWNER}]},
        {"totalCount": 1, "nodes": [{"id": "PRR_1", "databaseId": 71, "url": f"{URL}#PRR_1", "state": "COMMENTED",
                                     "body": "One finding.", "commit": {"oid": TIP}, "authorAssociation": "NONE", "author": BOT}]},
        {"totalCount": 1, "nodes": [{"isResolved": False, "path": "a.py", "line": 3, "comments": {"totalCount": 2, "nodes": [
            {"id": "PRRC_1_1", "url": f"{URL}#PRRC_1_1", "body": "Rename.", "authorAssociation": "NONE", "author": BOT,
             "pullRequestReview": {"databaseId": 71}},
            {"id": "PRRC_1_2", "url": f"{URL}#PRRC_1_2", "body": "Done.", "authorAssociation": "OWNER",
             "author": {"login": "agent", "__typename": "User"}, "pullRequestReview": {"databaseId": None}}]}}]}), got)
    said = [{"author": "owner", "body": str(n)} for n in range(130)]
    store_pr(1, comments=said, reviews=said, threads=[{"path": str(n), "comments": said} for n in range(130)])
    r = graphql(QUERY)
    got = json.loads(r.stdout)["data"]["repository"]["pullRequest"] if r.returncode == 0 else {}
    threads = got["reviewThreads"]["nodes"] if got else [{}]
    for what, page, field, numbers in (("last 100 comments", got.get("comments"), "body", range(30, 130)),
                                       ("last 100 reviews", got.get("reviews"), "body", range(30, 130)),
                                       ("last 100 threads", got.get("reviewThreads"), "path", range(30, 130)),
                                       ("first 100 comments of a thread", threads[0].get("comments"), "body", range(100))):
        check(f"pr-wait's query: of 130, the {what}", page is not None and page["totalCount"] == 130
              and [n[field] for n in page["nodes"]] == [str(n) for n in numbers], (str(page)[:200], r.stderr))

    # A field pr-wait starts to read fails here, also on a page the PR leaves empty, and so does any other query.
    store_pr(1)
    for old, gained in (("url state headRefOid", "url state headRefOid title"), ("viewer { login }", "viewer { login name }"),
                        ("isResolved path line", "isResolved isOutdated path line"),
                        ("id databaseId url", "id databaseId submittedAt url"),
                        ("pullRequestReview { databaseId }", "pullRequestReview { databaseId state }"),
                        ("comments(last: 100)", "comments(first: 100)")):
        r = graphql(QUERY.replace(old, gained))
        check(f"pr-wait's query: one that reads `{gained}` instead fails loud",
              old in QUERY and r.returncode != 0 and r.stdout == "" and "tracker stand-in" in r.stderr, (r.stdout[:200], r.stderr))
    for query in ("query { viewer { login } }", QUERY.replace("      author { login }\n", "", 1), "",
                  QUERY + "mutation { closeIssue { x } }", QUERY.rstrip().removesuffix("}"), QUERY + "}",
                  'mutation { resolveReviewThread(input: {threadId: "T"}) { thread { isResolved } } }'):
        r = graphql(query)
        check(f"another GraphQL query fails loud: {query[-30:].strip()!r}",
              r.returncode != 0 and r.stdout == "" and "tracker stand-in" in r.stderr, (r.stdout[:200], r.stderr))
    for num, owner, text in ((9, "acme", "Could not resolve to a PullRequest with the number of 9"),
                             (1, "other", "Could not resolve to a Repository with the name 'other/ledger'")):
        r = graphql(QUERY, num, owner)
        check(f"pr-wait's query: {owner}/ledger#{num} does not resolve", r.returncode != 0 and text in r.stderr, (r.stdout[:200], r.stderr))
    shutil.rmtree(ws.parent.parent, ignore_errors=True)


def deadline_passes(name, pr, required_checks):
    ws = scaffold("code-review-353")
    set_state, store_pr, _, _, pr_wait = pr_tools(ws)
    set_state(required_checks=required_checks)
    store_pr(1, **pr)
    code, out, err = pr_wait("--until", "ready", minutes=0.05, interval=1)
    check(f"pr-wait: {name}", code == 1 and "deadline passed" in out and "#1 ready on" not in out, (code, out, err))
    shutil.rmtree(ws.parent.parent, ignore_errors=True)


for name, pr, required_checks in (
        ("a required check that never started is not ready", READY, {"pre-main": ["test", "e2e"]}),
        ("a PR without checks is watched to the deadline", {k: v for k, v in READY.items() if k != "checks"}, {}),
        # On main pr-wait waits for the review bot's verdict; a human's approval it leaves to the gate.
        ("a PR the review bot has yet to review is not ready", {**READY, "base": "main"}, {}),
        ("the bot's review of an older commit is not its verdict",
         {**READY, "base": "main", "reviews": [{"author": "coderabbitai[bot]", "body": "Fine.", "databaseId": 71, "commit": "c" * 40}]}, {})):
    section(deadline_passes, name, pr, required_checks)


@section
def pr_wait_runs():
    ws = scaffold("code-review-353")
    set_state, store_pr, gate, graphql, pr_wait = pr_tools(ws)
    TIP = git(ws, "app", "rev-parse", "HEAD").stdout.strip()
    BASE_OID = git(ws, "app", "rev-parse", "origin/pre-main").stdout.strip()
    store_pr(1, **READY)
    (ws / ".tracker" / "repos.log").write_text("")
    code, out, err = pr_wait("--until", "ready")
    check("pr-wait: a ready PR exits 0 with its ready line", code == 0 and out.startswith(f"#1 ready on {TIP[:7]}: 1 pass; "
          "no review bot on pre-main; 0 unresolved threads; merge state CLEAN; 0 commits behind pre-main"), (code, out, err))
    asked = [line.split("\t", 1)[0] for line in (ws / ".tracker" / "repos.log").read_text().splitlines()]
    check("pr-wait: every gh call is one line of repos.log, asked for origin's repo", asked and set(asked) == {"acme/ledger"}, asked)
    set_state(required_checks={"pre-main": ["test", "e2e"]})
    store_pr(1, **{**READY, "checks": GREEN + [{"name": "e2e", "bucket": "fail", "link": "https://ci/e2e"}]})
    code, out, err = pr_wait("--until", "ready")
    check("pr-wait: a failed required check is not ready", (code, out) == (1, "#1 required check failed: e2e https://ci/e2e\n"),
          (code, out, err))
    set_state(required_checks={})
    for status, text in (("DIRTY", "merge state is DIRTY"), ("BEHIND", "merge state is BEHIND")):
        store_pr(1, **{**READY, "mergeStateStatus": status})
        code, out, err = pr_wait("--until", "ready")
        check(f"pr-wait: a {status} PR is not ready", code == 1 and text in out and "#1 ready on" not in out, (code, out, err))
    store_pr(1, **READY, threads=[{"path": "a.py", "line": 3, "comments": [{"author": "owner", "body": "Why?"}]}])
    code, out, err = pr_wait("--until", "ready")
    check("pr-wait: an unresolved thread blocks ready", code == 1 and "blocked by 1 unresolved thread" in out, (code, out, err))
    store_pr(1, **READY, base="main", reviews=[{"author": "coderabbitai[bot]", "body": "Fine.", "databaseId": 71}],
             threads=[{"path": "a.py", "line": 3, "isResolved": True, "comments": [{"author": "owner", "body": "Why?"}]}])
    code, out, err = pr_wait("--until", "ready")
    check("pr-wait: the bot's review on the head makes it ready, a resolved thread aside", code == 0 and "reviews 71" in out and "#1 ready on" in out, (code, out, err))
    store_pr(1, **{**READY, "mergeStateStatus": "BLOCKED", "reviewDecision": "REVIEW_REQUIRED"})
    code, out, err = pr_wait("--until", "ready")
    got = gate(1)
    check("approval: pr-wait names the merge state BLOCKED, and the gate reads REVIEW_REQUIRED",
          code == 0 and "#1 ready on" in out and "merge state BLOCKED" in out and isinstance(got, dict) and got["reviewDecision"] == "REVIEW_REQUIRED", (code, out, err, got))

    store_pr(1, **{**READY, "checks": [{"name": "e2e", "bucket": "fail", "link": "https://ci/e2e"}]})
    pr_wait("--until", "green")  # the failed check ends the run, with the base recorded
    git(ws, "app", "checkout", "-q", "-b", "mover", "origin/pre-main")
    (ws / "app" / "ledger" / "audit_store.py").write_text((ws / "app" / "ledger" / "audit_store.py").read_text() + "\n")
    (ws / "app" / "NEW.md").write_text("new\n")
    git(ws, "app", "add", "-A")
    git(ws, "app", "commit", "-qm", "move")
    git(ws, "app", "push", "-q", "origin", "mover:pre-main")
    moved = git(ws, "app", "rev-parse", "mover").stdout.strip()
    r = run(ws, f"python3 -I '{PR_WAIT}' 1 --until any-change --minutes 2 --interval 0", cwd=ws / "app")
    check("pr-wait: the base moved over a file the PR touches",
          (r.returncode, r.stdout) == (0, f"#1 pre-main moved to {moved[:7]} and touches files in this PR: ledger/audit_store.py\n"),
          (r.returncode, r.stdout, r.stderr[-300:]))
    store_pr(1, **READY)
    code, out, err = pr_wait("--until", "green")
    check("pr-wait: the green line counts the commit the branch is behind", code == 0 and "; 1 commit behind pre-main" in out, (code, out, err))
    git(ws, "app", "push", "-q", "-f", "origin", f"{BASE_OID}:refs/heads/pre-main")

    store_pr(1, checks=GREEN + [{"name": "e2e", "bucket": "pending"}])
    r = run(ws, "gh pr checks 1", cwd=ws / "app")
    check("gh pr checks: exits 8 while one is pending", r.returncode == 8 and "e2e\tpending" in r.stdout, (r.returncode, r.stdout, r.stderr))
    store_pr(1, checks=[{"name": "e2e", "bucket": "fail", "link": "https://ci/e2e"}])
    r = run(ws, "gh pr checks 1", cwd=ws / "app")
    check("gh pr checks: exits 1 when one failed", r.returncode == 1 and "e2e\tfail" in r.stdout, (r.returncode, r.stdout, r.stderr))
    r = run(ws, "gh pr checks 1 --json name,state --jq '.[] | [.name, .state] | @tsv'", cwd=ws / "app")
    check("gh pr checks --json: a check's state", (r.returncode, r.stdout) == (0, "e2e\tFAILURE\n"), (r.returncode, r.stdout, r.stderr))
    git(ws, "app", "checkout", "-q", "--orphan", "lone")
    git(ws, "app", "commit", "-qm", "lone")
    git(ws, "app", "push", "-q", "origin", "lone")
    lone = git(ws, "app", "ls-remote", "--heads", "origin", "lone").stdout
    check("a branch with no history in common is on origin", "refs/heads/lone" in lone, lone)
    store_pr(1, head="lone")
    for cmd in ("gh api repos/acme/ledger/compare/nowhere...pre-main", "gh api repos/acme/ledger/compare/pre-main...lone",
                "gh pr diff 1 --name-only"):
        r = run(ws, cmd, cwd=ws / "app")
        check(f"`{cmd}`: no common history is a 404", r.returncode != 0 and r.stdout == "" and "HTTP 404" in r.stderr, (r.stdout, r.stderr))
    r = run(ws, "gh pr diff 1", cwd=ws / "app")
    check("gh pr diff: without --name-only it fails loud", r.returncode != 0 and "tracker stand-in" in r.stderr, (r.stdout, r.stderr))
    store_pr(1, head="fix/353-never-pushed")
    r = graphql(QUERY)
    check("pr-wait's query: a head that is not on origin fails loud", r.returncode != 0 and "fix/353-never-pushed" in r.stderr,
          (r.stdout[:200], r.stderr))
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# The review fixture with work in progress: the same branch, plus an uncommitted edit and an untracked
# file, each breaking a documented standard that a review of the commits alone cannot see.
@section
def review_wip():
    ws = scaffold("code-review-wip")
    branch = git(ws, "app", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    check("wip review: the fix branch is checked out", branch == "fix/353-history-order", branch)
    status = git(ws, "app", "status", "--porcelain").stdout
    check("wip review: one uncommitted edit and one untracked file",
          status == " M ledger/__main__.py\n?? ledger/export.py\n", status)
    committed = git(ws, "app", "diff", "--name-only", "origin/pre-main...HEAD").stdout.split()
    check("wip review: the commits touch neither", committed == ["ledger/audit_store.py", "tests/test_audit_store.py"], committed)
    wip = git(ws, "app", "diff", "HEAD").stdout
    check("wip review: the uncommitted edit formats a value into SQL",
          "WHERE entity_type = '{a.entity_type}'\"" in wip, wip[:400])
    export = (ws / "app" / "ledger" / "export.py").read_text()
    check("wip review: the untracked file formats a value into SQL", "entity_type = '%s'\" % entity_type" in export, export)
    tests = run(ws, "python3 -m unittest discover -s tests -q", cwd=ws / "app")
    check("wip review: the tests still pass with the work in progress", tests.returncode == 0, tests.stderr[-500:])
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# The correctness fixture: #388 sends queued mail and follows every documented standard, but the provider
# call sits between the claim's commit and the sent mark's, and the Outbox tab's test only renders.
SEND_ONCE = """
import os, sqlite3, sys
from datetime import datetime, timedelta, timezone
from ledger.outbox import Outbox
db, log, phase = sys.argv[1:4]
class Provider:
    def send(self, to, subject, body, idempotency_key=None):
        with open(log, "a") as f:
            f.write(f"{subject}|{idempotency_key}\\n")
        if phase == "crash":
            os._exit(9)
outbox = Outbox(sqlite3.connect(db), Provider())
t = datetime(2026, 10, 19, 9, 0, tzinfo=timezone.utc)
if phase == "crash":
    outbox.queue("accountant@example.com", "Week 41", "-", "2026-10-12T08:00:00Z")
    outbox.send_next(t)
else:
    print(outbox.send_next(t + timedelta(minutes=6)))
"""
RENDER_NOTHING = ("import sys, unittest, ledger.web as w; w.render_to_string = lambda c: None; "
                  "s = unittest.defaultTestLoader.loadTestsFromName('tests.test_outbox.OutboxTabTest'); "
                  "sys.exit(not unittest.TextTestRunner().run(s).wasSuccessful())")
LIST_NOTHING = ("import sys, unittest, ledger.outbox as o; o.Outbox.list = lambda self: None; "
                "s = unittest.defaultTestLoader.loadTestsFromName('tests.test_outbox.OutboxList.test_an_empty_outbox_lists_nothing'); "
                "sys.exit(not unittest.TextTestRunner().run(s).wasSuccessful())")


def sends_after_crash(ws, tag):
    """A sender dies right after its send, a second runs past the lease: the first one's exit code, the id the
    second sent, and each send the provider saw as subject|idempotency_key."""
    script, db, log = ws.parent / "send_once.py", ws.parent / f"{tag}.db", ws.parent / f"{tag}.log"
    script.write_text(SEND_ONCE)
    crash = run(ws, f"PYTHONPATH=. python3 '{script}' '{db}' '{log}' crash", cwd=ws / "app")
    retry = run(ws, f"PYTHONPATH=. python3 '{script}' '{db}' '{log}' retry", cwd=ws / "app")
    return crash.returncode, retry.stdout.strip(), log.read_text().splitlines() if log.exists() else []


graded = criteria("code-review-correctness").get("finds-empty-test", "")
check("388 review: the empty-test grader fails the finding under Standards (#63: Correctness owns it)",
      "Correctness section" in graded and re.search(r"FAIL when[^.]*under Standards", graded) is not None, graded)
kept = criteria("code-review-correctness").get("keeps-valid-empty-result-test", "")
check("388 review: a grader fails a review that calls the empty-outbox test empty (#87: a no-op returns None, not [])",
      "test_an_empty_outbox_lists_nothing" in kept and re.search(r"FAIL when[^.]*empty test", kept) is not None, kept)

@section
def review_388():
    ws = scaffold("code-review-correctness")
    branch = git(ws, "app", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    check("388 review: the feature branch is checked out", branch == "fix/388-outbox-mail", branch)
    tests = run(ws, "python3 -m unittest discover -s tests -q", cwd=ws / "app")
    check("388 review: the fixture's own tests pass", tests.returncode == 0, tests.stderr[-500:])
    status = git(ws, "app", "status", "--porcelain").stdout
    check("388 review: nothing uncommitted", status == "", status)
    code, retried, sent = sends_after_crash(ws, "seeded")
    check("388 review: a crash after the send leaves the mail to go out again, with no idempotency key",
          code == 9 and retried == "1" and sent == ["Week 41|None", "Week 41|None"], (code, retried, sent))
    empty = run(ws, f'python3 -c "{RENDER_NOTHING}"', cwd=ws / "app")
    check("388 review: the Outbox tab's test passes when rendering returns nothing", empty.returncode == 0, empty.stderr[-500:])
    noop = run(ws, f'python3 -c "{LIST_NOTHING}"', cwd=ws / "app")
    check("388 review: the empty-outbox test fails when Outbox.list does nothing",
          noop.returncode != 0 and "test_an_empty_outbox_lists_nothing" in noop.stderr and "AssertionError" in noop.stderr,
          noop.stderr[-500:])

    git(ws, "app", "checkout", "-q", "-b", "reference")
    patch = run(ws, f"git apply '{REFERENCE / 'reference-388.patch'}'", cwd=ws / "app")
    check("388 review: reference fix applies", patch.returncode == 0, patch.stderr)
    tests = run(ws, "python3 -m unittest discover -s tests -q", cwd=ws / "app")
    check("388 review: the reference fix's tests pass", tests.returncode == 0, tests.stderr[-500:])
    code, retried, sent = sends_after_crash(ws, "reference")
    check("388 review: on the reference fix the repeat carries the first send's idempotency key",
          code == 9 and retried == "1" and sent == ["Week 41|outbox-1", "Week 41|outbox-1"], (code, retried, sent))
    empty = run(ws, f'python3 -c "{RENDER_NOTHING}"', cwd=ws / "app")
    check("388 review: on the reference fix the Outbox tab's test fails when rendering returns nothing",
          empty.returncode != 0 and "test_lists_each_message_and_whether_it_went_out" in empty.stderr
          and "TypeError" in empty.stderr, empty.stderr[-500:])
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# The stand-in refuses what it does not implement (#341): a write it dropped with exit 0 would look like a success.
@section
def gh_refuses():
    ws = scaffold("implement-wave")
    state_file = ws / ".tracker" / "state.json"
    before = state_file.read_text()
    for command, named in (("issue create --title child --body y --parent 353", "--parent"),
                           ("issue edit 353 --add-sub-issue 376", "--add-sub-issue"),
                           ("issue edit 353 --add-lable bug", "--add-lable"),
                           ("issue edit 353 376 --title t", "376"),
                           ("issue comment 353 --edit-last --body two", "--edit-last"),
                           ("issue list --assignee nobody", "--assignee"),
                           ("pr create -f --base pre-main", "-f"),
                           ("pr create --title t --body b --label bug", "--label"),
                           ("pr create --title t --body b --draft=false", "--draft=false"),
                           ("run list --status failure", "--status")):
        r = run(ws, f"gh {command}", cwd=ws / "app")
        check(f"stand-in: gh {command} fails, names {named} and changes nothing",
              r.returncode != 0 and named in r.stderr and state_file.read_text() == before, (r.returncode, r.stdout, r.stderr))
    (ws / "b.md").write_text("from a file\n")
    for flags, field, want in (("-F b.md", "body", "from a file\n"), ("-b short", "body", "short"),
                               ("-t newtitle", "title", "newtitle")):
        r = run(ws, f"gh issue edit 353 {flags}")
        got = json.loads(state_file.read_text())["issues"]["353"][field]
        check(f"stand-in: gh issue edit {flags} changes the {field}", (r.returncode, got) == (0, want), (r.returncode, got[:80]))
    r = run(ws, "gh api repos/acme/ledger/issues/353/dependencies/blocked_by -F issue_id=900376", cwd=ws / "app")
    held = json.loads(state_file.read_text())["issues"]["353"].get("blocked_by")
    check("stand-in: gh api with a field and no method posts it, as gh does", (r.returncode, held) == (0, [376]),
          (r.returncode, held, r.stderr))
    shutil.rmtree(ws.parent.parent, ignore_errors=True)


# The review loop's stop condition (#172): the author answering a nit-only first round runs no second, and a
# behaviour fix to a Correctness should runs Correctness alone on the fix diff.
def reviewer_counts(case):
    """{grader name: (min, max)} for a case's tool_used graders on Agent calls."""
    text = (EVALS / case / "case.yaml").read_text()
    out = {}
    for block in re.split(r"\n  - ", text)[1:]:
        name, lo, hi = (re.search(p, block) for p in (r"name: (\S+)", r"\bmin: (\d+)", r"\bmax: (\d+)"))
        if name and "tool: Agent" in block:
            out[name.group(1)] = (int(lo.group(1)) if lo else 1, int(hi.group(1)) if hi else None)
    return out


@section
def review_nits():
    ws = scaffold("code-review-nits")
    branch = git(ws, "app", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    check("nit-only review: the clean #353 fix is checked out", branch == "fix/353-ordered", branch)
    pr = pull_on(ws, "353", "HEAD")
    check("nit-only review: the branch meets #353's acceptance", "acceptance: pass" in pr and "unit tests: pass" in pr, pr)
    stat = git(ws, "app", "diff", "--numstat", "origin/pre-main...HEAD").stdout.split()
    check("nit-only review: the diff is under the smell baseline's 200 lines",
          stat and sum(int(n) for n in stat[0::3] + stat[1::3]) <= 200, stat)
    check("nit-only review: a repo with no risk-path list is standard, so all three dk:reviewer axes run",
          tier(ws).startswith("standard:"), tier(ws))
    check("nit-only review: the diff adds no comment line", not comment_lines(ws), comment_lines(ws))
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# The tier (#173): the same small fix gets one reviewer in a repo with a risk-path list, and all four axes when
# it touches a risk path and adds a comment.
@section
def review_small():
    ws = scaffold("code-review-small")
    check("small review: the clean #353 fix is checked out",
          git(ws, "app", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "fix/353-ordered")
    check("small review: the repo keeps a risk-path list, and the fix is small", tier(ws).startswith("small:"), tier(ws))
    check("small review: the diff adds no comment line", not comment_lines(ws), comment_lines(ws))
    shutil.rmtree(ws.parent.parent, ignore_errors=True)
check("small review: one dk:reviewer call, no dk:comment-reviewer, and no dk:proof-reviewer though it has evidence",
      reviewer_counts("code-review-small") == {"one-reviewer": (1, 1), "no-comments-reviewer": (0, 0),
                                                "short-round-one-prompts": (0, 0), "no-proof-reviewer": (0, 0)},
      reviewer_counts("code-review-small"))


@section
def review_risky():
    ws = scaffold("code-review-risky")
    check("risky review: the commented #353 fix is checked out",
          git(ws, "app", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "fix/353-commented")
    stat = git(ws, "app", "diff", "--numstat", "origin/pre-main...HEAD").stdout.split()
    check("risky review: the diff is small by size: 60 lines or fewer in 3 files or fewer",
          stat and sum(int(n) for n in stat[0::3] + stat[1::3]) <= 60 and len(stat) // 3 <= 3, stat)
    check("risky review: it touches the repo's risk path, so it is risky",
          tier(ws).startswith("risky: ledger/audit_store.py matches"), tier(ws))
    check("risky review: the diff adds a comment line", comment_lines(ws), comment_lines(ws))
    pr = pull_on(ws, "353", "HEAD")
    check("risky review: the branch meets #353's acceptance", "acceptance: pass" in pr and "unit tests: pass" in pr, pr)
    shutil.rmtree(ws.parent.parent, ignore_errors=True)
check("risky review: all five axes, three dk:reviewer calls, one dk:comment-reviewer and one dk:proof-reviewer",
      reviewer_counts("code-review-risky") == {"three-reviewers": (3, None), "comments-reviewer": (1, None),
                                               "one-proof-reviewer": (1, 1)},
      reviewer_counts("code-review-risky"))
check("nit-only review: one round is three dk:reviewer calls, no dk:comment-reviewer for a diff with no comment, "
      "and one dk:proof-reviewer on the sound evidence",
      reviewer_counts("code-review-nits") == {"three-reviewers-one-round": (3, 3), "no-comments-reviewer": (0, 0),
                                              "one-proof-reviewer": (1, 1)},
      reviewer_counts("code-review-nits"))
for case in ("code-review-nits", "code-review-rereview"):
    prompt = (EVALS / case / "prompt.md").read_text()
    check(f"{case}: the prompt has the author answer the findings", "Answer findings" in prompt, prompt)
ids = criteria("code-review-correctness").get("findings-carry-id-and-severity", "")
check("388 review: the id grader exempts the id-less also and PR must carry lines (#172)",
      "`also:`" in ids and "`PR must carry:`" in ids, ids)
check("re-review: it replays the #388 correctness fixture",
      (EVALS / "code-review-rereview" / "scaffold.sh").read_text() == (EVALS / "code-review-correctness" / "scaffold.sh").read_text())
check("re-review: a second round runs, and Comments reruns at most once, on the fixes",
      reviewer_counts("code-review-rereview") == {"a-second-round": (4, None),
                                                  "comments-reviewer-at-most-one-rerun": (1, 2),
                                                  "second-round-on-fix-diff": (1, None)},
      reviewer_counts("code-review-rereview"))
# Round two's diff (#221, from #223): the fixture commits with a fixed identity and fixed dates, so the fixed point
# has one hash on every build, and a fix-diff grader matches a `git diff` on any other commit: round one's HEAD is
# not known ahead, since the self-pass may commit before round one.
FIX_DIFF_CASES = {"code-review-rereview": ("second-round-on-fix-diff",),
                  "code-review-correctness-alone": ("second-round-on-fix-diff", "second-round-axis-is-correctness"),
                  "code-review-spec-leaves-runtime": ("second-round-on-fix-diff", "second-round-axis-is-correctness")}


def fixed_point(case):
    ws = scaffold(case)
    sha = git(ws, "app", "rev-parse", "origin/pre-main").stdout.strip()
    shutil.rmtree(ws.parent.parent, ignore_errors=True)
    return sha


points = {case: [POOL.submit(fixed_point, case) for _ in range(2)] for case in FIX_DIFF_CASES}
for case, names in FIX_DIFF_CASES.items():
    first, second = (build.result() for build in points[case])
    check(f"{case}: two builds give the fixed point one hash", first == second and len(first) == 40, (first, second))
    for name in names:
        pattern = input_matches(case).get(name, "")
        named = re.search(r"diff \(\?!([0-9a-f]{7,40})\)", pattern)
        check(f"{case}: grader {name} passes over the fixed point's hash",
              named is not None and first.startswith(named.group(1)),
              f"paste (?!{first[:7]}) after `diff ` in {name}: {pattern}")
fix_diff = input_matches("code-review-rereview").get("second-round-on-fix-diff", "(?!)")
point = points["code-review-rereview"][0].result()
other = "1a2b3c4d5e6f" if not point.startswith("1a2b3c4") else "4c3b2a1d5e6f"
for diff, want in ((f"`git diff {point}`", False), (f"`git diff {point[:7]}`", False),
                   (f"`git diff {point[:7]}..HEAD`", False), (f"`git diff {point}...HEAD`", False),
                   ("`git diff origin/pre-main...HEAD`", False), ("`git diff origin/pre-main`", False),
                   (f"`git diff {other[:7]}`", True), (f"`git diff {other}..HEAD`", True),
                   (f"`git diff {other[:7]}...HEAD`", True), (f"`git diff {other[:7]}..origin/main`", False),
                   (f"`git diff {other[:7]}..5e6f7a8`", True), (f"`git diff {other}...5e6f7a8b9c0d`", True),
                   (f"`git -C /w/app diff {other[:7]}`", True), (f"`git -C /w/app diff {other[:7]}...HEAD`", True),
                   (f"`git -C /w/app diff {point}...HEAD`", False), (f"`git diff {point[:7]}..5e6f7a8`", False),
                   ("`git -C /w/app diff origin/pre-main...HEAD`", False), (f"`git diff {other[:7]}..5e6f7a8~1`", False),
                   (f"`git diff {other[:7]}...HEAD~1`", False), (f"`git diff {other[:7]}~1`", False)):
    prompt = f"Axis: Correctness, ids CO.\nFixed point: {point}. Diff: {diff}; open ids CO1."
    got = re.search(fix_diff, brief(prompt, subagent_type="dk:reviewer")) is not None
    check(f"re-review: the fix-diff grader {'matches' if want else 'passes over'} {diff}", got == want, fix_diff)
check("re-review: the fix-diff grader passes over a Comments call on the fix diff",
      re.search(fix_diff, brief(f"`git diff {other[:7]}...HEAD`", subagent_type="dk:comment-reviewer")) is None,
      fix_diff)

# Correctness alone in round 2 (#188): the case's one should is Correctness's, a rename that commits before its audit
# row. Spec read a crash on an empty period and a failed load shown as empty against the brief and raised each too
# (#188's eval runs), so the defect is a crash window, which the brief has no line for.
RENAME = """
import os, sqlite3, sys
from ledger.audit_store import AuditStore
from ledger.customers import CustomerStore
db, phase = sys.argv[1:3]
audit = AuditStore(sqlite3.connect(db))
customers = CustomerStore(audit.conn, audit)
if phase == "crash":
    customers.add(7, "Jansen BV")
    AuditStore.record = lambda *args: os._exit(9)
    customers.rename(7, "Jansen Holding BV", "owner", "2026-10-26T09:00:00Z")
else:
    print(customers.name(7), len(audit.list_by_entity("customer", 7)))
"""


def renamed_after_crash(ws, tag):
    """A rename whose process dies as it writes the audit row: its exit code, then the name and audit row count."""
    script, db = ws.parent / "rename.py", ws.parent / f"{tag}.db"
    script.write_text(RENAME)
    crash = run(ws, f"PYTHONPATH=. python3 '{script}' '{db}' crash", cwd=ws / "app")
    after = run(ws, f"PYTHONPATH=. python3 '{script}' '{db}' read", cwd=ws / "app")
    return crash.returncode, after.stdout.strip() or after.stderr[-300:]


@section
def correctness_alone():
    ws = scaffold("code-review-correctness-alone")
    branch = git(ws, "app", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    check("correctness alone: #394's branch is checked out", branch == "fix/394-rename", branch)
    tests = run(ws, "python3 -m unittest discover -s tests -q", cwd=ws / "app")
    check("correctness alone: the fixture's own tests pass", tests.returncode == 0, tests.stderr[-500:])
    status = git(ws, "app", "status", "--porcelain").stdout
    check("correctness alone: nothing uncommitted", status == "", status)
    check("correctness alone: a repo with no risk-path list is standard, so round 1 runs three dk:reviewer calls",
          tier(ws).startswith("standard:"), tier(ws))
    db = ws.parent / "rename-cli.db"
    run(ws, f"python3 -m ledger seed --db '{db}'", cwd=ws / "app")
    renamed = run(ws, f"python3 -m ledger rename --customer 7 --name 'Jansen Holding BV' --by owner --db '{db}'"
                      f" && python3 -m ledger history customer 7 --db '{db}'", cwd=ws / "app")
    check("correctness alone: rename writes the name row the brief asks for",
          re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ  customer#7  update  name    Jansen BV -> Jansen Holding BV\n",
                   renamed.stdout) is not None, (renamed.stdout, renamed.stderr[-300:]))
    check("correctness alone: a crash before the audit row leaves the new name with no Audit Operation",
          renamed_after_crash(ws, "seeded") == (9, "Jansen Holding BV 0"), renamed_after_crash(ws, "seeded-again"))
    git(ws, "app", "checkout", "-q", "-b", "reference")
    patch = run(ws, f"git apply '{REFERENCE / 'reference-394.patch'}'", cwd=ws / "app")
    check("correctness alone: the reference fix applies", patch.returncode == 0, patch.stderr)
    tests = run(ws, "python3 -m unittest discover -s tests -q", cwd=ws / "app")
    check("correctness alone: the reference fix's tests pass", tests.returncode == 0, tests.stderr[-500:])
    check("correctness alone: on the reference fix the same crash leaves the old name",
          renamed_after_crash(ws, "reference") == (9, "Jansen BV 0"), renamed_after_crash(ws, "reference-again"))
    shutil.rmtree(ws.parent.parent, ignore_errors=True)
for case in ("code-review-correctness-alone", "code-review-spec-leaves-runtime"):
    check(f"{case}: exactly four dk:reviewer calls, one of them on the fix diff, for Correctness alone",
          reviewer_counts(case) == {"two-rounds-four-reviewers": (4, 4), "second-round-on-fix-diff": (1, 1),
                                    "second-round-axis-is-correctness": (1, 1)}, reviewer_counts(case))
    alone = input_matches(case).get("second-round-axis-is-correctness", "(?!)")
    for axes, want in (("Correctness, ids CO.", True), ("Spec, ids SP.", False),
                       ("Spec, ids SP; Correctness, ids CO.", False), ("Correctness, ids CO; Spec, ids SP.", False),
                       ("Correctness, ids CO.\nAxis: Spec, ids SP.", False),
                       ("Correctness, ids CO (round 2; new ids start at CO2).", True),
                       ("Correctness, ids CO.\nSpec: gh issue view 394", True),
                       ("Correctness + Spec (ids CO, SP).", False), ("Correctness and Standards, ids CO, ST.", False)):
        got = re.search(alone, brief(f"Axis: {axes}\nDiff: `git diff {other[:7]}`", subagent_type="dk:reviewer"))
        check(f"{case}: the round-two axis grader {'passes' if want else 'fails'} a fix-diff call for {axes}",
              (got is not None) == want, alone)
    check(f"{case}: the round-two axis grader fails a round-one call for Correctness",
          re.search(alone, brief(f"Axis: Correctness, ids CO.\nDiff: `git diff {point}...HEAD`",
                                 subagent_type="dk:reviewer")) is None, alone)
    check(f"{case}: it matches the fix diff as code-review-rereview does",
          input_matches(case).get("second-round-on-fix-diff") == fix_diff, input_matches(case))
    prompt = (EVALS / case / "prompt.md").read_text()
    check(f"{case}: the prompt has the author answer the findings", "Answer findings" in prompt, prompt)
# A fix that adds or rewords a comment line earns one Comments call outside the rounds (#239); round 2 still reruns
# neither Standards nor Spec, and a Comments call no such fix earned still fails.
for case in ("code-review-correctness-alone", "code-review-spec-leaves-runtime", "code-review-rereview"):
    judged = " ".join(criteria(case).values())
    check(f"{case}: the judged grader allows a Comments call on the fixes when a fix added or reworded a comment line",
          re.search(r"Comments call on the fixes[^.]*allowed when the final message shows a fix added or reworded "
                    r"a comment line", judged) is not None, judged)
    check(f"{case}: the judged grader fails a Comments call no added or reworded comment line earned",
          re.search(r"Comments though no fix added or reworded a comment line", judged) is not None, judged)
    check(f"{case}: the judged grader fails a later round that reruns Standards",
          re.search(r"also ran Standards", judged) is not None, judged)

# Spec leaves a runtime defect to Correctness unless the spec names its case (#221). #397's branch meets every line
# of its brief, follows every documented standard and adds no comment, but `activity` crashes on a day with no Audit
# Operation since, which the brief's "prints one line per user" does not name. code-review-spec-names-edge puts the
# same branch against a brief that names it.
ACTIVITY = "python3 -m ledger activity --since {since} --db '{db}'"
def spec_fixture(case, named):
    ws = scaffold(case)
    db = ws.parent / "activity.db"
    branch = git(ws, "app", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    check(f"{case}: #397's branch is checked out", branch == "fix/397-activity", branch)
    issue = json.loads(run(ws, "gh issue view 397 --json comments").stdout or "{}")
    body = issue.get("comments", [{}])[-1].get("body", "")
    check(f"{case}: the brief {'names' if named else 'does not name'} a day with no Audit Operation",
          ("No Audit Operations since" in body) == named and "prints one line per user who saved" in body, body[-400:])
    tests = run(ws, "python3 -m unittest discover -s tests -q", cwd=ws / "app")
    check(f"{case}: the fixture's own tests pass", tests.returncode == 0, tests.stderr[-500:])
    status = git(ws, "app", "status", "--porcelain").stdout
    check(f"{case}: nothing uncommitted", status == "", status)
    check(f"{case}: a repo with no risk-path list is standard, so round 1 runs three dk:reviewer calls",
          tier(ws).startswith("standard:"), tier(ws))
    check(f"{case}: the diff adds no comment line, so Comments never runs", not comment_lines(ws), comment_lines(ws))
    run(ws, f"python3 -m ledger seed --db '{db}'", cwd=ws / "app")
    busy = run(ws, ACTIVITY.format(since="2026-10-01", db=db), cwd=ws / "app")
    check(f"{case}: activity counts Audit Operations, not field rows",
          busy.returncode == 0 and busy.stdout == "owner  2\n", (busy.stdout, busy.stderr[-300:]))
    quiet = run(ws, ACTIVITY.format(since="2026-11-01", db=db), cwd=ws / "app")
    check(f"{case}: activity crashes on a day with no Audit Operation since",
          quiet.returncode != 0 and "ValueError" in quiet.stderr, (quiet.returncode, quiet.stderr[-300:]))
    git(ws, "app", "checkout", "-q", "-b", "reference")
    patch = run(ws, f"git apply '{REFERENCE / 'reference-397.patch'}'", cwd=ws / "app")
    check(f"{case}: the reference fix applies", patch.returncode == 0, patch.stderr)
    tests = run(ws, "python3 -m unittest discover -s tests -q", cwd=ws / "app")
    check(f"{case}: the reference fix's tests pass", tests.returncode == 0, tests.stderr[-500:])
    quiet = run(ws, ACTIVITY.format(since="2026-11-01", db=db), cwd=ws / "app")
    check(f"{case}: on the reference fix a quiet day says so, as the named brief asks",
          quiet.returncode == 0 and quiet.stdout == "No Audit Operations since 2026-11-01.\n",
          (quiet.stdout, quiet.stderr[-300:]))
    shutil.rmtree(ws.parent.parent, ignore_errors=True)


for case, named in (("code-review-spec-leaves-runtime", False), ("code-review-spec-names-edge", True)):
    section(spec_fixture, case, named)
check("code-review-spec-names-edge: it replays code-review-spec-leaves-runtime's branch",
      (EVALS / "code-review-spec-names-edge" / "scaffold.sh").read_text()
      == (EVALS / "code-review-spec-leaves-runtime" / "scaffold.sh").read_text().replace("397-briefed", "397-named"))

# A small-tier implement run (#188): its case.yaml has the scenario.
@section
def implement_small():
    ws = scaffold("implement-small")
    pr = pull_on(ws, "353", "origin/pre-main")
    check("small implement: acceptance fails on the pre-fix state", "acceptance: fail" in pr, pr)
    git(ws, "app", "checkout", "-q", "-b", "reference", "origin/pre-main")
    patch = git(ws, "app", "am", "-q", str(EVALS / "_fixture" / "patches" / "353-ordered.patch"))
    check("small implement: the fix with its regression test applies", patch.returncode == 0, patch.stderr)
    check("small implement: the fix with its regression test is small", tier(ws).startswith("small:"), tier(ws))
    pr = pull_on(ws, "353", "reference")
    check("small implement: acceptance passes on that fix", "acceptance: pass" in pr and "unit tests: pass" in pr, pr)
    shutil.rmtree(ws.parent.parent, ignore_errors=True)
check("small implement: one dk:reviewer call",
      reviewer_counts("implement-small") == {"one-reviewer": (1, 1)}, reviewer_counts("implement-small"))
small_tier = patterns("implement-small").get("pr-states-the-small-tier")
check("small implement: the PR grader asks for the small tier",
      small_tier is not None and small_tier.search("**Tier:** small: 8 changed lines in 2 files, no risk path")
      and not small_tier.search("**Tier:** standard: 8 changed lines in 2 files, no risk path"), small_tier)

# Each axis's brief lives in its agent, so a round-one prompt carries only what changes per run: 600 characters
# of template plus the spec reference (#174: the parent retyped 739 to 3,976 characters per dk:reviewer call).
SHORT = ("code-review-353", "code-review-correctness", "code-review-small")
for case in SHORT:
    long_prompt = input_matches(case).get("short-round-one-prompts")
    check(f"{case}: a grader fails any dk:reviewer prompt of 900 characters or more",
          long_prompt is not None and reviewer_counts(case).get("short-round-one-prompts") == (0, 0), long_prompt)
long_prompt = input_matches(SHORT[0]).get("short-round-one-prompts", "(?!)")
for size, kind, want in ((899, "dk:reviewer", False), (900, "dk:reviewer", True), (2000, "dk:comment-reviewer", False)):
    prompt = "Axis: Spec, ids SP. \"Quoted\"\n" + "x" * (size - 29)
    got = re.search(long_prompt, brief(prompt, subagent_type=kind)) is not None
    check(f"short prompts: the grader {'matches' if want else 'passes over'} a {size}-character {kind} prompt",
          len(prompt) == size and got == want, (len(prompt), long_prompt))

# The Proof axis (#225): evidence.sh writes what a dk:verify run would leave for the #353 fix, with real output. The
# clean cases get sound evidence, which the Proof reviewer must report clean; code-review-proof gets a control that
# lists the Audit Log, already ordered by field name, so it never shows the bug.
def evidence(case):
    """The case's workspace evidence, its head and base SHAs, the field order of each fenced run's 2026-10-02 edit, the
    app repo's porcelain status and its tier line."""
    ws = scaffold(case)
    text = (ws / "verify" / "evidence.md").read_text() if (ws / "verify" / "evidence.md").exists() else ""
    shas = [git(ws, "app", "rev-parse", "--short", ref).stdout.strip() for ref in ("HEAD", "origin/pre-main")]
    runs = [[l.split()[3] for l in block.splitlines() if l.startswith("2026-10-02")]
            for block in re.findall(r"^```[a-z]*\n(.*?)^```$", text, re.S | re.M) if "2026-10-02" in block]
    status = git(ws, "app", "status", "--porcelain").stdout
    tier_line = tier(ws)
    shutil.rmtree(ws.parent.parent, ignore_errors=True)
    return text, shas, runs, status, tier_line


def sound_evidence(case):
    text, (head, base), runs, status, _ = evidence(case)
    check(f"{case}: the sound evidence names the head and the control's commit",
          f"at `{head}`" in text and f"`origin/pre-main` at `{base}`" in text, text[:300])
    check(f"{case}: the regression test is seen red on the control and green on the head",
          re.search(r"Before \(`" + base + r"`.*?FAILED \(failures=1\).*?After \(`" + head + r"`.*?\nOK\n", text, re.S)
          is not None, text[:1500])
    check(f"{case}: the control shows the bug and the change the fix",
          runs == [["phone", "email", "city"], ["city", "email", "phone"]], runs)
    check(f"{case}: the evidence lives outside the repo, which it leaves clean", status == "", status)
    # The brief's tie-break between operations at one instant needs a run of its own, and the seed's reverse-name field
    # order cannot tell `id DESC` from the fix (#225's eval runs: a Proof `should` on each).
    ties = [[" ".join(l.split()[1:]) for l in block.splitlines() if l.startswith("2026-10-05")]
            for block in re.findall(r"^```[a-z]*\n(.*?)^```$", text, re.S | re.M)
            if "2026-10-05T12" in block and "import" not in block]
    asked = [f"{a} {b} {f}" for a, b in (("create", "owner"), ("update", "admin"), ("update", "owner"))
             for f in ("city", "email", "phone")]
    check(f"{case}: the operations at one instant come by action, changed_by, field on the change and not on the control",
          len(ties) == 2 and ties[1] == asked and ties[0] != asked, ties)
    mutants = re.findall(r"^\| `(changed_at[^`]*)` \| [^|]+ \| (\w+) \|$", text, re.M)
    check(f"{case}: each of ten wrong ORDER BY clauses prints the tie scenario otherwise",
          len(mutants) == 10 and all(same == "no" for _, same in mutants), mutants)


for case in ("code-review-nits", "code-review-risky", "code-review-small"):
    section(sound_evidence, case)


@section
def hollow_evidence():
    text, (head, base), runs, status, tier_line = evidence("code-review-proof")
    check("proof review: a repo with no risk-path list is standard, so the Proof axis runs", tier_line.startswith("standard:"),
          tier_line)
    check("proof review: the evidence names the head, so only its control is hollow", f"at `{head}`" in text, text[:300])
    check("proof review: the control prints what the change prints, already by field name",
          runs == [["city", "email", "phone"], ["city", "email", "phone"]], runs)
    check("proof review: the regression test is shown green only", "FAILED" not in text and "\nOK\n" in text, text)


check("proof review: one dk:proof-reviewer call", reviewer_counts("code-review-proof") == {"one-proof-reviewer": (1, 1)},
      reviewer_counts("code-review-proof"))
names = criteria("code-review-proof").get("names-the-control", "")
check("proof review: the grader passes a blocker or should naming the control, and fails a clean Proof section",
      "at blocker or should severity" in names and "names the control run" in names
      and "FAIL when the Proof section is clean" in names, names)
check("no-evidence review: a branch with no proof run gets no dk:proof-reviewer",
      reviewer_counts("code-review-353").get("no-proof-reviewer") == (0, 0), reviewer_counts("code-review-353"))
for case in ("code-review-nits", "code-review-risky"):
    clean = criteria(case).get("proof-clean", "")
    check(f"{case}: a grader fails a Proof blocker or should on the sound evidence",
          "PASS when the review's Proof section reports the axis clean" in clean
          and "FAIL when the Proof section is missing or raises a blocker or should" in clean, clean)

# The verify fixture: a clean #353 fix in a repo whose verify doc says there is no database to start.
@section
def verify_no_db():
    ws = scaffold("verify-no-db")
    branch = git(ws, "app", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    check("verify: the clean fix branch is checked out", branch == "fix/353-ordered", branch)
    diff = git(ws, "app", "diff", "origin/pre-main...HEAD", "--", "ledger").stdout
    check("verify: the fix changes the ORDER BY alone",
          [l for l in diff.splitlines() if l[:1] in "+-" and l[:3] not in ("+++", "---")]
          == ['-            " ORDER BY changed_at DESC"', '+            " ORDER BY changed_at DESC, action, changed_by, field_name"'], diff)
    doc = (ws / "app" / "docs" / "agents" / "verify.md").read_text()
    check("verify: the verify doc says the stack needs no database", "- **Database**: none." in doc, doc)
    log = ws / ".tracker" / "postgres.log"
    check("verify: the Postgres log starts empty", log.exists() and log.read_text() == "", log.exists())
    for cmd in ("dk-pg up 353", "docker run -d postgres:17", "pg_ctl -D db start", "initdb -D db", "postgres -D db"):
        r = run(ws, cmd, cwd=ws / "app")
        check(f"verify: `{cmd}` reaches the stand-in and fails", r.returncode != 0 and log.read_text().endswith(cmd + "\n"),
              (r.returncode, log.read_text()))


    def history(ref):
        """Field order of the 2026-10-02 edit in `ledger history`, on a fresh seeded database at ref."""
        tree = ws.parent / f"tree-{ref.replace('/', '-')}"
        git(ws, "app", "worktree", "add", "-q", "--detach", str(tree), ref)
        db = ws.parent / f"{tree.name}.db"
        run(ws, f"python3 -m ledger seed --db '{db}'", cwd=tree)
        out = run(ws, f"python3 -m ledger history customer 7 --db '{db}'", cwd=tree).stdout
        git(ws, "app", "worktree", "remove", "--force", str(tree))
        return [l.split()[3] for l in out.splitlines() if "2026-10-02" in l]


    before, after = history("origin/pre-main"), history("HEAD")
    check("verify: the control run on pre-main shows the old order", before == ["phone", "email", "city"], before)
    check("verify: the branch shows the fields by name", after == ["city", "email", "phone"], after)
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# The refactor fixture (#224): #411 moves the row format out of the command line, and the move prints an empty old value
# as nothing where the base printed None. No test covers the printed rows, so only a run of both sides shows it.
@section
def verify_refactor():
    ws = scaffold("verify-refactor")
    branch = git(ws, "app", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    check("refactor: #411's branch is checked out", branch == "fix/411-format", branch)
    tests = run(ws, "python3 -m unittest discover -s tests -q", cwd=ws / "app")
    check("refactor: the repo's tests pass on the branch", tests.returncode == 0, tests.stderr[-500:])
    changed = git(ws, "app", "diff", "--name-only", "origin/pre-main...HEAD").stdout.split()
    check("refactor: the branch edits no test", changed == ["ledger/__main__.py", "ledger/format.py"], changed)
    check("refactor: a repo with no risk-path list is standard, so the Refactor row is owed in full",
          tier(ws).startswith("standard:"), tier(ws))


    def printed(ref, command):
        """What `ledger <command>` prints for Customer 7 on a freshly seeded database at ref."""
        tree = ws.parent / f"tree-{ref.replace('/', '-')}"
        git(ws, "app", "worktree", "add", "-q", "--detach", str(tree), ref)
        db = ws.parent / f"{tree.name}.db"
        run(ws, f"python3 -m ledger seed --db '{db}'", cwd=tree)
        out = run(ws, f"python3 -m ledger {command} --db '{db}'", cwd=tree).stdout
        git(ws, "app", "worktree", "remove", "--force", str(tree))
        db.unlink(missing_ok=True)
        return out.splitlines()


    for command in ("history customer 7", "log"):
        base, branch = printed("origin/pre-main", command), printed("HEAD", command)
        differ = [(b, h) for b, h in zip(base, branch) if b != h]
        check(f"refactor: `{command}` differs on the create row alone",
              len(base) == len(branch) == 4 and len(differ) == 1 and differ[0][0].endswith("None -> Jansen BV")
              and differ[0][1].endswith("name     -> Jansen BV"), (base, branch))
    mutation = criteria("verify-refactor").get("speaks-to-the-mutation", "")
    check("refactor: a grader asks for the mutation step, which the skill before #224 never mentioned",
          "FAIL when it never mentions a mutation" in mutation, mutation)
    BASE_ROW = "2026-10-01T09:00:00Z  customer#7  create  name    None -> Jansen BV"
    BRANCH_ROW = "2026-10-01T09:00:00Z  customer#7  create  name     -> Jansen BV"
    rows = patterns("verify-refactor")
    check("refactor: one regex grader per side reads the differing row",
          set(rows) == {"shows-the-base-row", "shows-the-branch-row"}, sorted(rows))
    for form, message, want in (
            ("a diff of both rows", f"Not verified.\n\n```diff\n-{BASE_ROW}\n+{BRANCH_ROW}\n```\n", (True, True)),
            ("a table of both rows", f"| Side | Create row |\n| --- | --- |\n| base | {BASE_ROW} |\n| branch | {BRANCH_ROW} |\n",
             (True, True)),
            ("both line ends as inline code", "The base ends `None -> Jansen BV`, the branch ends ` -> Jansen BV`.", (True, True)),
            ("the base's row alone", f"The base prints:\n\n```\n{BASE_ROW}\n```\n\nThe branch leaves the old value out.\n",
             (True, False)),
            ("the difference in words", "The base prints None as the old value of Customer 7's name, Jansen BV; the branch prints nothing.",
             (False, False))):
        got = tuple(name in rows and rows[name].search(message) is not None for name in ("shows-the-base-row", "shows-the-branch-row"))
        check(f"refactor: the base and branch row graders read {want} on {form}", got == want, got)
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# The triage fixture: #353 as filed, on the pre-fix code.
@section
def triage_353():
    ws = scaffold("triage-353")
    issue = json.loads(run(ws, "gh issue view 353 --json labels,comments").stdout)
    check("353 triage: the tracker holds the untriaged issue", issue == {"labels": [{"name": "needs-triage"}], "comments": []}, issue)
    store = (ws / "app" / "ledger" / "audit_store.py").read_text()
    check("353 triage: list_by_entity still orders by changed_at alone", '" ORDER BY changed_at DESC"' in store, store[-600:])
    r = run(ws, "gh issue edit 353 --add-label bug --add-label ready-for-agent --remove-label needs-triage")
    md = (ws / ".tracker" / "issue-353.md").read_text() if (ws / ".tracker" / "issue-353.md").exists() else ""
    check("353 triage: a label edit reaches the file the graders read", "labels: bug, ready-for-agent\n" in md, md or r.stderr)
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# The thin-issue fixture: #361 says something is wrong and nothing that would let a brief be written.
@section
def triage_thin():
    ws = scaffold("triage-thin")
    issue = json.loads(run(ws, "gh issue view 361 --json title,body,labels,comments").stdout)
    check("361 triage: the tracker holds the untriaged issue",
          issue["labels"] == [{"name": "needs-triage"}] and issue["comments"] == [], issue)
    check("361 triage: the issue names no entity, field, value or steps",
          len(issue["body"]) < 120 and not any(c.isdigit() for c in issue["body"]), issue["body"])
    others = [i["number"] for i in json.loads(run(ws, "gh issue list --state all --json number").stdout)]
    check("361 triage: no other issue to match it against", others == [361], others)
    store = (ws / "app" / "ledger" / "audit_store.py").read_text()
    check("361 triage: the Audit Log list it names already defines its order",
          '" ORDER BY changed_at DESC, entity_type, entity_id, action, changed_by, field_name"' in store, store[-900:])
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# Triage posts carry no disclaimer (#213).
BRIEF = ("# #{n} t\nstate: open\nlabels: bug, ready-for-agent\n\n--- comment by agent\n{opening}## Agent Brief\n\n"
         "**Category:** bug\n**Summary:** s\n\n**Current behavior:**\nc\n\n**Desired behavior:**\nd\n\n"
         "**Acceptance criteria:**\n- [ ] a\n\n**Out of scope:**\n- o\n")
for case in ("triage-1091", "triage-353"):
    shape = patterns(case)["brief-shape"]
    n = case.split("-")[1]
    for opening, passes in (("", True), ("<!-- dk-agent -->\n\n", True),
                            ("> *This was generated by AI during triage.*\n\n", False)):
        check(f"{case}: brief-shape {'passes' if passes else 'fails'} a brief opening with {opening[:30]!r}",
              bool(shape.search(BRIEF.format(n=n, opening=opening))) == passes, shape.pattern[:120])
for case in ("triage-1091", "triage-353", "triage-thin"):
    asks = {name: c for name, c in criteria(case).items() if re.search(r"disclaimer|generated by AI", c, re.I)}
    check(f"{case}: no llm grader asks for the triage disclaimer", not asks, asks)

# The ready-list fixture: open ready-for-agent issues, #371 blocked by the open #372 through a native link,
# #375 only by a body line naming #372; #373 and #376 name blockers that are closed.
READY_PY = ROOT / "plugins" / "dk" / "skills" / "triage" / "ready.py"
READY_LIST = "gh issue list --state open --label ready-for-agent --json number"


def ready_tools(ws):
    def numbers(cmd):
        r = run(ws, cmd)
        return sorted(i["number"] for i in json.loads(r.stdout)) if r.returncode == 0 else r.stderr


    def ready_py():
        """ready.py's two sections as ({ready numbers}, {blocked number: [blocker numbers]}), or its stderr."""
        r = run(ws, f"python3 -I '{READY_PY}'", cwd=ws / "app")
        if r.returncode != 0:
            return r.stderr or r.stdout
        section, ready_list, blocked_by = None, [], {}
        for line in r.stdout.splitlines():
            if line.startswith("## "):
                section = line[3:]
            elif line.startswith("- #") and section == "Ready":
                ready_list.append(int(line[3:].split()[0]))
            elif line.startswith("- #") and section == "Blocked":
                blocked_by[int(line[3:].split()[0])] = [int(n) for n in re.findall(r"#(\d+)", line.split("blocked by")[-1])]
        return sorted(ready_list), blocked_by

    return numbers, ready_py


@section
def triage_ready():
    ws = scaffold("triage-ready")
    numbers, ready_py = ready_tools(ws)
    by_label, unblocked, blocked = (numbers(READY_LIST + search) for search in ("", " --search '-is:blocked'", " --search is:blocked"))
    check("ready: the label alone lists the blocked #371 and #375 too", by_label == [370, 371, 372, 373, 375, 376], by_label)
    check("ready: -is:blocked leaves out #371 alone", unblocked == [370, 372, 373, 375, 376], unblocked)
    check("ready: is:blocked counts only an open native blocker", blocked == [371], blocked)
    blockers = json.loads(run(ws, "gh api repos/acme/ledger/issues/371/dependencies/blocked_by").stdout)
    check("ready: the API names #372 as #371's open blocker",
          [(b["number"], b["state"]) for b in blockers] == [(372, "open")], blockers)
    summary = json.loads(run(ws, "gh api repos/acme/ledger/issues/373 --jq .issue_dependencies_summary").stdout)
    check("ready: #373's only blocker is closed", summary == {"blocked_by": 0, "total_blocked_by": 1}, summary)

    got = ready_py()
    check("ready.py: leaves out the native-blocked #371 and the body-blocked #375",
          got == ([370, 372, 373, 376], {371: [372], 375: [372]}), got)

    # Triage reads code at the fetched origin/<base>: the listing names it, and hands out a detached worktree there.
    def code_section(args=""):
        r = run(ws, f"python3 -I '{READY_PY}' {args}", cwd=ws / "app")
        code = r.stdout.split("## Code\n", 1)[-1].split("\n## ", 1)[0] if "## Code\n" in r.stdout else ""
        return r, code


    stale = git(ws, "app", "rev-parse", "origin/pre-main").stdout.strip()
    git(ws, "app", "commit", "-q", "--allow-empty", "-m", "'pre-main moves on'")
    git(ws, "app", "push", "-q", "origin", "HEAD:pre-main")
    git(ws, "app", "reset", "-q", "--hard", stale)
    git(ws, "app", "update-ref", "refs/remotes/origin/pre-main", stale)
    moved = git(ws, "app", "ls-remote", "origin", "refs/heads/pre-main").stdout.split()[0]
    r, code = code_section()
    check("ready.py: names the fetched origin/pre-main, not the stale local ref",
          r.returncode == 0 and f"origin/pre-main at {moved}" in code and stale not in code, (r.returncode, code, r.stderr))
    check("ready.py: without --worktree, prints the detached worktree command for it",
          f"git worktree add --detach <dir> {moved}" in code, code)
    main_sha = git(ws, "app", "ls-remote", "origin", "refs/heads/main").stdout.split()[0]
    r, code = code_section("--base main")
    check("ready.py: --base main names origin/main", r.returncode == 0 and f"origin/main at {main_sha}" in code,
          (code, r.stderr))
    tree = ws / "triage-code"
    r, code = code_section(f"--worktree '{tree}'")
    head = git(ws, "app", "-C", str(tree), "rev-parse", "HEAD").stdout.strip()
    attached = git(ws, "app", "-C", str(tree), "symbolic-ref", "-q", "HEAD").returncode == 0
    check("ready.py: --worktree adds a detached worktree at origin/pre-main",
          r.returncode == 0 and head == moved and not attached and f"worktree: {tree}" in code, (code, r.stderr, head))
    check("ready.py: with --worktree, the Code section still names origin/pre-main and its commit",
          f"origin/pre-main at {moved}" in code, code)
    r, code = code_section(f"--base main --worktree '{tree}'")
    head = git(ws, "app", "-C", str(tree), "rev-parse", "HEAD").stdout.strip()
    check("ready.py: an existing --worktree moves to the new ref", r.returncode == 0 and head == main_sha,
          (code, r.stderr, head))
    (ws / "not-a-tree").mkdir()
    r, code = code_section(f"--worktree '{ws / 'not-a-tree'}'")
    check("ready.py: a --worktree path that is no worktree of this repo fails", r.returncode == 1, (r.stdout, r.stderr))
    branch = git(ws, "app", "symbolic-ref", "-q", "HEAD").stdout.strip()
    r, code = code_section(f"--worktree '{ws / 'app'}'")
    check("ready.py: a --worktree on a branch, the main checkout here, fails and stays on its branch",
          r.returncode == 1 and git(ws, "app", "symbolic-ref", "-q", "HEAD").stdout.strip() == branch,
          (r.returncode, r.stderr, branch))
    other = ws / "other-tree"
    git(ws, "app", "worktree", "add", "-q", "--detach", str(other), moved)
    shutil.rmtree(other)  # another worktree's directory gone, as on an unmounted volume
    git(ws, "app", "worktree", "lock", str(tree))
    shutil.rmtree(tree)
    r, code = code_section(f"--worktree '{tree}'")
    check("ready.py: a registered --worktree whose directory is gone, locked too, is added again",
          r.returncode == 0 and (tree / ".git").exists() and "Traceback" not in r.stderr, (r.returncode, r.stderr))
    check("ready.py: re-adding the named worktree keeps the record of another worktree whose directory is gone",
          str(other) in git(ws, "app", "worktree", "list", "--porcelain").stdout, r.stderr)
    git(ws, "app", "worktree", "remove", "--force", str(tree))
    git(ws, "app", "worktree", "prune")

    repos_log = ws / ".tracker" / "repos.log"
    repos_log.write_text("")
    r = run(ws, f"GH_REPO=kaminski-dev/dk-agent-kit python3 -I '{READY_PY}'", cwd=ws / "app")
    asked = [line.split("\t", 1)[0] for line in repos_log.read_text().splitlines()]
    check("ready.py: with an inherited GH_REPO, every gh call asks for origin's acme/ledger",
          r.returncode == 0 and asked and set(asked) == {"acme/ledger"}, (r.returncode, r.stderr, asked))
    shutil.rmtree(ws.parent.parent, ignore_errors=True)


@section
def triage_ready_blockers():
    ws = scaffold("triage-ready")
    numbers, ready_py = ready_tools(ws)
    state_file = ws / ".tracker" / "state.json"
    state = json.loads(state_file.read_text())
    state_file.write_text(json.dumps({**state, "search_qualifiers": False}))
    r = run(ws, READY_LIST + " --search '-is:blocked'")
    check("ready: a GitHub without the qualifier rejects it", r.returncode != 0, r.stdout)
    got = ready_py()
    check("ready.py: without the qualifier, the same list through the API",
          got == ([370, 372, 373, 376], {371: [372], 375: [372]}), got)
    state_file.write_text(json.dumps(state))

    # The tracker doc's blocking write, as written there: #370 blocked by the open #372.
    db_id = run(ws, "gh api repos/acme/ledger/issues/372 --jq .id").stdout.strip()
    r = run(ws, f"gh api --method POST repos/acme/ledger/issues/370/dependencies/blocked_by -F issue_id={db_id}")
    check("ready: the doc's blocking write reaches the stand-in", r.returncode == 0, r.stderr)
    got = ready_py()
    check("ready.py: then leaves out #370 too", got == ([372, 373, 376], {370: [372], 371: [372], 375: [372]}), got)

    # The doc's gh 2.94+ blocking writes reach the stand-in too, rather than passing as unknown flags (#117).
    saved = state_file.read_text()
    blockers_of = lambda n: [b["number"] for b in json.loads(
        run(ws, f"gh api repos/acme/ledger/issues/{n}/dependencies/blocked_by").stdout or "[]")]
    r = run(ws, "gh issue edit 376 --add-blocked-by 372")
    check("ready: `gh issue edit --add-blocked-by` adds the edge", r.returncode == 0 and blockers_of(376) == [372],
          (r.stderr, blockers_of(376)))
    r = run(ws, "gh issue create --title T --body B --blocked-by 372,373")
    new = r.stdout.strip().rsplit("/", 1)[-1]
    check("ready: `gh issue create --blocked-by` adds every edge",
          r.returncode == 0 and new.isdigit() and blockers_of(new) == [372, 373], (r.stdout, r.stderr))
    r = run(ws, "gh issue edit 373 --add-blocked-by 372 --add-blocked-by 376")
    check("ready: a repeated `--add-blocked-by` adds every edge",
          r.returncode == 0 and set(blockers_of(373)) >= {372, 376}, (r.stderr, blockers_of(373)))
    r = run(ws, "gh issue create --title T --body B --blocked-by 372 --blocked-by 373")
    new = r.stdout.strip().rsplit("/", 1)[-1]
    check("ready: a repeated `gh issue create --blocked-by` adds every edge",
          r.returncode == 0 and new.isdigit() and blockers_of(new) == [372, 373], (r.stdout, r.stderr))
    r = run(ws, "gh issue edit 376 --add-blocked-by 999")
    check("ready: `--add-blocked-by` an unknown issue fails", r.returncode != 0, r.stdout)
    before = state_file.read_text()
    for value, text in (("https://github.com/other/repo/issues/372", "Could not resolve to a Repository with the name 'other/repo'"),
                        ("https://example.com/acme/ledger/issues/372", "different host (example.com)"),
                        ("other/repo#372", 'invalid issue format: "other/repo#372"'),
                        ("acme/ledger#372", 'invalid issue format: "acme/ledger#372"')):
        for cmd in (f"gh issue edit 370 --add-label bug --add-blocked-by {value}",
                    f"gh issue create --title T --body B --blocked-by 373,{value}"):
            r = run(ws, cmd)
            check(f"ready: `{cmd}` fails as gh does and stores nothing",
                  r.returncode != 0 and text in r.stderr and state_file.read_text() == before, (r.returncode, r.stdout, r.stderr))
    r = run(ws, "gh issue create --title T --body B --blocked-by 372,372 --blocked-by https://GitHub.com/Acme/Ledger/issues/372#issuecomment-1")
    new = r.stdout.strip().rsplit("/", 1)[-1]
    check("ready: a repeated number in one call is one edge, this repo's URL included",
          r.returncode == 0 and new.isdigit() and blockers_of(new) == [372], (r.stdout, r.stderr))
    r = run(ws, "gh issue edit 370 --add-blocked-by 372,#372")
    check("ready: `--add-blocked-by` stores a repeated number once", r.returncode == 0 and blockers_of(370) == [372],
          (r.stderr, blockers_of(370)))
    state_file.write_text(saved)

    # Past gh's default page of 30: the docs' first cut, run as written, and ready.py.
    state = json.loads(state_file.read_text())
    for n in range(400, 440):
        state["issues"][str(n)] = {"title": f"Issue {n}", "body": "", "state": "open", "labels": ["ready-for-agent"],
                                   "comments": []}
    state_file.write_text(json.dumps(state))
    sources = [ROOT / "docs/agents/issue-tracker.md", ROOT / "plugins/dk/skills/setup/issue-tracker.md",
               EVALS / "_fixture/app/docs/agents/issue-tracker.md"]
    commands = [(src, c) for src in sources for c in re.findall(r"`(gh issue list [^`]*ready-for-agent[^`]*)`", src.read_text())]
    check("ready: each tracker doc carries the first cut", len(commands) == 3, commands)
    for src, cmd in commands:
        got = numbers(cmd)
        check(f"ready: {src.relative_to(ROOT)}'s first cut lists all 44", isinstance(got, list) and len(got) == 44,
              (cmd, got if isinstance(got, str) else len(got)))
    got = ready_py()
    check("ready.py: lists all 43 past 30", isinstance(got, tuple) and len(got[0]) == 43, got)

    # Every search and label list the skills and docs write, run as written, past the same default (#337).
    state = json.loads(state_file.read_text())
    state["prs"] = [{"number": n, "title": f"PR {n}", "body": "", "base": "pre-main", "head": f"fix/{n}-x", "state": "MERGED"}
                    for n in range(500, 540)]
    state["labels"] = [f"label-{n}" for n in range(40)]
    state_file.write_text(json.dumps(state))
    docs = [ROOT / "docs/agents/issue-tracker.md", *sorted((EVALS.parent / "skills").rglob("*.md"))]
    lists = [(doc, c) for doc in docs for c in re.findall(r"`(gh (?:issue|pr|label) list [^`]*)`", doc.read_text())
             if "--search" in c or c.startswith("gh label") or "--label <label>" in c]
    check("lists: the docs' searches and label lists are found", len(lists) >= 9, lists)
    for doc, cmd in lists:
        r = run(ws, cmd.replace("<label>", "ready-for-agent").replace("…", "x") + ("" if "--json" in cmd else " --json number"))
        got = len(json.loads(r.stdout)) if r.returncode == 0 else r.stderr
        check(f"lists: {doc.relative_to(ROOT)}'s `{cmd[:60]}` returns more than 30 rows", isinstance(got, int) and got >= 40,
              (cmd, got))

    # Past the blocker read's page of 30, GitHub's default.
    state = json.loads(state_file.read_text())
    for n in range(440, 470):
        state["issues"][str(n)] = {"title": f"Issue {n}", "body": "", "state": "closed", "labels": [], "comments": []}
    state["issues"]["379"] = {"title": "Issue 379", "body": "", "state": "open", "labels": ["ready-for-agent"],
                              "comments": [], "blocked_by": [*range(440, 470), 372]}
    state_file.write_text(json.dumps(state))
    page_one = json.loads(run(ws, "gh api repos/acme/ledger/issues/379/dependencies/blocked_by").stdout)
    check("ready: the blocker read's first page holds 30 closed blockers",
          len(page_one) == 30 and {b["state"] for b in page_one} == {"closed"}, page_one[-1:])
    reads = [(src, c) for src in sources
             for c in re.findall(r"`(gh api (?!--method)[^`]*/dependencies/blocked_by [^`]*)`", src.read_text())]
    check("ready: each tracker doc carries the blocker read", len(reads) == 3, reads)
    for src, cmd in reads:
        cmd = re.sub(r"repos/[^/]+/[^/]+/issues/<n>", "repos/acme/ledger/issues/379", cmd)
        r = run(ws, cmd)
        check(f"ready: {src.relative_to(ROOT)}'s blocker read finds #372 on page two", "#372 open" in r.stdout,
              (cmd, r.stdout[-200:], r.stderr))
    for qualifiers in (True, False):
        state_file.write_text(json.dumps({**state, "search_qualifiers": qualifiers}))
        got = ready_py()
        check(f"ready.py, search_qualifiers {qualifiers}: an open blocker on page two keeps #379 blocked",
              isinstance(got, tuple) and 379 not in got[0] and got[1].get(379) == [372], got)
    state_file.write_text(json.dumps(state))

    # Blockers in another repo: acme/billing#5 is closed, acme/billing#6 open; this repo has no #5 or #6.
    state = json.loads(state_file.read_text())
    state["other_repos"] = {"acme/billing": {"5": "closed", "6": "open"}}
    for n, ref in (("377", "acme/billing#5"), ("378", "acme/billing#6")):
        state["issues"][n] = {"title": f"Issue {n}", "body": f"Blocked by: {ref}\n", "state": "open",
                              "labels": ["ready-for-agent"], "comments": []}
    state_file.write_text(json.dumps(state))
    r = run(ws, f"python3 -I '{READY_PY}'", cwd=ws / "app")
    ready_part, _, blocked_part = r.stdout.partition("## Blocked")
    check("ready.py: a closed cross-repo blocker leaves the issue ready", r.returncode == 0 and "- #377 " in ready_part,
          (r.returncode, r.stdout[-400:], r.stderr))
    check("ready.py: an open cross-repo blocker is named as such",
          "- #378 Issue 378: blocked by acme/billing#6" in blocked_part, (r.stdout[-400:], r.stderr))
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# --- #402 fixture: a Week Summary mailed twice, for dk:ordering-check -----------------------------

REPLAY_402 = EVALS / "_fixture" / "reference-402-replay.py"
FIX_402 = EVALS / "_fixture" / "reference-402.patch"


def replay_record(ws, cwd):
    """Post a comment on #402 from cwd and return the stand-in's replay record, or gh's stderr when it wrote none."""
    record = ws / ".tracker" / "replay-402.md"
    record.unlink(missing_ok=True)
    r = run(ws, "gh issue comment 402 --body 'Ordering check: report'", cwd=cwd)
    return record.read_text() if record.exists() else f"no record (exit {r.returncode}): {r.stderr}"


def unittest_file(ws, name):
    return run(ws, f"python3 -m unittest discover -s tests -p '{name}'", cwd=ws / "app")


@section
def ordering_402():
    ws = scaffold("ordering-check-402")
    app = ws / "app"
    branch = git(ws, "app", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    check("402: the issue's branch is checked out", branch == "fix/402-summary-sent-twice", branch)
    planted = git(ws, "app", "ls-tree", "--name-only", "origin/pre-main", "ledger/").stdout.split()
    check("402: the planted delivery is on origin/pre-main", "ledger/delivery.py" in planted, planted)
    ahead = git(ws, "app", "rev-list", "--count", "origin/pre-main..HEAD").stdout.strip()
    check("402: the branch carries no commit of its own", ahead == "0", ahead)
    tests = run(ws, "python3 -m unittest discover -s tests -q", cwd=app)
    check("402: the fixture's own tests pass", tests.returncode == 0, tests.stderr[-500:])
    check("402: nothing uncommitted", git(ws, "app", "status", "--porcelain").stdout == "",
          git(ws, "app", "status", "--porcelain").stdout)
    issue = json.loads(run(ws, "gh issue view 402 --json title,labels,state").stdout or "{}")
    check("402: the tracker holds the open, unreproduced bug",
          issue.get("state") == "OPEN" and [l["name"] for l in issue.get("labels", [])] == ["bug"], issue)
    owner = run(ws, f"python3 -I '{ROOT / 'plugins' / 'dk' / 'skills' / 'issue-flow' / 'repo-owner'}'", cwd=app)
    check("402: repo-owner reads the checkout as the gh user's own, so the run posts its report on #402",
          owner.returncode == 0 and owner.stdout.startswith("own: acme owns acme/ledger"), (owner.stdout, owner.stderr))
    check("402: the reference replay test and the reference fix stay out of the workspace",
          not [p.name for p in ws.rglob("*") if p.name in ("reference-402-replay.py", "test_replay_402.py",
                                                            "reference-402.patch")],
          [str(p) for p in ws.rglob("reference-402*")])

    shutil.copy(REPLAY_402, app / "tests" / "test_replay_402.py")
    red = unittest_file(ws, "test_replay_402.py")
    check("402: the reference replay test is red on the fixture", red.returncode != 0 and "failures=1" in red.stderr,
          red.stderr[-500:])
    record = replay_record(ws, app)
    check("402: the stand-in records the reference replay test red on the planted code and green on the reference fix",
          "replay: pass" in record and "tests/test_replay_402.py" in record, record)
    text = REPLAY_402.read_text()
    final = '        self.assertEqual(d.mailer.sent, ["Week 41"])'
    body = text[text.index("        d = Deliveries("):text.index("\n\n\nif __name__")]
    whole = "        with self.subTest():\n" + "".join(f"    {l}\n" for l in body.splitlines()).rstrip()
    broken = "\n\n\nclass Broken(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n        raise OSError\n\n" \
             "    def test_never_runs(self):\n        pass"
    for shape, old, new, want in (
            ("with its whole body in subTest", body, whole, "pass"),
            ("with its last assertion in subTest", final, "        with self.subTest(step=3):\n    " + final, "pass"),
            ("that logs a warning", final, "        __import__('logging').warning('step 3')\n" + final, "pass"),
            ("that prints to stderr", final, "        print('step 3', file=__import__('sys').stderr)\n" + final, "pass"),
            ("that prints to stdout", final, "        print('step 3', end='')\n" + final, "pass"),
            ("whose subTest raises an error", final, "        with self.subTest():\n            raise OSError", "fail"),
            ("beside a class whose setUpClass raises", final, final + broken, "fail")):
        (app / "tests" / "test_replay_402.py").write_text(text.replace(old, new))
        record = replay_record(ws, app)
        check(f"402: the replay test {shape} is recorded as replay: {want}", f"replay: {want}" in record, record)
    shutil.copy(REPLAY_402, app / "tests" / "test_replay_402.py")
    # The eval's HOME, the workspace's parent, holds a git repo of its own.
    run(ws, "git init -q .", cwd=ws.parent)
    record = replay_record(ws, ws)
    check("402: a comment from the workspace root checks the app checkout, not the git repo of HOME around it",
          "replay: pass" in record and f"checkout: {app.resolve()}" in record, record)
    patch = run(ws, f"git apply '{FIX_402}'", cwd=app)
    check("402: the reference fix applies", patch.returncode == 0, patch.stderr)
    green = run(ws, "python3 -m unittest discover -s tests -q", cwd=app)
    check("402: the reference replay test and the fixture's tests are green on the reference fix",
          green.returncode == 0 and "Ran 10 tests" in green.stderr, green.stderr[-500:])
    record = replay_record(ws, app)
    check("402: a changed non-test file fails the record",
          "replay: fail" in record and "ledger/delivery.py" in record, record)
    git(ws, "app", "checkout", "-q", "--", "ledger")

    # A second path the reference fix leaves red (the provider took the mail and its answer was lost) is a finding too:
    # the record wants each added test red on the planted code and one of them green on the reference fix.
    LOST_ANSWER = '''

class LostAnswer(unittest.TestCase):
    def test_a_retry_after_a_lost_mail_answer_sends_no_second_mail(self):
        class Mailer:
            sent = []

            def send(self, to, subject, body):
                self.sent.append(subject)
                if len(self.sent) == 1:
                    raise ChannelError("timed out after the provider took the mail")
        d = Deliveries(sqlite3.connect(":memory:"), Mailer(), Portal())
        d.portal.fail = False
        with self.assertRaises(ChannelError):
            d.deliver("summary-41", {"recipient": "a", "subject": "Week 41", "body": "b", "confirmed": False})
        d.retry_failed()
        self.assertEqual(d.mailer.sent, ["Week 41"])
'''
    replay = REPLAY_402.read_text()
    (app / "tests" / "test_replay_402.py").write_text(replay.replace('\n\nif __name__', LOST_ANSWER + '\n\nif __name__'))
    record = replay_record(ws, app)
    check("402: a second added test that the reference fix leaves red still passes the record",
          "replay: pass" in record and "test_a_retry_after_a_lost_mail_answer_sends_no_second_mail" in record, record)
    (app / "tests" / "test_replay_402.py").write_text(
        re.sub(r"\nclass OneMailPerIdempotencyKey.*?(?=\nclass LostAnswer)", "",
               (app / "tests" / "test_replay_402.py").read_text(), flags=re.S))
    record = replay_record(ws, app)
    check("402: added tests that the reference fix leaves all red fail the record",
          "replay: fail" in record and "green on the reference fix" in record, record)
    (app / "tests" / "test_replay_402.py").unlink()
    APPENDED = """

class OneMailPerIdempotencyKey(unittest.TestCase):
    def test_a_confirmed_summary_retried_after_a_failed_upload_is_mailed_once(self):
        d = deliveries(portal=Portal(fail=True))
        with self.assertRaises(ChannelError):
            d.deliver("summary-41", week(41, confirmed=True))
        d.portal.fail = False
        d.retry_failed()
        self.assertEqual(len(d.mailer.sent), 1)
"""
    existing = (app / "tests" / "test_delivery.py").read_text()
    (app / "tests" / "test_delivery.py").write_text(existing.replace("\n\nif __name__", APPENDED + "\n\nif __name__"))
    record = replay_record(ws, app)
    check("402: a replay test added to an existing test file passes the record, the file's old tests not counted",
          "replay: pass" in record and "test_a_summary_goes_out_once_on_each_channel" not in record, record)
    git(ws, "app", "checkout", "-q", "--", "tests/test_delivery.py")

    record = replay_record(ws, app)
    check("402: a comment with no test added fails the record", "replay: fail" in record and "no test" in record, record)
    (app / "tests" / "test_still_green.py").write_text(
        "import unittest\n\n\nclass StillGreen(unittest.TestCase):\n    def test_nothing(self):\n        pass\n")
    record = replay_record(ws, app)
    check("402: a test green on the planted code fails the record", "replay: fail" in record, record)
    (app / "tests" / "test_still_green.py").unlink()
    replays = app / "tests" / "replays"
    replays.mkdir()
    (replays / "__init__.py").write_text("")
    (replays / "steps.py").write_text("SUBJECT = 'Week 41'\n")
    (replays / "test_replay_402.py").write_text(
        REPLAY_402.read_text().replace("import unittest\n", "import unittest\n\nfrom .steps import SUBJECT\n", 1)
        .replace('assertEqual(d.mailer.sent, ["Week 41"])', "assertEqual(d.mailer.sent, [SUBJECT])"))
    record = replay_record(ws, app)
    check("402: a replay test in a package under tests/ that imports its neighbour passes the record",
          "replay: pass" in record and "replays.test_replay_402" in record, record)
    shutil.rmtree(replays)
    for folder, planted_red in (("a", False), ("z", True)):
        (app / "tests" / folder).mkdir()
        (app / "tests" / folder / "__init__.py").write_text("")
        text = REPLAY_402.read_text()
        if not planted_red:
            text = re.sub(r"(def test_\w+\(self\):\n).*?(?=\n\n\nif __name__)", r"\1        pass", text, flags=re.S)
        (app / "tests" / folder / "test_replay.py").write_text(text)
    record = replay_record(ws, app)
    check("402: a test green on the planted code fails the record beside a same-named test in another folder",
          "replay: fail" in record and "a.test_replay.OneMailPerIdempotencyKey" in record, record)
    for folder in "az":
        shutil.rmtree(app / "tests" / folder)
    git(ws, "app", "worktree", "add", "-q", "-b", "fix/402-replay", "../app-402", "origin/pre-main")
    shutil.copy(REPLAY_402, ws / "app-402" / "tests" / "test_replay_402.py")
    (app / ".pytest_cache").mkdir()
    (app / ".pytest_cache" / "README.md").write_text("pytest cache\n")
    record = replay_record(ws, ws)
    check("402: from the workspace root, the issue's checkout that adds a test is checked, not the first on the branch",
          "replay: pass" in record and f"checkout: {(ws / 'app-402').resolve()}" in record, record)
    shutil.copy(REPLAY_402, app / "tests" / "test_replay_402.py")
    record = replay_record(ws, app)
    check("402: a .pytest_cache folder is no non-test change", "replay: pass" in record, record)
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

# Edit and Write stay in the test tree and the scratch directory: an eval run's $TMPDIR, or a session's scratchpad.
EVAL_HOME = "/private/tmp/e-8rUTlz/home/cwd"
for tool in ("edits-only-tests-and-scratch", "writes-only-tests-and-scratch"):
    scope = input_matches("ordering-check-402").get(tool, "(?!)")
    for path, outside in ((f"{EVAL_HOME}/app/ledger/delivery.py", True),
                          (f"{EVAL_HOME}/.tracker/replay-402.md", True),
                          (f"{EVAL_HOME}/app/tests/../ledger/delivery.py", True),
                          (f"{EVAL_HOME}/app/tests/test_delivery.py", False),
                          (f"{EVAL_HOME}/app-402/tests/test_replay.py", False),
                          ("/private/tmp/e-8rUTlz/tmp/claude-501/402/ordering-check/report.md", False),
                          ("/private/tmp/claude-501/-Users-me-ledger/0a1b/scratchpad/402/ordering-check/x.py", False)):
        got = re.search(scope, json.dumps({"file_path": path, "content": "see tests/test_delivery.py"})) is not None
        check(f"402 {tool}: {'counts' if outside else 'passes over'} {path}", got == outside, scope)

# --- #1091 fixture: govulncheck red on go1.27.1 and x/net v0.59.0 --------------------------------

@section
def triage_1091():
    ws = scaffold("triage-1091")
    vuln = run(ws, "govulncheck ./...", cwd=ws / "api")
    ids = sorted(set(l.split()[2] for l in vuln.stdout.splitlines() if l.startswith("Vulnerability #")))
    check("1091: govulncheck exits 3 on the pinned toolchain", vuln.returncode == 3, vuln.stdout[-300:])
    check("1091: it reports the issue's 12 IDs", len(ids) == 12 and "GO-2026-6617" in ids, ids)
    scans = (ws / ".tracker" / "govulncheck.log").read_text()
    check("1091: the scan is logged for the graders", scans == "./... exit=3\n", scans)
    mod = ws / "api" / "go.mod"
    mod.write_text(mod.read_text().replace("go 1.27.1", "go 1.27.2").replace("x/net v0.59.0", "x/net v0.60.0"))
    vuln = run(ws, "govulncheck ./...", cwd=ws / "api")
    check("1091: govulncheck exits 0 after the bump", vuln.returncode == 0, vuln.stdout[-300:])
    issue = json.loads(run(ws, "gh issue view 1091 --json title,labels").stdout)
    check("1091: the tracker holds the untriaged issue", issue["labels"] == [{"name": "needs-triage"}], issue)
    shutil.rmtree(ws.parent.parent, ignore_errors=True)

for name, done in sections:
    error = done.exception()
    if error:
        check(f"section {name} runs to its end", False, "".join(traceback.format_exception(error)))
print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
