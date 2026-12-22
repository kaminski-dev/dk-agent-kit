#!/usr/bin/env python3
"""Runs pr-attribution.py as a real PreToolUse hook on MCP pull request and issue comment payloads (#234, #251, #262,
#274).

The host's PR tools (`mcp__t3-code__pull_request_create`, `mcp__github__update_pull_request` and the like) never
reach the Bash guard. The hook denies a create or update whose `body` holds the `Generated with [Claude Code]` line
outside a code span or fenced block, a create whose `body` lacks the `Old rows:` line its change owes, and a create
whose commits add a comment line no comment reviewer read, in a repo of the gh user that GH_CONFIG_DIR's hosts.yml
names (none by default). It denies a create or an issue comment whose `body` breaks a deny rule of dk-unslop, and
hands on that lint's hints. It prints nothing otherwise, and fails open. The matcher hooks.json gives it
takes those tools of any server and no other tool.
"""
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.abspath(os.path.join(HERE, "..", "..", "plugins", "dk-guard"))
HOOK = os.path.join(PLUGIN, "scripts", "pr-attribution.py")
LINE = "🤖 Generated with [Claude Code](https://claude.com/claude-code)"
BODY = "## Summary\n\nA change.\n\nCloses #9"
PR_TOOLS = ("mcp__t3-code__pull_request_create", "mcp__t3-code__pull_request_update",
            "mcp__github__create_pull_request", "mcp__github__update_pull_request",
            "mcp__plugin_x_github__create_pull_request")
COMMENT_TOOLS = ("mcp__t3-code__comment_on_issue", "mcp__github__add_issue_comment")
OTHER_TOOLS = ("mcp__t3-code__create_issue", "mcp__github__create_pull_request_review",
               "mcp__t3-code__pull_request_respond", "mcp__github__pull_request_read", "Bash", "Agent",
               "create_pull_request")


def run(tool_input=None, tool="mcp__t3-code__pull_request_create", raw=None, hook=HOOK, cwd=HERE, env=None):
    payload = {"session_id": "test", "cwd": cwd, "hook_event_name": "PreToolUse",
               "tool_name": tool, "tool_input": tool_input}
    out = subprocess.run([sys.executable, "-I", hook], input=raw if raw is not None else json.dumps(payload),
                         capture_output=True, text=True,
                         env={"PATH": os.environ["PATH"], "GH_CONFIG_DIR": os.devnull, **(env or {})})
    return out.returncode, json.loads(out.stdout) if out.stdout.strip() else None, out.stderr


def assert_denied(result, says=("dk:pr", "Closes #N")):
    code, out, err = result
    assert code == 0, (code, err)
    spec = (out or {}).get("hookSpecificOutput", {})
    assert spec.get("hookEventName") == "PreToolUse" and spec.get("permissionDecision") == "deny", out
    reason = spec.get("permissionDecisionReason", "")
    assert all(phrase in reason for phrase in says) and reason.startswith("dk-guard: "), reason


def assert_allowed(result):
    assert result == (0, None, ""), result


def matcher():
    groups = json.load(open(os.path.join(PLUGIN, "hooks", "hooks.json")))["hooks"]["PreToolUse"]
    found = [g["matcher"] for g in groups for h in g["hooks"] if "pr-attribution.py" in h["command"]]
    assert len(found) == 1, found
    return found[0]


def case_a_create_call_whose_body_holds_the_line_is_denied():
    assert_denied(run({"title": "t", "body": BODY + "\n\n" + LINE}))
    assert_denied(run({"title": "t", "body": LINE + "\n\n" + BODY}))


def case_an_update_call_whose_body_holds_the_line_is_denied():
    assert_denied(run({"number": 12, "body": BODY + "\n\n" + LINE}, tool="mcp__t3-code__pull_request_update"))


def case_the_pr_tools_of_any_server_are_read():
    for tool in PR_TOOLS:
        assert_denied(run({"title": "t", "body": BODY + "\n\n" + LINE}, tool=tool))


def case_a_body_without_the_line_or_with_it_as_code_is_allowed():
    assert_allowed(run({"title": "t", "body": BODY}))
    assert_allowed(run({"title": "t", "body": f"The guard denies this line:\n\n```\n{LINE}\n```\n\n{BODY}"}))
    assert_allowed(run({"title": "t", "body": f"The guard denies `{LINE}`.\n\n{BODY}"}))
    assert_denied(run({"title": "t", "body": f"Intro `a` and ``b`\n\n{LINE}\n\n{BODY} `c`"}))
    assert_allowed(run({"number": 12, "title": "Only the title"}, tool="mcp__t3-code__pull_request_update"))


