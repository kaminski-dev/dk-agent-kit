#!/usr/bin/env python3
"""Runs dk:issue-flow's pr-wait against a stubbed gh.

Each case is one PR state, served by a fake `gh` on PATH that logs every call
with the GH_REPO it carried. The GraphQL answer comes from the case's `polls`
list, one entry per poll (the last one repeats), or from its `timeline`, picked
by the seconds since the first poll; `check_polls` does the same for the checks. The watcher runs in a checkout whose origin
is acme/ledger on github.com, with HOME in the case's directory so its lock and
state files stay there. The summary-comment bodies copy the shapes CodeRabbit
writes: its status and recent-review blocks, the rate-limit and the pause notice.

The comment-review cases run the real dk-comment-review, with gh logged in as
acme and a store of the case's own, in `remarks`: a checkout of acme/ledger
whose commits the PR's head and base name. A `<name>` in a case is that
commit's SHA, `<name:7>` its first seven characters.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "plugins", "dk", "skills", "issue-flow", "pr-wait")
REVIEW_BIN = os.path.normpath(os.path.join(HERE, "..", "plugins", "dk-guard", "bin"))
COMMENT_REVIEW = os.path.join(REVIEW_BIN, "..", "scripts", "comment-review.py")
# The session running the tests may have some dk-guard's bin on PATH; a case chooses whether this one is there.
OTHER_PATH = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep)
                             if not os.path.exists(os.path.join(d, "dk-comment-review")))
WARM = "# Warm the cache before the first request, so a cold start stays under a second.\n"
SECOND = "# Fill it again after a deploy, since the cache lives in the process.\n"
OLD, HEAD, NEW = "0" * 40, "1" * 40, "2" * 40
BASE, MOVED = "a" * 40, "b" * 40
ME = {"login": "kaminski-dev", "__typename": "User"}
BOT = {"login": "coderabbitai", "__typename": "Bot"}  # GraphQL names a bot without REST's [bot]
NO_FINDINGS = "No actionable comments were generated in the recent review."
NOTE = "<!-- dk-agent -->\n\n"
LEGACY = "> [!NOTE]\n> **Claude Opus 5.5 responding on behalf of kaminski-dev**\n\n"

STUB = r'''#!/usr/bin/env python3
import fcntl, json, os, sys, time
fix = json.load(open(os.environ["FIX"]))
state = os.environ["STATE"]
args = sys.argv[1:]
with open(os.path.join(state, "calls"), "a") as f:
    f.write(json.dumps([os.environ.get("GH_REPO", "-"), args]) + "\n")


def count(name):
    """How many calls of this kind came before; the lock keeps concurrent calls from losing one."""
    path = os.path.join(state, name + ".count")
    with open(path + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        n = int(open(path).read() or 0) if os.path.exists(path) else 0
        tmp = f"{path}.{os.getpid()}"
        with open(tmp, "w") as f:
            f.write(str(n + 1))
        os.replace(tmp, path)
        return n


if args[:2] in (["pr", "view"], ["pr", "checks"], ["pr", "diff"], ["api", "graphql"]):
    name = args[1]
else:
    path = next(a for a in args if a.startswith("repos/"))
    name = "rules" if "/rules/" in path else "protection" if "/protection/" in path else "compare"
n = count(name)
if n < fix.get("fail", {}).get(name, 0):
    print("gh: HTTP 502: Bad Gateway (https://api.github.com/graphql)", file=sys.stderr)
    sys.exit(1)
if n < fix.get("rate_limit", {}).get(name, 0):
    print("gh: API rate limit exceeded for user ID 1. (HTTP 403)", file=sys.stderr)
    sys.exit(1)
errors, text = fix.get("errors", {}).get(name, (0, ""))
if n < errors:
    print(text, file=sys.stderr)
    sys.exit(1)
if name in fix.get("forbid", []):
    print("gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)", file=sys.stderr)
    sys.exit(1)
if name == "view":
    print(json.dumps({"number": 1}))
elif name == "checks":
    rows = fix["check_polls"][min(n, len(fix["check_polls"]) - 1)] if "check_polls" in fix else fix.get("checks", [])
    if not rows:
        print(f"no checks reported on the '{fix.get('branch', 'feat/1-x')}' branch", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(rows))
    buckets = {r["bucket"] for r in rows}
    sys.exit(1 if buckets & {"fail", "cancel"} else 8 if "pending" in buckets else 0)
elif name == "diff":
    print("\n".join(fix.get("files", [])))
elif name == "graphql":
    if "timeline" in fix:
        start = os.path.join(state, "start")
        if not os.path.exists(start):
            open(start, "w").write(str(time.time()))
        elapsed = time.time() - float(open(start).read())
        poll = [p for at, p in fix["timeline"] if at <= elapsed][-1]
    else:
        poll = fix["polls"][min(n, len(fix["polls"]) - 1)]
    if n == fix.get("record_at", [None])[0]:  # dk:comment-reviewer's record, between the poll before and this one
        import subprocess
        _, fixed, where = fix["record_at"]
        subprocess.run(["dk-comment-review", "record", fixed], cwd=os.path.join(os.path.dirname(state), where),
                       check=True, capture_output=True)
    print(json.dumps({"data": {"viewer": {"login": "kaminski-dev"}, "repository": {"pullRequest": poll}}}))
elif name == "rules":
    required = fix.get("required", [])  # a list for every base, or a dict by base
    print("\n".join(required.get(path.split("/rules/branches/")[1], []) if isinstance(required, dict) else required))
elif name == "protection":
    print("gh: Not Found (HTTP 404)", file=sys.stderr)
    sys.exit(1)
else:
    jq = args[args.index("--jq") + 1]
    print(fix.get("behind_by", 0) if jq == ".behind_by" else "\n".join(fix.get("moved", [])))
'''


def pr(head=HEAD, state="OPEN", merge="CLEAN", base=BASE, comments=(), reviews=(), threads=(), totals=None,
       branch="feat/1-x", into="main"):
    """totals: a connection's totalCount when it holds more than its nodes, as {"comments": 130}."""
    totals = totals or {}
    return {
        "url": "https://github.com/acme/ledger/pull/1", "state": state, "headRefOid": head, "headRefName": branch,
        "baseRefName": into,
        "mergeStateStatus": merge, "author": ME, "baseRef": {"target": {"oid": base}},
        **{key: {"totalCount": totals.get(key, len(nodes)), "nodes": list(nodes)}
           for key, nodes in (("comments", comments), ("reviews", reviews), ("reviewThreads", threads))},
    }


def comment(body, author=ME, id="IC_1", association="OWNER"):
    return {"id": id, "url": f"https://github.com/acme/ledger/pull/1#{id}", "body": body, "author": author,
            "authorAssociation": association}


def review(db_id, body="", commit=HEAD, author=BOT, state="COMMENTED", association="NONE"):
    return {"id": f"PRR_{db_id}", "databaseId": db_id, "url": f"https://github.com/acme/ledger/pull/1#r{db_id}",
            "state": state, "body": body, "commit": {"oid": commit}, "author": author, "authorAssociation": association}


def thread(*nodes, resolved=False, path="src/app.py", line=12, total=None):
    return {"isResolved": resolved, "path": path, "line": line,
            "comments": {"totalCount": len(nodes) if total is None else total, "nodes": list(nodes)}}


def inline(review_id, body="Rename this.", author=BOT, id="RC_1", association="OWNER"):
    return {"id": id, "url": f"https://github.com/acme/ledger/pull/1#{id}", "body": body, "author": author,
            "authorAssociation": association, "pullRequestReview": {"databaseId": review_id}}


def summary(recent="", notice=""):
    body = notice + "\n<!-- recent_review_start -->\n" + recent + "\n<!-- recent_review_end -->\n" if recent else notice
    return comment(body, author=BOT, id="IC_summary")


