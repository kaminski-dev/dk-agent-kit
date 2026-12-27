#!/usr/bin/env python3
"""Runs dk-gate against throwaway git repos whose gate records each run.

Each case builds a repo with a committed .claude/gate.sh that appends a line
to .gate-runs (ignored, so the record never changes the tree it gates), runs
`dk-gate` in it with the cache in a temp directory (DK_GATE_CACHE), and checks
the exit code, what it printed and how many times the gate ran.
"""
import fcntl
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
DK_GATE = os.path.join(HERE, "..", "plugins", "dk-guard", "bin", "dk-gate")
GATE_PY = os.path.join(HERE, "..", "plugins", "dk-guard", "scripts", "gate.py")
# What the push hook does with gate.py: load it and call check() under a timeout. Prints [status, entry].
CHECK = ("import importlib.util, json, sys\n"
         "spec = importlib.util.spec_from_file_location('gate', sys.argv[1])\n"
         "gate = importlib.util.module_from_spec(spec)\n"
         "spec.loader.exec_module(gate)\n"
         "status, _, entry = gate.check(sys.argv[2], timeout=float(sys.argv[3]))\n"
         "print(json.dumps([status, entry]))\n")
RUN_GATE_ON_FAKED_MACHINE = """
import importlib.util, json, os, sys
cores, gib = json.loads(sys.argv[2])
sysconf = os.sysconf
def machine_sysconf(name):
    if name == "SC_PAGE_SIZE":
        return 16384
    if name == "SC_PHYS_PAGES":
        if gib is None:
            raise ValueError("unrecognized configuration name")
        return int(gib * 2**30 / 16384)
    return sysconf(name)
os.sysconf, os.cpu_count = machine_sysconf, lambda: cores
spec = importlib.util.spec_from_file_location("gate", sys.argv[1])
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
sys.exit(gate.main(["--fresh", sys.argv[3]]))
"""

PASS = "#!/bin/sh\necho 'lint ok'\necho run >> .gate-runs\n"
CACHED = "did not run again (cached)"
FAIL = "#!/bin/sh\necho run >> .gate-runs\necho 'src/a.ts(3,1): error TS2304: Cannot find name foo' >&2\nexit 1\n"


def git(path, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", path, *args],
                          check=True, capture_output=True, text=True).stdout


def write(repo, rel, text, executable=False):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if executable:
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


