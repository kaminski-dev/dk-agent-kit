#!/usr/bin/env python3
"""Runs session-baseline.py as a real SessionStart hook against throwaway git repos.

`gh` and `docker` are stub scripts first on PATH: each answers from a canned
file in the stub directory, or fails when there is none, so no case reaches
GitHub or a Docker daemon. HOME is a temporary one that holds what bootstrap.sh
writes, so this machine's own setup reaches no case. The hook runs from a copy of
the kit, so this checkout's own state reaches no case either. The checks read the hook's stdout, which Claude
Code adds to the session's context.
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "..", "..", "plugins", "dk-guard", "scripts", "session-baseline.py")
DUE = os.path.join(HERE, "..", "..", "plugins", "dk", "skills", "post-deploy-check", "due")
with open(os.path.join(HERE, "..", "fixtures", "awaiting_verification.json")) as f:
    AWAITING = json.load(f)  # the issues dk:post-deploy-check's `due` reads too
OVERDUE = "post-deploy checks overdue: 6 (#11, #15, #16, #17, #18, #20); dk:post-deploy-check runs them"
DK_RUNS = os.path.join(HERE, "..", "..", "plugins", "dk-guard", "bin", "dk-runs")
BOOTSTRAP = os.path.join(HERE, "..", "..", "bootstrap.sh")
with open(os.path.join(HERE, "..", "..", "plugins", "dk-guard", "hooks", "hooks.json")) as f:
    HOOK_TIMEOUT = json.load(f)["hooks"]["SessionStart"][0]["hooks"][0]["timeout"]
FRAGMENT_FILE = os.path.join(HERE, "..", "..", "settings", "user.fragment.json")
with open(FRAGMENT_FILE) as f:
    FRAGMENT = json.load(f)

STUB = """#!/bin/sh
dir=$(dirname "$0")
echo "$*" >> "$dir/{name}.calls"
echo "${{GH_REPO-unset}}" >> "$dir/{name}.repos"
for key in "$1-$2" "$1"; do
  [ -f "$dir/{name}.$key.sleep" ] && touch "$dir/{name}.$key.sleeping" && sleep "$(cat "$dir/{name}.$key.sleep")"
  if [ -f "$dir/{name}.$key.out" ]; then cat "$dir/{name}.$key.out"; exit 0; fi
done
exit 1
"""
# The slow-gh case gives each git and gh call each budget in turn. A loaded machine can answer git too late for
# 1 s, so the case first checks that the hook reached gh with the branch it read: a run that did not says the
# machine was slow and moves to the next budget; a run that did checks the hook in full.
BUDGETS = (1, 5, 15)
SLACK = 10  # s a loaded machine may add to a hook run beyond its budget
# s a hook may take to exit once a 1 s budget for gh ran out; one that ignored it would wait out the 5 s default
AFTER_CUT = 3


def make_stubs(root, name, answers=None):
    """answers maps keys like 'gh pr-list' or 'docker ps' to stdout; a key ending ' sleep' to seconds."""
    path = os.path.join(root, name + "-bin")
    os.makedirs(path)
    for tool in ("gh", "docker"):
        script = os.path.join(path, tool)
        with open(script, "w") as f:
            f.write(STUB.format(name=tool))
        os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
    for key, out in (answers or {}).items():
        tool, args = key.split(" ", 1)
        suffix = "sleep" if args.endswith(" sleep") else "out"
        with open(os.path.join(path, f"{tool}.{args.removesuffix(' sleep')}.{suffix}"), "w") as f:
            f.write(out)
    zsh = os.path.join(path, "zsh")  # bootstrap.sh asks it for the alias names; a CI machine may have none
    with open(zsh, "w") as f:
        f.write("#!/bin/sh\necho dk-alias:g\n")
    os.chmod(zsh, 0o755)
    return path


def calls(stubs, tool):
    try:
        with open(os.path.join(stubs, f"{tool}.calls")) as f:
            return f.read()
    except FileNotFoundError:
        return ""


def make_repo(root, name, branch="main"):
    path = os.path.join(root, name)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", path]
    subprocess.run(["git", "-c", "init.defaultBranch=main", "init", "-q", path], check=True)
    with open(os.path.join(path, "README.md"), "w") as f:
        f.write("hi\n")
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "init"], check=True)
    if branch != "main":
        subprocess.run(git + ["checkout", "-q", "-b", branch], check=True)
    return path


def make_home(root, name, settings=FRAGMENT, aliases=True):
    """A HOME for the hook, set up as bootstrap.sh leaves it unless told otherwise; settings None writes no file."""
    home = os.path.join(root, name + "-home")
    os.makedirs(os.path.join(home, ".claude"))
    os.makedirs(os.path.join(home, ".config", "dk-agent-kit"))
    if settings is not None:
        with open(os.path.join(home, ".claude", "settings.json"), "w") as f:
            f.write(settings if isinstance(settings, str) else json.dumps(settings))
    if aliases:
        with open(os.path.join(home, ".config", "dk-agent-kit", "zsh-aliases"), "w") as f:
            f.write("# names\ng\n")
    return home


def make_kit(path):
    """The files of the kit the hook reads, at their places in a kit checkout; returns the hook's path there."""
    scripts = os.path.join(path, "plugins", "dk-guard", "scripts")
    os.makedirs(scripts)
    os.makedirs(os.path.join(path, "settings"))
    shutil.copy(FRAGMENT_FILE, os.path.join(path, "settings"))
    return shutil.copy(HOOK, scripts)


def within_a_budget(attempt):
    for budget in BUDGETS:
        if attempt(budget):
            return
    raise AssertionError(f"git never answered the hook inside {BUDGETS[-1]} s")


