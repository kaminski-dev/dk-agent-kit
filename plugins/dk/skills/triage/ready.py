#!/usr/bin/env python3
"""List the open ready-for-agent issues no open issue blocks, and the code to read them against.

usage: ready.py [--base <branch>] [--worktree <dir>]

Run from inside the repo: gh is asked about origin's github.com repo, whatever
GH_REPO says. Prints:

  ## Code      origin/<base> at its sha, fetched first, and a detached worktree
               at it: <dir> with --worktree (added, or moved there when it is
               already one of this repo's detached worktrees), else the command that adds one
  ## Ready     issues with no open blocker, oldest first
  ## Blocked   the other ready-for-agent issues, each with its open blockers

The base is pre-main when origin has one, else main, unless --base names it.
Beside the fetch and the worktree, it changes nothing.

A blocker is a native dependency, or in the issue body a `Blocked by: #n` line,
bold or not, or an issue listed under a `## Blocked by` heading; `owner/repo#n`
there names another repo's issue, looked up in that repo.
The first cut is the search `-is:blocked`, which counts only open native
blockers. GitHub does not document that qualifier; it was checked by hand on
2026-11-02. Where search rejects it, every issue's native blockers are read
through the API instead, every page of them. Exit 1: gh or git failed, origin
is no github.com repo, or --worktree names an existing path that is no worktree
of this repo or a worktree on a branch.
"""
import itertools
import json
import os
import pathlib
import re
import subprocess
import sys

LIST = ["gh", "issue", "list", "--state", "open", "--label", "ready-for-agent", "--limit", "1000",
        "--json", "number,title,body,createdAt"]
BLOCKER_LINE = re.compile(r"^\s*(?:\*\*)?Blocked by:?(.*)$", re.I | re.M)
BLOCKER_SECTION = re.compile(r"^#{1,6}[ \t]+Blocked by\b(.*(?:\n(?!#{1,6}[ \t]).*)*)", re.I | re.M)
# #12 is this repo's issue, owner/repo#12 another repo's; the lookbehind keeps the second from reading as #12.
BLOCKER_REF = re.compile(r"(?<![\w/.-])((?:[\w.-]+/[\w.-]+)?)#(\d+)")


def body_blockers(body):
    """(owner/repo or "", number) of each issue the body names as a blocker. A section's blockers are in its first
    paragraph and the lists right after it; later text, such as where the issue was found, names none."""
    lines = BLOCKER_LINE.findall(body)
    for section in BLOCKER_SECTION.findall(body):
        first, *rest = re.split(r"\n\s*\n", section.strip())
        for block in [first, *itertools.takewhile(re.compile(r"\s*(?:[-*+]|\d+[.)])\s").match, rest)]:
            lines += [line for line in block.splitlines() if not re.match(r"\W*None\b", line, re.I)]
    return [ref for line in lines for ref in BLOCKER_REF.findall(line)]


def gh(*args, check=True):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"gh {' '.join(args)}: {r.stderr.strip() or r.returncode}")
    return r


def git(*args, cwd=None):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"git {' '.join(args)}: {r.stderr.strip() or r.returncode}")
    return r.stdout


def code_at(base, tree):
    """Fetch origin's base and put a detached worktree at it; the lines of the Code section."""
    if base is None:
        base = "pre-main" if git("ls-remote", "--heads", "origin", "pre-main").strip() else "main"
    # An explicit refspec, so a single-branch clone gets origin/<base> too.
    git("fetch", "-q", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}")
    sha = git("rev-parse", f"origin/{base}^{{commit}}").strip()
    lines = [f"origin/{base} at {sha}: read code there, not in this checkout."]
    if tree is None:
        return lines + [f"git worktree add --detach <dir> {sha}"]
    path = pathlib.Path(tree).expanduser().resolve()
    on_branch = {}
    for block in git("worktree", "list", "--porcelain").split("\n\n"):
        entry = block.splitlines()
        if entry and entry[0].startswith("worktree "):
            on_branch[pathlib.Path(entry[0].removeprefix("worktree ")).resolve()] = any(
                line.startswith("branch ") for line in entry)
    if path in on_branch and not path.exists():
        # its directory is gone: drop this one record, locked or not, and add it again below
        git("worktree", "remove", "--force", "--force", str(path))
        del on_branch[path]
    if on_branch.get(path):
        sys.exit(f"--worktree {tree}: is on a branch; name a detached worktree or a new path.")
    if path in on_branch:
        git("checkout", "-q", "--detach", sha, cwd=path)
    elif path.exists():
        sys.exit(f"--worktree {tree}: exists and is no worktree of this repo.")
    else:
        git("worktree", "add", "-q", "--detach", str(path), sha)
    return lines + [f"worktree: {tree}"]


def origin_repo():
    """None when origin is no github.com repo. Read from the configured URL, before any insteadOf rewrites it."""
    url = subprocess.run(["git", "config", "--get", "remote.origin.url"], capture_output=True, text=True).stdout.strip()
    m = re.search(r"^(?:[\w.+-]+://(?:[^@/?#]+@)?|(?:[^@/:]+@)?)github\.com(?::\d+)?[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url, re.I)
    return m.group(1) if m else None


def main():
    args, opts = sys.argv[1:], {"--base": None, "--worktree": None}
    while args and args[0] in opts and len(args) > 1:
        flag, value, *args = args
        opts[flag] = value
    if args:
        print(__doc__.strip())
        return 0 if args[0] in ("-h", "--help") else 1

    repo = origin_repo()
    if not repo:
        sys.exit("origin names no github.com repo, so there is no repo to ask gh about.")
    code = code_at(opts["--base"], opts["--worktree"])
    os.environ["GH_REPO"] = repo  # an inherited GH_REPO would point gh at another repo
    issues = json.loads(gh(*LIST[1:]).stdout)
    first_cut = gh(*LIST[1:], "--search", "-is:blocked", check=False)
    natively_free = {i["number"] for i in json.loads(first_cut.stdout)} if first_cut.returncode == 0 else set()

    states = {}

    def is_open(ref):
        if ref not in states:
            other, n = ref
            where = ["--repo", other] if other else []
            states[ref] = gh("issue", "view", n, *where, "--json", "state", "--jq", ".state").stdout.strip().upper()
        return states[ref] == "OPEN"

    ready, blocked = [], []
    for issue in sorted(issues, key=lambda i: (i.get("createdAt") or "", i["number"])):
        open_blockers = set()
        if issue["number"] not in natively_free:
            pages = json.loads(gh("api", "--paginate", "--slurp",
                                  f"repos/{repo}/issues/{issue['number']}/dependencies/blocked_by").stdout)
            native = [b for page in pages for b in page]
            open_blockers |= {f"#{b['number']}" for b in native if b["state"].lower() == "open"}
        open_blockers |= {f"{other}#{n}" for other, n in body_blockers(issue["body"] or "") if is_open((other, n))}
        (blocked if open_blockers else ready).append((issue, sorted(open_blockers)))

    print("## Code")
    print("\n".join(code))
    print("\n## Ready")
    for issue, _ in ready:
        print(f"- #{issue['number']} {issue['title']}")
    print("\n## Blocked")
    for issue, by in blocked:
        print(f"- #{issue['number']} {issue['title']}: blocked by " + ", ".join(by))
    return 0


if __name__ == "__main__":
    sys.exit(main())