def make_repo(root, name, gate=PASS):
    """A repo on main with a committed gate, a lockfile and a source file, and origin/main at its first commit."""
    repo = os.path.join(root, name)
    subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
    write(repo, ".gitignore", ".gate-runs\n")
    write(repo, ".claude/gate.sh", gate, executable=True)
    write(repo, "bun.lock", "lock 1\n")
    write(repo, "src/a.ts", "export const a = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "switch", "-q", "-c", f"feat/{name}")
    return repo


def gate_env(cwd, cache, env=None):
    return {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", cwd), "DK_GATE_CACHE": cache, **(env or {})}


def run(cwd, *args, cache, env=None):
    out = subprocess.run([DK_GATE, *args], cwd=cwd, capture_output=True, text=True, env=gate_env(cwd, cache, env))
    return out.returncode, out.stdout + out.stderr


def check(repo, timeout, cache, env=None):
    """gate.check(repo, timeout) in a process of its own, as the push hook calls it: (status, entry)."""
    out = subprocess.run([sys.executable, "-I", "-c", CHECK, GATE_PY, repo, str(timeout)], capture_output=True,
                         text=True, env=gate_env(repo, cache, env))
    assert out.returncode == 0, out
    return tuple(json.loads(out.stdout))


def slow_hash(root, name, seconds):
    """A PATH whose git takes `seconds` longer over `git diff` once the returned flag file exists: the tree hash
    of a big checkout on a loaded machine."""
    bin_dir, flag = os.path.join(root, name + "-bin"), os.path.join(root, name + ".slow")
    os.makedirs(bin_dir)
    write(bin_dir, "git", f"#!/bin/sh\ncase \" $* \" in *\" diff \"*) test -e {flag} && sleep {seconds};; esac\n"
                         f"exec {shutil.which('git')} \"$@\"\n", executable=True)
    return bin_dir + os.pathsep + os.environ["PATH"], flag


def start(cwd, *args, cache, env=None):
    """dk-gate started in the background; its pid is the gate command's own (bin/dk-gate execs it)."""
    return subprocess.Popen([DK_GATE, *args], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            env=gate_env(cwd, cache, env))


def wait_for(path, seconds=20):
    deadline = time.monotonic() + seconds
    while not os.path.exists(path):
        assert time.monotonic() < deadline, f"{path} never appeared"
        time.sleep(0.05)


def runs(repo):
    try:
        with open(os.path.join(repo, ".gate-runs")) as f:
            return len(f.read().splitlines())
    except FileNotFoundError:
        return 0


def case_unchanged_tree_returns_the_cached_pass_without_running_the_gate(root):
    repo, cache = make_repo(root, "unchanged"), os.path.join(root, "cache-unchanged")
    code, out = run(repo, cache=cache)
    assert code == 0 and "lint ok" in out and runs(repo) == 1, (code, out)
    code, out = run(repo, cache=cache)
    assert code == 0 and CACHED in out and runs(repo) == 1, (code, out)


def tracked_edit(repo):
    write(repo, "src/a.ts", "export const a = 2\n")


def new_untracked_file(repo):
    write(repo, "src/b.ts", "export const b = 1\n")


def changed_lockfile(repo):
    write(repo, "bun.lock", "lock 2\n")


def changed_gate_script(repo):
    write(repo, ".claude/gate.sh", PASS + "echo 'one more check'\n", executable=True)


def new_base_commit_that_moves_the_merge_base(repo):
    """main gets the branch's own change as a commit of its own and the branch resets onto it: the tree stays the
    same, only the merge base with origin/main moves."""
    git(repo, "switch", "-q", "main")
    write(repo, "src/c.ts", "export const c = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "main moves")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "switch", "-q", "-")
    git(repo, "reset", "-q", "--hard", "main")


def edited_untracked_file(repo):
    write(repo, "src/b.ts", "export const b = 2\n")


def changed_ignored_lockfile(repo):
    write(repo, "bun.lockb", "binary lock 2\n")


def changed_ignored_gate_script(repo):
    write(repo, ".claude/gate.sh", PASS + "echo 'one more check'\n", executable=True)


def commit_the_change_the_base_repeats(repo):
    write(repo, "src/c.ts", "export const c = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "work")


def ignore(*paths):
    def setup(repo):
        with open(os.path.join(repo, ".gitignore"), "a") as f:
            f.write("".join(p + "\n" for p in paths))
        for p in paths:
            if p == "bun.lockb":
                write(repo, p, "binary lock 1\n")
            else:
                git(repo, "rm", "-q", "--cached", p)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "ignore " + " ".join(paths))
    return setup


INVALIDATIONS = (
    (None, tracked_edit),
    (None, new_untracked_file),
    (new_untracked_file, edited_untracked_file),
    (None, changed_lockfile),
    (ignore("bun.lockb"), changed_ignored_lockfile),
    (None, changed_gate_script),
    (ignore(".claude/gate.sh"), changed_ignored_gate_script),
    (commit_the_change_the_base_repeats, new_base_commit_that_moves_the_merge_base),
)


def case_each_input_of_the_pass_invalidates_it(root):
    wrong = []
    for setup, change in INVALIDATIONS:
        name = change.__name__.replace("_", "-")
        repo, cache = make_repo(root, name), os.path.join(root, "cache-" + name)
        if setup:
            setup(repo)
        tree = git(repo, "rev-parse", "HEAD^{tree}")
        assert run(repo, cache=cache)[0] == 0 and runs(repo) == 1, name
        change(repo)
        if change is new_base_commit_that_moves_the_merge_base:
            assert git(repo, "rev-parse", "HEAD^{tree}") == tree, "the fixture must leave the tree as it was"
        code, out = run(repo, cache=cache)
        if code != 0 or CACHED in out or runs(repo) != 2:
            wrong.append(f"{name}: the gate did not run again ({code}, {out!r})")
            continue
        code, out = run(repo, cache=cache)
        if code != 0 or CACHED not in out or runs(repo) != 2:
            wrong.append(f"{name}: the new pass was not cached ({code}, {out!r})")
    assert not wrong, wrong


def case_a_failing_gate_is_never_cached(root):
    repo, cache = make_repo(root, "failing", FAIL), os.path.join(root, "cache-failing")
    for attempt in (1, 2):
        code, out = run(repo, cache=cache)
        assert code == 1 and "TS2304" in out and "failed (exit 1)" in out and runs(repo) == attempt, (code, out)


def case_fresh_runs_the_gate_whatever_the_cache_holds(root):
    repo, cache = make_repo(root, "fresh"), os.path.join(root, "cache-fresh")
    run(repo, cache=cache)
    code, out = run(repo, "--fresh", cache=cache)
    assert code == 0 and CACHED not in out and runs(repo) == 2, (code, out)


def case_a_gate_linked_to_an_ignored_script_is_keyed_on_the_script(root):
    repo, cache = make_repo(root, "linked"), os.path.join(root, "cache-linked")
    with open(os.path.join(repo, ".gitignore"), "a") as f:
        f.write("gate.local\n")
    write(repo, "gate.local", PASS, executable=True)
    git(repo, "rm", "-q", ".claude/gate.sh")
    os.makedirs(os.path.join(repo, ".claude"), exist_ok=True)
    os.symlink("../gate.local", os.path.join(repo, ".claude/gate.sh"))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "link the gate")
    assert run(repo, cache=cache)[0] == 0 and runs(repo) == 1
    write(repo, "gate.local", PASS + "echo 'one more check'\n", executable=True)
    code, out = run(repo, cache=cache)
    assert code == 0 and CACHED not in out and runs(repo) == 2, (code, out)


def case_a_fresh_run_that_fails_drops_the_older_pass(root):
    repo, cache = make_repo(root, "fresh-fails"), os.path.join(root, "cache-fresh-fails")
    assert run(repo, cache=cache)[0] == 0 and runs(repo) == 1
    with open(os.path.join(repo, ".gitignore"), "a") as f:
        f.write("gate.conf\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "ignore the gate's config")
    assert run(repo, cache=cache)[0] == 0 and runs(repo) == 2
    write(repo, ".claude/gate.sh", PASS + "test -e gate.conf || exit 1\n", executable=True)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "gate reads an ignored config")
    write(repo, "gate.conf", "ok\n")
    assert run(repo, cache=cache)[0] == 0 and runs(repo) == 3
    os.remove(os.path.join(repo, "gate.conf"))  # an input the key cannot see
    code, out = run(repo, "--fresh", cache=cache)
    assert code == 1 and runs(repo) == 4, (code, out)
    code, out = run(repo, cache=cache)
    assert code == 1 and CACHED not in out and runs(repo) == 5, (code, out)


def case_a_failed_run_on_another_tree_drops_the_older_pass(root):
    repo, cache = make_repo(root, "fails-elsewhere"), os.path.join(root, "cache-fails-elsewhere")
    with open(os.path.join(repo, ".gitignore"), "a") as f:
        f.write("gate.conf\n")
    write(repo, ".claude/gate.sh", PASS + "test -e gate.conf || exit 1\n", executable=True)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "gate reads an ignored config")
    write(repo, "gate.conf", "ok\n")
    assert run(repo, cache=cache)[0] == 0 and runs(repo) == 1
    os.remove(os.path.join(repo, "gate.conf"))  # an input the key cannot see
    write(repo, "src/a.ts", "export const a = 2\n")
    assert run(repo, cache=cache)[0] == 1 and runs(repo) == 2
    write(repo, "src/a.ts", "export const a = 1\n")  # back on the tree of the older pass
    code, out = run(repo, cache=cache)
    assert code == 1 and CACHED not in out and runs(repo) == 3, (code, out)


def case_a_tree_that_changes_while_the_gate_runs_is_not_cached(root):
    repo, cache = make_repo(root, "racing", PASS + "echo x > src/generated.ts\n"), os.path.join(root, "cache-racing")
    code, out = run(repo, cache=cache)
    assert code == 0 and "the pass is not cached" in out, (code, out)
    os.remove(os.path.join(repo, "src", "generated.ts"))
    assert CACHED not in run(repo, cache=cache)[1] and runs(repo) == 2


def case_a_subdirectory_gates_its_checkout(root):
    repo, cache = make_repo(root, "subdir"), os.path.join(root, "cache-subdir")
    run(repo, cache=cache)
    code, out = run(os.path.join(repo, "src"), cache=cache)
    assert code == 0 and CACHED in out and runs(repo) == 1, (code, out)
    code, out = run(root, repo, cache=cache)
    assert code == 0 and CACHED in out and runs(repo) == 1, (code, out)


def case_a_checkout_whose_path_is_not_utf8_is_gated_and_cached(root):
    repo = make_repo(root, os.fsdecode(b"caf\xe9"), "#!/bin/sh\ntest ! -e src/broken\n")
    env = gate_env(root, os.path.join(root, "cache-latin1"), {"LC_ALL": "C.UTF-8"})  # where Python prints strictly

    def gate():
        out = subprocess.run([DK_GATE], cwd=repo, capture_output=True, env=env)
        return out.returncode, os.fsdecode(out.stdout + out.stderr)
    code, out = gate()
    assert code == 0 and "passed; a push" in out and repo in out, (code, out)
    code, out = gate()
    assert code == 0 and CACHED in out, (code, out)
    write(repo, "src/broken", "")
    code, out = gate()
    assert code == 1 and "failed (exit 1)" in out, (code, out)


def case_a_pre_push_hook_in_a_subdirectory_of_a_linked_worktree_runs_the_gate(root):
    # git starts a linked worktree's hook with GIT_DIR set, and git then takes the current directory as the root.
    repo = make_repo(root, "hooked", FAIL)
    remote, linked = os.path.join(root, "hooked.git"), os.path.join(root, "hooked-w")
    subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
    write(repo, ".git/hooks/pre-push", f"#!/bin/sh\ncd src && exec {DK_GATE}\n", executable=True)
    git(repo, "worktree", "add", "-q", linked, "-b", "feat/linked")
    push = subprocess.run(["git", "push", remote, "feat/linked"], cwd=linked, capture_output=True, text=True,
                          env=gate_env(linked, os.path.join(root, "cache-hooked")))
    out = push.stdout + push.stderr
    assert push.returncode != 0 and "TS2304" in out and f"in {linked} failed (exit 1)" in out, (push.returncode, out)
    assert not git(remote, "branch"), "the push went out"


def case_a_pass_drops_the_entries_of_worktrees_that_are_gone(root):
    cache = os.path.join(root, "cache-gone")
    gone, kept = make_repo(root, "gone"), make_repo(root, "kept")
    run(gone, cache=cache)
    run(kept, cache=cache)
    subprocess.run(["rm", "-rf", gone], check=True)
    run(make_repo(root, "later"), cache=cache)
    entries = [n for n in os.listdir(cache) if n.endswith(".json")]
    assert len(entries) == 2, os.listdir(cache)
    locks = [n for n in os.listdir(os.path.join(cache, "slots")) if n.startswith("checkout-")]
    assert len(locks) == 2, locks
    assert CACHED in run(kept, cache=cache)[1]


TIERED = "#!/bin/sh\necho \"run ${1:-full} $DK_GATE_WORKERS\" >> .gate-runs\ntest ! -e broken\n"


def tiers_run(repo):
    with open(os.path.join(repo, ".gate-runs")) as f:
        return f.read().splitlines()


def case_a_tier_passes_its_flag_and_workers_and_never_counts_as_a_push_pass(root):
    repo, cache = make_repo(root, "tier", TIERED), os.path.join(root, "cache-tier")
    code, out = run(repo, "--tier", "fast", cache=cache)
    assert code == 0 and "gate.sh --fast" in out and "A push still runs the full gate" in out, (code, out)
    code, out = run(repo, cache=cache)
    assert code == 0 and CACHED not in out and tiers_run(repo) == ["run --fast 4", "run full 4"], (out, tiers_run(repo))
    code, out = run(repo, "--tier", "fast", cache=cache)
    assert code == 0 and CACHED in out and "the full gate passed" in out and runs(repo) == 2, (code, out)
    code, out = run(repo, "--fresh", "--tier", "fast", repo, cache=cache)
    assert code == 0 and CACHED not in out and runs(repo) == 3, (code, out)


def case_a_fresh_tier_drops_the_full_pass_before_it_runs(root):
    flag, go = os.path.join(root, "fresh-tier.started"), os.path.join(root, "fresh-tier.go")
    gate = f"#!/bin/sh\necho run >> .gate-runs\ntest -z \"$1\" && exit 0\ntouch {flag}\nwhile test ! -e {go}; do sleep 0.05; done\n"
    repo, cache = make_repo(root, "fresh-tier", gate), os.path.join(root, "cache-fresh-tier")
    assert run(repo, cache=cache)[0] == 0
    entries = [n for n in os.listdir(cache) if n.endswith(".json")]
    assert len(entries) == 1, entries
    proc = start(repo, "--fresh", "--tier", "fast", cache=cache)
    try:
        wait_for(flag)
        with open(os.path.join(cache, entries[0])) as f:
            assert json.load(f)["key"] is None, "a push could still reuse the full pass"
    finally:
        write(root, "fresh-tier.go", "")
        proc.communicate(timeout=20)


def case_a_tier_that_fails_drops_the_full_pass(root):
    repo, cache = make_repo(root, "tier-fails", TIERED), os.path.join(root, "cache-tier-fails")
    with open(os.path.join(repo, ".gitignore"), "a") as f:
        f.write("broken\n")
    assert run(repo, cache=cache)[0] == 0
    write(repo, "broken", "")
    code, out = run(repo, "--fresh", "--tier", "fast", cache=cache)
    assert code == 1 and "gate.sh --fast" in out, (code, out)
    code, out = run(repo, cache=cache)
    assert code == 1 and CACHED not in out, (code, out)


def case_a_tier_waits_for_a_slot(root):
    cache, env = os.path.join(root, "cache-tier-busy"), {"DK_GATE_SLOTS": "1", "DK_GATE_WAIT": "1"}
    holder, flag = holding_gate(root, "tier-holder")
    proc = start(holder, "--tier", "fast", cache=cache, env=env)
    try:
        wait_for(flag)
        repo = make_repo(root, "tier-busy")
        code, out = run(repo, "--tier", "fast", cache=cache, env=env)
        assert code == 3 and "gates are busy" in out and runs(repo) == 0, (code, out)
    finally:
        stop(flag, proc)


def case_a_tier_needs_a_plain_name(root):
    repo, cache = make_repo(root, "tier-name"), os.path.join(root, "cache-tier-name")
    for args in (["--tier"], ["--tier", "--fast"], ["--tier", "a b"], ["--tier", ""]):
        code, out = run(repo, *args, cache=cache)
        assert code == 2 and "usage: dk-gate" in out and runs(repo) == 0, (args, code, out)


def case_a_checkout_without_a_gate_says_so(root):
    repo, cache = make_repo(root, "no-gate"), os.path.join(root, "cache-no-gate")
    git(repo, "rm", "-q", ".claude/gate.sh")
    code, out = run(repo, cache=cache)
    assert code == 0 and "no executable .claude/gate.sh" in out, (code, out)


def case_outside_a_checkout_is_an_error(root):
    plain = os.path.join(root, "plain")
    os.makedirs(plain)
    code, out = run(plain, cache=os.path.join(root, "cache-plain"))
    assert code == 2 and "not in a git checkout" in out, (code, out)


def case_three_gates_started_together_run_at_most_two_at_once(root):
    shared, cache = os.path.join(root, "overlap"), os.path.join(root, "cache-overlap")
    os.makedirs(os.path.join(shared, "running"))
    # Each run counts the runs under way as it starts; the last to start at the peak sees all of them.
    gate = (f"#!/bin/sh\ntouch {shared}/running/$$\nls {shared}/running | wc -l >> {shared}/peaks\n"
            f"sleep 2\nrm {shared}/running/$$\necho run >> .gate-runs\n")
    repos = [make_repo(root, f"overlap-{i}", gate) for i in range(3)]
    procs = [start(repo, cache=cache, env={"DK_GATE_SLOTS": "2"}) for repo in repos]
    outs = [p.communicate(timeout=60)[0] for p in procs]
    assert all(p.returncode == 0 for p in procs) and all(runs(r) == 1 for r in repos), outs
    with open(os.path.join(shared, "peaks")) as f:
        peaks = [int(line) for line in f.read().split()]
    assert max(peaks) == 2, (peaks, outs)


def holding_gate(root, name):
    """A repo whose gate says it started, then sleeps with its own pid on record."""
    flag = os.path.join(root, name + ".started")
    return make_repo(root, name, f"#!/bin/sh\necho $$ > {flag}\nexec sleep 30\n"), flag


def stop(flag, *procs):
    """Kill the dk-gate runs and the sleep of the holding gate whose pid `flag` holds."""
    for proc in procs:
        if proc:
            proc.kill()
    try:
        with open(flag) as f:
            os.kill(int(f.read()), signal.SIGKILL)
    except ProcessLookupError:
        pass  # the sleep already ended
    for proc in procs:
        if proc:
            proc.communicate()


def case_a_gate_that_gets_no_slot_in_its_wait_is_refused_as_busy(root):
    cache, env = os.path.join(root, "cache-busy"), {"DK_GATE_SLOTS": "1", "DK_GATE_WAIT": "1"}
    holder, flag = holding_gate(root, "busy-holder")
    proc = start(holder, cache=cache, env=env)
    try:
        wait_for(flag)
        repo = make_repo(root, "busy")
        code, out = run(repo, cache=cache, env=env)
        assert code == 3 and "gates are busy" in out and holder in out and runs(repo) == 0, (code, out)
    finally:
        proc.kill()
        with open(flag) as f:
            os.kill(int(f.read()), signal.SIGKILL)
        proc.communicate()


def case_a_slot_that_comes_late_and_a_slow_hash_start_no_gate_the_timeout_would_kill(root):
    # The gate's last pass took 2 s and the check has 6 s. The slot frees after 1 s, well inside the wait, but the
    # hash of the tree after it takes 4 s, so about 1 s is left: the gate must not start.
    cache, env = os.path.join(root, "cache-late"), {"DK_GATE_SLOTS": "1"}
    started = os.path.join(root, "late.starts")
    repo = make_repo(root, "late", f"#!/bin/sh\necho start >> {started}\nsleep 2\necho run >> .gate-runs\n")
    assert run(repo, cache=cache, env=env)[0] == 0 and runs(repo) == 1
    os.remove(started)
    tracked_edit(repo)
    path, slow = slow_hash(root, "late", 4)
    flag = os.path.join(root, "late-holder.started")
    holder = make_repo(root, "late-holder", f"#!/bin/sh\necho $$ > {flag}\nsleep 1\ntouch {slow}\n")
    proc = start(holder, cache=cache, env=env)
    try:
        wait_for(flag)
        status, entry = check(repo, 6, cache, {**env, "PATH": path})
        assert status == "busy" and not os.path.exists(started), (status, entry)
        assert entry["cause"] == "late" and entry["left"] < 2 <= entry["needs"], entry
    finally:
        proc.communicate()


def counting_gate(root, name, then="echo run >> .gate-runs\n"):
    """A gate that says it started, records how many runs of it are under way, and takes 2 s. Returns (the gate
    script, the flag its start makes, peaks(): the count each run saw as it started)."""
    shared = os.path.join(root, name + "-shared")
    os.makedirs(os.path.join(shared, "running"))
    flag = os.path.join(shared, "started")

    def peaks():
        with open(os.path.join(shared, "peaks")) as f:
            return [int(line) for line in f.read().split()]
    return (f"#!/bin/sh\ntouch {shared}/running/$$ {flag}\nls {shared}/running | wc -l >> {shared}/peaks\n"
            f"sleep 2\nrm {shared}/running/$$\n" + then), flag, peaks


def case_a_second_run_on_a_checkout_waits_for_the_first_and_reuses_its_pass(root):
    gate, flag, peaks = counting_gate(root, "same")
    repo, cache = make_repo(root, "same", gate), os.path.join(root, "cache-same")
    first = start(repo, cache=cache)
    wait_for(flag)
    code, out = run(repo, cache=cache)
    assert first.wait(timeout=20) == 0, first.stdout.read()
    assert code == 0 and CACHED in out and runs(repo) == 1 and peaks() == [1], (code, out, peaks())
    assert f"another run of .claude/gate.sh in {repo}" in out and "waiting for it to end" in out, out


def case_a_second_run_on_a_checkout_runs_the_gate_when_the_first_fails(root):
    gate, flag, peaks = counting_gate(root, "same-fails", "echo run >> .gate-runs\ntest $(wc -l < .gate-runs) -gt 1\n")
    repo, cache = make_repo(root, "same-fails", gate), os.path.join(root, "cache-same-fails")
    first = start(repo, cache=cache)
    wait_for(flag)
    code, out = run(repo, cache=cache)
    assert first.wait(timeout=20) == 1, first.stdout.read()
    assert code == 0 and CACHED not in out and runs(repo) == 2 and peaks() == [1, 1], (code, out, peaks())


def case_a_fresh_run_that_fails_behind_a_run_in_flight_leaves_no_cached_pass(root):
    # The gate reads an ignored config as it starts. Run A starts with it in place and passes 2 s later; meanwhile
    # the config goes, an input the key cannot see, and run B (--fresh) fails on it. B is the later run, so no pass
    # may stay cached.
    gate, flag, _ = counting_gate(root, "stale-pass")
    repo, cache = make_repo(root, "stale-pass"), os.path.join(root, "cache-stale-pass")
    with open(os.path.join(repo, ".gitignore"), "a") as f:
        f.write("gate.conf\n")
    write(repo, ".claude/gate.sh", gate.replace("\n", "\ntest -e gate.conf || exit 1\n", 1), executable=True)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "gate reads an ignored config")
    write(repo, "gate.conf", "ok\n")
    first = start(repo, cache=cache)
    wait_for(flag)
    os.remove(os.path.join(repo, "gate.conf"))
    code, out = run(repo, "--fresh", cache=cache)
    assert first.wait(timeout=20) == 0, first.stdout.read()
    assert code == 1, (code, out)
    code, out = run(repo, cache=cache)
    assert code == 1 and CACHED not in out, (code, out)


