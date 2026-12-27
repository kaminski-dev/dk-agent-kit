#!/usr/bin/env python3
"""Runs push-gate.py as a real PreToolUse hook against throwaway git repos.

Each case builds a main checkout with a linked worktree, the way sessions run:
the session's cwd is the clean main checkout and the agent pushes from the
worktree (`cd <worktree> && git push`). The case checks what the hook prints
(a deny with the gate's last lines, a user-only message, or nothing) and
whether the worktree's gate ran.
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "..", "..", "plugins", "dk-guard", "scripts", "push-gate.py")
HOOKS_JSON = os.path.join(HERE, "..", "..", "plugins", "dk-guard", "hooks", "hooks.json")
DK_GATE = os.path.join(HERE, "..", "..", "plugins", "dk-guard", "bin", "dk-gate")
# The gate cache of the case this process runs, set by run_case, so no case reads or writes the real one under
# ~/.claude. One per case: the slots are counted in it, so cases that shared one would wait for each other.
CACHE = None
WORKERS = 4

PASS = "#!/bin/sh\necho 'lint ok'\ntouch .gate-ran\n"
FAIL = ("#!/bin/sh\ntouch .gate-ran\necho 'first line, scrolled away'\n"
        "for i in $(seq 1 60); do echo \"noise $i\"; done\n"
        "echo 'src/a.ts(3,1): error TS2304: Cannot find name foo' >&2\nexit 1\n")
# The timeout case gives the gate each budget in turn. A loaded machine can start a gate too late to print its
# first line inside 1 s, so the fixture touches .started after that line: a run without it says the machine
# was slow and moves to the next budget; a run with it checks the hook in full.
BUDGETS = (1, 5, 15)


def git(path, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", path, *args],
                   check=True, capture_output=True)


def write_gate(repo, gate):
    path = os.path.join(repo, ".claude", "gate.sh")
    with open(path, "w") as f:
        f.write(gate)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


def make_checkout(root, name, worktree_gate=None):
    """A main checkout on main, whose committed gate passes, and a linked worktree on feat/<name>, whose gate is
    `worktree_gate` (None: the worktree has no gate). Returns (main checkout, worktree)."""
    main = os.path.join(root, name)
    subprocess.run(["git", "init", "-q", "-b", "main", main], check=True)
    os.makedirs(os.path.join(main, ".claude"))
    with open(os.path.join(main, ".gitignore"), "w") as f:
        f.write(".gate-ran\n")
    write_gate(main, PASS)
    git(main, "add", "-A")
    git(main, "commit", "-q", "-m", "init")
    wt = os.path.join(root, name + "-1")
    git(main, "worktree", "add", "-q", wt, "-b", f"feat/{name}")
    if worktree_gate is None:
        git(wt, "rm", "-q", ".claude/gate.sh")
    else:
        write_gate(wt, worktree_gate)
        git(wt, "add", "-A")
    git(wt, "commit", "-q", "--allow-empty", "-m", "work")
    return main, wt


def run(cwd, command, env=None, tool="Bash"):
    payload = {"session_id": "test", "cwd": cwd, "hook_event_name": "PreToolUse", "tool_name": tool,
               "tool_input": {"command": command}}
    out = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(payload),
                         capture_output=True, text=True,
                         env={"PATH": os.environ["PATH"], "DK_GATE_CACHE": CACHE, **(env or {})})
    return out.returncode, json.loads(out.stdout) if out.stdout.strip() else None, out.stderr


def gate_ran(repo, forget=False):
    """Whether the repo's gate ran; with forget, clears the record so the next check sees only later runs."""
    marker = os.path.join(repo, ".gate-ran")
    ran = os.path.exists(marker)
    if ran and forget:
        os.remove(marker)
    return ran


def within_a_budget(attempt):
    for budget in BUDGETS:
        if attempt(budget):
            return
    raise AssertionError(f"the fixture gate never printed its first line inside {BUDGETS[-1]} s")


def denial(out):
    spec = (out or {}).get("hookSpecificOutput") or {}
    return spec.get("permissionDecisionReason") if spec.get("permissionDecision") == "deny" else None


