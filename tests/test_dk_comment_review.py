#!/usr/bin/env python3
"""Runs dk-comment-review against fixture repos, with its store in a temp dir ($DK_COMMENT_REVIEW_DIR), so the real
store is never read or written. Each case asserts what a caller sees: the lines `check` prints and its exit code."""
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
CMD = ROOT / "plugins/dk-guard/bin/dk-comment-review"
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


def git(path, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", path, *args],
                          check=True, capture_output=True, text=True).stdout


def write(repo, rel, text):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def commit(repo, msg="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)


def make_repo(root, name, origin=None):
    """A repo on main with one source file, origin/main at its first commit, and a feature branch checked out."""
    repo = os.path.join(root, name)
    subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
    if origin:
        git(repo, "remote", "add", "origin", origin)
    write(repo, "src/a.py", "x = 1\n")
    commit(repo, "init")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "switch", "-q", "-c", f"feat/{name}")
    return repo


with tempfile.TemporaryDirectory() as tmp:
    tmp = os.path.realpath(tmp)
    env = {"PATH": os.environ["PATH"], "HOME": tmp, "DK_COMMENT_REVIEW_DIR": os.path.join(tmp, "store")}

    def run(cwd, *args, extra=None):
        out = subprocess.run([str(CMD), *args], cwd=cwd, capture_output=True, text=True, env={**env, **(extra or {})})
        return out.returncode, out.stdout, out.stderr

    def gate(cwd, base="origin/main", head="HEAD"):
        return run(cwd, "check", base, head)

    # A recorded comment passes; a new or reworded one fails and is named; a deleted one leaves the check passing.
    app = make_repo(tmp, "app")
    write(app, "src/a.py", "x = 1\n# why x is one\ny = 2  # why y\n")
    commit(app)
    code, out, err = gate(app)
    check("check: an added comment with no record fails, named by file and line",
          (code, out) == (1, "src/a.py:2: # why x is one\nsrc/a.py:3: y = 2  # why y\n"), (code, out, err))
    code, out, err = run(app, "record", "origin/main")
    check("record: exits 0", code == 0, (code, out, err))
    code, out, err = gate(app)
    check("check: every added comment recorded passes", (code, out) == (0, ""), (code, out, err))
    write(app, "src/a.py", "x = 1\n# why x is 1\ny = 2  # why y\n")
    commit(app)
    code, out, err = gate(app)
    check("check: a reworded comment fails and only it is named", (code, out) == (1, "src/a.py:2: # why x is 1\n"),
          (code, out, err))
    write(app, "src/a.py", "x = 1\ny = 2  # why y\n# a new one\n")
    commit(app)
    code, out, err = gate(app)
    check("check: a deleted comment needs nothing, a new one is named", (code, out) == (1, "src/a.py:3: # a new one\n"),
          (code, out, err))
    write(app, "src/a.py", "x = 1\ny = 2  # why y\n")
    commit(app)
    code, out, err = gate(app)
    check("check: deleting the unrecorded comment passes", (code, out) == (0, ""), (code, out, err))

    # record reads the change as tier counts it: committed, staged, unstaged and untracked lines.
    web = make_repo(tmp, "web")
    write(web, "src/a.py", "x = 1  # committed\n")
    commit(web)
    write(web, "src/b.py", "# staged\n")
    git(web, "add", "src/b.py")
    write(web, "src/a.py", "x = 1  # committed\n# unstaged\n")
    write(web, "src/new.py", "# untracked\n")
    code, out, err = run(web, "record", "origin/main")
    check("record: reports the lines it recorded", code == 0 and out.startswith("recorded 4 added lines"), (code, out))
    commit(web)
    code, out, err = gate(web)
    check("record: staged, unstaged and untracked lines are covered once committed", (code, out) == (0, ""),
          (code, out, err))

    # One repo's worktrees share its store: a record made in one covers the same lines in another.
    wt = os.path.join(tmp, "web-wt")
    git(web, "worktree", "add", "-q", "-b", "feat/other", wt, "origin/main")
    write(wt, "src/c.py", "# made in the worktree\n")
    commit(wt)
    code, out, err = run(wt, "record", "origin/main")
    code, out, err = gate(web, head="feat/other")
    check("worktrees: a record made in one covers the same lines checked from another", (code, out) == (0, ""),
          (code, out, err))

    # A repo is named by origin's <owner>/<repo>, as dk-runs names it, so two clones of it share one store.
    one = make_repo(tmp, "one", "git@github.com:acme/shop.git")
    two = os.path.join(tmp, "two")
    git(tmp, "clone", "-q", one, two)
    git(two, "remote", "set-url", "origin", "https://github.com/acme/shop")
    git(two, "switch", "-q", "-c", "feat/two", "origin/main")
    write(two, "src/a.py", "x = 1  # in the clone\n")
    commit(two)
    code, out, err = gate(two)
    check("repos: an added comment in the clone has no record yet", code == 1, (code, out, err))
    git(one, "fetch", "-q", two, "feat/two:feat/two")
    git(one, "switch", "-q", "feat/two")
    run(one, "record", "origin/main")
    code, out, err = gate(two)
    check("repos: a record in a clone with another URL for the same origin repo covers the line",
          (code, out) == (0, ""), (code, out, err))
    other = make_repo(tmp, "other", "git@github.com:acme/other.git")
    write(other, "src/a.py", "x = 1  # in the clone\n")
    commit(other)
    code, out, err = gate(other)
    check("repos: another repo's record does not cover the same line", code == 1, (code, out, err))

    plain = os.path.join(tmp, "plain")
    os.makedirs(plain)
    for args, why in ((("check", "origin/main"), "check with no head"), (("record",), "record with no fixed point"),
                      (("sweep",), "an unknown verb"), (("check", "nope", "HEAD"), "a base that does not resolve"),
                      (("record", "nope"), "a fixed point that does not resolve")):
        code, out, err = run(app, *args)
        check(f"usage: {why} exits 2", code == 2 and out == "" and err, (code, out, err))
    for args in (("check", "origin/main", "HEAD"), ("record", "origin/main")):
        code, out, err = run(plain, *args)
        check(f"{args[0]} outside a checkout: exit 2", code == 2 and "not in a git checkout" in err, (code, err))

print(f"\n{'FAILED: ' + ', '.join(failures) if failures else 'all passed'}")
sys.exit(1 if failures else 0)