def case_a_run_waiting_for_its_own_checkout_holds_no_slot(root):
    # Two slots: the run in flight holds one. A waiter that held the other would keep it from the third run.
    cache, env = os.path.join(root, "cache-own-wait"), {"DK_GATE_SLOTS": "2", "DK_GATE_WAIT": "30"}
    holder, flag = holding_gate(root, "own-wait-holder")
    first = start(holder, cache=cache, env=env)
    waiter = None
    try:
        wait_for(flag)
        waiter = start(holder, cache=cache, env=env)
        line = waiter.stdout.readline()
        assert "waiting for it to end" in line, line
        other = make_repo(root, "own-wait-other")
        code, out = run(other, cache=cache, env={**env, "DK_GATE_WAIT": "1"})
        assert code == 0 and runs(other) == 1, (code, out)
    finally:
        stop(flag, first, waiter)


def case_a_run_whose_checkout_stays_busy_is_refused_and_names_that_run(root):
    cache, env = os.path.join(root, "cache-own-busy"), {"DK_GATE_WAIT": "1"}
    repo, flag = holding_gate(root, "own-busy")
    first = start(repo, cache=cache, env=env)
    try:
        wait_for(flag)
        code, out = run(repo, cache=cache, env=env)
        assert code == 3 and f"another run of .claude/gate.sh in {repo} is still going" in out, (code, out)
        assert "did not run" in out and "held every slot" not in out, out
    finally:
        stop(flag, first)


