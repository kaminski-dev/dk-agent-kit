#!/usr/bin/env python3
"""Replays guard_bash_cases.json through guard-bash.py's decide(), in this process.

Each case runs in a throwaway git repo checked out on `main` or on a feature
branch, so implicit pushes resolve the way they would in a session (`"repo":
"verify"`: in a dk:verify run directory, `<scratch>/50/verify.Ab3dE9`; the `main` one holds `linked`, a link into the feature repo), and with a
throwaway HOME whose zsh alias list holds ALIASES (`"aliases": false`: a HOME
without the list). That HOME also holds the checkouts of make_rows_checkouts, in
`~/workspace`, for the rule on a change that touches a stored-row path; `"repo":
"rows"` starts in their main checkout. The HOME's gh hosts.yml logs in `acme`, and its `~/workspace` holds
make_comment_checkouts too, for the rule on a PR whose added comment lines no comment reviewer read; `"repo":
"remarks"` starts in the worktree whose comment lines have no record. A case with `"process": true` or `max_seconds` runs as a real
hook call instead: the command hooks.json names for the Bash guard, through
`sh -c` as the harness starts it, JSON on stdin to the answer on stdout, so the
wiring stays covered; a `max_seconds` case fails when the hook takes longer, and
a case with `says` when the reason leaves out any of its phrases. The process
cases must hold an allow, a deny, an ask, a hint and a `max_seconds` case. A
case's `files` ({path under HOME: text, or [text, times]}) are on disk while it
runs, for a rule that reads a file the command names (`~/scratch/1/pr.md`). A case's
`agent_type` is the hook input's key of that name, the type of the subagent that makes
the call; a case without one is the main session's call, whose input has no such key. A case's `tool`
(`"Monitor"`) is the tool that runs the command, Bash without it; such a case runs as a real hook call. After the cases,
shared_deadline checks that a call's PR-open checks share one time budget.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.abspath(os.path.join(HERE, "..", "..", "plugins", "dk-guard"))
GUARD = os.path.join(PLUGIN, "scripts", "guard-bash.py")
ALIASES = ["g", "gs", "gst", "ll"]
LEVELS = ("allow", "deny", "ask", "hint")
PATH = os.environ["PATH"]


def make_home(root, name, aliases):
    home = os.path.join(root, name)
    os.makedirs(os.path.join(home, ".config", "dk-agent-kit"))
    if aliases is not None:
        with open(os.path.join(home, ".config", "dk-agent-kit", "zsh-aliases"), "w") as f:
            f.write("# zsh alias names, written by bootstrap.sh\n" + "\n".join(aliases) + "\n")
    return home


def make_repo(root, name, branch):
    path = os.path.join(root, name)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main", "-C"]
    subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q", path], check=True)
    subprocess.run(git + [path, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    if branch != "main":
        subprocess.run(git + [path, "checkout", "-q", "-b", branch], check=True)
    return path


ROWS_WORKFLOW = """# Workflow

## Risk paths

- Mail: `*mail*`

## Stored-row paths

- Migrations: `*migrations/*`
- Lists: `api/query/*`

## Evidence

