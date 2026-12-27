#!/usr/bin/env python3
"""Runs dk-comment-edit against the eval `gh` stand-in: the maintainer's own marked comment is replaced, one that opens
with the earlier visible note included, and another author's, one without the agent marker, a new body without it
(or with the earlier note in its place) and an unknown id are refused.

The workspace is the shape plugins/dk/evals/_fixture/build.sh builds: .bin/gh first on PATH, its state in
.tracker/state.json. Nothing reaches GitHub.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _lib import ROOT, check, finish, git

CMD = ROOT / "plugins" / "dk-guard" / "bin" / "dk-comment-edit"
GH = ROOT / "plugins" / "dk" / "evals" / "_fixture" / "bin" / "gh"
WATCHER = ROOT / "plugins" / "dk" / "skills" / "issue-flow" / "pr-wait"
NOTE = "<!-- dk-agent -->\n\n"
LEGACY = "> [!NOTE]\n> **Claude Opus 5.5 responding on behalf of kaminski-dev**\n\n"


root = pathlib.Path(tempfile.mkdtemp(prefix="dk-comment-edit-"))
(root / ".bin").mkdir()
(root / ".tracker").mkdir()
(root / "repo").mkdir()
git(root / "repo", "init", "-q", "-b", "main")
git(root / "repo", "remote", "add", "origin", "https://github.com/acme/app.git")
shutil.copy(GH, root / ".bin" / "gh")
env = {"PATH": os.pathsep.join([str(root / ".bin"), os.environ["PATH"]]), "HOME": str(root), "TERM": "dumb"}
STATE = root / ".tracker" / "state.json"
STATE.write_text(json.dumps({
    "repo": "acme/app", "viewer": "kaminski-dev", "labels": [],
    "issues": {"7": {"title": "Login fails", "body": "", "state": "open", "labels": [], "comments": [
        {"id": 101, "author": "kaminski-dev", "body": NOTE + "Fixed in #12, out on Friday."},
        {"id": 102, "author": "customer", "body": NOTE + "Quoting the bot's format."},
        {"id": 103, "author": "kaminski-dev", "body": "The maintainer's own words."},
        {"id": 104, "author": "kaminski-dev", "body": LEGACY + "Scope amendment: one more case."},
    ]}},
    "prs": [{"number": 12, "title": "Fix login", "body": "", "base": "main", "head": "fix/7-login", "state": "OPEN",
             "comments": [{"id": 201, "author": "kaminski-dev", "body": NOTE + "Ready for review."}],
             "threads": [{"path": "app.py", "line": 3, "comments": [
                 {"id": 301, "author": "coderabbitai[bot]", "body": "Handle None."},
                 {"id": 302, "author": "kaminski-dev", "body": NOTE + "Fixed in abc123."}]}]}],
}))


def body(cid):
    state = json.loads(STATE.read_text())
    held = [c for i in state["issues"].values() for c in i["comments"]]
    held += [c for p in state["prs"] for c in p.get("comments", []) + [c for t in p["threads"] for c in t["comments"]]]
    return next(c["body"] for c in held if c["id"] == cid)


def edit(*args, extra=None):
    return subprocess.run([str(CMD), *map(str, args)], cwd=root / "repo", env={**env, **(extra or {})},
                          capture_output=True, text=True)


new = root / "reply.md"
new.write_text(NOTE + "Fixed in #12, out on Monday.")

r = edit(101, new)
check("own issue comment: replaced", r.returncode == 0 and body(101) == new.read_text(), (r.returncode, r.stderr))
check("own issue comment: prints its URL",
      r.stdout.strip() == "https://github.com/acme/app/issues/7#issuecomment-101", r.stdout)
r = edit(201, new)
check("own PR comment: replaced", r.returncode == 0 and body(201) == new.read_text(), (r.returncode, r.stderr))
r = edit(104, new)
check("own comment with the earlier visible note: replaced by a marked body, the note gone",
      r.returncode == 0 and body(104) == new.read_text() and "responding on behalf" not in body(104),
      (r.returncode, r.stderr))
r = edit(302, new)
check("own thread reply: replaced", r.returncode == 0 and body(302) == new.read_text()
      and r.stdout.strip() == "https://github.com/acme/app/pull/12#discussion_r302", (r.returncode, r.stdout, r.stderr))

# An inherited GH_REPO names another repo; the edit goes to origin's.
r = edit(201, new, extra={"GH_REPO": "kaminski-dev/dk-agent-kit"})
patch = [call for call in (root / ".tracker" / "calls.log").read_text().splitlines() if "PATCH" in call][-1]
check("an inherited GH_REPO: the edit goes to origin's acme/app",
      r.returncode == 0 and " repos/acme/app/" in patch, (r.returncode, r.stderr, patch))

r = edit(102, new)
check("another author's comment: refused and left as it was",
      r.returncode == 1 and body(102) == NOTE + "Quoting the bot's format." and "customer" in r.stderr
      and "kaminski-dev" in r.stderr, (r.returncode, r.stderr))
r = edit(301, new)
check("a bot's thread comment: refused", r.returncode == 1 and body(301) == "Handle None.", (r.returncode, r.stderr))
r = edit(103, new)
check("the maintainer's comment without the note: refused and left as it was",
      r.returncode == 1 and body(103) == "The maintainer's own words." and "agent marker" in r.stderr,
      (r.returncode, r.stderr))

bare = root / "bare.md"
bare.write_text("Fixed in #12, out on Tuesday.")
before = body(101)
r = edit(101, bare)
check("a new body without the marker: refused, the comment left as it was",
      r.returncode == 1 and body(101) == before and "agent marker" in r.stderr and str(bare) in r.stderr,
      (r.returncode, r.stderr))
old_note = root / "old-note.md"
old_note.write_text(LEGACY + "Fixed in #12, out on Tuesday.")
r = edit(101, old_note)
check("a new body opening with the earlier visible note: refused, the comment left as it was",
      r.returncode == 1 and body(101) == before and "agent marker" in r.stderr, (r.returncode, r.stderr))

r = edit(999, new)
check("an unknown id: fails and says no comment has it",
      r.returncode == 1 and "no issue or PR comment 999" in r.stderr, (r.returncode, r.stderr))
r = edit("abc", new)
check("an id that is not a number: usage", r.returncode == 2 and "dk-comment-edit <comment id> <file>" in r.stderr,
      (r.returncode, r.stderr))
r = edit(101, root / "missing.md")
check("a missing file: fails and names it", r.returncode == 1 and "missing.md" in r.stderr, (r.returncode, r.stderr))

calls = (root / ".tracker" / "calls.log").read_text()
check("a refusal sends no PATCH", calls.count("PATCH") == 5, calls)

watcher = re.search(r'^MARKER = re\.compile\(r"([^"\n]+)"\)$', WATCHER.read_text(), re.M)
own = re.search(r'^NEW_BODY = re\.compile\(r"([^"\n]+)"\)$', CMD.read_text(), re.M)
check("the pattern of a new body is pr-wait's MARKER, which tests/skills/test_issue-flow.py ties to the skill's marker",
      bool(watcher and own and watcher.group(1) == own.group(1)), (own and own.group(1), watcher and watcher.group(1)))
shutil.rmtree(root, ignore_errors=True)
finish()