def case_a_run_killed_mid_gate_leaves_its_checkout_free(root):
    cache, env = os.path.join(root, "cache-own-killed"), {"DK_GATE_WAIT": "1"}
    flag = os.path.join(root, "own-killed.started")
    repo = make_repo(root, "own-killed", f"#!/bin/sh\ntest -e {flag} && echo run >> .gate-runs && exit\n"
                                         f"echo $$ > {flag}\nexec sleep 30\n")
    first = start(repo, cache=cache, env=env)
    wait_for(flag)
    first.send_signal(signal.SIGKILL)
    with open(flag) as f:
        os.kill(int(f.read()), signal.SIGKILL)
    first.communicate()
    code, out = run(repo, cache=cache, env=env)
    assert code == 0 and runs(repo) == 1 and "waiting" not in out, (code, out)


def case_gates_under_two_claude_config_dirs_share_the_slots(root):
    home = os.path.join(root, "home-shared")
    env = {"DK_GATE_CACHE": "", "HOME": home, "DK_GATE_SLOTS": "1", "DK_GATE_WAIT": "1"}
    holder, flag = holding_gate(root, "config-holder")
    proc = start(holder, cache="", env={**env, "CLAUDE_CONFIG_DIR": os.path.join(root, "config-a")})
    try:
        wait_for(flag)
        repo = make_repo(root, "config-other")
        code, out = run(repo, cache="", env={**env, "CLAUDE_CONFIG_DIR": os.path.join(root, "config-b")})
        assert code == 3 and "gates are busy" in out and runs(repo) == 0, (code, out)
    finally:
        proc.kill()
        with open(flag) as f:
            os.kill(int(f.read()), signal.SIGKILL)
        proc.communicate()