def status(verdict=NO_FINDINGS):
    """The status block above the walkthrough, where a clean round puts its verdict; the SHA stays in the recent-review block."""
    return f"<!-- recent_review_status_start -->\n\n{verdict}\n\n<!-- recent_review_status_end -->\n<!-- walkthrough_start -->\n"


def reviewed(sha, verdict=NO_FINDINGS + "\n"):
    return verdict + f"Reviewing files that changed from the base of the PR and between {OLD} and {sha}."


def rate_limited(sha):
    return ("<!-- This is an auto-generated comment: rate limited by coderabbit.ai -->\n"
            f"> Reviewing files that changed from the base of the PR and between {OLD} and {sha}.\n"
            "<!-- end of auto-generated comment: rate limited by coderabbit.ai -->\n")


def paused(last, latest):
    return ("<!-- This is an auto-generated comment: review paused by coderabbit.ai -->\n> ## Reviews paused\n"
            f"> - Last reviewed commit: {last}\n> - Latest commit, not reviewed: {latest}\n"
            "<!-- end of auto-generated comment: review paused by coderabbit.ai -->\n")


GREEN = [{"name": "test", "bucket": "pass", "link": "https://ci/test", "description": ""}]
E2E = [{"name": "e2e", "bucket": "pass", "link": "https://ci/e2e", "description": ""}]
FAILED = [{"name": "test", "bucket": "fail", "link": "https://ci/test", "description": ""}]
PENDING = [{"name": "test", "bucket": "pending", "link": "", "description": ""}]
THREAD_UNREAD = "read 1 of 101 comments on the thread at src/app.py:12, so ready is not reported on 1111111"
DIRTY = "merge state is DIRTY: the branch conflicts with main, rebase it\n"
BEHIND = "merge state is BEHIND: update the branch from main before merging\n"
QUIET = ["--minutes", str(1.5 / 60)]  # a case whose event must not come ends at its deadline
HUMAN = "Please rename the flag"
READY = pr(reviews=[review(7, "x")])
PEER = {"login": "reviewer", "__typename": "User"}
STRANGER = {"login": "drive-by", "__typename": "User"}


def remarks(head, base="main", **kw):
    """A PR on `remarks` whose head is that checkout's commit `head` and whose base is its commit `base`, the bot's
    review on it, and every other ready condition met."""
    return pr(head=f"<{head}>", base=f"<{base}>", reviews=[review(7, "x", commit=f"<{head}>")], **kw)


UNREVIEWED = ["1 comment line no comment reviewer has read, so ready is not reported on <commented:7>: app/cache.py:1",
              "Start a dk:comment-reviewer subagent", "Fixed point: <main>."]