@contextlib.contextmanager
def rows_checkout():
    """(main checkout, worktree on `feat/rows` whose change touches a listed stored-row path)."""
    with tempfile.TemporaryDirectory() as root:
        origin, main, tree = (os.path.join(root, name) for name in ("rows.git", "rows", "rows-9"))

        def git(path, *args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", path, *args], check=True,
                           capture_output=True)

        for path, bare in ((origin, ["--bare"]), (main, [])):
            subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q", *bare, path], check=True)
        os.makedirs(os.path.join(main, "docs", "agents"))
        with open(os.path.join(main, "docs", "agents", "workflow.md"), "w") as f:
            f.write("# Workflow\n\n## Stored-row paths\n\n- Migrations: `*migrations/*`\n")
        git(main, "add", "-A")
        git(main, "commit", "-q", "-m", "x")
        git(main, "remote", "add", "origin", origin)
        git(main, "push", "-q", "origin", "main", "main:pre-main")
        git(main, "fetch", "-q", "origin")
        git(main, "worktree", "add", "-q", "-b", "feat/rows", tree)
        os.makedirs(os.path.join(tree, "migrations"))
        with open(os.path.join(tree, "migrations", "2.sql"), "w") as f:
            f.write("select 1;\n")
        git(tree, "add", "-A")
        git(tree, "commit", "-q", "-m", "x")
        yield main, tree


def case_a_create_call_whose_change_touches_a_stored_row_path_needs_the_old_rows_line():
    says = ("dk:verify", "Old rows:", "migrations/2.sql")
    with rows_checkout() as (main, tree):
        assert_denied(run({"title": "t", "body": BODY}, cwd=tree), says)
        assert_denied(run({"title": "t", "body": BODY, "base": "pre-main", "head": "feat/rows"}, cwd=main), says)
        create = "mcp__github__create_pull_request"
        refs = {"owner": os.path.basename(os.path.dirname(main)), "repo": "rows", "base": "pre-main", "head": "feat/rows"}
        assert_denied(run({"title": "t", "body": BODY, **refs}, tool=create, cwd=main), says)
        assert_allowed(run({"title": "t", "body": BODY, **refs, "repo": "other"}, tool=create, cwd=main))
        assert_allowed(run({"title": "t", "body": BODY + "\n\n- **Old rows:** none differ."}, cwd=tree))
        assert_allowed(run({"title": "t", "body": BODY}, cwd=main))
        assert_allowed(run({"number": 12, "body": BODY}, tool="mcp__t3-code__pull_request_update", cwd=tree))
        assert_allowed(run({"title": "t", "body": BODY, "base": ["pre-main"]}, cwd=tree))
        assert_denied(run({"title": "t", "body": BODY + "\n\n" + LINE}, cwd=tree))


WARM = "# Warm the cache before the first request, so a cold start stays under a second.\n"
CACHE = "def warm(cache):\n    cache.fill()  # fill is idempotent: a second worker's call costs one lookup\n"


@contextlib.contextmanager
def comments_checkout(login="acme"):
    """(main checkout, worktree on `feat/notes` whose commit adds two comment lines in app/cache.py, the hook's env,
    and a function that records the worktree's change as dk:comment-reviewer's last step does), in a repo of
    `acme`, with gh logged in as `login`."""
    with tempfile.TemporaryDirectory() as root:
        origin, main, tree, gh = (os.path.join(root, name) for name in ("notes.git", "notes", "notes-9", "gh"))
        env = {"GH_CONFIG_DIR": gh, "DK_COMMENT_REVIEW_DIR": os.path.join(root, "store"), "HOME": root}
        os.makedirs(gh)
        with open(os.path.join(gh, "hosts.yml"), "w") as f:
            f.write(f"github.com:\n    users:\n        {login}:\n    user: {login}\n")

        def git(path, *args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", path, *args], check=True,
                           capture_output=True)

        def commit(text):
            os.makedirs(os.path.join(tree, "app"), exist_ok=True)
            with open(os.path.join(tree, "app", "cache.py"), "w") as f:
                f.write(text)
            git(tree, "add", "-A")
            git(tree, "commit", "-q", "-m", "x")

        def record():
            subprocess.run([sys.executable, "-I", os.path.join(PLUGIN, "scripts", "comment-review.py"), "record",
                            "origin/pre-main"], cwd=tree, check=True, capture_output=True,
                           env={"PATH": os.environ["PATH"], **env})

        for path, bare in ((origin, ["--bare"]), (main, [])):
            subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q", *bare, path], check=True)
        git(main, "commit", "-q", "--allow-empty", "-m", "x")
        git(main, "remote", "add", "origin", "git@github.com:acme/notes.git")
        git(main, "config", f"url.{origin}.insteadOf", "git@github.com:acme/notes.git")
        git(main, "push", "-q", "origin", "main", "main:pre-main")
        git(main, "fetch", "-q", "origin")
        git(main, "worktree", "add", "-q", "--no-track", "-b", "feat/notes", tree, "origin/pre-main")
        commit(WARM + CACHE)
        yield main, tree, env, commit, record