def run(cwd, stubs, raw=None, env=None, timeout=None, hook=None):
    """The hook's exit code and output, in zsh, with a HOME that lacks nothing unless env names another and from a
    kit that is no git checkout unless hook names another."""
    if hook is None:
        kit = os.path.join(os.path.dirname(stubs), "plain-kit")
        hook = os.path.join(kit, "plugins", "dk-guard", "scripts", "session-baseline.py")
        if not os.path.isfile(hook):
            make_kit(kit)
    env = dict(env or {})
    if "HOME" not in env:
        env["HOME"] = os.path.join(os.path.dirname(stubs), "current-home")
        if not os.path.isdir(env["HOME"]):
            make_home(os.path.dirname(stubs), "current")
    payload = {"session_id": "test", "cwd": cwd, "hook_event_name": "SessionStart", "source": "startup"}
    out = subprocess.run([sys.executable, "-I", hook], input=raw if raw is not None else json.dumps(payload),
                         capture_output=True, text=True, timeout=timeout,
                         env={"PATH": stubs + os.pathsep + os.environ["PATH"], "SHELL": "/bin/zsh", **env})
    return out.returncode, out.stdout, out.stderr


def case_primary_checkout_names_repo_and_branch(root):
    repo = make_repo(root, "acme")
    code, out, err = run(repo, make_stubs(root, "primary"))
    assert code == 0, (code, err)
    first = out.splitlines()[0]
    assert "acme" in first and "main" in first and "primary checkout" in first, out


def case_linked_worktree_with_uncommitted_changes(root):
    repo = make_repo(root, "wt-main")
    wt = os.path.join(root, "wt-main-19")
    subprocess.run(["git", "-C", repo, "worktree", "add", "-q", "-b", "feat/19-session-hooks", wt], check=True)
    with open(os.path.join(wt, "README.md"), "a") as f:
        f.write("more\n")
    with open(os.path.join(wt, "new.py"), "w") as f:
        f.write("x = 1\n")
    code, out, err = run(wt, make_stubs(root, "wt"))
    assert code == 0, (code, err)
    assert "feat/19-session-hooks" in out and f"worktree {wt}" in out and repo in out, out
    assert "uncommitted: 2 files" in out and "README.md" in out and "new.py" in out, out


def case_long_worktree_paths_are_kept_whole(root):
    deep = os.path.join(root, "a-rather-long-directory-name-" * 4)
    os.makedirs(deep)
    repo = make_repo(deep, "deep-main")
    wt = os.path.join(deep, "deep-main-19")
    subprocess.run(["git", "-C", repo, "worktree", "add", "-q", "-b", "feat/19-deep", wt], check=True)
    _, out, _ = run(wt, make_stubs(root, "deep"))
    assert f"worktree {wt}" in out and f"primary: {repo}" in out, out


def case_clean_tree_says_so(root):
    repo = make_repo(root, "clean")
    _, out, _ = run(repo, make_stubs(root, "clean"))
    assert "uncommitted: none" in out, out


def case_many_changes_stay_within_15_lines(root):
    repo = make_repo(root, "busy", "feat/7-busy")
    for i in range(40):
        with open(os.path.join(repo, f"f{i:02}.txt"), "w") as f:
            f.write("x\n")
    stubs = make_stubs(root, "busy", {
        "gh pr-list": json.dumps([{"number": 3, "title": "Busy", "url": "https://x/pull/3"}]),
        "gh issue-view": json.dumps({"number": 7, "title": "Busy", "state": "OPEN",
                                "labels": [{"name": f"label-{i}"} for i in range(30)]}),
        "docker ps": "".join(f"dk-pg-busy-{i}\t127.0.0.1:{5000 + i}->5432/tcp\n" for i in range(20)),
    })
    code, out, err = run(repo, stubs)
    assert code == 0, (code, err)
    assert 0 < len(out.splitlines()) <= 15, out
    assert "uncommitted: 40 files" in out, out


def add_worktrees(repo, count):
    for n in range(1, count + 1):
        subprocess.run(["git", "-C", repo, "worktree", "add", "-q", "-b", f"feat/{n}-x", f"{repo}-{n}"], check=True)
    return f"{repo}-1"


def case_five_linked_worktrees_point_to_dk_gc(root):
    wt = add_worktrees(make_repo(root, "five"), 5)
    code, out, err = run(wt, make_stubs(root, "five"))
    assert code == 0, (code, err)
    assert "5 linked worktrees; dk-gc --dry-run lists this repo's finished ones" in out, out


def case_four_linked_worktrees_say_nothing_about_them(root):
    repo = make_repo(root, "four")
    add_worktrees(repo, 4)
    _, out, _ = run(repo, make_stubs(root, "four"))
    assert out.startswith("four · main") and "linked worktrees" not in out and "dk-gc" not in out, out


def case_worktree_line_survives_a_full_baseline(root):
    repo = make_repo(root, "full", "feat/9-full")
    add_worktrees(repo, 6)
    for i in range(40):
        with open(os.path.join(repo, f"f{i:02}.txt"), "w") as f:
            f.write("x\n")
    stubs = make_stubs(root, "full", {
        "gh pr-list": json.dumps([{"number": 3, "title": "Full", "url": "https://x/pull/3"}]),
        "gh issue-view": json.dumps({"number": 9, "title": "Full", "state": "OPEN", "labels": []}),
        "docker ps": "".join(f"dk-pg-full-{i}\t127.0.0.1:{5000 + i}->5432/tcp\n" for i in range(20)),
    })
    _, out, _ = run(repo, stubs)
    assert len(out.splitlines()) <= 15 and "6 linked worktrees;" in out, out


def case_branch_issue_shows_pr_labels_and_its_databases(root):
    repo = make_repo(root, "linked", "feat/19-session-hooks")
    stubs = make_stubs(root, "linked", {
        "gh pr-list": json.dumps([{"number": 23, "title": "Session hooks", "url": "https://gh/pull/23"}]),
        "gh issue-view": json.dumps({"number": 19, "title": "Session hooks", "state": "OPEN",
                                     "labels": [{"name": "ready-for-agent"}, {"name": "enhancement"}]}),
        "docker ps": "dk-pg-linked-123-19\t127.0.0.1:55001->5432/tcp\n",
    })
    code, out, err = run(repo, stubs)
    assert code == 0, (code, err)
    assert "PR #23" in out and "https://gh/pull/23" in out, out
    assert "#19" in out and "ready-for-agent" in out and "enhancement" in out, out
    assert "dk-pg-linked-123-19" in out and "127.0.0.1:55001" in out, out
    assert "--head feat/19-session-hooks" in calls(stubs, "gh"), calls(stubs, "gh")
    docker = calls(stubs, "docker")
    assert f"label=dk.root={repo}" in docker and "label=dk.issue=19" in docker, docker