def case_failing_gate_in_the_pushed_worktree_denies_with_last_lines(root):
    main, wt = make_checkout(root, "failing", FAIL)
    code, out, err = run(main, f"cd {wt} && git push -u origin feat/failing")
    reason = denial(out)
    assert code == 0 and reason, (code, out, err)
    assert "error TS2304: Cannot find name foo" in reason and "noise 60" in reason, reason
    assert "first line, scrolled away" not in reason, "reason should hold only the last lines"
    assert gate_ran(wt) and not gate_ran(main)


def case_a_push_under_monitor_runs_the_gate(root):
    with open(HOOKS_JSON) as f:
        matcher, = [g["matcher"] for g in json.load(f)["hooks"]["PreToolUse"] for h in g["hooks"]
                    if "push-gate.py" in h["command"]]
    assert "Monitor" in matcher.split("|"), matcher
    main, wt = make_checkout(root, "monitor", FAIL)
    code, out, err = run(main, f"cd {wt} && git push -u origin feat/monitor", tool="Monitor")
    assert code == 0 and denial(out) and gate_ran(wt), (code, out, err)


def case_passing_gate_in_the_pushed_worktree_allows(root):
    main, wt = make_checkout(root, "passing", PASS)
    assert run(main, f"cd {wt} && git push -u origin feat/passing") == (0, None, "")
    assert gate_ran(wt)


def case_second_push_of_an_unchanged_tree_reuses_the_pass(root):
    main, wt = make_checkout(root, "unchanged", PASS)
    assert run(main, f"cd {wt} && git push") == (0, None, "") and gate_ran(wt, forget=True)
    assert run(main, f"cd {wt} && git push") == (0, None, "")
    assert not gate_ran(wt), "the second push ran the gate again on the same tree"
    with open(os.path.join(wt, "src.txt"), "w") as f:
        f.write("new\n")
    assert run(main, f"cd {wt} && git push") == (0, None, "") and gate_ran(wt), "a changed tree must be gated"


def case_push_after_a_hand_run_of_dk_gate_reuses_its_pass(root):
    main, wt = make_checkout(root, "by-hand", PASS)
    hand = subprocess.run([DK_GATE], cwd=wt, capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "DK_GATE_CACHE": CACHE})
    assert hand.returncode == 0 and gate_ran(wt, forget=True), hand
    assert run(main, f"cd {wt} && git push") == (0, None, "")
    assert not gate_ran(wt), "the push ran the gate again after a hand pass on the same tree"


def case_failing_gate_runs_again_on_the_next_push(root):
    main, wt = make_checkout(root, "fails-twice", FAIL)
    assert denial(run(main, f"cd {wt} && git push")[1]) and gate_ran(wt, forget=True)
    assert denial(run(main, f"cd {wt} && git push")[1]) and gate_ran(wt)


def case_git_dash_c_push_runs_the_worktree_gate(root):
    main, wt = make_checkout(root, "dash-c", FAIL)
    assert denial(run(main, f"git -C {wt} push")[1])


def case_bare_push_from_the_session_cwd_runs_its_gate(root):
    _, wt = make_checkout(root, "bare", FAIL)
    assert denial(run(wt, "git add -A && git commit -qm x; git push")[1])


def case_command_the_guard_cannot_read_runs_no_gate(root):
    """The Bash guard denies such a call, so its push never runs."""
    main, wt = make_checkout(root, "unreadable", FAIL)
    assert run(main, f'cd {wt} && git push; echo "unterminated') == (0, None, "")
    assert not gate_ran(wt)


def case_command_without_a_push_runs_no_gate(root):
    main, wt = make_checkout(root, "no-push", FAIL)
    assert run(main, f"cd {wt} && git status && echo push") == (0, None, "")
    assert not gate_ran(wt)


def case_verify_assets_push_runs_no_gate(root):
    main, wt = make_checkout(root, "assets", FAIL)
    for cmd in (f"cd {wt} && git push origin HEAD:verify-assets/47",
                f"cd {wt} && git push --force-with-lease origin verify-assets/47"):
        assert run(main, cmd) == (0, None, ""), cmd
    git(wt, "switch", "-q", "-c", "verify-assets/49")
    assert run(main, f"cd {wt} && git push -u origin HEAD") == (0, None, "")
    assert not gate_ran(wt)