def case_a_create_call_whose_change_adds_a_comment_line_no_reviewer_read_is_denied():
    says = ("app/cache.py:1", "app/cache.py:3", "dk:comment-reviewer", "Axis: Comments, ids CM.", "Fixed point: ")
    with comments_checkout() as (main, tree, env, _, _):
        assert_denied(run({"title": "t", "body": BODY}, cwd=tree, env=env), says)
        assert_denied(run({"title": "t"}, cwd=tree, env=env), says)
        assert_denied(run({"title": "t", "body": BODY, "base": "pre-main", "head": "feat/notes"}, cwd=main, env=env),
                      says)
        refs = {"owner": "acme", "repo": "notes", "base": "pre-main", "head": "feat/notes"}
        assert_denied(run({"title": "t", "body": BODY, **refs}, tool="mcp__github__create_pull_request", cwd=main,
                          env=env), says)


def case_the_reviewer_prompt_shows_the_uncommitted_work_the_record_marks():
    with comments_checkout() as (main, tree, env, _, _):
        with open(os.path.join(tree, "app", "cache.py"), "a") as f:
            f.write("VALUE = 1\n")
        with open(os.path.join(tree, "app", "extra.py"), "w") as f:
            f.write("VALUE = 2\n")
        assert_denied(run({"title": "t", "body": BODY}, cwd=tree, env=env),
                      ("app/cache.py:1", "/notes-9 && git diff HEAD`.", "Untracked files: app/extra.py."))


def case_a_create_call_passes_once_the_comment_reviewer_has_read_the_lines():
    with comments_checkout() as (main, tree, env, commit, record):
        record()
        assert_allowed(run({"title": "t", "body": BODY}, cwd=tree, env=env))
        commit(CACHE)  # a comment the review flagged, deleted
        assert_allowed(run({"title": "t", "body": BODY}, cwd=tree, env=env))
        commit(WARM + CACHE.replace("one lookup", "a lookup"))  # one reworded
        code, out, err = run({"title": "t", "body": BODY}, cwd=tree, env=env)
        assert_denied((code, out, err), ("1 comment line ", "app/cache.py:3"))
        assert "app/cache.py:1" not in out["hookSpecificOutput"]["permissionDecisionReason"], out


def case_an_update_call_a_batch_pr_and_a_repo_of_another_owner_pass():
    with comments_checkout() as (main, tree, env, _, _):
        update = {"number": 12, "title": "t", "body": BODY, "base": "pre-main", "head": "feat/notes"}
        assert_allowed(run(update, tool="mcp__t3-code__pull_request_update", cwd=tree, env=env))
        assert_allowed(run({**update, "owner": "acme", "repo": "notes"}, tool="mcp__github__update_pull_request",
                           cwd=tree, env=env))
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", tree]
        subprocess.run(git + ["branch", "-q", "-m", "pre-main"], check=True)
        assert_allowed(run({"title": "Batch", "body": BODY, "base": "main"}, cwd=tree, env=env))
    with comments_checkout(login="someone") as (main, tree, env, _, _):
        assert_allowed(run({"title": "t", "body": BODY}, cwd=tree, env=env))


def case_a_missing_check_or_an_unreadable_store_fails_open():
    with comments_checkout() as (main, tree, env, commit, record), tempfile.TemporaryDirectory() as alone:
        for name in ("pr-attribution.py", "guard-bash.py"):  # the hook and the guard, without comment-review.py
            shutil.copy(os.path.join(PLUGIN, "scripts", name), alone)
        assert_allowed(run({"title": "t", "body": BODY}, hook=os.path.join(alone, "pr-attribution.py"), cwd=tree,
                           env=env))
        record()
        commit(WARM + CACHE + "# Read by no reviewer yet.\n")
        assert_denied(run({"title": "t", "body": BODY}, cwd=tree, env=env), ("app/cache.py:4",))
        store, = (os.path.join(env["DK_COMMENT_REVIEW_DIR"], f) for f in os.listdir(env["DK_COMMENT_REVIEW_DIR"])
                  if f.endswith(".jsonl"))
        os.chmod(store, 0)
        try:
            assert_allowed(run({"title": "t", "body": BODY}, cwd=tree, env=env))
        finally:
            os.chmod(store, 0o600)