def case_a_forks_pr_from_a_branch_of_the_same_name_is_not_shown(root):
    repo = make_repo(root, "forked")
    fork = {"number": 31, "title": "From a fork", "url": "https://gh/pull/31", "isCrossRepository": True}
    own = {"number": 30, "title": "Own", "url": "https://gh/pull/30", "isCrossRepository": False}
    stubs = make_stubs(root, "forked", {"gh pr-list": json.dumps([fork, own])})
    _, out, _ = run(repo, stubs)
    assert "PR #30 open: Own" in out and "#31" not in out, out
    asked = calls(stubs, "gh")
    # gh cuts the list before the hook sees which PRs come from forks.
    assert "isCrossRepository" in asked and "--limit 100" in asked.split("pr list")[1].splitlines()[0], asked
    _, out, _ = run(repo, make_stubs(root, "forked-only", {"gh pr-list": json.dumps([fork])}))
    assert "PR: none open for this branch" in out and "#31" not in out, out


def case_gh_is_asked_about_origin_whatever_gh_repo_says(root):
    """An origin gh has to resolve itself, such as an ssh alias, gets no GH_REPO at all."""
    for name, origin, asked in (("pinned", "git@github.com:acme/app.git", "acme/app"),
                                ("aliased", "git@gh-work:acme/app.git", "unset")):
        repo = make_repo(root, name, "feat/7-pinned")
        subprocess.run(["git", "-C", repo, "remote", "add", "origin", origin], check=True)
        stubs = make_stubs(root, name, {"gh pr-list": "[]"})
        code, _, err = run(repo, stubs, env={"GH_REPO": "other/repo"})
        with open(os.path.join(stubs, "gh.repos")) as f:
            repos = f.read().split()
        # The branch's PR, its issue and the overdue checks.
        assert (code, err, repos) == (0, "", [asked] * 3), (name, code, err, repos)


def case_no_pr_and_no_database_say_so(root):
    repo = make_repo(root, "quiet", "fix/4-typo")
    stubs = make_stubs(root, "quiet", {"gh pr-list": "[]", "docker ps": "",
                                       "gh issue-view": json.dumps({"number": 4, "title": "Typo", "state": "OPEN",
                                                                    "labels": []})})
    _, out, _ = run(repo, stubs)
    assert "PR: none open" in out and "dk-pg: none running for #4" in out and "#4" in out, out


def case_failing_gh_and_docker_are_left_out(root):
    repo = make_repo(root, "offline", "feat/5-offline")
    code, out, err = run(repo, make_stubs(root, "offline"))
    assert code == 0 and err == "", (code, err)
    assert "PR" not in out and "dk-pg" not in out and "#5" not in out, out
    assert out.startswith("offline · feat/5-offline"), out


def case_branch_without_issue_skips_issue_and_databases(root):
    repo = make_repo(root, "no-issue")
    stubs = make_stubs(root, "no-issue", {"gh pr-list": "[]"})
    _, out, _ = run(repo, stubs)
    assert "issue view" not in calls(stubs, "gh") and calls(stubs, "docker") == "", (calls(stubs, "gh"), out)


def case_slow_gh_is_cut_off(root):
    def attempt(budget):
        name = f"slow-{budget}"
        repo = make_repo(root, name, "feat/6-slow")
        stubs = make_stubs(root, name, {"gh pr-list sleep": "30", "gh pr-list": "[]"})
        limit = 4 * budget + SLACK  # rev-parse, branch and status run one after another before gh, each on the budget
        try:
            code, out, _ = run(repo, stubs, env={"DK_BASELINE_TIMEOUT": str(budget)}, timeout=limit)
        except subprocess.TimeoutExpired:
            raise AssertionError(f"hook waited over {limit} s for gh") from None
        sleeping = os.path.join(stubs, "gh.pr-list.sleeping")
        if "pr list --head feat/6-slow " not in calls(stubs, "gh") or not os.path.exists(sleeping):
            return False
        cut = time.time() - os.stat(sleeping).st_mtime
        # The later budgets are as long as the default, so only the first shows a hook that ignores them.
        bound = budget + (AFTER_CUT if budget == BUDGETS[0] else SLACK)
        assert cut < bound, f"hook exited {cut:.1f} s after gh started, on a {budget} s budget"
        assert code == 0 and out.startswith(f"{name} · feat/6-slow") and "PR" not in out, out
        return True
    within_a_budget(attempt)


def case_slow_status_leaves_no_index_lock(root):
    """git holds the index lock while it asks a submodule for its changes, here behind a filter that hangs."""
    def attempt(budget):
        name = f"locked-{budget}"
        module, repo = make_repo(root, f"{name}-module"), make_repo(root, name)
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "protocol.file.allow=always", "-C", repo]
        subprocess.run(git + ["submodule", "--quiet", "add", module, "sub"], check=True)
        subprocess.run(git + ["commit", "-q", "-m", "submodule"], check=True)
        started, release = os.path.join(root, f"{name}-started"), os.path.join(root, f"{name}-release")
        with open(os.path.join(repo, ".git", "modules", "sub", "info", "attributes"), "w") as f:
            f.write("* filter=slow\n")
        subprocess.run(["git", "-C", os.path.join(repo, "sub"), "config", "filter.slow.clean",
                        f"touch '{started}'; for i in $(seq 600); do [ -e '{release}' ] && break; sleep 0.1; done; cat"],
                       check=True)
        os.utime(os.path.join(repo, "sub", "README.md"), (1, 1))  # so status has to run the filter
        try:
            code, out, err = run(repo, make_stubs(root, name), env={"DK_BASELINE_TIMEOUT": str(budget)})
            if not os.path.exists(started) or not out:
                return False
            assert (code, err) == (0, "") and "uncommitted" not in out, (code, out, err)
            assert not os.path.exists(os.path.join(repo, ".git", "index.lock")), "index.lock is left behind"
            done = subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "next"], capture_output=True, text=True)
            assert done.returncode == 0, done
        finally:
            open(release, "w").close()
        return True
    within_a_budget(attempt)