def case_a_slot_held_by_a_killed_process_is_reclaimed(root):
    cache, env = os.path.join(root, "cache-stale"), {"DK_GATE_SLOTS": "1", "DK_GATE_WAIT": "2"}
    holder, flag = holding_gate(root, "stale-holder")
    proc = start(holder, cache=cache, env=env)
    wait_for(flag)
    proc.send_signal(signal.SIGKILL)  # the gate command dies without releasing anything
    with open(flag) as f:
        os.kill(int(f.read()), signal.SIGKILL)  # its gate's sleep holds the pipe until it goes too
    proc.communicate()
    repo = make_repo(root, "stale")
    code, out = run(repo, cache=cache, env=env)
    assert code == 0 and runs(repo) == 1, (code, out)


def case_the_gate_gets_the_worker_limit(root):
    gate = "#!/bin/sh\necho \"workers=$DK_GATE_WORKERS\"\n"
    for name, env, want in (("workers-default", None, "workers=4"), ("workers-set", {"DK_GATE_WORKERS": "3"},
                                                                      "workers=3")):
        repo = make_repo(root, name, gate)
        code, out = run(repo, cache=os.path.join(root, "cache-" + name), env=env)
        assert code == 0 and want in out.splitlines(), (name, code, out)


def slots_and_workers(root, name, cores, gib, env=None):
    repo = make_repo(root, name, "#!/bin/sh\necho \"workers=$DK_GATE_WORKERS\"\n")
    cache = os.path.join(root, "cache-" + name)
    env = gate_env(repo, cache, {"DK_GATE_WAIT": "1", **(env or {})})

    def gate():
        out = subprocess.run([sys.executable, "-I", "-c", RUN_GATE_ON_FAKED_MACHINE, GATE_PY,
                              json.dumps([cores, gib]), repo], capture_output=True, text=True, env=env)
        return out.returncode, out.stdout + out.stderr

    code, out = gate()
    assert code == 0, (name, code, out)
    workers = re.search(r"^workers=(.*)$", out, re.M).group(1)
    return slots_named_when_all_are_held(os.path.join(cache, "slots"), gate), workers


