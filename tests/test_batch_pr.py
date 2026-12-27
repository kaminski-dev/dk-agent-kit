#!/usr/bin/env python3
"""Runs the dk:batch-pr collection, review and finish scripts against a fixture repo, the eval `gh` stand-in,
a `coderabbit` stand-in and a `dk-gc` stand-in.

The workspace copies the shape plugins/dk/evals/_fixture/build.sh builds: .bin/gh
first on PATH, its state in .tracker/state.json, a bare origin beside the repo, which
origin's github.com URL is rewritten to. GH_REPO names another repo, as it does in a
session started from another checkout. Directories holding a real `coderabbit` are left
off PATH. Nothing reaches GitHub or CodeRabbit, and no case may open a PR.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "plugins" / "dk" / "skills" / "batch-pr" / "batch.py"
REVIEW = ROOT / "plugins" / "dk" / "skills" / "batch-pr" / "review.py"
FINISH = ROOT / "plugins" / "dk" / "skills" / "batch-pr" / "finish.py"
GH = ROOT / "plugins" / "dk" / "evals" / "_fixture" / "bin" / "gh"
ORIGIN = "https://github.com/acme/ledger.git"
INHERITED = "kaminski-dev/dk-agent-kit"

failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


def pr(number, base, head, state, body, merge_commit=None):
    return {"number": number, "title": f"PR {number}", "body": body, "base": base, "head": head, "state": state,
            "mergeCommit": {"oid": merge_commit} if merge_commit else None}


class Workspace:
    def __init__(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="dk-batch-"))
        (self.root / ".bin").mkdir()
        (self.root / ".tracker").mkdir()
        shutil.copy(GH, self.root / ".bin" / "gh")
        self.repo = self.root / "repo"
        path = [d for d in os.environ["PATH"].split(os.pathsep) if not (pathlib.Path(d) / "coderabbit").exists()]
        gitconfig = self.root / ".gitconfig"
        gitconfig.write_text(f'[url "file://{self.root / "origin.git"}"]\n\tinsteadOf = {ORIGIN}\n')
        self.env = {"PATH": os.pathsep.join([str(self.root / ".bin"), *path]), "HOME": str(self.root), "TERM": "dumb",
                    "GIT_CONFIG_GLOBAL": str(gitconfig), "GIT_CONFIG_NOSYSTEM": "1", "GH_REPO": INHERITED}
        self.git_in(self.root, "init", "-q", "--bare", "origin.git")
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        self.git("remote", "add", "origin", ORIGIN)
        self.commit("base")

    def git_in(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True, check=True).stdout

    def git(self, *args):
        return self.git_in(self.repo, *args)

    def commit(self, name):
        (self.repo / name).write_text(name + "\n")
        self.git("add", name)
        self.git("commit", "-qm", name)
        return self.git("rev-parse", "HEAD").strip()

    def push(self):
        self.git("push", "-q", "--force", "origin", "main", "pre-main")

    def state(self, prs):
        (self.root / ".tracker" / "state.json").write_text(json.dumps(
            {"repo": "acme/ledger", "labels": [], "issues": {}, "prs": prs}))

    def run(self, cwd=None):
        r = subprocess.run([sys.executable, "-I", str(SCRIPT)], cwd=cwd or self.repo, env=self.env,
                           capture_output=True, text=True)
        log = self.root / ".tracker" / "calls.log"
        return r, log.read_text() if log.exists() else ""

    def repos_asked(self):
        log = self.root / ".tracker" / "repos.log"
        return [line.split("\t", 1)[0] for line in log.read_text().splitlines()] if log.exists() else []

    def remove(self):
        shutil.rmtree(self.root, ignore_errors=True)


# Two PRs merged into pre-main since the last batch, one from an earlier batch already in main,
# and one still open against pre-main.
ws = Workspace()
earlier = ws.commit("earlier")
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "pre-main")
first, second = ws.commit("first"), ws.commit("second")
ws.push()
ws.state([
    pr(10, "pre-main", "fix/100-earlier", "MERGED", "Earlier batch.\n\nCloses #100\n", earlier),
    pr(11, "pre-main", "fix/101-first", "MERGED", "First.\n\nCloses #101\n", first),
    pr(12, "pre-main", "feat/102-second", "MERGED", "Second.\n\nRefs #102\n", second),
    pr(13, "pre-main", "fix/103-open", "OPEN", "Still open.\n\nCloses #103\n"),
])
r, calls = ws.run()
check("two merged PRs: exits 0", r.returncode == 0, r.stdout + r.stderr)
check("two merged PRs: both PRs listed", "#11 PR 11" in r.stdout and "#12 PR 12" in r.stdout, r.stdout)
check("two merged PRs: both lines, each once", r.stdout.count("Closes #101\n") == 1 and r.stdout.count("Refs #102\n") == 1,
      r.stdout)
check("two merged PRs: the earlier batch's and the open PR's lines left out",
      "#100" not in r.stdout and "#103" not in r.stdout and "#10 " not in r.stdout, r.stdout)
check("two merged PRs: opens no PR", "pr create" not in calls, calls)
asked = ws.repos_asked()
check("an inherited GH_REPO: every gh call asks for origin's acme/ledger",
      asked and set(asked) == {"acme/ledger"}, asked)
ws.remove()

# A merged PR whose body carries no Closes or Refs line is named, so the batch body can say so;
# an issue one PR closes and a later one only refers to keeps its Refs line for the post-deploy check.
ws = Workspace()
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "pre-main")
lined, bare, follow_up = ws.commit("lined"), ws.commit("bare"), ws.commit("follow-up")
ws.push()
ws.state([
    pr(21, "pre-main", "fix/201-lined", "MERGED", "Closes #201", lined),
    pr(22, "pre-main", "chore/ci", "MERGED", "CI bump, no issue.", bare),
    pr(23, "pre-main", "fix/201-follow-up", "MERGED", "refs #201", follow_up),
])
r, _ = ws.run()
check("a PR without a line: named under its own heading",
      r.returncode == 0 and "## Without a line\n- #22 PR 22" in r.stdout, r.stdout)
check("Closes and Refs for one issue: Refs alone",
      "Refs #201\n" in r.stdout and "Closes #201" not in r.stdout, r.stdout)
ws.remove()

# GitHub reads a colon after the keyword as the plain form: `Closes: #N` keeps its line.
ws = Workspace()
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "pre-main")
colon, fixes = ws.commit("colon"), ws.commit("fixes")
ws.push()
ws.state([
    pr(24, "pre-main", "fix/12-colon", "MERGED", "Colon.\n\nCloses: #12\n", colon),
    pr(25, "pre-main", "fix/13-fixes", "MERGED", "Fixes:  #13", fixes),
])
r, _ = ws.run()
check("a colon after the keyword: the line is kept",
      r.returncode == 0 and "Closes #12\nCloses #13\n" in r.stdout and "Without a line" not in r.stdout,
      (r.returncode, r.stdout, r.stderr))
ws.remove()

# GitHub reads the keyword and number whatever follows them. A list of issues is left for a person to split.
ws = Workspace()
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "pre-main")
bodies = {26: "Closes #14.", 27: "Closes #15 (parent #90).", 28: "Refs #16.\r\n", 29: "Closes #17, closes #18"}
ws_prs = [pr(n, "pre-main", f"fix/{n}", "MERGED", body, ws.commit(f"c{n}")) for n, body in bodies.items()]
ws.push()
ws.state(ws_prs)
r, _ = ws.run()
check("text after the number: the line is kept, and its parent is not closed",
      r.returncode == 0 and "## Lines\nCloses #14\nCloses #15\nRefs #16\n\n" in r.stdout,
      (r.returncode, r.stdout, r.stderr))
check("two issues on one line: the PR is named, not half collected",
      r.stdout.endswith("## Without a line\n- #29 PR 29\n"), r.stdout)
ws.remove()

ws = Workspace()
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "pre-main")
merged = ws.commit("merged")
ws.push()
ws.state([
    pr(31, "pre-main", "fix/301-merged", "MERGED", "Closes #301", merged),
    pr(32, "main", "pre-main", "OPEN", "Batch.\n\nCloses #301\n"),
])
r, calls = ws.run()
check("open batch PR: exits 3", r.returncode == 3, (r.returncode, r.stdout, r.stderr))
check("open batch PR: prints its URL", "https://github.com/acme/ledger/pull/32" in r.stdout, r.stdout)
check("open batch PR: opens no PR", "pr create" not in calls, calls)
ws.remove()

ws = Workspace()
ws.git("branch", "pre-main")
ws.push()
ws.state([])
r, calls = ws.run()
check("pre-main level with main: exits 4", r.returncode == 4, (r.returncode, r.stdout, r.stderr))
check("pre-main level with main: says so", "not ahead of main" in r.stdout, r.stdout)
check("pre-main level with main: opens no PR", "pr create" not in calls, calls)
ws.remove()

# A long pre-main history: 600 PRs from earlier batches, two in this one.
ws = Workspace()
earlier = ws.commit("earlier")
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "pre-main")
first, second = ws.commit("first"), ws.commit("second")
ws.push()
ws.state([pr(n, "pre-main", f"fix/{n}", "MERGED", f"Closes #{n}", earlier) for n in range(1000, 1600)]
         + [pr(1601, "pre-main", "fix/1601", "MERGED", "Closes #1601", first),
            pr(1602, "pre-main", "fix/1602", "MERGED", "Refs #1602", second)])
r, _ = ws.run()
check("600 earlier PRs: the batch is still collected",
      r.returncode == 0 and "Closes #1601\nRefs #1602\n" in r.stdout and "#1000" not in r.stdout,
      (r.returncode, r.stdout[-300:], r.stderr[-300:]))
ws.remove()

# A shallow checkout: the first PR's merge commit is below the clone's depth.
ws = Workspace()
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "pre-main")
first, second = ws.commit("first"), ws.commit("second")
ws.push()
ws.state([pr(41, "pre-main", "fix/401-first", "MERGED", "Closes #401", first),
          pr(42, "pre-main", "fix/402-second", "MERGED", "Closes #402", second)])
ws.git_in(ws.root, "clone", "-q", "--depth", "1", "--no-single-branch", ORIGIN, "shallow")
r, _ = ws.run(cwd=ws.root / "shallow")
check("shallow checkout: both PRs and both lines",
      r.returncode == 0 and "#41 PR 41" in r.stdout and "Closes #401\nCloses #402\n" in r.stdout,
      (r.returncode, r.stdout, r.stderr))
ws.remove()

# A single-branch shallow clone, the usual CI checkout: only main is in its fetch refspec.
ws = Workspace()
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "pre-main")
first, second = ws.commit("first"), ws.commit("second")
ws.push()
ws.state([pr(43, "pre-main", "fix/403-first", "MERGED", "Closes #403", first),
          pr(44, "pre-main", "fix/404-second", "MERGED", "Closes #404", second)])
ws.git_in(ws.root, "clone", "-q", "--depth", "1", "--branch", "main", ORIGIN, "single")
r, _ = ws.run(cwd=ws.root / "single")
check("single-branch shallow clone: both PRs and both lines",
      r.returncode == 0 and "#43 PR 43" in r.stdout and "Closes #403\nCloses #404\n" in r.stdout,
      (r.returncode, r.stdout, r.stderr))
ws.remove()

# A merged PR whose merge commit origin does not hold: stop and name it, rather than leave its line out.
ws = Workspace()
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "pre-main")
known = ws.commit("known")
ws.push()
ws.state([pr(51, "pre-main", "fix/501-known", "MERGED", "Closes #501", known),
          pr(52, "pre-main", "fix/502-lost", "MERGED", "Closes #502", "0123456789abcdef0123456789abcdef01234567")])
r, _ = ws.run()
check("unknown merge commit: exits 1 and names the PR",
      r.returncode == 1 and "#52" in r.stderr and "## Lines" not in r.stdout, (r.returncode, r.stdout, r.stderr))
ws.remove()

ws = Workspace()
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "-b", "fix/701-merged")
ws.commit("merged")
ws.git("checkout", "-q", "pre-main")
ws.git("merge", "-q", "--no-ff", "-m", "Merge pull request #71 from acme/fix/701-merged", "fix/701-merged")
ws.push()
ws.state([])
r, _ = ws.run()
check("merge commits but no merged PR: exits 1 and names the repo asked",
      r.returncode == 1 and "acme/ledger" in r.stderr and "## PRs" not in r.stdout, (r.returncode, r.stdout, r.stderr))
ws.remove()

ws = Workspace()
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "pre-main")
ws.commit("pushed")
ws.push()
ws.state([])
r, _ = ws.run()
check("a commit pushed onto pre-main (the push route) and no merged PR: an empty batch, exit 0", r.returncode == 0 and "## PRs" in r.stdout,
      (r.returncode, r.stdout, r.stderr))
ws.remove()

ws = Workspace()
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "pre-main")
ws.commit("pushed")
ws.git("checkout", "-q", "main")
ws.commit("hotfix")
ws.git("checkout", "-q", "pre-main")
ws.git("merge", "-q", "--no-ff", "-m", "Merge branch 'main' into pre-main", "main")
ws.push()
ws.state([])
r, _ = ws.run()
check("pre-main levelled by merging main, no merged PR: an empty batch, exit 0",
      r.returncode == 0 and "## PRs" in r.stdout, (r.returncode, r.stdout, r.stderr))
ws.remove()

ws = Workspace()
ws.git("branch", "pre-main")
ws.git("checkout", "-q", "pre-main")
first = ws.commit("first")
ws.push()
batch_prs = [pr(61, "pre-main", "fix/601-first", "MERGED", "Closes #601", first)]
ws.state(batch_prs)
before, _ = ws.run()
fix = ws.commit("fix")
ws.push()
ws.state(batch_prs + [pr(62, "pre-main", "fix/batch-review-1-period", "MERGED", "Review fix.\n\nCloses #602\n", fix)])
after, _ = ws.run()
check("fix PR merged after the first collection: the first run lacks it",
      before.returncode == 0 and "#62" not in before.stdout and "#602" not in before.stdout, before.stdout)
check("fix PR merged after the first collection: the second run lists it and its line",
      after.returncode == 0 and "- #62 PR 62" in after.stdout and "Closes #601\nCloses #602\n" in after.stdout,
      (after.returncode, after.stdout, after.stderr))
ws.remove()

# The local review. The stand-in logs its argv, its directory's HEAD and its branch, then
# reports one finding; CODERABBIT_FAIL makes it fail the way a rate limit does.
CODERABBIT = """#!/bin/sh
log="$(dirname "$0")/../.tracker/coderabbit.log"
printf '%s\\n' "$*" >> "$log"
git rev-parse HEAD >> "$log"
git rev-parse --abbrev-ref HEAD >> "$log"
if [ -n "$CODERABBIT_FAIL" ]; then echo "Rate limit exceeded, try again in 12 minutes" >&2; exit 1; fi
echo '{"type":"finding","file":"first","line":1,"severity":"minor","comment":"first is missing its trailing period"}'
"""


def review_ws():
    """A batch on pre-main, and a hotfix on main after pre-main branched: the merge base is not origin/main."""
    ws = Workspace()
    ws.git("branch", "pre-main")
    hotfix = ws.commit("hotfix")
    ws.git("checkout", "-q", "pre-main")
    ws.commit("first")
    ws.push()
    ws.git("checkout", "-q", "main")
    ws.git("fetch", "-q", "origin")
    ws.out = ws.root / "scratch" / "batch-review"
    ws.base = ws.git("merge-base", "origin/main", "origin/pre-main").strip()
    ws.head = ws.git("rev-parse", "origin/pre-main").strip()
    assert ws.base != hotfix
    return ws


def run_review(ws, env=None):
    r = subprocess.run([sys.executable, "-I", str(REVIEW), str(ws.out)], cwd=ws.repo, env={**ws.env, **(env or {})},
                       capture_output=True, text=True)
    log = ws.root / ".tracker" / "coderabbit.log"
    return r, log.read_text().splitlines() if log.exists() else []


def stub_coderabbit(ws):
    stub = ws.root / ".bin" / "coderabbit"
    stub.write_text(CODERABBIT)
    stub.chmod(0o755)


ws = review_ws()
r, calls = run_review(ws)
check("no coderabbit on PATH: exits 4 and says so",
      r.returncode == 4 and r.stdout == "No local review: coderabbit is not on PATH.\n",
      (r.returncode, r.stdout, r.stderr))
check("no coderabbit on PATH: writes nothing", not ws.out.exists() or not any(ws.out.iterdir()), r.stdout)
ws.remove()

ws = review_ws()
stub_coderabbit(ws)
r, calls = run_review(ws)
check("coderabbit on PATH: exits 0", r.returncode == 0, (r.returncode, r.stdout, r.stderr))
check("coderabbit on PATH: one agent review of the committed batch against the merge base, without --use-credits",
      calls[:1] == [f"review --agent --committed --base-commit {ws.base}"], calls)
check("coderabbit on PATH: reviews origin/pre-main's head", calls[1:2] == [ws.head], (calls, ws.head))
found = list(ws.out.glob("*")) if ws.out.exists() else []
check("coderabbit on PATH: the finding lands in the scratch directory, and its path is printed",
      len(found) == 1 and "first is missing its trailing period" in found[0].read_text() and str(found[0]) in r.stdout,
      (found, r.stdout))
check("coderabbit on PATH: the checkout keeps its branch and no worktree is left",
      ws.git("rev-parse", "--abbrev-ref", "HEAD").strip() == "main" and ws.git("worktree", "list").count("\n") == 1,
      ws.git("worktree", "list"))

# One review per batch: a fix pushed onto pre-main does not earn a second one.
ws.git("checkout", "-q", "pre-main")
ws.commit("fix")
ws.git("push", "-q", "origin", "pre-main")
ws.git("checkout", "-q", "main")
ws.git("fetch", "-q", "origin")
r, calls = run_review(ws)
check("second run for the batch: exits 3, names the first review and runs none",
      r.returncode == 3 and str(found[0] if found else "?") in r.stdout and len(calls) == 3,
      (r.returncode, r.stdout, r.stderr, calls))
ws.remove()

ws = review_ws()
stub_coderabbit(ws)
r, calls = run_review(ws, {"CODERABBIT_FAIL": "1"})
check("coderabbit fails: exits 1 with its message", r.returncode == 1 and "Rate limit exceeded" in r.stderr,
      (r.returncode, r.stdout, r.stderr))
r, calls = run_review(ws)
check("coderabbit fails: a failed run is no review, the next run reviews",
      r.returncode == 0 and len(calls) == 6, (r.returncode, r.stdout, r.stderr, calls))
check("coderabbit fails: no worktree is left", ws.git("worktree", "list").count("\n") == 1, ws.git("worktree", "list"))
ws.remove()

# Finishing a merged batch. The stand-in dk-gc logs its argv and directory, and prints one list line.
DK_GC = """#!/bin/sh
printf '%s\\t%s\\n' "$*" "$PWD" >> "$(dirname "$0")/../.tracker/dk-gc.log"
echo "dk-gc stand-in: remove worktree ~/workspace/ledger-101"
"""
SETUP_LINE = "- **Fresh-worktree setup**: `touch installed`, then `echo routes > generated.txt`.\n"


def finish_ws(setup_line=SETUP_LINE, batch=None):
    """main checked out with workflow.md, pre-main one commit ahead (or batch's); the batch PR merged on origin from another clone."""
    ws = Workspace()
    (ws.repo / "docs" / "agents").mkdir(parents=True)
    (ws.repo / "docs" / "agents" / "workflow.md").write_text("# Workflow\n\n## Worktree\n\n" + setup_line)
    ws.git("add", "docs")
    ws.git("commit", "-qm", "workflow")
    ws.git("branch", "pre-main")
    ws.git("checkout", "-q", "pre-main")
    (batch or (lambda ws: ws.commit("first")))(ws)
    ws.push()
    ws.git("checkout", "-q", "main")
    ws.git_in(ws.root, "clone", "-q", "--branch", "main", ORIGIN, "github")
    github = ws.root / "github"
    ws.git_in(github, "-c", "user.name=GitHub", "-c", "user.email=gh@example.com", "merge", "-q", "--no-ff",
              "-m", "Merge pull request #90 from acme/pre-main", "origin/pre-main")
    ws.git_in(github, "push", "-q", "origin", "main")
    ws.merged = ws.git_in(github, "rev-parse", "HEAD").strip()
    stub = ws.root / ".bin" / "dk-gc"
    stub.write_text(DK_GC)
    stub.chmod(0o755)
    return ws


def run_finish(ws, cwd=None):
    r = subprocess.run([sys.executable, "-I", str(FINISH)], cwd=cwd or ws.repo, env=ws.env, capture_output=True, text=True)
    log = ws.root / ".tracker" / "dk-gc.log"
    return r, log.read_text().splitlines() if log.exists() else []


def refs(ws):
    """origin's main and pre-main, then the local ones."""
    remote = ws.git_in(ws.root / "origin.git", "rev-parse", "main", "pre-main").split()
    return remote + ws.git("rev-parse", "main", "pre-main").split()


ws = finish_ws()
r, gc = run_finish(ws)
check("merged batch: exits 0", r.returncode == 0, (r.returncode, r.stdout, r.stderr))
check("merged batch: pre-main fast-forwarded to main on origin, and both local branches with it",
      refs(ws) == [ws.merged] * 4, (refs(ws), ws.merged))
check("merged batch: the checked-out main carries the merge, with nothing left uncommitted",
      (ws.repo / "first").exists() and ws.git("status", "--porcelain", "-uno") == "", ws.git("status", "--porcelain"))
check("merged batch: the setup commands from workflow.md ran in the checkout",
      (ws.repo / "installed").exists() and (ws.repo / "generated.txt").read_text() == "routes\n"
      if (ws.repo / "generated.txt").exists() else False, r.stdout)
check("merged batch: dk-gc --dry-run ran in the checkout, and its list is printed",
      gc == [f"--dry-run\t{ws.repo.resolve()}"] and "remove worktree ~/workspace/ledger-101" in r.stdout, (gc, r.stdout))
ws.remove()

# A commit landed on pre-main after the batch PR merged: origin's pre-main cannot fast-forward.
ws = finish_ws()
ws.git_in(ws.root / "github", "fetch", "-q", "origin")
ws.git_in(ws.root / "github", "checkout", "-q", "-b", "late", "origin/pre-main")
(ws.root / "github" / "late").write_text("late\n")
ws.git_in(ws.root / "github", "add", "late")
ws.git_in(ws.root / "github", "-c", "user.name=Dev", "-c", "user.email=dev@example.com", "commit", "-qm", "late")
ws.git_in(ws.root / "github", "push", "-q", "origin", "late:pre-main")
before = refs(ws)
r, gc = run_finish(ws)
check("origin's pre-main ahead of main: exits 1 and names it", r.returncode == 1 and "origin/pre-main cannot fast-forward" in r.stderr,
      (r.returncode, r.stdout, r.stderr))
check("origin's pre-main ahead of main: no branch moves, no setup runs, no cleanup list",
      refs(ws) == before and not (ws.repo / "installed").exists() and gc == [], (refs(ws), before, gc))
ws.remove()

# A local commit on pre-main: checked before origin's pre-main is pushed, so origin stays too.
ws = finish_ws()
ws.git("checkout", "-q", "pre-main")
ws.commit("local")
ws.git("checkout", "-q", "main")
before = refs(ws)
r, gc = run_finish(ws)
check("a local commit on pre-main: exits 1 and names it", r.returncode == 1 and "pre-main cannot fast-forward" in r.stderr,
      (r.returncode, r.stdout, r.stderr))
check("a local commit on pre-main: origin's pre-main and the local main stay", refs(ws) == before and gc == [],
      (refs(ws), before, gc))
ws.remove()

# Uncommitted work on the checked-out main: a merge refused there would come after origin moved, so nothing moves.
ws = finish_ws()
(ws.repo / "base").write_text("edited\n")
before = refs(ws)
r, gc = run_finish(ws)
check("uncommitted change on the checked-out main: exits 1, nothing moves, the change stays",
      r.returncode == 1 and "uncommitted" in r.stderr and refs(ws) == before
      and (ws.repo / "base").read_text() == "edited\n", (r.returncode, r.stderr, refs(ws), before))
ws.remove()

# A repo whose workflow.md names no setup line (this kit's own): the setup is skipped, the rest runs.
ws = finish_ws(setup_line="- Path and branch: `git worktree add ~/workspace/ledger-<issue> origin/main`. No install step.\n")
r, gc = run_finish(ws)
check("no setup line: exits 0, says the setup is skipped, runs no backticked command",
      r.returncode == 0 and "no **Fresh-worktree setup** line" in r.stdout and "git worktree add" not in r.stdout
      and not (ws.root / "workspace").exists(), (r.returncode, r.stdout, r.stderr))
check("no setup line: the branches still move and the cleanup list is printed",
      refs(ws) == [ws.merged] * 4 and len(gc) == 1, (refs(ws), gc))
r, gc = run_finish(ws)
check("a second run: says the branches are level and changes nothing",
      r.returncode == 0 and "level with origin/main" in r.stdout and refs(ws) == [ws.merged] * 4, (r.stdout, r.stderr))
ws.remove()

# A setup line written as prose: its backticked spans are no list of commands, so nothing runs and nothing moves.
ws = finish_ws(setup_line="- **Fresh-worktree setup**: `touch installed`, then `cp .env .env` (or `cp .env.example .env` "
                          "and fill `SECRET` with `openssl rand -base64 32`).\n")
before = refs(ws)
r, gc = run_finish(ws)
check("a prose setup line: exits 1 and names the line, before any branch moves",
      r.returncode == 1 and "Fresh-worktree setup" in r.stderr and refs(ws) == before
      and not (ws.repo / "installed").exists() and gc == [], (r.returncode, r.stdout, r.stderr, refs(ws), before))
ws.remove()

# A repo whose origin has no pre-main (batch.py's exit 4 sends it here): main still moves, and no pre-main is pushed.
ws = finish_ws()
ws.git_in(ws.root / "github", "push", "-q", "origin", "--delete", "pre-main")
r, gc = run_finish(ws)
remote = ws.git_in(ws.root / "origin.git", "for-each-ref", "--format=%(refname)", "refs/heads")
check("no pre-main on origin: exits 0, moves the local main, and pushes no pre-main",
      r.returncode == 0 and ws.git("rev-parse", "main").strip() == ws.merged and remote == "refs/heads/main\n"
      and (ws.repo / "installed").exists() and len(gc) == 1, (r.returncode, r.stdout, r.stderr, remote, gc))
ws.remove()

# An untracked file in the checked-out main that the merge adds: the merge there would refuse after origin moved.
ws = finish_ws()
(ws.repo / "first").write_text("mine\n")
before = refs(ws)
r, gc = run_finish(ws)
check("untracked file the merge would overwrite: exits 1 and names it, nothing moves, the file stays",
      r.returncode == 1 and "first" in r.stderr and refs(ws) == before
      and (ws.repo / "first").read_text() == "mine\n", (r.returncode, r.stderr, refs(ws), before))
ws.remove()

def commit_paths(ws, message, files):
    """Writes each path with its text, or git-mvs it there when the text is "<- old"."""
    for path, text in files.items():
        if text.startswith("<- "):
            ws.git("mv", text[3:], path)
            continue
        (ws.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (ws.repo / path).write_text(text)
        ws.git("add", path)
    ws.git("commit", "-qm", message)


def refused_before_moving(name, ws, path, text, why, says=""):
    """The finish exits 1 naming the path in its own refusal, no ref moves, and the local file keeps its text."""
    before = refs(ws)
    r, gc = run_finish(ws)
    check(f"{name}: exits 1 and names {path}, nothing moves, the file stays",
          r.returncode == 1 and says + path in r.stderr and "Nothing was changed." in r.stderr
          and refs(ws) == before and gc == []
          and (ws.repo / path).read_text() == text, (why, r.returncode, r.stdout, r.stderr, refs(ws), before))


# The batch renames base to renamed, and an untracked renamed sits in the checked-out main.
ws = finish_ws(batch=lambda ws: commit_paths(ws, "rename", {"renamed": "<- base"}))
(ws.repo / "renamed").write_text("mine\n")
refused_before_moving("untracked rename destination", ws, "renamed", "mine\n", "a rename is no A in git diff")
ws.remove()

# The batch adds assets/routes.json, and an untracked file assets sits where its directory goes.
ws = finish_ws(batch=lambda ws: commit_paths(ws, "routes", {"assets/routes.json": "{}\n"}))
(ws.repo / "assets").write_text("mine\n")
refused_before_moving("untracked file where the batch adds a directory", ws, "assets", "mine\n", "file/directory")
ws.remove()

# The batch adds config.local.json, which the checkout ignores and holds: a fast-forward overwrites ignored files.
ws = finish_ws(batch=lambda ws: commit_paths(ws, "config", {"config.local.json": "{}\n"}))
(ws.repo / ".git" / "info" / "exclude").write_text("config.local.json\n")
(ws.repo / "config.local.json").write_text("mine\n")
refused_before_moving("ignored file the batch adds", ws, "config.local.json", "mine\n", "ignored",
                      says="would overwrite ignored ")
ws.remove()

# The batch turns the tracked folder logs into a file, and the checkout holds an ignored file in that folder.
def folder_to_file(ws):
    commit_paths(ws, "folder", {"logs/kept": "kept\n"})
    ws.git("branch", "-f", "main")
    ws.git("rm", "-q", "logs/kept")
    commit_paths(ws, "file", {"logs": "one file\n"})


ws = finish_ws(batch=folder_to_file)
(ws.repo / ".git" / "info" / "exclude").write_text("*.log\n")
(ws.repo / "logs" / "a.log").write_text("mine\n")
refused_before_moving("ignored file in a folder the batch turns into a file", ws, "logs/a.log", "mine\n", "ignored",
                      says="would overwrite ignored ")
ws.remove()


# The batch turns the tracked file base into a folder, and the checkout is clean.
def file_to_folder(ws):
    ws.git("rm", "-q", "base")
    commit_paths(ws, "folder", {"base/x": "x\n"})


ws = finish_ws(batch=file_to_folder)
r, gc = run_finish(ws)
check("tracked file the batch turns into a folder: exits 0, the branches move",
      r.returncode == 0 and refs(ws) == [ws.merged] * 4 and (ws.repo / "base" / "x").read_text() == "x\n",
      (r.returncode, r.stdout, r.stderr))
ws.remove()

# Ignored files the batch does not add stay permitted, an ignored directory it adds a file into among them.
ws = finish_ws(batch=lambda ws: commit_paths(ws, "build", {"build/out.js": "out\n"}))
(ws.repo / ".git" / "info" / "exclude").write_text("build/\n*.log\n")
(ws.repo / "build").mkdir()
(ws.repo / "build" / "cache").write_text("cache\n")
(ws.repo / "debug.log").write_text("log\n")
r, gc = run_finish(ws)
check("unrelated ignored files: exits 0, the branches move, the ignored files stay",
      r.returncode == 0 and refs(ws) == [ws.merged] * 4 and (ws.repo / "build" / "cache").read_text() == "cache\n"
      and (ws.repo / "build" / "out.js").exists() and (ws.repo / "debug.log").exists(), (r.returncode, r.stdout, r.stderr))
ws.remove()

# The worktree registered for pre-main was deleted by hand: git still lists it, and pre-main moves without it.
ws = finish_ws()
ws.git("worktree", "add", "-q", str(ws.root / "pm"), "pre-main")
shutil.rmtree(ws.root / "pm")
r, gc = run_finish(ws)
check("a registered worktree gone from disk: exits 0, the branches move, the setup runs in the one that is there",
      r.returncode == 0 and refs(ws) == [ws.merged] * 4 and (ws.repo / "installed").exists() and len(gc) == 1,
      (r.returncode, r.stdout, r.stderr[-300:]))
ws.remove()

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