- `web/*`
"""


def make_rows_checkouts(root, workspace):
    """A repo that lists stored-row paths, at `<workspace>/rows` on `main` with an origin that has `main` and
    `pre-main`, and a worktree per kind of change."""
    main, origin = os.path.join(workspace, "rows"), os.path.join(root, "rows-origin.git")

    def git(path, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", path, *args], check=True,
                       capture_output=True)

    def commit(path, files):
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(path, rel)), exist_ok=True)
            with open(os.path.join(path, rel), "w") as f:
                f.write(text)
        git(path, "add", "-A")
        git(path, "commit", "-q", "-m", "x")

    def worktree(name, branch, files, base="origin/pre-main"):
        path = os.path.join(workspace, name)
        git(main, "worktree", "add", "-q", "--no-track", "-b", branch, path, base)
        commit(path, files)

    make_repo(workspace, "rows", "main")
    commit(main, {"docs/agents/workflow.md": ROWS_WORKFLOW, "api/query/guests.sql": "select 1\n"})
    subprocess.run(["git", "init", "-q", "--bare", origin], check=True)
    git(main, "remote", "add", "origin", origin)
    git(main, "push", "-q", "origin", "main", "main:pre-main")
    git(main, "fetch", "-q", "origin")
    worktree("jetztbar-2334", "feat/2334-reservations-invariant-audit", {"api/query/staff_list.sql": "select 2\n"})
    worktree("rows-off", "feat/off", {"web/list.tsx": "list\n"})
    worktree("rows-no-section", "feat/no-section", {"docs/agents/workflow.md": "# Workflow\n", "api/query/b.sql": "b\n"})
    worktree("rows-batch", "pre-main", {"api/query/c.sql": "c\n"})
    worktree("rows-uncommitted", "feat/uncommitted", {"web/a.tsx": "a\n"})
    with open(os.path.join(workspace, "rows-uncommitted", "api", "query", "new.sql"), "w") as f:
        f.write("new\n")
    worktree("rows-stacked", "feat/stacked", {"web/b.tsx": "b\n"}, base="feat/2334-reservations-invariant-audit")
    git(main, "push", "-q", "origin", "feat/2334-reservations-invariant-audit")
    git(main, "branch", "-q", "feat/nowhere", "feat/2334-reservations-invariant-audit")
    git(main, "remote", "set-url", "origin", "git@github.com:acme/rows.git")
    git(main, "config", f"url.{origin}.insteadOf", "git@github.com:acme/rows.git")
    return main


COMMENT_REVIEW = os.path.join(PLUGIN, "scripts", "comment-review.py")
WARM = "# Warm the cache before the first request, so a cold start stays under a second.\n"
FILL = "    cache.fill()  # fill is idempotent: a second worker's call costs one lookup\n"
TEMPLATES = {  # each label breaks a deny rule of dk-unslop
    ".github/PULL_REQUEST_TEMPLATE.md": "## \U0001f4dd What changes\n\n- [ ] Tests added \u2014 or not needed\n",
    ".github/ISSUE_TEMPLATE/bug.yml": """name: Bug
body:
  - type: textarea
    attributes:
      label: "Steps \u2192 result"
      value: |
        1. Open the page \u2014 as a guest
  - type: checkboxes
    attributes:
      label: Before you file
      options:
        - label: I searched \u2014 it is new
          required: true
  - type: dropdown
    attributes:
      label: Version
      options:
        - 'Latest \u2014 nightly'