def slots_named_when_all_are_held(slots_dir, gate):
    more_than_any_machine_has = 20
    held = []
    try:
        for i in range(more_than_any_machine_has):
            held.append(open(os.path.join(slots_dir, f"slot-{i}.lock"), "w"))
            fcntl.flock(held[-1], fcntl.LOCK_EX)
            held[-1].write(f"1 /holder-{i}\n")
            held[-1].flush()
        code, out = gate()
    finally:
        for f in held:
            f.close()
    busy = re.search(r"gates are busy \((.*) held every slot\)", out)
    assert code == 3 and busy, (code, out)
    return len(busy.group(1).split(", "))


def on_machines_in_parallel(root, machines):
    with ThreadPoolExecutor() as pool:
        return dict(zip(machines, pool.map(lambda m: slots_and_workers(root, f"machine-{m[0]}-{m[1]}", *m), machines)))


def case_the_slots_follow_the_machines_cores_and_memory(root):
    machines = {(12, 18): 2, (24, 46): 4, (32, 62): 5, (8, 16): 1, (2, 4): 1}
    got = on_machines_in_parallel(root, machines)
    assert got == {machine: (slots, "4") for machine, slots in machines.items()}, got


def case_memory_limits_a_machine_with_cores_to_spare(root):
    got = slots_and_workers(root, "machine-low-memory", 32, 18)
    assert got == (2, "4"), got