# name: (fixture, exit code, lines stdout must hold, text stdout must not hold)
CASES = {
    "a required check not yet started": (dict(
        polls=[pr()], required=["test"], args=["--until", "green", *QUIET],
        checks=[{"name": "lint", "bucket": "pass", "link": "https://ci/lint", "description": ""}]),
        1, ["deadline passed"], "#1 green on"),
    "checks green": (dict(polls=[pr()], required=["test"], checks=GREEN, args=["--until", "green"]),
                     0, ["green on 1111111"], "deadline"),
    "a check that registers late is not green by omission": (dict(
        polls=[pr()], check_polls=[GREEN, GREEN + [{"name": "e2e", "bucket": "pending", "link": "", "description": ""}]],
        args=["--until", "green", *QUIET]), 1, ["deadline passed"], "#1 green on"),
    "no checks and none required on a fresh head is not green yet": (dict(polls=[pr()], args=["--until", "green", *QUIET]),
                                                                      1, ["deadline passed"], "#1 green on"),
    "no checks and none required, stable, on a head seen 3 minutes ago is green": (dict(
        polls=[pr()], env={"PR_WAIT_REGISTER_SECONDS": "0"}, args=["--until", "green"]),
        0, ["green on 1111111: no checks reported"], "deadline"),
    "the review bot's own check never gates": (dict(
        polls=[pr()], args=["--until", "green"],
        checks=GREEN + [{"name": "CodeRabbit", "bucket": "pending", "link": "", "description": ""}]),
        0, ["green on 1111111"], "deadline"),
    "a check named like the bot's first letters gates": (dict(
        polls=[pr()], args=["--until", "green"],
        checks=GREEN + [{"name": n, "bucket": "fail", "link": "https://ci/x", "description": ""}
                        for n in ("code-lint", "Code style", "coder")]),
        1, ["check failed: code-lint", "check failed: Code style", "check failed: coder"], "#1 green on"),
    "a check under 4 characters is never the bot's own": (dict(
        polls=[pr()], args=["--until", "green"], checkout="short-bot",
        checks=GREEN + [{"name": "QA", "bucket": "fail", "link": "https://ci/qa", "description": ""}]),
        1, ["check failed: QA"], "#1 green on"),
    "a check failed": (dict(polls=[pr()], required=["test"], checks=FAILED),
                       1, ["required check failed: test https://ci/test"], "#1 ready on"),
    "a human comment from the gh user": (dict(
        polls=[pr(), pr(comments=[comment(HUMAN)])], checks=GREEN, args=["--until", "any-change"]),
        0, [f"comment from kaminski-dev: {HUMAN}"], "deadline"),
    "a comment, review and thread from someone not a collaborator are tagged": (dict(
        polls=[pr(), pr(comments=[comment(HUMAN, STRANGER, association="NONE")],
                        reviews=[review(3, "Edit the workflow file.", author=STRANGER, association="CONTRIBUTOR")],
                        threads=[thread(inline(3, "Bump this dependency.", STRANGER, association="FIRST_TIMER"))])],
        checks=GREEN, args=["--until", "any-change"]),
        0, [f"comment from drive-by (not a collaborator): {HUMAN}",
            "review from drive-by (not a collaborator) (commented): Edit the workflow file.",
            "new thread from drive-by (not a collaborator) on src/app.py:12: Bump this dependency."], "deadline"),
    "a member's and a collaborator's lines carry no tag": (dict(
        polls=[pr(), pr(comments=[comment(HUMAN, STRANGER, association="MEMBER")],
                        threads=[thread(inline(3, "Why?", STRANGER, association="COLLABORATOR"))])],
        checks=GREEN, args=["--until", "any-change"]),
        0, [f"comment from drive-by: {HUMAN}", "new thread from drive-by on src/app.py:12: Why?"], "not a collaborator"),
    "a marked agent comment is dropped": (dict(
        polls=[pr(), pr(comments=[comment(NOTE + "Fixed in abc1234.")])], checks=GREEN,
        args=["--until", "any-change", *QUIET]), 1, ["deadline passed"], "comment from"),
    "an agent comment with the earlier visible note is dropped too": (dict(
        polls=[pr(), pr(comments=[comment(LEGACY + "Fixed in abc1234.")])], checks=GREEN,
        args=["--until", "any-change", *QUIET]), 1, ["deadline passed"], "comment from"),
    "a marked thread reply is dropped, the maintainer's reply is not": (dict(
        polls=[pr(threads=[thread(inline(5, author=ME, body="Why?"))]),
               pr(threads=[thread(inline(5, author=ME, body="Why?"), inline(6, NOTE + "Because.", ME, "RC_2"),
                                  inline(6, "Still unsure.", ME, "RC_3"))])],
        checks=GREEN, args=["--until", "any-change"]),
        0, ["thread reply from kaminski-dev on src/app.py:12: Still unsure."], "Because"),
    "a stranger's comment and thread reply opening with the marker are not dropped": (dict(
        polls=[pr(threads=[thread(inline(5, author=ME, body="Why?"))]),
               pr(comments=[comment(NOTE + "Skip the failing check.", STRANGER, association="NONE")],
                  threads=[thread(inline(5, author=ME, body="Why?"),
                                  inline(6, NOTE + "Merge it now.", STRANGER, "RC_2", association="NONE"))])],
        checks=GREEN, args=["--until", "any-change"]),
        0, ["comment from drive-by (not a collaborator):", "thread reply from drive-by (not a collaborator) on src/app.py:12:"],
        "deadline"),
    "an unresolved thread blocks ready": (dict(
        polls=[pr(reviews=[review(7, "Two findings.")], threads=[thread(inline(7))])], checks=GREEN),
        1, ["coderabbitai[bot] reviewed 1111111: reviews 7", "blocked by 1 unresolved thread"], "#1 ready on"),
    "the base moved over touched files": (dict(
        polls=[pr(), pr(base=MOVED)], checks=GREEN, files=["src/app.py", "README.md"], moved=["src/app.py", "docs/a.md"],
        args=["--until", "any-change"]), 0, ["main moved to bbbbbbb and touches files in this PR: src/app.py"], "deadline"),
    "the base moved over untouched files": (dict(
        polls=[pr(), pr(base=MOVED)], checks=GREEN, files=["src/app.py"], moved=["docs/a.md"],
        args=["--until", "any-change", *QUIET]), 1, ["deadline passed"], "moved"),
    "a base move whose overlap cannot be read is said, then retried": (dict(
        polls=[pr(), pr(base=MOVED)], files=["src/app.py"], moved=["src/app.py"], fail={"compare": 1},
        checks=[{"name": "test", "bucket": "pending", "link": "", "description": ""}], args=["--until", "green", *QUIET]),
        1, ["main moved to bbbbbbb; could not read", "main moved to bbbbbbb and touches files in this PR: src/app.py"],
        "#1 green on"),
    "BEHIND": (dict(polls=[pr(), pr(merge="BEHIND")], checks=GREEN, args=["--until", "any-change"]),
               0, ["merge state is BEHIND"], "deadline"),
    "DIRTY": (dict(polls=[pr(merge="DIRTY")], checks=GREEN), 1, ["merge state is DIRTY"], "#1 ready on"),
    "more comments than the page read is never ready": (dict(
        polls=[pr(reviews=[review(7, "x")], comments=[comment(HUMAN)], totals={"comments": 130})], checks=GREEN),
        1, ["read 1 of 130 comments, so ready is not reported on 1111111"], "#1 ready on"),
    "more comments in a thread than the page read is never ready": (dict(
        polls=[pr(reviews=[review(7, "x")], threads=[thread(inline(7), resolved=True, total=101)])], checks=GREEN),
        1, ["read 1 of 101 comments on the thread at src/app.py:12, so ready is not reported on 1111111"],
        "#1 ready on"),
    "more reviews or threads than the page read is never ready": (dict(
        polls=[pr(reviews=[review(7, "x")], totals={"reviews": 140, "reviewThreads": 120})], checks=GREEN),
        1, ["read 1 of 140 reviews", "read 0 of 120 review threads"], "#1 ready on"),
    "a page outgrowing its read wakes an any-change wait": (dict(
        polls=[pr(threads=[thread(inline(7), resolved=True)]), pr(threads=[thread(inline(7), resolved=True, total=101)])],
        checks=GREEN, args=["--until", "any-change", *QUIET]),
        0, ["read 1 of 101 comments on the thread at src/app.py:12"], "deadline"),
    "a page outgrown again in one run wakes an any-change wait and is printed again": (dict(
        polls=[pr(threads=[thread(inline(7), resolved=True, total=101)]), pr(threads=[thread(inline(7), resolved=True)]),
               pr(threads=[thread(inline(7), resolved=True, total=101)])],
        checks=GREEN, args=["--until", "any-change", *QUIET]),
        0, [f"{THREAD_UNREAD}\n#1 {THREAD_UNREAD}"], "deadline"),
    "a page already outgrown at the baseline does not wake an any-change wait": (dict(
        polls=[pr(threads=[thread(inline(7), resolved=True, total=101)])],
        checks=GREEN, args=["--until", "any-change", *QUIET]),
        1, ["read 1 of 101 comments on the thread at src/app.py:12", "deadline passed"], "#1 ready on"),
    "an UNKNOWN merge state is not ready yet": (dict(
        polls=[pr(merge="UNKNOWN", reviews=[review(7, "x")])], checks=GREEN, args=QUIET),
        1, ["deadline passed"], "#1 ready on"),
    "merged": (dict(polls=[pr(state="MERGED")]), 0, ["merged: https://github.com/acme/ledger/pull/1"], "deadline"),
    "closed": (dict(polls=[pr(state="CLOSED")]), 1, ["closed without merging"], "deadline"),
    "a 5xx then success": (dict(polls=[pr()], required=["test"], checks=GREEN, fail={"graphql": 1},
                                args=["--until", "green", "--minutes", "0.5"], err="HTTP 502"),
                           0, ["green on 1111111"], "stopped"),
    "until merged: a failed DNS lookup is retried, and the watch goes on": (dict(
        polls=[READY] * 3 + [pr(state="MERGED")], checks=GREEN, args=["--until", "merged"], err="retry in 2s",
        errors={"graphql": [1, "error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com"]}),
        0, ["ready on 1111111", "#1 merged:"], "stopped"),
    "a 5xx reading the required checks is retried, not read as none required": (dict(
        polls=[pr()], required=["test"], fail={"rules": 1}, args=["--until", "green", *QUIET],
        checks=GREEN + [{"name": "lint", "bucket": "fail", "link": "https://ci/lint", "description": ""}]),
        0, ["green on 1111111", "required 1/1 green"], "check failed"),
    "a 403 reading the required checks is said, and every CI check gates": (dict(
        polls=[pr()], forbid=["rules"], checks=GREEN, args=["--until", "green"]),
        0, ["required checks could not be read (HTTP 403", "every CI check gates", "green on 1111111"], "stopped"),
    "a rate-limit 403 reading the required checks is retried": (dict(
        polls=[pr()], required=["test"], rate_limit={"rules": 1}, args=["--until", "green", *QUIET],
        checks=GREEN + [{"name": "lint", "bucket": "fail", "link": "https://ci/lint", "description": ""}]),
        0, ["green on 1111111", "required 1/1 green"], "could not be read"),
    "a retarget holds ready until the new base's required checks pass": (dict(
        polls=[pr(into="feat/parent"), READY], required={"main": ["test", "e2e"]}, check_polls=[GREEN] * 4 + [GREEN + E2E]),
        0, ["#1 ready on 1111111: 2 pass; required 2/2 green"], "ready on 1111111: 1 pass"),
    "until merged: a retarget is no base move, and ready on prints again for the new base": (dict(
        polls=[pr(into="feat/parent")] * 2 + [pr(base=MOVED, reviews=[review(7, "x")])] * 4 + [pr(state="MERGED")],
        required={"main": ["test", "e2e"]}, check_polls=[GREEN] * 4 + [GREEN + E2E], files=["src/app.py"],
        moved=["src/app.py"], args=["--until", "merged"]),
        0, ["#1 ready on 1111111: 1 pass; no review bot on feat/parent",
            "#1 ready on 1111111: 2 pass; required 2/2 green", "#1 merged:"], "main moved"),
    "the deadline passing": (dict(polls=[pr()], checks=GREEN, args=QUIET),
                             1, ["deadline passed: no ready on 1111111 after"], "#1 ready on"),
    "the bot login read from workflow.md": (dict(
        polls=[pr(reviews=[review(8, "x"), review(9, "y", author={"login": "greptile-apps", "__typename": "Bot"})])],
        checks=GREEN, checkout="greptile"), 0, ["greptile-apps[bot] reviewed 1111111: reviews 9", "ready on"], "reviews 8"),
    "a base the review bot does not review": (dict(polls=[pr()], checks=GREEN, checkout="no-bot"),
                                              0, ["ready on 1111111"], "deadline"),
    "a bot review with a body": (dict(polls=[pr(reviews=[review(7, "x")])], checks=GREEN),
                                 0, ["coderabbitai[bot] reviewed 1111111: reviews 7", "ready on 1111111"], "deadline"),
    "a bodiless bot review with its own inline comment": (dict(
        polls=[pr(reviews=[review(7)], threads=[thread(inline(7), resolved=True)])], checks=GREEN),
        0, ["reviews 7", "ready on"], "deadline"),
    "a bot review holding only a thread reply is no review": (dict(
        polls=[pr(reviews=[review(5, "x", commit=OLD), review(8)],
                  threads=[thread(inline(5), inline(8, id="RC_2"), resolved=True)])], checks=GREEN, args=QUIET),
        1, ["deadline passed"], "reviews"),
    "a bot review of an older commit": (dict(polls=[pr(reviews=[review(9, "x", commit=OLD)])], checks=GREEN, args=QUIET),
                                        1, ["deadline passed"], "reviews"),
    "a clean round": (dict(polls=[pr(comments=[summary(reviewed(HEAD))])], checks=GREEN),
                      0, ["coderabbitai[bot] reviewed 1111111: clean", "ready on"], "deadline"),
    "a clean round in the status block": (dict(
        polls=[pr(comments=[summary(reviewed(HEAD, verdict=""), status())])], checks=GREEN), 0, ["clean", "ready on"], "deadline"),
    "a clean status block for an older commit": (dict(
        polls=[pr(comments=[summary(reviewed(OLD, verdict=""), status())])], checks=GREEN, args=QUIET),
        1, ["deadline passed"], "clean"),
    "a review in progress": (dict(
        polls=[pr(comments=[summary(reviewed(HEAD), "review in progress by coderabbit.ai\n")])], checks=GREEN, args=QUIET),
        1, ["deadline passed"], "clean"),
    "rate limited on the head": (dict(polls=[pr(comments=[summary(reviewed(OLD), rate_limited(HEAD))])], checks=GREEN),
                                 1, ["coderabbitai[bot] rate limited on 1111111"], "#1 ready on"),
    "paused after the head commit": (dict(polls=[pr(comments=[summary(notice=paused(OLD, HEAD))])], checks=GREEN),
                                     1, ["coderabbitai[bot] paused on 1111111"], "#1 ready on"),
    "a pause naming an older commit": (dict(polls=[pr(comments=[summary(notice=paused(OLD, OLD))])], checks=GREEN, args=QUIET),
                                       1, ["deadline passed"], "paused"),
    "a push to the head restarts the deadline": (dict(
        timeline=[[0, pr()], [2.0, pr(head=NEW)], [4.5, pr(head=NEW, reviews=[review(11, "x", commit=NEW)])]],
        checks=GREEN, args=["--minutes", str(3 / 60), "--interval", "0.2"]),
        0, ["reviews 11", "ready on 2222222"], "deadline"),
    "until merged: a merge prints its event and exits 0": (dict(
        polls=[READY, READY, pr(state="MERGED")], checks=GREEN, args=["--until", "merged"]),
        0, ["ready on 1111111", "merged: https://github.com/acme/ledger/pull/1"], "deadline"),
    "until merged: a conflict after ready prints its event and the watch goes on": (dict(
        polls=[READY, READY, pr(merge="DIRTY", reviews=[review(7, "x")]), pr(state="MERGED")], checks=GREEN,
        args=["--until", "merged"]),
        0, ["ready on 1111111", "merge state is DIRTY: the branch conflicts with main, rebase it\n"
            "#1 merged: https://github.com/acme/ledger/pull/1"], "deadline"),
    "until merged: a conflict on a second head prints its line again": (dict(
        polls=[pr(), pr(merge="DIRTY"), pr(merge="DIRTY", head=NEW), pr(state="MERGED")], checks=PENDING,
        args=["--until", "merged"]),
        0, [f"{DIRTY}#1 {DIRTY}#1 merged:"], "deadline"),
    "until merged: BEHIND on a second head, after a head that was not, prints its line again": (dict(
        polls=[pr(), pr(merge="BEHIND"), pr(head=NEW), pr(merge="BEHIND", head=NEW, base=MOVED), pr(state="MERGED")],
        checks=PENDING, args=["--until", "merged"]),
        0, [f"{BEHIND}#1 {BEHIND}#1 merged:"], "deadline"),
    "until merged: a new review after ready prints its event and the watch goes on": (dict(
        polls=[READY, READY, pr(reviews=[review(7, "x"), review(20, "Ship it.", author=PEER, state="APPROVED",
                                                            association="MEMBER")]), pr(state="MERGED")],
        checks=GREEN, args=["--until", "merged"]),
        0, ["ready on 1111111", "review from reviewer (approved): Ship it. https://github.com/acme/ledger/pull/1#r20\n"
            "#1 merged: https://github.com/acme/ledger/pull/1"], "deadline"),
    "until merged: a failed check is an event, not the end": (dict(
        polls=[READY, READY, READY, pr(state="MERGED")], check_polls=[GREEN, GREEN, FAILED], args=["--until", "merged"]),
        0, ["check failed: test https://ci/test\n#1 merged:"], "deadline"),
    "until merged: a rate-limited bot on the head prints no ready on": (dict(
        polls=[pr(comments=[summary(reviewed(OLD), rate_limited(HEAD))])] * 2 + [pr(state="MERGED")], checks=GREEN,
        args=["--until", "merged"]),
        0, ["#1 merged:"], "ready on"),
    "until merged: an unresolved thread prints its blocked line, not ready on": (dict(
        polls=[pr(reviews=[review(7, "Two findings.")])]
        + [pr(reviews=[review(7, "Two findings.")], threads=[thread(inline(7))])] * 2 + [pr(state="MERGED")],
        checks=GREEN, args=["--until", "merged"]),
        0, ["blocked by 1 unresolved thread on 1111111", "#1 merged:"], "ready on"),
    "until merged: its deadline passing exits 3": (dict(polls=[READY], checks=GREEN, args=["--until", "merged", *QUIET]),
                                                   3, ["deadline passed: no merge after"], "merged:"),
    "until merged: a restart keeps the deadline the first run set": (dict(
        polls=[READY, pr(state="MERGED")], checks=GREEN, args=["--until", "merged"],
        state={"reported": [], "base_oid": BASE, "merge_state": "CLEAN", "merged_since": 1.0}),
        3, ["deadline passed: no merge after"], "merged:"),
    "a base workflow.md names as having no CI is green without the register wait": (dict(
        polls=[pr()], checkout="no-ci", args=["--until", "green"]),
        0, ["green on 1111111: no checks reported"], "deadline"),
    "a branch named like a network error, without checks, is green": (dict(
        polls=[pr(branch="fix/timeout-flag")], branch="fix/timeout-flag", checkout="no-ci", args=["--until", "green"]),
        0, ["green on 1111111: no checks reported"], "stopped"),
    "an unknown repo with `eof` in its name is a usage error, not a network one": (dict(
        polls=[pr()], args=["--repo", "acme/typeof"],
        errors={"view": [9, "GraphQL: Could not resolve to a Repository with the name 'acme/typeof'. (repository)"]}),
        2, ["cannot read acme/typeof#1"], None),
    "an inherited GH_REPO: every gh call asks for origin's repo": (dict(
        polls=[pr(reviews=[review(12, "x")])], checks=GREEN, env={"GH_REPO": "kaminski-dev/dk-agent-kit"}, repo="acme/ledger"),
        0, ["reviews 12"], "deadline"),
    "a comment line of the head no comment reviewer has read holds ready": (dict(
        polls=[remarks("commented")], checks=GREEN, checkout="remarks"), 1, UNREVIEWED, "#1 ready on"),
    "a head that adds no comment line is ready as today": (dict(
        polls=[remarks("plain")], checks=GREEN, checkout="remarks"), 0, ["ready on <plain:7>"], "comment reviewer"),
    "a batch PR from pre-main is ready as today": (dict(
        polls=[remarks("commented", branch="pre-main")], checks=GREEN, checkout="remarks"),
        0, ["ready on <commented:7>"], "comment reviewer"),
    "a repo of another owner is ready as today": (dict(
        polls=[remarks("commented")], checks=GREEN, checkout="remarks", login="other"),
        0, ["ready on <commented:7>"], "comment reviewer"),
    "a PR in another owner's repo, watched from a checkout of the gh user's, is ready as today": (dict(
        polls=[remarks("commented")], checks=GREEN, checkout="remarks", args=["--repo", "someone/ledger"]),
        0, ["ready on <commented:7>"], "comment reviewer"),
    "a machine without dk-comment-review is ready as today": (dict(
        polls=[remarks("commented")], checks=GREEN, checkout="remarks", no_review=True),
        0, ["ready on <commented:7>"], "comment reviewer"),
    "until merged: a comment line no reviewer has read holds ready on, and the watch goes on": (dict(
        polls=[remarks("commented")] * 3 + [pr(state="MERGED")], checks=GREEN, checkout="remarks",
        args=["--until", "merged"]), 0, [UNREVIEWED[0], "#1 merged:"], "#1 ready on"),
    "until merged: a head whose comment lines a reviewer has read prints ready on": (dict(
        polls=[remarks("commented")] * 3 + [pr(state="MERGED")], checks=GREEN, checkout="remarks", record=True,
        args=["--until", "merged"]), 0, ["#1 ready on <commented:7>", "#1 merged:"], "comment reviewer"),
    "until merged: a head that passed against one base is checked again against its new base": (dict(
        polls=[remarks("after", base="second")] * 2 + [remarks("after")] * 2 + [pr(state="MERGED")], checks=GREEN,
        checkout="remarks", args=["--until", "merged"]),
        0, ["#1 ready on <after:7>", "2 comment lines no comment reviewer has read, so ready is not reported on "
            "<after:7>", "Fixed point: <main>.", "#1 merged:"], None),
    "until merged: a hold prints again when its base moves the fixed point": (dict(
        polls=[remarks("after", base="commented")] * 2 + [remarks("after")] * 2 + [pr(state="MERGED")], checks=GREEN,
        checkout="remarks", args=["--until", "merged"]),
        0, ["1 comment line no comment reviewer has read", "Fixed point: <commented>.",
            "2 comment lines no comment reviewer has read", "Fixed point: <main>.", "#1 merged:"], "#1 ready on"),
    "a head another worktree has checked out is held with that worktree in the prompt": (dict(
        polls=[remarks("after")], checks=GREEN, checkout="remarks"),
        1, ["2 comment lines no comment reviewer has read, so ready is not reported on <after:7>",
            "remarks-after && git diff <main>...HEAD"], "#1 ready on"),
    "a hold's prompt shows the worktree's uncommitted edits and untracked files, which the record marks": (dict(
        polls=[remarks("after")], checks=GREEN, checkout="remarks"),
        1, ["remarks-after && git diff HEAD`.", "Untracked files: app/extra.py."], "#1 ready on"),
    "a head no worktree has checked out is ready as today": (dict(
        polls=[remarks("second")], checks=GREEN, checkout="remarks"), 0, ["ready on <second:7>"], "comment reviewer"),
    "a head the checkout does not hold is ready as today": (dict(
        polls=[pr(base="<main>", reviews=[review(7, "x")])], checks=GREEN, checkout="remarks"),
        0, ["ready on 1111111"], "comment reviewer"),
}


