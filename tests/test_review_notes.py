#!/usr/bin/env python3
"""Runs dk:code-review's review-notes against a temp HOME, fixture checkouts and the eval `gh` stand-in: the path of
the maintainer's private notes on a repo's reviewers, under the upstream's name for a fork, and nothing when there is
no such file. Nothing reaches GitHub, and the machine's own ~/.config is never read.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "plugins" / "dk" / "skills" / "code-review" / "review-notes"
GH = ROOT / "plugins" / "dk" / "evals" / "_fixture" / "bin" / "gh"

failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


def run(remotes, notes=(), repos=None):
    """review-notes in a checkout with these {name: URL} remotes, HOME holding a notes file for each of `notes`.
    Returns its exit code, its output with HOME written as ~, its stderr, and whether it called gh."""
    root = pathlib.Path(tempfile.mkdtemp(prefix="dk-review-notes-"))
    try:
        (root / ".bin").mkdir()
        (root / ".tracker").mkdir()
        shutil.copy(GH, root / ".bin" / "gh-stand-in")
        (root / ".bin" / "gh").write_text(f'#!/bin/sh\ntouch "{root}/gh-called"\nexec "{root}/.bin/gh-stand-in" "$@"\n')
        (root / ".bin" / "gh").chmod(0o755)
        (root / ".tracker" / "state.json").write_text(json.dumps(
            {"repo": "me/none", "viewer": "me", "labels": [], "issues": {}, "prs": [], "repos": repos or {}}))
        for slug in notes:
            path = root / ".config" / "dk-agent-kit" / "review" / f"{slug}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("- a note\n")
        env = {"PATH": os.pathsep.join([str(root / ".bin"), os.environ["PATH"]]), "HOME": str(root), "TERM": "dumb",
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(root / ".gitconfig")}
        repo = root / "repo"
        subprocess.run(["git", "init", "-q", str(repo)], env=env, check=True)
        for name, url in remotes.items():
            subprocess.run(["git", "-C", str(repo), "remote", "add", name, url], env=env, check=True)
        r = subprocess.run([sys.executable, "-I", str(SCRIPT)], cwd=repo, env=env, capture_output=True, text=True)
        return r.returncode, r.stdout.replace(str(root), "~"), r.stderr, (root / "gh-called").exists()
    finally:
        shutil.rmtree(root, ignore_errors=True)


def gh(slug):
    return f"https://github.com/{slug}.git"


NOTES = "~/.config/dk-agent-kit/review/acme/ledger.md\n"

r = run({"origin": gh("acme/ledger")}, ["acme/ledger"], {"acme/ledger": {}})
check("a notes file for the repo: its absolute path", r[:2] == (0, NOTES), r)
r = run({"origin": gh("acme/ledger")})
check("no notes at all: prints nothing, and asks GitHub nothing", r == (0, "", "", False), r)
r = run({"origin": gh("acme/ledger")}, ["acme/other"], {"acme/ledger": {}})
check("notes for another repo only: prints nothing", r[:3] == (0, "", ""), r)

r = run({"origin": gh("me/ledger"), "upstream": gh("acme/ledger")}, ["acme/ledger", "me/ledger"])
check("a fork with an upstream remote: the upstream's notes, not the fork's", r[:2] == (0, NOTES), r)
r = run({"origin": gh("me/ledger")}, ["acme/ledger", "me/ledger"], {"me/ledger": {"parent": "acme/ledger"}})
check("a fork no remote names the upstream of: the notes of the parent GitHub gives", r[:2] == (0, NOTES), r)
r = run({"origin": gh("acme/ledger"), "fork": gh("me/ledger")}, ["acme/ledger"], {"acme/ledger": {}})
check("origin upstream, the fork under another name: the upstream's notes", r[:2] == (0, NOTES), r)

r = run({"origin": gh("Acme/Ledger")}, ["acme/ledger"], {"Acme/Ledger": {}})
check("GitHub names compare without case", r[:2] == (0, NOTES), r)
r = run({"origin": "git@gitlab.com:acme/ledger.git"}, ["acme/ledger"])
check("a repo that is not on GitHub: prints nothing", r[:3] == (0, "", ""), r)
r = run({}, ["acme/ledger"])
check("a checkout with no remote: prints nothing", r[:3] == (0, "", ""), r)
r = run({"origin": gh("me/gone")}, ["acme/ledger"])
check("a repo gh cannot read: exit 2, never a guess", r[0] == 2 and not r[1] and "me/gone" in r[2], r)

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