def case_branch_delete_runs_no_gate(root):
    main, wt = make_checkout(root, "delete", FAIL)
    for cmd in (f"cd {wt} && git push origin --delete feat/old", f"cd {wt} && git push origin :feat/old",
                f"cd {wt} && git push -d origin feat/old"):
        assert run(main, cmd) == (0, None, ""), cmd
    assert not gate_ran(wt)


def case_push_the_guard_denies_runs_no_gate(root):
    main, wt = make_checkout(root, "to-main", FAIL)
    assert run(main, f"cd {wt} && git push origin HEAD:main") == (0, None, "")
    assert not gate_ran(wt)


def case_push_after_a_switch_in_the_same_call_is_gated_by_the_new_branch(root):
    """#162: the guard judges such a push by the branch the switch names, so the gate does too."""
    main, wt = make_checkout(root, "switched", FAIL)
    write_gate(main, FAIL)
    assert denial(run(main, "git checkout -b feat/new && git push -u origin HEAD")[1]), "a new branch from main"
    assert gate_ran(main)
    assert run(main, f"cd {wt} && git switch -c verify-assets/50 && git push -u origin HEAD") == (0, None, "")
    assert not gate_ran(wt), "a push to verify-assets/* runs no gate"


def case_push_after_a_switch_to_another_tree_runs_no_gate_and_says_so(root):
    """PR #220 review: the gate runs before the call, on the tree the checkout holds then, so a push after a switch
    to an existing branch would pass on a tree it does not push."""
    main, wt = make_checkout(root, "switch-away", PASS)
    git(main, "branch", "feat/broken")
    git(main, "update-ref", "refs/remotes/origin/feat/remote", "HEAD")
    for cwd, cmd in ((main, "git switch feat/broken && git push origin HEAD"),
                     (main, f"cd {wt} && git checkout feat/broken && git push"),
                     (main, f"cd {wt} && git checkout feat/remote && git push"),
                     (main, f"cd {wt} && git switch -c feat/other main && git push -u origin HEAD")):
        code, out, err = run(cwd, cmd)
        context = ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")
        assert code == 0 and not denial(out) and "did not run" in context, (cmd, code, out, err)
        assert not gate_ran(main) and not gate_ran(wt), cmd
    assert run(main, f"cd {wt} && git switch feat/switch-away && git push") == (0, None, "")
    assert gate_ran(wt), "a switch to the branch the checkout is on keeps its tree, so the gate runs"


def case_worktree_without_a_gate_does_nothing(root):
    main, wt = make_checkout(root, "no-gate")
    assert run(main, f"cd {wt} && git push") == (0, None, "")
    assert not gate_ran(main), "the main checkout's gate must not stand in for the pushed worktree's"


def case_push_outside_a_repo_does_nothing(root):
    plain = os.path.join(root, "plain")
    os.makedirs(plain)
    assert run(root, f"cd {plain} && git push origin feat/x") == (0, None, "")


def case_directory_in_a_variable_the_call_sets_runs_its_gate(root):
    main, wt = make_checkout(root, "same-call", FAIL)
    for push in ('cd "$WT" && git push origin feat/same-call', 'git -C "$WT" push origin feat/same-call'):
        _, out, _ = run(main, f"WT={wt}; {push}")
        assert denial(out) and gate_ran(wt), (push, out)
        os.remove(os.path.join(wt, ".gate-ran"))


def case_directory_known_only_at_run_time_runs_no_gate_and_says_so(root):
    main, wt = make_checkout(root, "runtime", FAIL)
    code, out, err = run(main, f'WT=$(echo {wt}); cd "$WT" && git push origin feat/runtime')
    context = ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")
    assert code == 0 and not denial(out) and "did not run" in context, (code, out, err)
    assert not gate_ran(wt)


def case_directory_the_call_creates_runs_no_gate_and_says_so(root):
    main, wt = make_checkout(root, "created", FAIL)
    code, out, err = run(main, f'WT={wt}-new; git worktree add "$WT" -b feat/new && cd "$WT" && git push origin feat/new')
    context = ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")
    assert code == 0 and not denial(out) and "did not run" in context, (code, out, err)