"""}


def make_comment_checkouts(root, home):
    """A repo of the gh user `acme` (the HOME's gh hosts.yml) at `~/workspace/remarks` on `main`, its origin holding
    `main` and `pre-main`, with a worktree per kind of change: comment lines no reviewer read, comments read and then
    deleted or reworded, code alone, the batch branch, code with the repo's TEMPLATES, and code committed under an uncommitted comment line, read or
    not (the unread one with an untracked comment line too), and an unread committed comment line under uncommitted
    work; and two checkouts of repos of another owner, with TEMPLATES."""
    workspace = os.path.join(home, "workspace")
    os.makedirs(os.path.join(home, ".config", "gh"))
    with open(os.path.join(home, ".config", "gh", "hosts.yml"), "w") as f:
        f.write("github.com:\n    git_protocol: ssh\n    users:\n        acme:\n    user: acme\n")
    env = {"PATH": PATH, "HOME": home}

    def git(path, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", path, *args], check=True,
                       capture_output=True, env=env)

    def commit(path, files):
        for rel, text in files.items():
            full = os.path.join(path, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            if text is None:
                os.remove(full)
                continue
            with open(full, "w") as f:
                f.write(text)
        git(path, "add", "-A")
        git(path, "commit", "-q", "-m", "x")

    def reviewed(path):  # what dk:comment-reviewer's last step runs
        subprocess.run([sys.executable, "-I", COMMENT_REVIEW, "record", "origin/pre-main"], cwd=path, check=True,
                       capture_output=True, env=env)
        return path

    def clone(name, url, upstream=None):
        origin = os.path.join(root, f"{name}-origin.git")
        path = os.path.join(workspace, name)
        make_repo(workspace, name, "main")
        commit(path, {"app/__init__.py": "VERSION = 1\n"})
        subprocess.run(["git", "init", "-q", "--bare", origin], check=True)
        git(path, "remote", "add", "origin", origin)
        git(path, "push", "-q", "origin", "main", "main:pre-main")
        git(path, "fetch", "-q", "origin")
        git(path, "remote", "set-url", "origin", url)
        git(path, "config", f"url.{origin}.insteadOf", url)
        if upstream:
            git(path, "remote", "add", "upstream", upstream)
        return path

    def worktree(main, name, branch, files):
        path = os.path.join(workspace, name)
        git(main, "worktree", "add", "-q", "--no-track", "-b", branch, path, "origin/pre-main")
        commit(path, files)
        return path

    cache = "def warm(cache):\n" + FILL
    main = clone("remarks", "git@github.com:acme/remarks.git")
    worktree(main, "remarks-262", "feat/262-unreviewed", {"app/cache.py": WARM + cache})
    worktree(main, "remarks-plain", "feat/plain", {"app/cache.py": cache.replace(FILL, "    cache.fill()\n"), **TEMPLATES})
    # the store is the repo's, so each reviewed worktree's lines live in a file of its own
    reviewed(worktree(main, "remarks-reviewed", "feat/reviewed", {"app/reviewed.py": WARM + cache}))
    commit(reviewed(worktree(main, "remarks-deleted", "feat/deleted", {"app/deleted.py": WARM + cache})),
           {"app/deleted.py": cache})
    commit(reviewed(worktree(main, "remarks-reworded", "feat/reworded", {"app/reworded.py": WARM + cache})),
           {"app/reworded.py": WARM + cache.replace("one lookup", "a lookup")})
    worktree(main, "remarks-batch", "pre-main", {"app/cache.py": WARM + cache})
    for name, review in (("remarks-dirty", False), ("remarks-dirty-reviewed", True)):
        path = worktree(main, name, f"feat/{name[8:]}", {f"app/{name[8:]}.py": cache.replace(FILL, "    cache.fill()\n")})
        with open(os.path.join(path, "app", f"{name[8:]}.py"), "w") as f:
            f.write(WARM + cache)
        if review:
            reviewed(path)
        else:  # a new file no `git diff` shows, which a commit after `git add -A` takes
            with open(os.path.join(path, "app", "notes.py"), "w") as f:
                f.write(WARM)
    # an unread committed comment under an uncommitted edit and an untracked file, both of which the record marks
    mixed = worktree(main, "remarks-mixed", "feat/mixed", {"app/mixed.py": WARM + cache})
    with open(os.path.join(mixed, "app", "mixed.py"), "a") as f:
        f.write("    return cache\n")
    with open(os.path.join(mixed, "app", "extra.py"), "w") as f:
        f.write("VALUE = 1\n")
    for name, url, upstream in (("theirs", "https://github.com/someone/theirs.git", None),
                                ("forked", "git@github.com:acme/forked.git", "git@github.com:someone/forked.git")):
        git(clone(name, url, upstream), "checkout", "-q", "-b", "feat/9-note")
        commit(os.path.join(workspace, name), {"app/cache.py": WARM + cache, **TEMPLATES})
    return os.path.join(workspace, "remarks-262")


def place_files(home, files):
    """Write the case's files under its HOME; returns the top-level paths to remove after it."""
    tops = set()
    for rel, text in files.items():
        path = os.path.join(home, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text if isinstance(text, str) else text[0] * text[1])
        tops.add(os.path.join(home, rel.split("/")[0]))
    return tops


def remove(paths):
    for path in paths:
        shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)