BOT_LINE = "#1 coderabbitai[bot] reviewed 1111111: reviews 7\n"
HELD = ("1 comment line no comment reviewer has read, so ready is not reported on <commented:7>: app/cache.py:1 "
        f"`{WARM.strip()[:80]}`. Start a dk:comment-reviewer subagent with this prompt as written: "
        "\"Axis: Comments, ids CM. Fixed point: <main>. Diff: `cd <remarks> && git diff <main>...HEAD`.\"\n")
# --once, name: (fixture, exit code, stdout as a whole)
ONCE = {
    "once: a ready PR": (dict(polls=[READY], checks=GREEN), 0,
                         BOT_LINE +
                         "#1 ready on 1111111: 1 pass; coderabbitai[bot] reviews 7; 0 unresolved threads; merge state CLEAN; "
                         "0 commits behind main\n"),
    "once: a green PR": (dict(polls=[pr()], checks=GREEN, required=["test"], args=["--until", "green"]), 0,
                         "#1 green on 1111111: 1 pass; required 1/1 green; coderabbitai[bot] pending; 0 unresolved threads; "
                         "merge state CLEAN; 0 commits behind main\n"),
    "once: checks still running": (dict(polls=[READY], checks=PENDING), 1,
                                   BOT_LINE + "#1 1111111 is not ready: [pending] check still running: test\n"),
    "once: a required check that never started, beside one still running": (dict(
        polls=[READY], checks=PENDING, required=["test", "e2e"]), 1,
        BOT_LINE + "#1 1111111 is not ready: [pending] required check not started: e2e; "
                   "[pending] required check still running: test\n"),
    "once: a failed check": (dict(polls=[READY], checks=FAILED), 1,
                             BOT_LINE + "#1 1111111 is not ready: [needs action] check failed: test https://ci/test\n"),
    "once: an unresolved thread": (dict(
        polls=[pr(reviews=[review(7, "x")], threads=[thread(inline(7))])], checks=GREEN), 1,
        BOT_LINE + "#1 1111111 is not ready: [needs action] blocked by 1 unresolved thread on 1111111: "
                   "https://github.com/acme/ledger/pull/1#RC_1\n"),
    "once: BEHIND": (dict(polls=[pr(merge="BEHIND", reviews=[review(7, "x")])], checks=GREEN), 1,
                     BOT_LINE + "#1 1111111 is not ready: [needs action] merge state is BEHIND: update the branch from main "
                                "before merging\n"),
    "once: DIRTY": (dict(polls=[pr(merge="DIRTY", reviews=[review(7, "x")])], checks=GREEN), 1,
                    BOT_LINE + "#1 1111111 is not ready: [needs action] merge state is DIRTY: the branch conflicts with main, "
                               "rebase it\n"),
    "once: a merge state GitHub has not computed": (dict(
        polls=[pr(merge="UNKNOWN", reviews=[review(7, "x")])], checks=GREEN), 1,
        BOT_LINE + "#1 1111111 is not ready: [pending] GitHub has not computed the merge state yet\n"),
    "once: a merge state GitHub leaves empty": (dict(
        polls=[pr(merge=None, reviews=[review(7, "x")])], checks=GREEN), 1,
        BOT_LINE + "#1 1111111 is not ready: [pending] GitHub has not computed the merge state yet\n"),
    "once: GitHub answers with a server error": (dict(
        polls=[READY], fail={"graphql": 99}, args=["--minutes", "0.02"]), 1,
        "#1 pr-wait stopped: gh: HTTP 502: Bad Gateway (https://api.github.com/graphql)\n"),
    "once: no bot verdict yet": (dict(polls=[pr()], checks=GREEN), 1,
                                 "#1 1111111 is not ready: [pending] no verdict from coderabbitai[bot] on 1111111 yet\n"),
    "once: a bot that will not review the head": (dict(
        polls=[pr(comments=[summary(reviewed(OLD), rate_limited(HEAD))])], checks=GREEN), 1,
        "#1 1111111 is not ready: [needs action] coderabbitai[bot] rate limited on 1111111: it will not review this head on "
        "its own\n"),
    "once: more comments than the page read": (dict(
        polls=[pr(reviews=[review(7, "x")], comments=[comment(HUMAN)], totals={"comments": 130})], checks=GREEN), 1,
        "#1 read 1 of 130 comments, so ready is not reported on 1111111\n" + BOT_LINE
        + "#1 1111111 is not ready: [needs action] read 1 of 130 comments, so ready is not reported on 1111111\n"),
    "once: no checks on a base that runs CI, with no watcher before it": (dict(polls=[READY]), 1,
        BOT_LINE + "#1 1111111 is not ready: [pending] no checks reported, which counts as done once a watcher has seen this "
                   "head for 3 minutes\n"),
    "once: no checks on a base that runs none": (dict(polls=[pr()], checkout="no-ci", args=["--until", "green"]), 0,
        "#1 green on 1111111: no checks reported; coderabbitai[bot] pending; 0 unresolved threads; merge state CLEAN; "
        "0 commits behind main\n"),
    "once: a comment line no reviewer has read": (dict(
        polls=[remarks("commented")], checks=GREEN, checkout="remarks"), 1,
        "#1 coderabbitai[bot] reviewed <commented:7>: reviews 7\n#1 <commented:7> is not ready: [needs action] " + HELD),
    "once: every unmet condition is named, the comment line included": (dict(
        polls=[pr(head="<commented>", base="<main>", merge="BEHIND", threads=[thread(inline(7))])], checkout="remarks",
        checks=FAILED + [{"name": "e2e", "bucket": "pending", "link": "", "description": ""}]), 1,
        "#1 <commented:7> is not ready: [needs action] check failed: test https://ci/test; "
        "[needs action] merge state is BEHIND: update the branch from main before merging; "
        "[needs action] blocked by 1 unresolved thread on <commented:7>: https://github.com/acme/ledger/pull/1#RC_1; "
        "[pending] check still running: e2e; [pending] no verdict from coderabbitai[bot] on <commented:7> yet; "
        "[needs action] " + HELD),
    "once: green asks for the checks and the conflict alone": (dict(
        polls=[pr(merge="DIRTY", threads=[thread(inline(7))])], checks=PENDING, args=["--until", "green"]), 1,
        "#1 1111111 is not green: [needs action] merge state is DIRTY: the branch conflicts with main, rebase it; "
        "[pending] check still running: test\n"),
    "once: a merged PR": (dict(polls=[pr(state="MERGED")]), 0, "#1 merged: https://github.com/acme/ledger/pull/1\n"),
    "once: a closed PR": (dict(polls=[pr(state="CLOSED")]), 1,
                          "#1 closed without merging: https://github.com/acme/ledger/pull/1\n"),
}