def case_gate_that_hangs_lets_the_push_through_and_says_so(root):
    def attempt(budget):
        gate = "#!/bin/sh\necho 'starting tests'\ntouch .started\nsleep 30\n"
        main, wt = make_checkout(root, f"hangs-{budget}", gate)
        code, out, err = run(main, f"cd {wt} && git push", env={"DK_PUSH_GATE_TIMEOUT": str(budget)})
        assert code == 0 and out and not denial(out), (code, out, err)
        message = out.get("systemMessage", "")
        assert f"timed out after {budget} s" in message, out
        if not os.path.exists(os.path.join(wt, ".started")):
            return False
        assert "starting tests" in message, out
        return True
    within_a_budget(attempt)


def case_a_failed_gate_whose_child_still_holds_its_output_denies_the_push(root):
    main, wt = make_checkout(root, "child-fails", "#!/bin/sh\nsleep 25 &\necho 'lint is broken'\nexit 1\n")
    code, out, err = run(main, f"cd {wt} && git push", env={"DK_PUSH_GATE_TIMEOUT": "12"})
    reason = denial(out)
    assert code == 0 and reason, (code, out, err)
    assert "failed (exit 1)" in reason and "lint is broken" in reason, reason


def case_a_passed_gate_whose_child_still_holds_its_output_passes_at_once(root):
    main, wt = make_checkout(root, "child-passes", "#!/bin/sh\nsleep 25 &\ntouch .gate-ran\n")
    began = time.monotonic()
    assert run(main, f"cd {wt} && git push", env={"DK_PUSH_GATE_TIMEOUT": "12"}) == (0, None, "")
    assert gate_ran(wt) and time.monotonic() - began < 12, "the push waited for the gate's child"
    entry, = [name for name in os.listdir(CACHE) if name.endswith(".json")]
    with open(os.path.join(CACHE, entry)) as f:
        assert json.load(f)["seconds"] < 10, "the stored duration counts the child's time"


def case_an_untracked_file_whose_name_is_not_utf8_keeps_the_gate_running(root):
    main, wt = make_checkout(root, "latin1-file", FAIL)
    with open(os.path.join(os.fsencode(wt), b"caf\xe9.txt"), "w"):
        pass
    code, out, err = run(main, f"cd {wt} && git push")
    assert code == 0 and "failed (exit 1)" in (denial(out) or ""), (code, out, err)


def case_push_that_gets_no_gate_slot_is_denied_as_busy(root):
    flag = os.path.join(root, "busy-holder.started")
    _, holder = make_checkout(root, "busy-holder", f"#!/bin/sh\necho $$ > {flag}\nexec sleep 30\n")
    env = {"DK_GATE_SLOTS": "1", "DK_GATE_WAIT": "1"}
    hand = subprocess.Popen([DK_GATE], cwd=holder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env={"PATH": os.environ["PATH"], "DK_GATE_CACHE": CACHE, **env})
    try:
        deadline = time.monotonic() + 20
        while not os.path.exists(flag):
            assert time.monotonic() < deadline, "the holding gate never started"
            time.sleep(0.05)
        main, wt = make_checkout(root, "busy", PASS)
        code, out, err = run(main, f"cd {wt} && git push", env=env)
        reason = denial(out)
        assert code == 0 and reason, (code, out, err)
        assert "gates are busy" in reason and holder in reason and "push again" in reason, reason
        assert "Fix the failure" not in reason and not gate_ran(wt), reason
    finally:
        hand.kill()
        with open(flag) as f:
            os.kill(int(f.read()), 9)
        hand.wait()


def hand_run(wt, started, env=None):
    """dk-gate started by hand in `wt`, returned once its gate has made the `started` file."""
    hand = subprocess.Popen([DK_GATE], cwd=wt, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env={"PATH": os.environ["PATH"], "DK_GATE_CACHE": CACHE, **(env or {})})
    deadline = time.monotonic() + 20
    while not os.path.exists(started):
        assert time.monotonic() < deadline, "the hand run's gate never started"
        time.sleep(0.05)
    return hand


def case_push_behind_a_hand_run_on_the_same_checkout_reuses_its_pass(root):
    started, record = os.path.join(root, "behind.started"), os.path.join(root, "behind.runs")
    main, wt = make_checkout(root, "behind", f"#!/bin/sh\necho run >> {record}\ntouch {started}\nsleep 2\n")
    hand = hand_run(wt, started)
    try:
        assert run(main, f"cd {wt} && git push") == (0, None, "")
        assert hand.wait(timeout=20) == 0
    finally:
        hand.kill()
    with open(record) as f:
        assert f.read() == "run\n", "the push ran the gate beside the hand run instead of reusing its pass"