def load_guard():
    spec = importlib.util.spec_from_file_location("guard_bash", GUARD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bash_guard():
    """(the command hooks.json names for the guard, the tools its matcher names)."""
    groups = json.load(open(os.path.join(PLUGIN, "hooks", "hooks.json")))["hooks"]["PreToolUse"]
    (command, tools), = [(h["command"], g["matcher"].split("|")) for g in groups for h in g["hooks"]
                         if h.get("onFailure") == "block"]
    return command.replace("${CLAUDE_PLUGIN_ROOT}", PLUGIN), tools


def by_process(case):
    return case.get("process", False) or "max_seconds" in case or "tool" in case


def decide(guard, cmd, cwd, home, background=False, agent_type=None):
    os.environ.clear()  # the environment a hook process gets in run(): the git calls inside decide() inherit it
    os.environ.update({"PATH": PATH, "HOME": home})
    try:
        return guard.decide(cmd, cwd, background, agent_type)
    except Exception as e:  # what the hook process exits nonzero on
        return "crash", f"{type(e).__name__}: {e}"


def run(cmd, cwd, home, background=False, max_seconds=None, agent_type=None, tool="Bash"):
    command, tools = bash_guard()
    tool_input = {"command": cmd}
    if background:  # the harness sends the key only when the call sets it
        tool_input["run_in_background"] = True
    payload = {"session_id": "test", "cwd": cwd, "hook_event_name": "PreToolUse",
               # Claude Code hands a Monitor call to a matcher that names only Bash as a Bash call.
               "tool_name": tool if tool in tools else "Bash", "tool_input": tool_input}
    if agent_type:  # sent only from inside a subagent
        payload["agent_type"] = agent_type
    try:
        out = subprocess.run(["sh", "-c", command], input=json.dumps(payload), timeout=max_seconds,
                             capture_output=True, text=True, env={"PATH": PATH, "HOME": home})
    except subprocess.TimeoutExpired:
        return "slow", f"took over {max_seconds} s"
    if out.returncode != 0:
        return "crash", out.stderr.strip()
    if not out.stdout.strip():
        return "allow", ""
    spec = json.loads(out.stdout)["hookSpecificOutput"]
    if "permissionDecision" in spec:
        return spec["permissionDecision"], spec.get("permissionDecisionReason", "")
    return "hint", spec.get("additionalContext", "")


def shared_deadline(guard, cwd, home, root):
    """Several PR opens in one call share COMMENT_CHECK_SECONDS: with a check that never answers, the call passes once
    that time is spent, where a budget per open would take one share each and outrun the hook's 30 s. Run in-process
    with the budget at 1 s and a stand-in check that sleeps. Prints the result and returns whether it passed."""
    slow = os.path.join(root, "slow-check.py")
    with open(slow, "w") as f:
        f.write("import time\ntime.sleep(30)\n")
    saved = guard.COMMENT_REVIEW, guard.COMMENT_CHECK_SECONDS
    guard.COMMENT_REVIEW, guard.COMMENT_CHECK_SECONDS = slow, 1
    try:
        opens = " && ".join(f"gh pr create --base pre-main --title t{k} --body x" for k in range(3))
        start = time.monotonic()
        got, _ = decide(guard, opens, cwd, home)
        took = time.monotonic() - start
    finally:
        guard.COMMENT_REVIEW, guard.COMMENT_CHECK_SECONDS = saved
    ok = got == "allow" and took < 2
    print(f"{'ok  ' if ok else 'FAIL'} allow got {got:5} in {took:.1f} s (under 2 s) | three PR opens with a check that "
          "never answers")
    return ok


def main():
    cases = json.load(open(os.path.join(HERE, "guard_bash_cases.json")))
    process = [c for c in cases if by_process(c)]
    missing = [l for l in LEVELS if not any(c["expect"] == l for c in process)] \
        + ["max_seconds"] * (not any("max_seconds" in c for c in process))
    guard = load_guard()
    failed = 0
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as root:
        repos = {"main": make_repo(root, "main-checkout", "main"),
                 "feature": make_repo(root, "feature", "feat/x"),
                 "none": root,
                 "verify": os.path.join(root, "50", "verify.Ab3dE9")}
        os.makedirs(os.path.join(repos["verify"], "shots"))
        os.symlink(os.path.join(repos["feature"], ".git"), os.path.join(repos["main"], "linked"))
        homes = {True: make_home(root, "home", ALIASES), False: make_home(root, "home-no-aliases", None)}
        repos["rows"] = make_rows_checkouts(root, os.path.join(homes[True], "workspace"))
        repos["remarks"] = make_comment_checkouts(root, homes[True])
        for case in cases:
            cwd, home = repos[case.get("repo", "none")], homes[case.get("aliases", True)]
            background, agent_type = case.get("background", False), case.get("agent_type")
            placed = place_files(home, case.get("files", {}))
            try:
                if by_process(case):
                    got, reason = run(case["cmd"], cwd, home, background, case.get("max_seconds"), agent_type,
                                      case.get("tool", "Bash"))
                else:
                    got, reason = decide(guard, case["cmd"], cwd, home, background, agent_type)
            finally:
                remove(placed)
            ok = got == case["expect"] and all(phrase in reason for phrase in case.get("says", []))
            failed += not ok
            mark = "ok  " if ok else "FAIL"
            tags = (" [bg]" if background else "") + (f" [{agent_type}]" if agent_type else "") \
                + (f" [{case['tool']}]" if "tool" in case else "") + (" [process]" if by_process(case) else "")
            print(f"{mark} {case['expect']:5} got {got:5} | {case['cmd'].splitlines()[0][:90]}{tags}")
            if not ok and reason:
                print(f"       reason: {reason}")
        failed += not shared_deadline(guard, repos["remarks"], homes[True], root)
    print(f"\n{len(cases) + 1 - failed}/{len(cases) + 1} passed ({len(process)} as hook processes) "
          f"in {time.monotonic() - start:.1f} s")
    if missing:
        print("FAIL the process cases lack: " + ", ".join(missing) + " (mark one with \"process\": true)")
    sys.exit(1 if failed or missing else 0)


if __name__ == "__main__":
    main()