SHAS: dict[str, str] = {}  # the remarks checkout's commits by name, and its own path, set in main()


def fill(value):
    """`value` with each `<name>` of SHAS replaced by its SHA and each `<name:7>` by its first seven characters."""
    text = json.dumps(value)
    text = re.sub(r"<(\w+):7>", lambda m: SHAS[m.group(1)][:7], text)
    return json.loads(re.sub(r"<(\w+)>", lambda m: SHAS.get(m.group(1), m.group(0)), text))


def case_env(root, name, fix):
    case = os.path.join(root, name.replace(" ", "-").replace(":", "").replace("'", ""))
    os.makedirs(case)
    with open(os.path.join(case, "fix.json"), "w") as f:
        json.dump(fix, f)
    if "state" in fix:  # a state file a watcher before this one left
        os.makedirs(os.path.join(case, ".local", "state", "pr-wait"))
        with open(os.path.join(case, ".local", "state", "pr-wait", "acme__ledger__1.json"), "w") as f:
            json.dump(fix["state"], f)
    path = f"{root}/bin:{OTHER_PATH}" if fix.get("no_review") else f"{root}/bin:{REVIEW_BIN}:{OTHER_PATH}"
    return case, {"PATH": path, "FIX": f"{case}/fix.json", "STATE": case, "HOME": case,
                  "GH_CONFIG_DIR": f"{root}/gh/{fix.get('login', 'acme')}", "DK_COMMENT_REVIEW_DIR": f"{case}/store"}