def case_push_behind_a_hand_run_that_outlasts_the_wait_is_denied_and_names_that_run(root):
    flag = os.path.join(root, "outlasts.started")
    main, wt = make_checkout(root, "outlasts", f"#!/bin/sh\ntest -e {flag} && exit\necho $$ > {flag}\nexec sleep 30\n")
    hand = hand_run(wt, flag)
    try:
        code, out, err = run(main, f"cd {wt} && git push", env={"DK_GATE_WAIT": "1"})
        reason = denial(out)
        assert code == 0 and reason, (code, out, err)
        assert "another run of .claude/gate.sh in " in reason and f"{wt} is still going" in reason, reason
        assert "push again when that run ends" in reason, reason
        assert "held every slot" not in reason and "Fix the failure" not in reason, reason
    finally:
        hand.kill()
        with open(flag) as f:
            os.kill(int(f.read()), 9)
        hand.wait()


def case_a_slot_that_frees_too_late_for_the_gate_denies_the_push_as_busy(root):
    # The gate's last pass took 3 s and the push has 6 s: the wait for a slot ends after 3, before the holder's
    # gate (6 s) frees it, so the gate is never started with too little time left and killed.
    main, wt = make_checkout(root, "late-slot", "#!/bin/sh\nsleep 3\ntouch .gate-ran\n")
    env = {"DK_GATE_SLOTS": "1", "DK_GATE_WAIT": "30", "DK_PUSH_GATE_TIMEOUT": "6"}
    assert run(main, f"cd {wt} && git push", env=env) == (0, None, "") and gate_ran(wt, forget=True)
    with open(os.path.join(wt, "src.txt"), "w") as f:
        f.write("new\n")
    flag = os.path.join(root, "late-holder.started")
    _, holder = make_checkout(root, "late-holder", f"#!/bin/sh\necho $$ > {flag}\nexec sleep 6\n")
    hand = subprocess.Popen([DK_GATE], cwd=holder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env={"PATH": os.environ["PATH"], "DK_GATE_CACHE": CACHE, **env})
    try:
        deadline = time.monotonic() + 20
        while not os.path.exists(flag):
            assert time.monotonic() < deadline, "the holding gate never started"
            time.sleep(0.05)
        code, out, err = run(main, f"cd {wt} && git push", env=env)
        reason = denial(out)
        assert code == 0 and reason and "gates are busy" in reason, (code, out, err)
        assert not gate_ran(wt), "the gate started with less time left than its last pass took"
    finally:
        hand.kill()
        try:
            with open(flag) as f:
                os.kill(int(f.read()), 9)
        except ProcessLookupError:
            pass  # its sleep already ended
        hand.wait()


def case_a_hash_that_leaves_the_gate_less_time_than_its_last_pass_took_denies_the_push(root):
    # The gate's last pass took 2 s (under a 6 s timeout, so a loaded machine still stores it) and the push has 4 s.
    # The slot is free, but git takes 3 s over the tree's diff, so 1 s is left once the tree is hashed: the gate
    # must not start, or it is killed and the push goes out ungated.
    main, wt = make_checkout(root, "slow-hash", "#!/bin/sh\ntouch .gate-ran\nsleep 2\n")
    env = {"DK_PUSH_GATE_TIMEOUT": "4"}
    assert run(main, f"cd {wt} && git push", env={"DK_PUSH_GATE_TIMEOUT": "6"}) == (0, None, "")
    assert gate_ran(wt, forget=True)
    with open(os.path.join(wt, "src.txt"), "w") as f:
        f.write("new\n")
    bin_dir = os.path.join(root, "slow-hash-bin")
    os.makedirs(bin_dir)
    with open(os.path.join(bin_dir, "git"), "w") as f:
        f.write(f"#!/bin/sh\ncase \" $* \" in *\" diff \"*) sleep 3;; esac\nexec {shutil.which('git')} \"$@\"\n")
    os.chmod(os.path.join(bin_dir, "git"), 0o755)
    code, out, err = run(main, f"cd {wt} && git push", env={**env, "PATH": bin_dir + os.pathsep + os.environ["PATH"]})
    reason = denial(out)
    assert code == 0 and reason, (code, out, err)
    assert "the last pass took" in reason and "push again" in reason and "did not run" in reason, reason
    assert "held every slot" not in reason and "Fix the failure" not in reason and not gate_ran(wt), reason