CREATE_TOOLS = ("mcp__t3-code__pull_request_create", "mcp__github__create_pull_request")
SLOP = {"mcp__t3-code__pull_request_create": "The label is \u201eAlle\u201c again.\n\nCloses #9",  # the past calls' hits
        "mcp__t3-code__comment_on_issue": "The label is \u201eAlle\" again."}


def case_a_created_pr_or_an_issue_comment_that_breaks_an_unslop_deny_rule_is_denied():
    for tool, body in SLOP.items():
        assert_denied(run({"title": "t", "body": body}, tool=tool), ("dk:unslop", "line 1: rule 19", "block quote"))
        assert_allowed(run({"title": "t", "body": 'The label is "Alle" again.'}, tool=tool))
    for tool in CREATE_TOOLS + COMMENT_TOOLS:
        assert_denied(run({"body": "It ran \u2014 then stopped."}, tool=tool), ("rule 13", "`ran \u2014 then`"))
        assert_allowed(run({"body": "So:\n\n```\na \u2192 b\n```\n\nThe `a \u2192 b` form.\n\n> \u201eAlle\u201c \u2014 yes\n"}, tool=tool))


def case_a_text_with_only_hints_passes_with_the_hint():
    for tool in CREATE_TOOLS + COMMENT_TOOLS:
        code, out, err = run({"body": "The retry belongs to the other surface."}, tool=tool)
        spec = (out or {}).get("hookSpecificOutput", {})
        assert code == 0 and "permissionDecision" not in spec, (code, out, err)
        assert "rule 26" in spec.get("additionalContext", "") and "goes through" in spec["additionalContext"], out


def case_the_lints_reason_joins_the_other_reasons_of_a_create():
    with comments_checkout() as (main, tree, env, _, _):
        assert_denied(run({"title": "t", "body": f"Warm first \u2014 then serve.\n\n{LINE}"}, cwd=tree, env=env),
                      ("rule 13", "dk:pr", "app/cache.py:1"))
        assert_denied(run({"title": "t", "body": "The other surface."}, cwd=tree, env=env), ("app/cache.py:1",))


def case_the_host_tools_without_a_past_hit_are_not_linted():
    for tool in ("mcp__t3-code__pull_request_update", "mcp__github__update_pull_request", "mcp__t3-code__create_issue",
                 "mcp__t3-code__pull_request_respond", "mcp__t3-code__pull_request_review"):
        assert_allowed(run({"number": 12, "body": SLOP["mcp__t3-code__comment_on_issue"]}, tool=tool))


def case_a_template_line_passes_in_a_repo_of_another_owner_only():
    for login, denied in (("someone", False), ("acme", True)):
        with comments_checkout(login=login) as (main, tree, env, _, record):
            record()
            with open(os.path.join(tree, "PULL_REQUEST_TEMPLATE.md"), "w") as f:
                f.write("## \U0001f4dd What changes\n")
            result = run({"title": "t", "body": "## \U0001f4dd What changes\n\nA cache."}, cwd=tree, env=env)
            assert_denied(result, ("line 1: rule 18",)) if denied else assert_allowed(result)


def case_malformed_input_fails_open():
    assert_allowed(run(raw="not json"))
    assert_allowed(run(raw='["a list"]'))
    assert_allowed(run(tool_input="a string"))
    assert_allowed(run(tool_input=None))
    assert_allowed(run({"title": "t", "body": 3}))
    assert_allowed(run({"title": "t", "body": [LINE]}))


def case_a_crash_fails_open():
    with tempfile.TemporaryDirectory() as root:  # the hook alone, without the guard it reads the rule from
        hook = os.path.join(root, "pr-attribution.py")
        shutil.copy(HOOK, hook)
        assert_allowed(run({"title": "t", "body": BODY + "\n\n" + LINE}, hook=hook))


def case_a_tool_that_is_no_pr_tool_is_not_matched():
    rx = matcher()
    hook = open(HOOK).read()
    assert f're.compile(r"{rx}")' in hook, "the hook's own TOOL pattern differs from the hooks.json matcher"
    for tool in PR_TOOLS + COMMENT_TOOLS:
        assert re.search(rx, tool), (rx, tool)
    for tool in OTHER_TOOLS:
        assert not re.search(rx, tool), (rx, tool)
        assert_allowed(run({"title": "t", "body": BODY + "\n\n" + LINE}, tool=tool))


CASES = [v for k, v in sorted(globals().items()) if k.startswith("case_")]


def main():
    failed = 0
    for case in CASES:
        try:
            case()
            print(f"ok   {case.__name__[5:]}")
        except Exception as e:
            failed += 1
            print(f"FAIL {case.__name__[5:]}: {e!r}")
    print(f"\n{len(CASES) - failed}/{len(CASES)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