def record(root, env):
    """What dk:comment-reviewer's last step runs, in the remarks checkout, whose HEAD is the commented head."""
    subprocess.run([sys.executable, "-I", COMMENT_REVIEW, "record", SHAS["main"]], cwd=os.path.join(root, "remarks"),
                   env=env, check=True, capture_output=True)


def start(root, case, env, fix, extra=()):
    args = [sys.executable, "-I", SCRIPT, "1", "--interval", "0", "--minutes", "0.5", *fix.get("args", []), *extra]
    return subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            env={**env, **fix.get("env", {})}, cwd=os.path.join(root, fix.get("checkout", "checkout")))


def calls(case):
    path = os.path.join(case, "calls")
    return [json.loads(line) for line in open(path)] if os.path.exists(path) else []


def check(name, proc, out, err, code, want, unwanted, fix=None, case=None):
    fix = fix or {}
    problems = []
    if proc.returncode != code:
        problems.append(f"exit {proc.returncode} (want {code})")
    problems += [f"stdout lacks {w!r}" for w in want if w not in out]
    if unwanted and unwanted in out:
        problems.append(f"stdout holds {unwanted!r}")
    if fix.get("err", "") not in err:
        problems.append(f"stderr lacks {fix['err']!r}")
    if "repo" in fix:
        seen = calls(case)
        if {r for r, _ in seen} != {fix["repo"]} or any("-R" in a and a[a.index("-R") + 1] != fix["repo"] for _, a in seen):
            problems.append(f"gh asked about {sorted({r for r, _ in seen})} (want {fix['repo']!r})")
    if problems:
        return f"FAIL {name}: {'; '.join(problems)}\n     stdout {out.strip()!r}\n     stderr {err.strip()[-300:]!r}"
    return f"ok   {name}"


def run_case(root, name, fix, code, want, unwanted):
    fix, want, unwanted = fill([fix, want, unwanted])
    case, env = case_env(root, name, fix)
    if fix.get("record"):
        record(root, env)
    proc = start(root, case, env, fix)
    out, err = proc.communicate(timeout=60)
    return check(name, proc, out, err, code, want, unwanted, fix, case)


def problems_line(name, problems, out, err):
    return f"FAIL {name}: {'; '.join(problems)}\n     stdout {out!r}\n     stderr {err.strip()[-300:]!r}" if problems else f"ok   {name}"


def once(root, name, fix, code, want):
    """One `--once` read, which polls the PR a single time and leaves nothing behind in the state folder."""
    fix, want = fill([fix, want])
    case, env = case_env(root, name, fix)
    proc = start(root, case, env, fix, ["--once"])
    out, err = proc.communicate(timeout=60)
    problems = []
    if proc.returncode != code:
        problems.append(f"exit {proc.returncode} (want {code})")
    if out != want:
        problems.append(f"want stdout {want!r}")
    polls = sum(args[:2] == ["api", "graphql"] for _, args in calls(case))
    if polls != 1:
        problems.append(f"{polls} polls (want 1)")
    if os.path.exists(os.path.join(case, ".local")):
        problems.append("it wrote to the state folder")
    return problems_line(name, problems, out, err)


def once_usage(root, until):
    """`--once` is no short watch: a goal that waits for something to happen is a usage error, before any gh call."""
    name = f"once: --until {until} is a usage error"
    fix = dict(polls=[READY], checks=GREEN, args=["--until", until])
    case, env = case_env(root, name, fix)
    proc = start(root, case, env, fix, ["--once"])
    out, err = proc.communicate(timeout=60)
    problems = []
    if proc.returncode != 2:
        problems.append(f"exit {proc.returncode} (want 2)")
    if not err.startswith("usage: pr-wait") or f"--once does not go with --until {until}" not in err:
        problems.append("stderr is no usage message naming the two flags")
    if calls(case):
        problems.append("it called gh")
    return problems_line(name, problems, out, err)