def case_unreadable_timeout_falls_back_to_the_default(root):
    repo = make_repo(root, "timeout", "feat/8-timeout")
    stubs = make_stubs(root, "timeout", {"gh pr-list": "[]"})
    code, out, err = run(repo, stubs, env={"DK_BASELINE_TIMEOUT": "soon"})
    assert code == 0 and err == "", (code, err)
    assert out.startswith("timeout · feat/8-timeout") and "PR: none open" in out, out


def awaiting(*numbers):
    return json.dumps([i for i in AWAITING if i["number"] in numbers] if numbers else AWAITING)


def case_overdue_post_deploy_checks_are_listed(root):
    repo = make_repo(root, "overdue")
    stubs = make_stubs(root, "overdue", {"gh issue-list": awaiting()})
    code, out, err = run(repo, stubs)
    assert code == 0, (code, err)
    assert OVERDUE in out.splitlines(), out
    assert "issue list --state open --label awaiting-verification" in calls(stubs, "gh"), calls(stubs, "gh")


def case_no_overdue_check_says_nothing(root):
    repo = make_repo(root, "on-time")
    stubs = make_stubs(root, "on-time", {"gh issue-list": awaiting(12, 13, 14)})
    _, out, _ = run(repo, stubs)
    assert out.startswith("on-time · main") and "overdue" not in out, out


def case_unreadable_issue_list_is_left_out(root):
    repo = make_repo(root, "garbled")
    for name, answer in (("garbled", "not json"), ("garbled-shape", json.dumps({"number": 1})),
                         ("garbled-items", json.dumps([{"number": 3, "comments": "x"}, 7]))):
        code, out, err = run(repo, make_stubs(root, name, {"gh issue-list": answer}))
        assert code == 0 and err == "" and out.startswith("garbled · main"), (name, code, out, err)
        assert "overdue" not in out, (name, out)


def case_overdue_line_survives_a_full_baseline(root):
    repo = make_repo(root, "crowded", "feat/9-crowded")
    add_worktrees(repo, 6)
    for i in range(40):
        with open(os.path.join(repo, f"f{i:02}.txt"), "w") as f:
            f.write("x\n")
    stubs = make_stubs(root, "crowded", {
        "gh pr-list": json.dumps([{"number": 3, "title": "Full", "url": "https://x/pull/3"}]),
        "gh issue-view": json.dumps({"number": 9, "title": "Full", "state": "OPEN", "labels": []}),
        "gh issue-list": awaiting(),
        "docker ps": "".join(f"dk-pg-crowded-{i}\t127.0.0.1:{5000 + i}->5432/tcp\n" for i in range(20)),
    })
    _, out, _ = run(repo, stubs)
    lines = out.splitlines()
    assert len(lines) <= 15 and OVERDUE in lines and "6 linked worktrees;" in out, out
    assert "PR #3" in out and "issue #9" in out and "dk-pg #9: … 17 more" in out, out


def case_baseline_and_due_agree_on_what_is_overdue(root):
    """dk:post-deploy-check's `due` reads the same due-date form; both name the same overdue issues."""
    repo = make_repo(root, "agree")
    subprocess.run(["git", "-C", repo, "remote", "add", "origin", "git@github.com:acme/app.git"], check=True)
    stubs = make_stubs(root, "agree", {"gh issue-list": awaiting()})
    due = subprocess.run([sys.executable, "-I", DUE], cwd=repo, capture_output=True, text=True,
                         env={"PATH": stubs + os.pathsep + os.environ["PATH"], "HOME": os.environ["HOME"]})
    assert due.returncode == 0, due
    listed = {line.split()[0] for line in due.stdout.splitlines() if line.endswith(" overdue")}
    _, out, _ = run(repo, stubs)
    line = next((line for line in out.splitlines() if line.startswith("post-deploy checks overdue: ")), "")
    named = set(re.findall(r"#\d+", line.partition("(")[2].partition(")")[0]))
    assert listed and listed == named, (due.stdout, out)


def dk_repo(root, name, docs=("workflow.md", "verify.md"), sessions=True):
    """A repo set up for dk, with origin on GitHub, its own Claude config directory and run record."""
    repo = make_repo(root, name)
    subprocess.run(["git", "-C", repo, "remote", "add", "origin", f"git@github.com:acme/{name}.git"], check=True)
    os.makedirs(os.path.join(repo, "docs", "agents"))
    for doc in docs:
        with open(os.path.join(repo, "docs", "agents", doc), "w") as f:
            f.write("x\n")
    config = os.path.join(root, name + "-config")
    os.makedirs(os.path.join(config, "projects"))
    if sessions:  # Claude Code files transcripts under the launch directory, every other character a dash
        os.makedirs(os.path.join(config, "projects", re.sub(r"[^A-Za-z0-9]", "-", repo) + "-12"))
    env = {"CLAUDE_CONFIG_DIR": config, "DK_RUNS_FILE": os.path.join(root, name + "-runs.jsonl")}
    return repo, env


def record(env, repo, skill, days_ago, outcome="clean"):
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days_ago * 86400))
    with open(env["DK_RUNS_FILE"], "a") as f:
        f.write(json.dumps({"at": at, "repo": repo, "skill": skill, "outcome": outcome}) + "\n")
    return at[:10]


def case_monthly_run_past_35_days_is_named(root):
    repo, env = dk_repo(root, "stale")
    last = record(env, "acme/stale", "retro", 40)
    record(env, "acme/stale", "verify-doc-check", 10)
    record(env, "acme/other", "retro", 1)
    code, out, err = run(repo, make_stubs(root, "stale"), env=env)
    assert code == 0, (code, err)
    assert f"monthly runs due: /dk:retro (last {last}, 40 days ago); dk-runs lists the last runs" in out.splitlines(), out