def case_a_gate_whose_last_pass_outlasts_the_push_is_sent_to_a_hand_run_at_once(root):
    # The last pass took 2 s, by hand or under a longer timeout, and the push has 1 s: no push can fit the gate, so
    # the denial names the hand run only, and comes before the wait for the slot the holder keeps.
    main, wt = make_checkout(root, "outgrown", "#!/bin/sh\ntouch .gate-ran\nsleep 2\n")
    env = {"DK_GATE_SLOTS": "1", "DK_GATE_WAIT": "30"}
    assert run(main, f"cd {wt} && git push", env=env) == (0, None, "") and gate_ran(wt, forget=True)
    with open(os.path.join(wt, "src.txt"), "w") as f:
        f.write("new\n")
    flag = os.path.join(root, "outgrown-holder.started")
    _, holder = make_checkout(root, "outgrown-holder", f"#!/bin/sh\necho $$ > {flag}\nexec sleep 30\n")
    hand = hand_run(holder, flag, env)
    try:
        began = time.monotonic()
        code, out, err = run(main, f"cd {wt} && git push", env={**env, "DK_PUSH_GATE_TIMEOUT": "1"})
        reason = denial(out)
        assert code == 0 and reason and time.monotonic() - began < 10, (code, out, err)
        assert "the push has only 1 s in all" in reason and "run dk-gate there first" in reason, reason
        assert "push again" not in reason and "held every slot" not in reason and not gate_ran(wt), reason
    finally:
        hand.kill()
        with open(flag) as f:
            os.kill(int(f.read()), 9)
        hand.wait()


def case_a_failed_run_keeps_the_duration_that_says_no_push_fits_the_gate(root):
    main, wt = make_checkout(root, "failed-since", "#!/bin/sh\ntest -e broken && exit 1\ntouch .gate-ran\nsleep 2\n")
    assert run(main, f"cd {wt} && git push") == (0, None, "") and gate_ran(wt, forget=True)
    broken = os.path.join(wt, "broken")
    with open(broken, "w"):
        pass
    assert "failed (exit 1)" in denial(run(main, f"cd {wt} && git push")[1])
    os.remove(broken)
    code, out, err = run(main, f"cd {wt} && git push", env={"DK_PUSH_GATE_TIMEOUT": "1"})
    assert code == 0 and "the push has only 1 s in all" in (denial(out) or ""), (code, out, err)
    assert run(main, f"cd {wt} && git push") == (0, None, "") and gate_ran(wt), "the failed run left the pass"


def case_decisions_go_to_the_guard_log(root):
    main, wt = make_checkout(root, "logged", FAIL)
    data = os.path.join(root, "plugin-data")
    os.makedirs(data)
    cmd = f"cd {wt} && git push"
    run(main, cmd, env={"CLAUDE_PLUGIN_DATA": data})
    with open(os.path.join(data, "guard-bash.jsonl")) as f:
        event = json.loads(f.read().splitlines()[-1])
    assert event["decision"] == "deny" and event["command"] == cmd and event["cwd"] == main, event
    assert event["session"] == "test" and "push gate" in event["reason"], event


CASES = [v for k, v in sorted(globals().items()) if k.startswith("case_")]
TIMING_SENSITIVE = [case_a_hash_that_leaves_the_gate_less_time_than_its_last_pass_took_denies_the_push,
                    case_a_slot_that_frees_too_late_for_the_gate_denies_the_push_as_busy]


def run_case(case):
    global CACHE
    with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory(prefix="dk-gate-cache-") as CACHE:
        try:
            case(root)
        except Exception as e:
            return repr(e)


def main():
    failed = 0
    together = [case for case in CASES if case not in TIMING_SENSITIVE]
    with ProcessPoolExecutor(WORKERS) as pool:
        for cases, errors in ((together, pool.map(run_case, together)), (TIMING_SENSITIVE, map(run_case, TIMING_SENSITIVE))):
            for case, error in zip(cases, errors):
                failed += error is not None
                print(f"ok   {case.__name__[5:]}" if error is None else f"FAIL {case.__name__[5:]}: {error}", flush=True)
    print(f"\n{len(CASES) - failed}/{len(CASES)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