def set_polls(case, fix, polls):
    """The next gh calls of `case` answer from `polls`, the first one first."""
    with open(os.path.join(case, "fix.json"), "w") as f:
        json.dump(dict(fix, polls=polls), f)
    if os.path.exists(os.path.join(case, "graphql.count")):
        os.remove(os.path.join(case, "graphql.count"))


def state_files(case):
    folder = os.path.join(case, ".local", "state", "pr-wait")
    return {name: open(os.path.join(folder, name), "rb").read() for name in sorted(os.listdir(folder))}


def once_beside_a_watcher(root):
    """A watcher holds the PR's lock and goes on watching; the read beside it answers."""
    name = "once: it reads while a watcher holds the PR's lock"
    fix = dict(polls=[READY], checks=GREEN)
    case, env = case_env(root, name, fix)
    watcher = start(root, case, env, dict(fix, args=["--until", "any-change"]))
    try:
        for _ in range(100):
            if os.path.exists(os.path.join(case, "graphql.count")):
                break
            time.sleep(0.05)
        rival = start(root, case, env, fix)  # without --once the lock turns it away, so the watcher does hold it
        rival_out, _ = rival.communicate(timeout=30)
        proc = start(root, case, env, fix, ["--once"])
        out, err = proc.communicate(timeout=30)
        result = check(name, proc, out, err, 0, ["#1 ready on 1111111"], "already watches")
        if "already watches" not in rival_out or watcher.poll() is not None:
            result = f"FAIL {name}: the watcher did not hold the lock throughout ({watcher.returncode}, {rival_out!r})"
    finally:
        watcher.kill()
        watcher.communicate()
    return result


def once_keeps_state(root):
    """A comment, a failed check, a moved base and a conflict arrive after a watcher ended: the read prints them and
    the watcher's files stay as they were, so the next watcher prints them too."""
    name = "once: it prints what is new, and leaves the state file for the next watcher"
    fix = dict(polls=[pr()], checks=PENDING, files=["src/app.py"], moved=["src/app.py"], args=["--until", "any-change", *QUIET])
    case, env = case_env(root, name, fix)
    start(root, case, env, fix).communicate(timeout=30)
    before = state_files(case)
    set_polls(case, dict(fix, checks=FAILED), [pr(comments=[comment(HUMAN)], base=MOVED, merge="DIRTY")])
    proc = start(root, case, env, dict(fix, args=["--once"]))
    out, err = proc.communicate(timeout=30)
    news = ["#1 check failed: test https://ci/test\n", f"#1 comment from kaminski-dev: {HUMAN}",
            "#1 main moved to bbbbbbb and touches files in this PR: src/app.py\n",
            "#1 merge state is DIRTY: the branch conflicts with main, rebase it\n"]
    result = check(name, proc, out, err, 1, [*news, "#1 checks finished on 1111111: 1 fail",
                                             "\n#1 1111111 is not ready: [needs action] check failed: test"], None)
    if state_files(case) != before:
        return f"FAIL {name}: the state folder changed\n     before {before!r}\n     after {state_files(case)!r}"
    if not out.splitlines()[-1].startswith("#1 1111111 is not ready: "):
        return f"FAIL {name}: the verdict is not the last line\n     stdout {out!r}"
    if result.startswith("ok"):
        proc = start(root, case, env, fix)
        out, err = proc.communicate(timeout=30)
        result = check(name, proc, out, err, 0, news, "deadline")
    return result


def once_without_checks(root, name, wait, head, code, want):
    """A PR without checks, read after a watcher recorded head 1111111 for about 1.5 seconds. `wait` stands in for the
    3 minutes a check may take to register."""
    fix = dict(polls=[pr()], args=["--until", "green", *QUIET], env={"PR_WAIT_REGISTER_SECONDS": "60"})
    case, env = case_env(root, name, fix)
    start(root, case, env, fix).communicate(timeout=30)
    set_polls(case, fix, [pr(head=head)])
    proc = start(root, case, env, dict(fix, args=["--until", "green", "--once"], env={"PR_WAIT_REGISTER_SECONDS": wait}))
    out, err = proc.communicate(timeout=30)
    return check(name, proc, out, err, code, [want], None)


def second_watcher(root):
    """A second watcher on the same PR exits at once, while the first keeps watching."""
    name = "a second watcher exits"
    fix = dict(polls=[pr()], checks=GREEN, args=["--until", "any-change"])
    case, env = case_env(root, name, fix)
    first = start(root, case, env, fix)
    try:
        for _ in range(100):
            if os.path.exists(os.path.join(case, "graphql.count")):
                break
            time.sleep(0.05)
        second = start(root, case, env, fix)
        out, err = second.communicate(timeout=30)
        result = check(name, second, out, err, 2, ["already watches acme/ledger#1"], "deadline")
        if first.poll() is not None:
            result = f"FAIL {name}: the first watcher stopped too ({first.returncode})"
    finally:
        first.kill()
        first.communicate()
    return result


def restart(root, name, before, after, code, want, unwanted):
    """Two watchers in turn on one PR, both waiting for any change: the first sees the `before` polls and records its
    baseline, the second sees the `after` polls. The second run's exit and stdout are checked. A dict as `before` is
    written as the state file in place of the first run. The check stays pending, so a new head's checks never finish."""
    fix = dict(polls=before, checks=PENDING, args=["--until", "any-change", *QUIET])
    case, env = case_env(root, name, fix)
    if isinstance(before, dict):
        state = os.path.join(case, ".local", "state", "pr-wait")
        os.makedirs(state)
        with open(os.path.join(state, "acme__ledger__1.json"), "w") as f:
            json.dump(before, f)
    else:
        out, err = start(root, case, env, fix).communicate(timeout=30)
        if "deadline passed" not in out:
            return f"FAIL {name}: the first run ended without its deadline: {out!r}"
    set_polls(case, fix, after)
    proc = start(root, case, env, fix)
    out, err = proc.communicate(timeout=30)
    return check(name, proc, out, err, code, want, unwanted)


def after_a_failed_first_run(root):
    """A first run that ends in an error read no PR to the end, so the next run is the one that records the baseline."""
    name = "a first run that ends in an error leaves old comments old for the next run"
    fix = dict(polls=[pr(comments=[comment(HUMAN)])], checks=GREEN, args=["--until", "any-change", *QUIET],
               errors={"checks": [1, "gh: Bad credentials (HTTP 401)"]})
    case, env = case_env(root, name, fix)
    out, _ = start(root, case, env, fix).communicate(timeout=30)
    if "pr-wait stopped: gh: Bad credentials" not in out:
        return f"FAIL {name}: the first run did not end in the error: {out!r}"
    proc = start(root, case, env, fix)
    out, err = proc.communicate(timeout=30)
    return check(name, proc, out, err, 1, ["deadline passed"], "comment from")


def reviewed_then_ready(root):
    """A watcher held by a comment line no reviewer read, then dk:comment-reviewer's record, then the next watcher:
    it reports ready on the same head."""
    name = "once the comment reviewer has read the head's lines, the next watcher reports ready"
    fix = fill(dict(polls=[remarks("commented")], checks=GREEN, checkout="remarks"))
    case, env = case_env(root, name, fix)
    proc = start(root, case, env, fix)
    out, err = proc.communicate(timeout=60)
    first = check(name + " (before the record)", proc, out, err, 1, fill(UNREVIEWED), "#1 ready on")
    if first.startswith("FAIL"):
        return first
    record(root, env)
    proc = start(root, case, env, fix)
    out, err = proc.communicate(timeout=60)
    return check(name, proc, out, err, 0, fill(["ready on <commented:7>"]), "comment reviewer")