def case_monthly_runs_never_recorded_are_named(root):
    repo, env = dk_repo(root, "fresh")
    _, out, _ = run(repo, make_stubs(root, "fresh"), env=env)
    assert ("monthly runs due: /dk:retro (none recorded), /dk:verify-doc-check (none recorded); "
            "dk-runs lists the last runs") in out.splitlines(), out


def case_monthly_runs_inside_35_days_say_nothing(root):
    repo, env = dk_repo(root, "recent")
    record(env, "acme/recent", "retro", 34)
    record(env, "acme/recent", "verify-doc-check", 0, "blocked")
    _, out, _ = run(repo, make_stubs(root, "recent"), env=env)
    assert out.startswith("recent · main") and "monthly" not in out, out


def case_monthly_run_needs_what_it_reads(root):
    """No verify doc: no doc check due. No sessions, or no dk setup: no retro due."""
    for name, docs, sessions in (("bare", (), True), ("no-sessions", ("workflow.md",), False),
                                 ("no-verify-doc", ("workflow.md",), True)):
        repo, env = dk_repo(root, name, docs, sessions)
        _, out, _ = run(repo, make_stubs(root, name), env=env)
        if name == "no-verify-doc":
            assert "monthly runs due: /dk:retro (none recorded); " in out and "verify-doc-check" not in out, out
        else:
            assert "monthly" not in out, (name, out)


def case_config_without_projects_still_names_the_doc_check(root):
    repo, env = dk_repo(root, "no-projects", sessions=False)
    os.rmdir(os.path.join(env["CLAUDE_CONFIG_DIR"], "projects"))
    _, out, _ = run(repo, make_stubs(root, "no-projects"), env=env)
    assert "monthly runs due: /dk:verify-doc-check (none recorded); " in out and "retro" not in out, out


def case_a_run_dk_runs_records_settles_the_line(root):
    repo, env = dk_repo(root, "recorded")
    for skill in ("retro", "verify-doc-check"):
        done = subprocess.run([sys.executable, "-I", DK_RUNS, "record", skill, "clean"], cwd=repo,
                              capture_output=True, text=True, env={**os.environ, **env})
        assert done.returncode == 0, done
    _, out, _ = run(repo, make_stubs(root, "recorded"), env=env)
    assert "monthly" not in out, out


def case_unreadable_run_record_lines_are_skipped(root):
    repo, env = dk_repo(root, "torn")
    record(env, "acme/torn", "retro", 1)
    record(env, "acme/torn", "verify-doc-check", 1)
    with open(env["DK_RUNS_FILE"], "a") as f:
        f.write('{"at": "yesterday", "repo": "acme/torn", "skill": "retro"}\n[1]\n{"torn\n')
    code, out, err = run(repo, make_stubs(root, "torn"), env=env)
    assert code == 0 and err == "" and out.startswith("torn · main") and "monthly" not in out, (out, err)


def case_a_run_record_it_cannot_read_is_named(root):
    """A record that exists but cannot be read would hide every due run, so the line says so instead."""
    repo, env = dk_repo(root, "locked")
    record(env, "acme/locked", "retro", 1)
    os.chmod(env["DK_RUNS_FILE"], 0)
    code, out, err = run(repo, make_stubs(root, "locked"), env=env)
    assert code == 0 and err == "" and out.startswith("locked · main"), (out, err)
    assert "monthly runs: cannot read the run record; dk-runs says why" in out.splitlines(), out


def setup_line(out):
    return next((line for line in out.splitlines() if line.startswith("dk-agent-kit setup behind")), None)


def case_missing_alias_list_is_named(root):
    repo = make_repo(root, "no-aliases")
    home = make_home(root, "no-aliases", aliases=False)
    stubs = make_stubs(root, "no-aliases")
    code, out, err = run(repo, stubs, env={"HOME": home})
    assert code == 0 and err == "", (code, err)
    assert setup_line(out) == "dk-agent-kit setup behind, run its ./bootstrap.sh: zsh alias list", out
    _, out, _ = run(repo, stubs, env={"HOME": home, "SHELL": "/bin/bash"})
    assert out.startswith("no-aliases · main") and setup_line(out) is None, out
    # with no zsh on PATH bootstrap.sh writes no list, so the line would never go away
    os.unlink(os.path.join(stubs, "zsh"))
    os.symlink(shutil.which("git"), os.path.join(stubs, "git"))
    _, out, _ = run(repo, stubs, env={"HOME": home, "PATH": stubs})
    assert out.startswith("no-aliases · main") and setup_line(out) is None, out


def without(*path):
    """The fragment without one key, or without one entry of an array."""
    settings = json.loads(json.dumps(FRAGMENT))
    node = settings
    for key in path[:-1]:
        node = node[key]
    if isinstance(node, list):
        node.remove(path[-1])
    else:
        del node[path[-1]]
    return settings


def case_settings_behind_the_fragment_are_named(root):
    repo = make_repo(root, "behind")
    keys = list(FRAGMENT)
    everything = f"{', '.join(keys[:3])} and {len(keys) - 3} more"
    for n, (settings, named) in enumerate((
            (without("permissions", "allow", "Bash(dk-comment-review *)"), "permissions.allow Bash(dk-comment-review *)"),
            (without("attribution"), "attribution"),
            (without("attribution", "pr"), "attribution.pr"),
            # bootstrap.sh lets a scalar of the fragment win over the settings' own
            ({**FRAGMENT, "attribution": {"pr": "By hand"}}, "attribution.pr"),
            ({}, everything),
            (None, everything))):
        home = make_home(root, f"behind-{n}", settings)
        code, out, err = run(repo, make_stubs(root, f"behind-{n}"), env={"HOME": home})
        assert code == 0 and err == "", (code, err)
        assert setup_line(out) == f"dk-agent-kit setup behind, run its ./bootstrap.sh: {named}", (named, out)