def case_a_machine_that_does_not_tell_its_cores_or_memory_has_two_slots(root):
    minus_one_page = -16384 / 2**30
    machines = [(None, 46), (24, None), (24, minus_one_page)]
    got = on_machines_in_parallel(root, machines)
    assert got == {machine: (2, "4") for machine in machines}, got


def case_the_environment_beats_the_machine(root):
    got = slots_and_workers(root, "machine-env", 24, 46, {"DK_GATE_SLOTS": "7", "DK_GATE_WORKERS": "3"})
    assert got == (7, "3"), got


CASES = [v for k, v in sorted(globals().items()) if k.startswith("case_")]
WORKERS = 4
TIMING_SENSITIVE = [case_a_slot_that_comes_late_and_a_slow_hash_start_no_gate_the_timeout_would_kill,
                    case_three_gates_started_together_run_at_most_two_at_once]


def main():
    failed = 0
    with tempfile.TemporaryDirectory() as root, ThreadPoolExecutor(WORKERS) as pool:
        root = os.path.realpath(root)

        def error(case):
            try:
                case(root)
            except Exception as e:
                return repr(e)

        together = [case for case in CASES if case not in TIMING_SENSITIVE]
        for cases, errors in ((together, pool.map(error, together)), (TIMING_SENSITIVE, map(error, TIMING_SENSITIVE))):
            for case, e in zip(cases, errors):
                failed += e is not None
                print(f"ok   {case.__name__[5:]}" if e is None else f"FAIL {case.__name__[5:]}: {e}", flush=True)
    print(f"\n{len(CASES) - failed}/{len(CASES)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