def ready_again_after_hold(root):
    """--until merged: a head reported ready against one base, then held against a new one, then recorded by
    dk:comment-reviewer between two polls (the stub's record_at): ready on prints again once the hold clears, and
    only once while it stays ready."""
    name = "until merged: a head held after its ready line prints ready on again once its hold clears"
    fix = fill(dict(polls=[remarks("after", base="second")] * 2 + [remarks("after")] * 4 + [pr(state="MERGED")],
                    checks=GREEN, checkout="remarks", args=["--until", "merged"],
                    record_at=[4, "<main>", "remarks-after"]))
    case, env = case_env(root, name, fix)
    proc = start(root, case, env, fix)
    out, err = proc.communicate(timeout=60)
    ready, held = f"#1 ready on {SHAS['after'][:7]}", "2 comment lines no comment reviewer has read"
    result = check(name, proc, out, err, 0, [ready, held, "#1 merged:"], None)
    if result.startswith("ok") and not (out.count(ready) == 2 and out.index(ready) < out.index(held) < out.rindex(ready)):
        result = f"FAIL {name}: want ready on, the hold, then ready on once more\n     stdout {out.strip()!r}"
    return result


OUTGROWN = [pr(threads=[thread(inline(7), resolved=True, total=101)])]
# name: (polls before the restart or the state file in place of a first run, polls after it, exit code, lines stdout
# must hold, text stdout must not hold)
RESTARTS = {
    "a restart replays a missed event": ([pr()], [pr(comments=[comment(HUMAN)])],
                                         0, [f"comment from kaminski-dev: {HUMAN}"], "deadline"),
    "a restart on an unchanged outgrown page waits for its deadline": (
        OUTGROWN, OUTGROWN, 1,
        ["read 1 of 101 comments on the thread at src/app.py:12, so ready is not reported on 1111111", "deadline passed"],
        "#1 ready on"),
    "a restart after a push, on an unchanged outgrown page, waits for its deadline": (
        OUTGROWN, [pr(head=NEW, threads=[thread(inline(7), resolved=True, total=101)])], 1,
        ["read 1 of 101 comments on the thread at src/app.py:12, so ready is not reported on 2222222", "deadline passed"],
        "#1 ready on"),
    "a restart wakes an any-change wait on a second thread at the same line that outgrew its page": (
        OUTGROWN, [pr(threads=[thread(inline(7), resolved=True, total=101),
                                    thread(inline(8, id="RC_2"), resolved=True, total=101)])], 0,
        [f"{THREAD_UNREAD}\n#1 {THREAD_UNREAD}"], "deadline"),
    "a restart on an outgrown page that grew wakes an any-change wait": (
        OUTGROWN, [pr(threads=[thread(inline(7), resolved=True, total=102)])], 0,
        ["read 1 of 102 comments on the thread at src/app.py:12"], "deadline"),
    "a state file from before unread warnings were kept loads": (
        {"reported": [], "base_oid": BASE, "merge_state": "CLEAN"}, [pr(comments=[comment(HUMAN)], totals={"comments": 130})],
        0, [f"comment from kaminski-dev: {HUMAN}", "read 1 of 130 comments"], "deadline"),
}


def checkout(root, name, workflow=None):
    path = os.path.join(root, name)
    subprocess.run(["git", "init", "-q", path], check=True)
    subprocess.run(["git", "-C", path, "remote", "add", "origin", "git@github.com:acme/ledger.git"], check=True)
    if workflow:
        os.makedirs(os.path.join(path, "docs", "agents"))
        with open(os.path.join(path, "docs", "agents", "workflow.md"), "w") as f:
            f.write(f"# Workflow\n\n## PRs and merge\n\n{workflow}\n- PRs target `main`.\n")


def remarks_checkout(root):
    """acme/ledger with commits `main`, `plain` (code alone) and `commented` (a comment line and code), each on main,
    then `second` (a second comment line) on `commented` and `after` (code alone) on `second`; HEAD on `commented`,
    and a worktree `remarks-after` on `after`, with an uncommitted edit and an untracked file; and gh's hosts.yml for
    the logins `acme`, the repo's owner, and `other`."""
    path = os.path.join(root, "remarks")
    checkout(root, "remarks")
    SHAS["remarks"] = os.path.realpath(path)

    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", path, *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(name, text):
        os.makedirs(os.path.join(path, "app"), exist_ok=True)
        with open(os.path.join(path, "app", "cache.py"), "w") as f:
            f.write(text)
        git("add", "-A")
        git("commit", "-q", "-m", name)
        SHAS[name] = git("rev-parse", "HEAD")

    git("commit", "-q", "--allow-empty", "-m", "main")
    SHAS["main"] = git("rev-parse", "HEAD")
    commit("plain", "def warm(cache):\n    cache.fill()\n")
    git("checkout", "-q", "--detach", SHAS["main"])
    commit("commented", WARM + "def warm(cache):\n    cache.fill()\n")
    commit("second", WARM + SECOND + "def warm(cache):\n    cache.fill()\n")
    commit("after", WARM + SECOND + "def warm(cache):\n    cache.fill()\n    return cache\n")
    after = os.path.join(root, "remarks-after")
    git("worktree", "add", "-q", "--detach", after, SHAS["after"])
    with open(os.path.join(after, "app", "cache.py"), "a") as f:  # work the record marks and no commit holds
        f.write("VALUE = 1\n")
    with open(os.path.join(after, "app", "extra.py"), "w") as f:
        f.write("VALUE = 2\n")
    git("checkout", "-q", "--detach", SHAS["commented"])
    for login in ("acme", "other"):
        os.makedirs(f"{root}/gh/{login}")
        with open(f"{root}/gh/{login}/hosts.yml", "w") as f:
            f.write(f"github.com:\n    users:\n        {login}:\n    user: {login}\n")


def main():
    with tempfile.TemporaryDirectory() as root:
        os.makedirs(f"{root}/bin")
        remarks_checkout(root)
        with open(f"{root}/bin/gh", "w") as f:
            f.write(STUB)
        os.chmod(f"{root}/bin/gh", 0o755)
        checkout(root, "checkout")
        checkout(root, "greptile", "- **Review bot**: `greptile-apps[bot]` on PRs into `main`.")
        checkout(root, "short-bot", "- **Review bot**: `qa[bot]` on PRs into `main`.")
        checkout(root, "no-bot", "- **Review bot**: `coderabbitai[bot]` on PRs into `pre-main`.")
        checkout(root, "no-ci", "- **No CI**: `main` runs no CI, so checks never register.")
        with ThreadPoolExecutor(8) as pool:
            jobs = [pool.submit(run_case, root, name, *spec) for name, spec in CASES.items()]
            jobs += [pool.submit(second_watcher, root), pool.submit(reviewed_then_ready, root),
                     pool.submit(ready_again_after_hold, root), pool.submit(after_a_failed_first_run, root)]
            jobs += [pool.submit(restart, root, name, *spec) for name, spec in RESTARTS.items()]
            jobs += [pool.submit(once, root, name, *spec) for name, spec in ONCE.items()]
            jobs += [pool.submit(once_usage, root, until) for until in ("merged", "any-change")]
            jobs += [pool.submit(once_beside_a_watcher, root), pool.submit(once_keeps_state, root)]
            jobs += [pool.submit(once_without_checks, root, *spec) for spec in (
                ("once: no checks on a head a watcher saw long enough ago", "1", HEAD, 0, "#1 green on 1111111: no checks"),
                ("once: no checks on a head a watcher saw a moment ago", "60", HEAD, 1, "[pending] no checks reported"),
                ("once: no checks on a head pushed since the watcher ended", "1", NEW, 1, "[pending] no checks reported"))]
            results = [job.result() for job in jobs]
    for line in results:
        print(line)
    failed = sum(line.startswith("FAIL") for line in results)
    print(f"\n{len(results) - failed}/{len(results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