def case_setup_line_fits_and_keeps_its_count(root):
    """Long rules are cut one by one, so the count behind the third survives the baseline's line limit."""
    repo = make_repo(root, "long-rules")
    settings = without("autoMode", "hard_deny", FRAGMENT["autoMode"]["hard_deny"][1])
    settings["autoMode"]["allow"] = []
    settings["permissions"]["ask"] = []
    lost = 1 + len(FRAGMENT["autoMode"]["allow"]) + len(FRAGMENT["permissions"]["ask"])
    home = make_home(root, "long-rules", settings, aliases=False)
    _, out, _ = run(repo, make_stubs(root, "long-rules"), env={"HOME": home})
    line = setup_line(out)
    assert line and "zsh alias list, permissions.ask Bash(git clean *)" in line, out
    assert len(line) <= 200 and line.endswith(f" and {lost + 1 - 3} more"), (lost, line)
    settings = without("autoMode", "hard_deny", FRAGMENT["autoMode"]["hard_deny"][1])
    settings["autoMode"].pop("allow")
    settings["autoMode"]["hard_deny"] = []
    home = make_home(root, "long-prose", settings)
    _, out, _ = run(repo, make_stubs(root, "long-prose"), env={"HOME": home})
    line = setup_line(out)
    assert line and len(line) <= 200 and "autoMode.hard_deny Never run docker" in line, out
    assert line.endswith(f" and {1 + len(FRAGMENT['autoMode']['hard_deny']) - 3} more"), out


def full_repo(root, name):
    """A repo and stubs whose baseline has every line but those on the kit, and more changed files than fit."""
    repo = make_repo(root, name, f"feat/9-{name}")
    add_worktrees(repo, 6)
    os.makedirs(os.path.join(repo, "docs", "agents"))
    with open(os.path.join(repo, "docs", "agents", "verify.md"), "w") as f:
        f.write("x\n")
    for i in range(40):
        with open(os.path.join(repo, f"f{i:02}.txt"), "w") as f:
            f.write("x\n")
    stubs = make_stubs(root, name, {
        "gh pr-list": json.dumps([{"number": 3, "title": "Full", "url": "https://x/pull/3"}]),
        "gh issue-view": json.dumps({"number": 9, "title": "Full", "state": "OPEN", "labels": []}),
        "gh issue-list": awaiting(),
        "docker ps": "".join(f"dk-pg-{name}-{i}\t127.0.0.1:{5000 + i}->5432/tcp\n" for i in range(20)),
    })
    return repo, stubs


def case_setup_line_survives_a_full_baseline(root):
    repo, stubs = full_repo(root, "packed")
    _, out, _ = run(repo, stubs, env={"HOME": make_home(root, "packed", {}, aliases=False)})
    assert len(out.splitlines()) == 15 and setup_line(out), out
    assert OVERDUE in out and "monthly runs due" in out and "dk-pg #9: … 17 more" in out, out


def case_plugin_outside_a_kit_checkout_skips_the_setup_line(root):
    """A copy where Claude Code caches an installed plugin: no settings/ or bootstrap.sh three levels up."""
    repo = make_repo(root, "cached")
    scripts = os.path.join(root, "cache", "dk-agent-kit", "dk-guard", "004ec708e037", "scripts")
    os.makedirs(scripts)
    hook = shutil.copy(HOOK, scripts)
    code, out, err = run(repo, make_stubs(root, "cached"), hook=hook,
                         env={"HOME": make_home(root, "cached", {}, aliases=False)})
    assert (code, out, err) == (0, "cached · main · primary checkout\nuncommitted: none\n", ""), (code, out, err)


def case_settings_that_are_not_json_skip_the_setup_line(root):
    repo = make_repo(root, "broken")
    for n, settings in enumerate(('{"env": ', "")):
        home = make_home(root, f"broken-{n}", settings, aliases=False)
        code, out, err = run(repo, make_stubs(root, f"broken-{n}"), env={"HOME": home})
        assert (code, out, err) == (0, "broken · main · primary checkout\nuncommitted: none\n", ""), (code, out, err)


def case_setup_line_agrees_with_bootstrap(root):
    """The line shows before a real `bootstrap.sh --apply` and is gone after it, private overlay included."""
    repo = make_repo(root, "agreed")
    overlay = {"env": {"BASH_MAX_TIMEOUT_MS": "3600000"}, "autoMode": {"environment": ["a client's line"]}}
    for n, (settings, private) in enumerate((
            (None, None),
            ({"model": "opus", "permissions": {"allow": ["Bash(npm test)", "Bash(git push)"]}}, None),
            ({**FRAGMENT, "attribution": None, "env": {"BASH_MAX_TIMEOUT_MS": "1"}}, overlay))):
        home = make_home(root, f"agreed-{n}", settings, aliases=False)
        if private:
            with open(os.path.join(home, ".config", "dk-agent-kit", "private.json"), "w") as f:
                json.dump(private, f)
        stubs = make_stubs(root, f"agreed-{n}")
        with open(os.path.join(stubs, "claude"), "w") as f:
            f.write("#!/bin/sh\n[ \"$1\" = mcp ] && echo 'No MCP server named \"playwright\"' && exit 1\nexit 0\n")
        os.chmod(os.path.join(stubs, "claude"), 0o755)
        env = {"HOME": home}
        _, out, _ = run(repo, stubs, env=env)
        assert "zsh alias list" in (setup_line(out) or ""), (n, out)
        done = subprocess.run([BOOTSTRAP, "--apply"], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              env={"PATH": stubs + os.pathsep + os.environ["PATH"], **env})
        assert done.returncode == 0, done
        _, out, _ = run(repo, stubs, env=env)
        assert out == "agreed · main · primary checkout\nuncommitted: none\n", (n, out)


def case_setup_line_reads_the_paths_bootstrap_writes(root):
    """CLAUDE_SETTINGS, CLAUDE_CONFIG_DIR and DK_PRIVATE_SETTINGS move the files bootstrap.sh writes."""
    repo = make_repo(root, "moved")
    stubs = make_stubs(root, "moved")
    behind, current = make_home(root, "moved-behind", without("attribution")), make_home(root, "moved-current")
    moved = {"CLAUDE_SETTINGS": os.path.join(current, ".claude", "settings.json")}
    _, out, _ = run(repo, stubs, env={"HOME": behind, **moved})
    assert out.startswith("moved · main") and setup_line(out) is None, out
    _, out, _ = run(repo, stubs, env={"HOME": behind, "CLAUDE_CONFIG_DIR": os.path.join(current, ".claude")})
    assert out.startswith("moved · main") and setup_line(out) is None, out
    _, out, _ = run(repo, stubs, env={"HOME": current, "CLAUDE_CONFIG_DIR": os.path.join(behind, ".claude")})
    assert (setup_line(out) or "").endswith(": attribution"), out
    private = os.path.join(root, "moved-private.json")
    with open(private, "w") as f:
        json.dump({"attribution": {"pr": "Mine"}}, f)
    _, out, _ = run(repo, stubs, env={"HOME": current, "DK_PRIVATE_SETTINGS": private})
    assert (setup_line(out) or "").endswith(": attribution.pr"), out


def kit_checkout(root, name, behind=0, branch=None):
    """A clone of a kit whose origin gained `behind` commits since, fetched, on main or on a branch of its own; the
    clone's path, its origin's and the hook's in the clone."""
    origin, kit = os.path.join(root, name + "-origin"), os.path.join(root, name + "-kit")
    make_kit(origin)
    make_repo(root, name + "-origin")
    subprocess.run(["git", "clone", "-q", origin, kit], check=True)
    if branch:
        subprocess.run(["git", "-C", kit, "checkout", "-q", "-b", branch], check=True)
        commit(kit, 1)
    commit(origin, behind)
    subprocess.run(["git", "-C", kit, "fetch", "-q"], check=True)
    return kit, origin, os.path.join(kit, "plugins", "dk-guard", "scripts", "session-baseline.py")


def commit(repo, count):
    for _ in range(count):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", repo, "commit", "-q",
                        "--allow-empty", "-m", f"more in {repo}"], check=True)


def kit_line(out):
    return next((line for line in out.splitlines() if "/reload-plugins" in line), None)


def case_kit_checkout_behind_its_origin_is_named(root):
    repo = make_repo(root, "stale-kit")
    kit, _, hook = kit_checkout(root, "stale-kit", behind=2)
    home = make_home(root, "stale-kit", without("attribution"))
    code, out, err = run(repo, make_stubs(root, "stale-kit"), env={"HOME": home}, hook=hook)
    assert code == 0 and err == "", (code, err)
    assert out.splitlines()[-2:] == [
        "dk-agent-kit setup behind, run its ./bootstrap.sh: attribution",
        f"dk-agent-kit checkout is 2 commits behind origin/main: git -C {kit} pull --ff-only, then /reload-plugins",
    ], out


def case_level_kit_checkout_says_nothing(root):
    repo = make_repo(root, "level-kit")
    _, _, hook = kit_checkout(root, "level-kit")
    code, out, err = run(repo, make_stubs(root, "level-kit"), hook=hook)
    assert (code, out, err) == (0, "level-kit · main · primary checkout\nuncommitted: none\n", ""), (code, out, err)


def case_kit_checkout_on_a_branch_is_measured_against_origin_main(root):
    repo = make_repo(root, "branch-kit")
    kit, _, hook = kit_checkout(root, "branch-kit", behind=1, branch="feat/1-x")
    subprocess.run(["git", "-C", kit, "branch", "-q", "-f", "main", "origin/main"], check=True)
    _, out, _ = run(repo, make_stubs(root, "branch-kit"), hook=hook)
    assert "checkout is 1 commit behind origin/main: " in (kit_line(out) or ""), out


def case_kit_outside_a_readable_checkout_says_nothing(root):
    """No checkout of its own though a stale one surrounds it, one without an origin, one git cannot read."""
    repo = make_repo(root, "no-kit")
    kit, _, _ = kit_checkout(root, "no-kit", behind=1)
    inside = make_kit(os.path.join(kit, "cache"))
    lone, _, lone_hook = kit_checkout(root, "lone", behind=1)
    subprocess.run(["git", "-C", lone, "remote", "remove", "origin"], check=True)
    broken, _, broken_hook = kit_checkout(root, "broken", behind=1)
    os.unlink(os.path.join(broken, ".git", "HEAD"))
    for n, hook in enumerate((inside, lone_hook, broken_hook)):
        code, out, err = run(repo, make_stubs(root, f"no-kit-{n}"), hook=hook)
        assert (code, out, err) == (0, "no-kit · main · primary checkout\nuncommitted: none\n", ""), (n, code, out, err)


def case_kit_line_survives_a_full_baseline(root):
    """Last of the 15 lines, and whole where the checkout's path alone passes the length other lines are cut at."""
    repo, stubs = full_repo(root, "brimful")
    deep = os.path.join(root, *["a-long-directory-name-for-the-kit-" * 4] * 2)
    os.makedirs(deep)
    kit, _, hook = kit_checkout(deep, "brimful", behind=2)
    _, out, _ = run(repo, stubs, env={"HOME": make_home(root, "brimful", {}, aliases=False)}, hook=hook)
    lines = out.splitlines()
    assert len(lines) == 15 and setup_line(out) == lines[-2] and OVERDUE in lines, out
    assert "monthly runs due" in out and "dk-pg #9: … 17 more" in out and "uncommitted: 41 files" in lines, out
    assert lines[-1] == ("dk-agent-kit checkout is 2 commits behind origin/main: "
                         f"git -C {kit} pull --ff-only, then /reload-plugins"), out


def watch_fetches(kit, origin):
    """Logs each fetch the origin serves the kit, and keeps it waiting while the hold file exists; both paths."""
    log, hold, serve = origin + ".fetches", origin + ".hold", origin + ".serve"
    with open(serve, "w") as f:
        f.write(f"#!/bin/sh\necho started >> '{log}'\nwhile [ -e '{hold}' ]; do sleep 0.1; done\n"
                'exec git-upload-pack "$@"\n')
    os.chmod(serve, 0o755)
    subprocess.run(["git", "-C", kit, "config", "remote.origin.uploadpack", serve], check=True)
    return log, hold


def last_fetch(kit, minutes_ago):
    at = time.time() - minutes_ago * 60
    os.utime(os.path.join(kit, ".git", "FETCH_HEAD"), (at, at))


def wait_until(done, what):
    deadline = time.monotonic() + 30
    while not done():
        assert time.monotonic() < deadline, f"not within 30 s: {what}"
        time.sleep(0.05)


def fetched(kit, origin):
    kit_ref, origin_head = (subprocess.run(["git", "-C", repo, "rev-parse", ref], capture_output=True,
                                           text=True).stdout for repo, ref in ((kit, "origin/main"), (origin, "main")))
    return kit_ref == origin_head


def case_kit_is_fetched_when_the_last_fetch_is_over_an_hour_old(root):
    """The young record runs first, so a fetch it started would be in the log by the time the old one's is done."""
    repo = make_repo(root, "fetch-kit")
    stubs = make_stubs(root, "fetch-kit")
    kit, origin, hook = kit_checkout(root, "fetch-kit")
    commit(origin, 2)
    log, _ = watch_fetches(kit, origin)
    for minutes in (55, 65):
        last_fetch(kit, minutes)
        code, out, err = run(repo, stubs, hook=hook)
        assert (code, err, kit_line(out)) == (0, "", None), (minutes, code, out, err)
    wait_until(lambda: fetched(kit, origin), "the fetch the old record starts")
    with open(log) as f:
        assert f.read() == "started\n"
    _, out, _ = run(repo, stubs, hook=hook)
    assert "checkout is 2 commits behind origin/main: " in (kit_line(out) or ""), out


def case_kit_never_fetched_since_its_clone_is_fetched(root):
    repo = make_repo(root, "cloned-kit")
    kit, origin, hook = kit_checkout(root, "cloned-kit")
    os.unlink(os.path.join(kit, ".git", "FETCH_HEAD"))
    commit(origin, 1)
    run(repo, make_stubs(root, "cloned-kit"), hook=hook)
    wait_until(lambda: fetched(kit, origin), "the fetch of a kit with no record of one")


def case_kit_without_its_origin_main_ref_is_fetched(root):
    repo = make_repo(root, "refless-kit")
    kit, origin, hook = kit_checkout(root, "refless-kit")
    subprocess.run(["git", "-C", kit, "update-ref", "-d", "refs/remotes/origin/main"], check=True)
    last_fetch(kit, 65)
    code, out, err = run(repo, make_stubs(root, "refless-kit"), hook=hook)
    assert (code, kit_line(out), err) == (0, None, ""), (code, out, err)
    wait_until(lambda: fetched(kit, origin), "the fetch that brings the ref back")


def case_kit_whose_origin_is_gone_says_nothing(root):
    repo = make_repo(root, "orphan-kit")
    kit, _, hook = kit_checkout(root, "orphan-kit", behind=2)
    subprocess.run(["git", "-C", kit, "config", "--remove-section", "remote.origin"], check=True)
    code, out, err = run(repo, make_stubs(root, "orphan-kit"), hook=hook)
    assert (code, kit_line(out), err) == (0, None, ""), (code, out, err)


def case_kit_is_read_past_a_git_dir_of_the_session(root):
    """With GIT_DIR in the session's environment, `git -C <kit>` still reads the session's repository."""
    repo = make_repo(root, "exported-git-dir")
    kit, origin, hook = kit_checkout(root, "exported-git-dir", behind=2)
    commit(origin, 1)
    last_fetch(kit, 65)
    code, out, err = run(repo, make_stubs(root, "exported-git-dir"), hook=hook,
                         env={"GIT_DIR": os.path.join(repo, ".git"), "GIT_WORK_TREE": repo})
    assert code == 0 and err == "" and "is 2 commits behind" in (kit_line(out) or ""), (code, out, err)
    wait_until(lambda: fetched(kit, origin), "the fetch in the kit")


def case_a_fetch_that_hangs_holds_nothing_up(root):
    """The hook is done while the fetch still hangs, with the line on the ref as it was, and leaves the fetch alive;
    the next session starts no second one beside it."""
    repo = make_repo(root, "hung-kit")
    kit, origin, hook = kit_checkout(root, "hung-kit", behind=2)
    commit(origin, 1)
    log, hold = watch_fetches(kit, origin)
    open(hold, "w").close()
    last_fetch(kit, 65)
    stubs = make_stubs(root, "hung-kit")
    try:
        code, out, err = run(repo, stubs, hook=hook, timeout=HOOK_TIMEOUT)
        assert code == 0 and err == "" and "is 2 commits behind" in (kit_line(out) or ""), (code, out, err)
        wait_until(lambda: os.path.exists(log), "the start of the fetch")
        run(repo, stubs, hook=hook, timeout=HOOK_TIMEOUT)
        assert not fetched(kit, origin)
    finally:
        os.unlink(hold)
    wait_until(lambda: fetched(kit, origin), "the end of the released fetch")
    with open(log) as f:
        assert f.read() == "started\n"


def case_unexpected_payload_is_silent(root):
    repo = make_repo(root, "payload")
    stubs = make_stubs(root, "payload")
    assert run(repo, stubs, raw="not json") == (0, "", "")
    assert run(repo, stubs, raw='["a list"]') == (0, "", "")


def case_outside_a_repo_is_silent(root):
    plain = os.path.join(root, "plain")
    os.makedirs(plain)
    assert run(plain, make_stubs(root, "plain")) == (0, "", "")


CASES = [v for k, v in sorted(globals().items()) if k.startswith("case_")]


def main():
    failed = 0
    with tempfile.TemporaryDirectory() as root:
        root = os.path.realpath(root)
        for case in CASES:
            try:
                case(root)
                print(f"ok   {case.__name__[5:]}")
            except Exception as e:
                failed += 1
                print(f"FAIL {case.__name__[5:]}: {e!r}")
    print(f"\n{len(CASES) - failed}/{len(CASES)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
