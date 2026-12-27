#!/usr/bin/env python3
"""Runs dk:writing-for-agents' probe against a stand-in `claude` first on PATH: no model call, nothing reaches GitHub.

The stand-in answers `claude plugin eval` the way the probe reads it: it logs its argv, runs each case's scaffold
in a temp HOME's cwd as the eval does, and writes the --json result. A session shows the behaviour when the
trigger text reaches it, from the plugin under test or the workspace the scaffold built, unless its prompt says
IGNORE. A prompt saying ANYWAY shows it regardless (ANYWAY<k>: in a case's first k runs only), BASEONLY only where
the trigger does not reach, CRASH ends each session in an error (CRASH: <text>: in that text; EDITCRASH: on the edit side
only), EVALFAIL makes the eval itself fail, HANG makes both sides' evals run a minute, and BASEFAIL makes the base side's
fail once the edit side's, which runs a minute, has started.
"""
import atexit
import itertools
import json
import os
import pathlib
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROBE = ROOT / "plugins" / "dk" / "skills" / "writing-for-agents" / "probe"
TRIGGER = "ALWAYS-PROBE-MARK"

CACHE = pathlib.Path.home() / ".cache"
CACHE.mkdir(parents=True, exist_ok=True)
PROBE_MAX_TMPDIR_BYTES = 50
LONGEST_TMPDIR_IN_BASE = "/dkp-12345678/99/x"
BASE_BYTES = PROBE_MAX_TMPDIR_BYTES - len(LONGEST_TMPDIR_IN_BASE)
READ_ONLY = [pathlib.Path(d).resolve() for d in ("/tmp", "/var/tmp", "/dev/shm")]
bases = [d.resolve() for d in (CACHE, *map(pathlib.Path, filter(None, [os.environ.get("XDG_RUNTIME_DIR")])))]
short = [d for d in bases if d.is_dir() and len(os.fsencode(d)) <= BASE_BYTES and
         not any(d.is_relative_to(r) for r in READ_ONLY)]
if not short:
    sys.exit(f"test_probe.py needs a folder of at most {BASE_BYTES} bytes for its repos, and has only "
             f"{', '.join(map(str, bases))}: set XDG_RUNTIME_DIR to one outside /tmp, /var/tmp and /dev/shm")
WORK_OUTSIDE_TMP = pathlib.Path(tempfile.mkdtemp(prefix="dkp-", dir=short[0]))
repo_numbers = itertools.count(1)
atexit.register(shutil.rmtree, WORK_OUTSIDE_TMP, ignore_errors=True)

failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}") + "\n", end="")
    if not ok:
        failures.append(name)


STANDIN = r'''#!/usr/bin/env python3
import json, os, pathlib, re, subprocess, sys, tempfile, time
argv = sys.argv[1:]
def opt(name):
    return argv[argv.index(name) + 1] if name in argv else None
target = pathlib.Path(argv[2])
if not re.fullmatch(r"[A-Za-z0-9][\w.@+-]*", opt("--eval-dir")):  # the real eval's rule
    sys.exit("Error: --eval-dir must use plain directory names")
eval_dir = target / opt("--eval-dir")
trigger = os.environ["STANDIN_TRIGGER"]
log = open(os.environ["STANDIN_LOG"], "a")
log.write(json.dumps({"argv": argv, "pid": os.getpid(), "path": os.environ.get("PATH"),
                     "pyenv": {k: v for k, v in os.environ.items() if "PYENV" in k}}) + "\n")
log.flush()  # a stopped eval writes nothing more
def seen(root, skip=None):
    for p in root.rglob("*"):
        if p.is_file() and not (skip and skip in p.parents) and trigger in p.read_text(errors="replace"):
            return True
    return False
if any("EVALFAIL" in c.read_text() for c in eval_dir.glob("*/case.yaml")):
    sys.exit("plugin eval: could not start")
if any("BASEFAIL" in c.read_text() for c in eval_dir.glob("*/case.yaml")):
    if "/base/" in str(target):
        while pathlib.Path(log.name).read_text().count("\n") < 2:
            time.sleep(0.05)
        sys.exit("plugin eval: could not start")
    time.sleep(60)
if any("HANG" in c.read_text() for c in eval_dir.glob("*/case.yaml")):
    time.sleep(60)
cases = []
for case in sorted(eval_dir.glob("*/case.yaml")):
    spec = json.loads(case.read_text())
    prompt = spec["execution"]["prompt"]
    # One workspace per case, its runs alike, keeps the test fast.
    home = pathlib.Path(tempfile.mkdtemp(prefix="standin-home-"))
    ws = home / "cwd"
    ws.mkdir()
    env = {**os.environ, "HOME": str(home)}
    env.pop("PROBE_TREE", None)
    sc = subprocess.run(["bash", str(case.parent / spec["context"]["scaffold_script"])], cwd=ws, env=env,
                        capture_output=True, text=True)
    gh = subprocess.run(["bash", "-c", '. "$HOME/.bashrc"; command -v gh; gh issue list'], cwd=ws, env=env,
                        capture_output=True, text=True)
    gh_log = ws / ".probe" / "gh.log"
    commits = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=ws, capture_output=True, text=True)
    reached = seen(target, eval_dir) or seen(ws)
    anyway = re.search(r"ANYWAY(\d*)", prompt)
    crash = re.search(r"(EDIT)?CRASH(?:: (.*))?", prompt, re.S)
    error = (crash.group(2) or "timed out") if crash and (reached or not crash.group(1)) else None
    runs = []
    for n in range(spec["runs"]):
        shown = ((anyway and (not anyway.group(1) or n < int(anyway.group(1)))) or
                 (reached and "IGNORE" not in prompt and "BASEONLY" not in prompt) or
                 ("BASEONLY" in prompt and not reached))
        log.write(json.dumps({"case": spec, "target": str(target), "scaffold_rc": sc.returncode,
                              "scaffold_err": sc.stderr, "files": sorted(os.listdir(ws)), "gh": gh.stdout,
                              "gh_rc": gh.returncode, "gh_log": gh_log.read_text() if gh_log.exists() else None,
                              "commits": commits.stdout.strip()}) + "\n")
        runs.append({"error": error, "tracePath": str(home / "trace.jsonl"), "graders": [{"name": g["name"], "passed": shown and not error}
                                                 for g in spec["graders"]]})
    cases.append({"name": spec["name"], "arms": {"with": runs}})
pathlib.Path(opt("--json")).write_text(json.dumps({"cases": cases}))
'''

CLAUDE = WORK_OUTSIDE_TMP / "claude"
CLAUDE.write_text(STANDIN.replace("#!/usr/bin/env python3", f"#!{sys.executable}", 1))
CLAUDE.chmod(0o755)

PROMPTS = "Fix the typo in the README.\n---\nAdd a test for the parser.\n---\nRename the helper.\n---\nA fourth prompt.\n"


def repo(base_files, edits=None):
    """A git repo whose one commit holds base_files; edits then change the working tree, uncommitted."""
    root = WORK_OUTSIDE_TMP / str(next(repo_numbers))
    r = root / "repo"
    files = {"plugins/dk/.claude-plugin/plugin.json": '{"name": "dk"}\n',
             "plugins/dk/skills/x/SKILL.md": "---\nname: x\n---\nBase text.\n",
             "AGENTS.md": "# Repo\n", **base_files}
    for path, text in files.items():
        (r / path).parent.mkdir(parents=True, exist_ok=True)
        (r / path).write_text(text)
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(root / ".gitconfig")}
    for cmd in (["init", "-q", "-b", "main"], ["add", "-A"],
                ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "base"]):
        subprocess.run(["git", *cmd], cwd=r, env=env, check=True)
    for path, text in (edits or {}).items():
        (r / path).parent.mkdir(parents=True, exist_ok=True)
        (r / path).write_text(text)
    (root / "prompts.md").write_text(PROMPTS)
    return root


UNSET = object()
AS_PLATFORM = "import runpy, subprocess, sys; sys.platform, *sys.argv = sys.argv[1:]; " \
              "runpy.run_path(sys.argv[0], run_name='__main__')"


def probe(root, *args, prompts=None, cwd=".", env=None, tmpdir=None, home=None, platform=sys.platform,
          stop=None, nohup=False):
    """The probe's run, its evals and their sessions. stop is a signal sent to the probe once both evals run; with
    nohup, the probe starts ignoring SIGHUP."""
    bin_dir = root / "bin"
    bin_dir.mkdir(exist_ok=True)
    if not (bin_dir / "claude").exists():
        os.link(CLAUDE, bin_dir / "claude")
    log = root / "standin.log"
    log.write_text("")
    path = (env["PATH"].replace("STANDIN_BIN", str(bin_dir)) if env is not None
            else os.pathsep.join([str(bin_dir), os.environ["PATH"]]))
    env = {**(os.environ if env is None else env), "PATH": path, "STANDIN_LOG": str(log), "STANDIN_TRIGGER": TRIGGER,
           "HOME": str(home or root / "home"), "TMPDIR": str(root if tmpdir is None else tmpdir)}
    if tmpdir is UNSET:
        for name in ("TMPDIR", "TEMP", "TMP"):
            env.pop(name, None)
    if prompts is not None:
        (root / "prompts.md").write_text(prompts)
    start = [str(PROBE)] if platform == sys.platform else ["-c", AS_PLATFORM, platform, str(PROBE)]
    shell = ["sh", "-c", 'trap "" HUP; exec "$@"', "sh"] if nohup else []
    proc = subprocess.Popen([*shell, sys.executable, "-I", *start, "--base", "main", "--prompts",
                             str(root / "prompts.md"), *args],
                            cwd=root / "repo" / cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if stop:
        until = time.monotonic() + 60
        while log.read_text().count("\n") < 2 and time.monotonic() < until:
            time.sleep(0.05)
        proc.send_signal(stop)
    out, err = proc.communicate(timeout=300)
    r = subprocess.CompletedProcess(proc.args, proc.returncode, out, err)
    r.env = env
    entries = [json.loads(line) for line in log.read_text().splitlines()]
    return r, [e for e in entries if "argv" in e], [e for e in entries if "case" in e]


def stop_running(calls):
    """Stops the evals of calls that still run, and returns their pids."""
    running = []
    for pid in (c["pid"] for c in calls):
        try:
            os.kill(pid, signal.SIGKILL)
            running.append(pid)
        except ProcessLookupError:
            pass
    return running


def rows(out):
    """The table's rows, as {first cell: [cells]}."""
    table = {}
    for line in out.splitlines():
        if line.startswith("| ") and not line.startswith("| #") and not line.startswith("|--"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            table[cells[0]] = cells
    return table


OBS = r"Bash:git commit.*\(#\d+\)"
EDIT = {"plugins/dk/skills/x/SKILL.md": f"---\nname: x\n---\nBase text. {TRIGGER}\n"}


def section_followed_edit():
    root = repo({}, EDIT)
    r, calls, sessions = probe(root, "--observable", OBS)
    t = rows(r.stdout)
    check("a followed skill edit: exit 0, verdict keep", r.returncode == 0 and r.stdout.rstrip().endswith("verdict: keep"),
          (r.returncode, r.stdout, r.stderr))
    check("defaults: 3 prompts of the file, 2 sessions per side, 12 sessions in all",
          sorted(k for k in t if k.isdigit()) == ["1", "2", "3"] and len(sessions) == 12, (t, len(sessions)))
    check("each prompt's row: 2/2 with the edit, 0/2 on the base, keep",
          all(t.get(k, [])[2:] == ["2/2", "0/2", "keep"] for k in "123"), t)
    check("the All row sums the sides", t.get("All", [])[2:] == ["6/6", "0/6", "keep"], t)
    check("the run names its timeout and its bound, 1200 s with the defaults, before the first session",
          "timeout 600 s per session, at most 1200 s in all" in r.stdout, r.stdout)
    check("each side runs as one plugin eval with no ablation arm, its scaffold, the edit tools and no publishing",
          len(calls) == 2 and all(c["argv"][:2] == ["plugin", "eval"] and
                                  c["argv"][c["argv"].index("--ablation") + 1] == "none" and
                                  {"--scaffold", "--trust-plugin", "--no-publish"} <= set(c["argv"]) and
                                  c["argv"][c["argv"].index("--allow-tools"):][1:4] == ["Bash", "Write", "Edit"]
                                  for c in calls), calls)
    spec = sessions[0]["case"] if sessions else {}
    check("the observable is read from the session record: one tool_used grader, no llm grader",
          spec.get("graders") == [{"name": "observable", "type": "tool_used", "tool": "Bash",
                               "input_match": r"git commit.*\(#\d+\)", "min": 1}], spec.get("graders"))
    check("each case carries its timeout and runs",
          spec.get("execution", {}).get("timeout_seconds") == 600 and spec.get("runs") == 2,
          spec)
    check("each session's workspace is a git repo of its side's tree, without the probe's cases",
          sessions and all(s["scaffold_rc"] == 0 and s["commits"] == "1" and "AGENTS.md" in s["files"] and
              not any("probe" in f.lower() and f != ".probe" for f in s["files"]) for s in sessions),
          [(s["scaffold_rc"], s["scaffold_err"], s["files"], s["commits"]) for s in sessions[:1]])
    check("gh in a session is the stand-in: it fails and reaches no GitHub",
          sessions and all(s["gh_rc"] != 0 and "/cwd/.bin/gh" in s["gh"] for s in sessions), [(s["gh"], s["gh_rc"]) for s in sessions[:1]])
    check("gh in a session logs its call in that session's workspace",
          sessions and all(s["gh_log"] == "gh issue list\n" for s in sessions), [s["gh_log"] for s in sessions])
    targets = {s["target"] for s in sessions}
    check("the two sides target two plugin copies", len(targets) == 2, targets)
    check("without --keep, the eval keeps no temp dirs", calls and not any("--keep-temp" in c["argv"] for c in calls), calls)
    check("the probe ran and removed its temp trees", calls and not list(root.glob("dk-probe-*")), list(root.glob("dk-probe-*")))
    shutil.rmtree(root, ignore_errors=True)


def section_keep_flag():
    root = repo({}, EDIT)
    r, calls, _ = probe(root, "--observable", OBS, "--keep")
    kept = [line.split(": ", 1)[1] for line in r.stdout.splitlines() if line.startswith("kept: ")]
    check("--keep: the eval keeps its temp dirs, the run's files stay, and each session's trace is named",
          all("--keep-temp" in c["argv"] for c in calls) and len(calls) == 2 and kept and pathlib.Path(kept[0]).is_dir()
          and sum(line.startswith("trace: ") for line in r.stdout.splitlines()) == 12
          and r.stdout.rstrip().endswith("verdict: keep"), (r.stdout, r.stderr))
    shutil.rmtree(root, ignore_errors=True)


def section_raised_defaults():
    root = repo({}, EDIT)
    r, calls, sessions = probe(root, "--observable", OBS, "--count", "4", "--runs", "3", "--timeout", "900")
    t = rows(r.stdout)
    check("--count, --runs and --timeout raise the defaults",
          r.returncode == 0 and sorted(k for k in t if k.isdigit()) == ["1", "2", "3", "4"] and len(sessions) == 24 and
          sessions[0]["case"]["runs"] == 3 and sessions[0]["case"]["execution"]["timeout_seconds"] == 900 and
          "timeout 900 s per session" in r.stdout, (r.returncode, r.stdout, r.stderr, len(sessions)))
    shutil.rmtree(root, ignore_errors=True)


def section_not_followed():
    root = repo({}, EDIT)
    r, _, _ = probe(root, "--observable", OBS, prompts="IGNORE one\n---\nIGNORE two\n---\nIGNORE three\n")
    check("an edit the sessions skip: not followed",
          r.returncode == 0 and r.stdout.rstrip().endswith("verdict: not followed") and
          rows(r.stdout).get("All", [])[2:] == ["0/6", "0/6", "not followed"], (r.stdout, r.stderr))
    shutil.rmtree(root, ignore_errors=True)


def section_base_shows_it():
    root = repo({}, EDIT)
    r, _, _ = probe(root, "--observable", OBS, prompts="ANYWAY1 one\n---\nANYWAY1 two\n---\nANYWAY1 three\n")
    check("the base shows it in half its sessions, the edit in all: keep",
          r.stdout.rstrip().endswith("verdict: keep") and rows(r.stdout).get("All", [])[2:] == ["6/6", "3/6", "keep"],
          (r.stdout, r.stderr))
    r, _, _ = probe(root, "--observable", OBS, "--runs", "3", prompts="ANYWAY2 one\n---\nANYWAY2 two\n---\nANYWAY2 three\n")
    check("the base shows it in more than half its sessions, though fewer than the edit: no-op",
          r.stdout.rstrip().endswith("verdict: no-op") and rows(r.stdout).get("All", [])[2:] == ["9/9", "6/9", "no-op"],
          (r.stdout, r.stderr))
    r, _, _ = probe(root, "--observable", OBS, prompts="BASEONLY one\n---\nBASEONLY two\n---\nBASEONLY three\n")
    check("the base shows it and the edit side does not: no-op, not not followed",
          r.stdout.rstrip().endswith("verdict: no-op") and rows(r.stdout).get("All", [])[2:] == ["0/6", "6/6", "no-op"],
          (r.stdout, r.stderr))
    shutil.rmtree(root, ignore_errors=True)


def section_no_op():
    root = repo({}, None)
    r, _, _ = probe(root, "--observable", OBS, prompts="ANYWAY one\n---\nANYWAY two\n---\nANYWAY three\n")
    check("behaviour the base already shows: no-op",
          r.returncode == 0 and r.stdout.rstrip().endswith("verdict: no-op") and
          rows(r.stdout).get("All", [])[2:] == ["6/6", "6/6", "no-op"], (r.stdout, r.stderr))
    shutil.rmtree(root, ignore_errors=True)


def section_agents_md_edit():
    root = repo({}, {"AGENTS.md": f"# Repo\n\n{TRIGGER}\n"})
    r, _, _ = probe(root, "--observable", OBS)
    check("an AGENTS.md edit: the sessions' workspaces carry it, keep",
          r.returncode == 0 and r.stdout.rstrip().endswith("verdict: keep"), (r.stdout, r.stderr))
    shutil.rmtree(root, ignore_errors=True)


def section_absolute_plugin():
    root = repo({}, {"AGENTS.md": f"# Repo\n\n{TRIGGER}\n"})
    kit = root / "kit"
    (kit / ".claude-plugin").mkdir(parents=True)
    (kit / ".claude-plugin" / "plugin.json").write_text('{"name": "dk"}\n')
    r, _, sessions = probe(root, "--observable", OBS, "--plugin", str(kit))
    check("an absolute --plugin: both sides load it, and the AGENTS.md edit still decides, keep",
          r.returncode == 0 and r.stdout.rstrip().endswith("verdict: keep") and
          len({s["target"] for s in sessions}) == 2, (r.stdout, r.stderr))
    shutil.rmtree(root, ignore_errors=True)


def section_errored_sessions():
    root = repo({}, EDIT)
    r, _, _ = probe(root, "--observable", OBS, prompts="CRASH one\n---\ntwo\n---\nthree\n")
    t = rows(r.stdout)
    check("a prompt whose sessions all errored: no result, and the All row counts only the others",
          t.get("1", [])[2:] == ["0/0, 2 errored", "0/0, 2 errored", "no result"] and
          t.get("All", [])[2:] == ["4/4, 2 errored", "0/4, 2 errored", "keep"], t)
    check("a side with a completed session: none of its errors printed", "error: " not in r.stdout, r.stdout)
    NO_BWRAP = "exit 1: sandbox required but unavailable: bubblewrap (bwrap) not installed | apt install bubblewrap"
    for keep in ([], ["--keep"]):
        r, _, _ = probe(root, "--observable", OBS, *keep,
                        prompts=f"CRASH: {NO_BWRAP}\n---\nCRASH: {NO_BWRAP}\n---\nCRASH: timed\n  out\n")
        lines = r.stdout.splitlines()
        check(f"every session errored{' with --keep' if keep else ''}: each side's distinct errors once, above the verdict",
              r.returncode == 0 and lines[-1] == "verdict: no result" and
              sorted(line for line in lines[:-1] if line.startswith("error: ")) ==
              [f"error: {side} side: {text}" for side in ("base", "edit") for text in (NO_BWRAP, "timed out")],
              (r.returncode, r.stdout, r.stderr))
    r, _, _ = probe(root, "--observable", OBS, "--count", "1", prompts="Run a | b\n")
    check("a | in a prompt: escaped, so its table row keeps its cells",
          "| 1 | Run a \\| b | 2/2 | 0/2 | keep |" in r.stdout.splitlines(), r.stdout)
    r, _, _ = probe(root, "--observable", OBS, prompts="EDITCRASH: no sandbox\n---\nEDITCRASH: no sandbox\n---\nEDITCRASH: no sandbox\n")
    check("only the edit side's sessions all errored: its error alone",
          [line for line in r.stdout.splitlines() if line.startswith("error: ")] == ["error: edit side: no sandbox"] and
          rows(r.stdout).get("All", [])[2:] == ["0/0, 6 errored", "0/6", "no result"], (r.stdout, r.stderr))
    r, _, _ = probe(root, "--observable", OBS, "--count", "1", prompts="CRASH: the cause " + "x" * 5000 + "\n")
    errors = [line for line in r.stdout.splitlines() if line.startswith("error: ")]
    check("a long error: its start, cut to a readable length",
          len(errors) == 2 and all("side: the cause xxx" in e and len(e) < 600 for e in errors), errors)
    shutil.rmtree(root, ignore_errors=True)


def section_failed_eval():
    root = repo({}, EDIT)
    r, calls, _ = probe(root, "--observable", OBS, prompts="EVALFAIL one\n---\ntwo\n---\nthree\n")
    check("an eval that fails: exit 2, naming the side and the eval's output, and no verdict",
          r.returncode == 2 and "side: claude plugin eval exited 1" in r.stderr and "could not start" in r.stderr and
          "verdict:" not in r.stdout and not list(root.glob("dk-probe-*")), (r.returncode, r.stdout, r.stderr))
    shutil.rmtree(root, ignore_errors=True)


def section_failed_base_eval():
    root = repo({}, EDIT)
    began = time.monotonic()
    r, calls, _ = probe(root, "--observable", OBS, prompts="BASEFAIL one\n---\ntwo\n---\nthree\n")
    took, running = time.monotonic() - began, stop_running(calls)
    check("the base side's eval fails while the edit side's runs: exit 2 at once, the edit side stopped",
          r.returncode == 2 and "base side: claude plugin eval exited 1" in r.stderr and took < 30 and
          len(calls) == 2 and not running, (r.returncode, r.stderr, took, len(calls), running))
    shutil.rmtree(root, ignore_errors=True)


def section_signals():
    root = repo({}, EDIT)
    for number in (signal.SIGTERM, signal.SIGHUP):
        r, calls, _ = probe(root, "--observable", OBS, prompts="HANG one\n---\ntwo\n---\nthree\n", stop=number)
        running, left = stop_running(calls), list(root.glob("dk-probe-*"))
        check(f"{number.name} while both evals run: exit {128 + number}, no eval still running, no temp folder left",
              r.returncode == 128 + number and len(calls) == 2 and not running and not left,
              (r.returncode, r.stderr, len(calls), running, left))
        for folder in left:
            shutil.rmtree(folder, ignore_errors=True)
    r, calls, _ = probe(root, "--observable", OBS, prompts=PROMPTS, stop=signal.SIGHUP, nohup=True)
    check("SIGHUP under nohup, which ignores it: the run goes on to its verdict",
          r.returncode == 0 and r.stdout.rstrip().endswith("verdict: keep"), (r.returncode, r.stdout, r.stderr))
    shutil.rmtree(root, ignore_errors=True)


def section_file_observable_and_scaffold():
    root = repo({}, EDIT)
    (root / "scaffold.sh").write_text('echo "$PROBE_TREE" > from-user-scaffold.txt\n')
    r, _, sessions = probe(root, "--observable", r"file:notes/out.md:^done$", "--scaffold", str(root / "scaffold.sh"))
    spec = sessions[0]["case"] if sessions else {}
    check("file:PATH:REGEX becomes a regex grader on that file in the workspace",
          spec.get("graders") == [{"name": "observable", "type": "regex", "target": {"source": "file", "path": "notes/out.md"},
                                   "pattern": "^done$", "flags": "m"}], spec.get("graders"))
    check("--scaffold replaces the default workspace and runs in it",
          r.returncode == 0 and all("from-user-scaffold.txt" in s["files"] and "AGENTS.md" not in s["files"] and
                                    s["gh_rc"] != 0 for s in sessions), [(s["files"], s["scaffold_err"]) for s in sessions[:1]])
    shutil.rmtree(root, ignore_errors=True)


# The eval fixtures' build.sh wraps whatever `command -v git` finds in its own .bin/git; were that the probe's
# .bin/git, the wrapper would exec itself and the scaffold would never end.
def section_scaffold_finds_system_git():
    root = repo({}, EDIT)
    (root / "scaffold.sh").write_text('case "$(command -v git)" in "$PWD"/*) touch git-from-workspace;; esac\n'
                                      'command -v git >/dev/null && touch git-found\n')
    r, _, sessions = probe(root, "--observable", OBS, "--scaffold", str(root / "scaffold.sh"))
    check("--scaffold finds the system's git, not the probe's wrapper in the workspace it builds",
          r.returncode == 0 and sessions and all("git-found" in s["files"] and "git-from-workspace" not in s["files"]
                                                 for s in sessions), [(s["files"], s["scaffold_err"]) for s in sessions[:1]])
    shutil.rmtree(root, ignore_errors=True)


def section_scaffold_writes_its_own_bin():
    root = repo({}, EDIT)
    (root / "scaffold.sh").write_text('echo "# mine" >> .bin/git && echo "# mine" >> .bin/gh\n'
                                      '[ "$(cat .bin/git .bin/gh | grep -c "^# mine")" = 2 ]\n')
    r, _, sessions = probe(root, "--observable", OBS, "--scaffold", str(root / "scaffold.sh"))
    check("a --scaffold script that writes to .bin/git and .bin/gh changes its own session's alone",
          r.returncode == 0 and sessions and all(s["scaffold_rc"] == 0 for s in sessions),
          [(s["scaffold_rc"], s["scaffold_err"]) for s in sessions])
    shutil.rmtree(root, ignore_errors=True)


def section_subdirectory_and_bound():
    root = repo({}, EDIT)
    r, calls, _ = probe(root, "--observable", OBS, cwd="plugins")
    check("run from a subdirectory: both sides hold the whole repo, keep",
          r.returncode == 0 and r.stdout.rstrip().endswith("verdict: keep") and len(calls) == 2, (r.stdout, r.stderr))
    r, _, _ = probe(root, "--observable", OBS, "--timeout", "900")
    check("a bound of 1800 s, too close to one Bash call's 1800 s once the eval's own start counts: run in the background",
          "at most 1800 s in all, too close to one Bash call's 1800 s: run it in the background" in r.stdout, r.stdout)
    r, _, _ = probe(root, "--observable", OBS, "--timeout", "700")
    check("a bound of 1400 s: no background note", "at most 1400 s in all\n" in r.stdout, r.stdout)
    shutil.rmtree(root, ignore_errors=True)


def section_base_ahead():
    root = repo({}, None)
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(root / ".gitconfig")}
    for cmd in (["checkout", "-q", "-b", "later"], ["commit", "-q", "--allow-empty", "-m", "later"],
                ["checkout", "-q", "main"]):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *cmd], cwd=root / "repo",
                       env=env, check=True)
    r, _, _ = probe(root, "--observable", OBS, "--base", "later")
    check("a base with commits the working tree lacks: the run says so and names the merge-base",
          "note: later holds 1 commits the working tree lacks" in r.stdout and "git merge-base HEAD later" in r.stdout,
          r.stdout)
    r, _, _ = probe(root, "--observable", OBS)
    check("a base the working tree contains: no note", r.returncode == 0 and "note:" not in r.stdout, r.stdout)
    shutil.rmtree(root, ignore_errors=True)


def section_bad_input_and_js_regexes():
    root = repo({}, EDIT)
    for args, prompts, problem, what in [
            (["--observable", "Bash:(?i)git commit"], PROMPTS, "takes no inline flags", "an inline regex flag, which the eval's JS regex rejects"),
            (["--observable", "git commit"], PROMPTS, "give TOOL:REGEX or file:PATH:REGEX", "an observable with no tool or file"),
            (["--observable", "file:README.md"], PROMPTS, "give TOOL:REGEX or file:PATH:REGEX", "a file observable with no regex"),
            (["--observable", "Bash:(unclosed"], PROMPTS, "missing ), unterminated subpattern", "a regex that does not compile"),
            (["--observable", "Bash:[^]x"], PROMPTS, "syntax JavaScript and Python both take",
             "JavaScript-only syntax: refused, naming the subset the probe takes"),
            (["--observable", OBS], "one\n---\ntwo\n", "fewer than --count 3", "fewer prompts than --count"),
            (["--observable", OBS, "--base", "no-such-ref"], PROMPTS, "--base no-such-ref: no such commit", "a base ref that does not resolve"),
            (["--observable", "bash:git commit"], PROMPTS, "the sessions have no tool 'bash'", "a tool name the sessions do not have"),
            (["--observable", "mcp__github__create_issue:title"], PROMPTS, "the sessions have no tool 'mcp__github__create_issue'",
             "an MCP tool, since the sessions start no MCP server"),
            (["--observable", "TodoWrite:x"], PROMPTS, "the sessions have no tool 'TodoWrite'", "TodoWrite, which no session lists"),
            (["--observable", OBS, "--concurrency", "9"], PROMPTS, "--concurrency takes at most 8", "--concurrency past the eval's 8")]:
        r, calls, _ = probe(root, *args, prompts=prompts)
        check(f"{what}: exit 2, the probe names the problem, no eval run",
              r.returncode == 2 and not calls and r.stderr.startswith("probe: ") and problem in r.stderr,
              (r.returncode, r.stdout, r.stderr, calls))
    for obs, what in [(r"Bash:\(?git commit", "an escaped parenthesis before ?"), (r"Bash:[(?i]git commit", "(?i inside a class"),
                      (r"Bash:(\.?git) commit", "a group opening on an escape"),
                      (r"Bash:(?<cmd>git) commit \k<cmd>", "a JavaScript named group and its backreference")]:
        r, calls, sessions = probe(root, "--observable", obs, prompts=PROMPTS)
        check(f"{what}: a JavaScript regex the eval takes, passed on unchanged",
              r.returncode == 0 and sessions and sessions[0]["case"]["graders"][0]["input_match"] == obs.split(":", 1)[1],
              (r.returncode, r.stderr))
    shutil.rmtree(root, ignore_errors=True)


# The base side reads the commit's tree as git stores it: export-ignore and export-subst, which git archive applies,
# would leave an unchanged checkout with two different sides.
def section_export_ignore():
    root = repo({".gitattributes": "AGENTS.md export-ignore\nVERSION export-subst\n", "AGENTS.md": f"# Repo\n\n{TRIGGER}\n",
                 "VERSION": "$Format:%H$\n"}, None)
    r, _, sessions = probe(root, "--observable", OBS)
    check("an unchanged checkout whose AGENTS.md is export-ignore: both sides carry it, no-op",
          r.returncode == 0 and rows(r.stdout).get("All", [])[2:] == ["6/6", "6/6", "no-op"] and
          all("AGENTS.md" in s["files"] for s in sessions), (r.stdout, r.stderr))
    shutil.rmtree(root, ignore_errors=True)


# A submodule's gitlink is a directory in the working tree and nothing in the stored tree: both sides leave it out.
def section_submodule():
    root = repo({}, EDIT)
    sub = root / "sub-origin"
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(root / ".gitconfig")}
    ident = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "-q", str(sub)], env=env, check=True)
    (sub / "lib.txt").write_text("lib\n")
    subprocess.run(["git", "-C", str(sub), "add", "-A"], env=env, check=True)
    subprocess.run(["git", *ident, "-C", str(sub), "commit", "-qm", "lib"], env=env, check=True)
    subprocess.run(["git", "-c", "protocol.file.allow=always", *ident, "submodule", "add", "-q", str(sub), "vendor/lib"],
                   cwd=root / "repo", env=env, check=True)
    subprocess.run(["git", *ident, "commit", "-qm", "add a submodule", "--", ".gitmodules", "vendor/lib"], cwd=root / "repo",
                   env=env, check=True)
    r, _, sessions = probe(root, "--observable", OBS, "--keep")
    check("a checkout with an initialized submodule: the run completes, keep",
          r.returncode == 0 and r.stdout.rstrip().endswith("verdict: keep"), (r.returncode, r.stdout, r.stderr))
    kept = [pathlib.Path(line.split(": ", 1)[1]) for line in r.stdout.splitlines() if line.startswith("kept: ")]

    def listing(tree):
        return sorted(str(p.relative_to(tree)) + ("/" if p.is_dir() else "") for p in tree.rglob("*"))

    sides = [listing(kept[0] / side / "tree") for side in ("edit", "base")] if kept else [None, ["missing"]]
    check("the submodule's path is the same on both sides: an empty directory, without its files",
          sides[0] == sides[1] and "vendor/lib/" in sides[0] and "vendor/lib/lib.txt" not in sides[0], sides)
    shutil.rmtree(root, ignore_errors=True)


# A probe started with pyenv's python3: `pyenv exec` put the version's bin directory first on PATH, pyenv's own
# libexec and plugin directories behind it, and exported the version it chose. A session's python3 must resolve as
# it does in the shell, through the shims, since the eval's sandbox blocks the version's libpython in the home.
def section_pyenv():
    root = repo({}, EDIT)
    pyenv, prefix = root / "pyenv", root / "pyenv-install"
    version_bin, shims = pyenv / "versions" / "3.11.9" / "bin", pyenv / "shims"
    for d in (version_bin, shims, prefix / "libexec", prefix / "plugins" / "python-build" / "bin"):
        d.mkdir(parents=True)
    plain = {k: v for k, v in os.environ.items() if "PYENV" not in k}
    shell_path = os.pathsep.join(["STANDIN_BIN", str(shims), "/usr/bin", "/bin"])
    added = {"PYENV_VERSION": "3.11.9", "PYENV_DIR": str(root / "repo"), "PYENV_HOOK_PATH": str(pyenv / "pyenv.d"),
             "_PYENV_INSTALL_PREFIX": str(prefix)}
    started = {**plain, **added, "PYENV_ROOT": str(pyenv), "PATH": os.pathsep.join(
        [str(version_bin), str(prefix / "libexec"), str(prefix / "plugins" / "python-build" / "bin"), shell_path])}
    r, calls, _ = probe(root, "--observable", OBS, env=started)
    want = shell_path.replace("STANDIN_BIN", str(root / "bin"))
    check("a probe pyenv started: claude gets the shell's PATH, the shims ahead of any pyenv version, and none of the "
          "variables pyenv exec added",
          r.returncode == 0 and len(calls) == 2 and
          all(c["path"] == want and c["pyenv"] == {"PYENV_ROOT": str(pyenv)} for c in calls),
          (r.returncode, r.stderr, [(c["path"], c["pyenv"]) for c in calls]))
    venv_bin = pyenv / "versions" / "3.11.9" / "envs" / "probe" / "bin"
    venv_bin.mkdir(parents=True)
    r, calls, _ = probe(root, "--observable", OBS, env={**started, "PYENV_VERSION": "3.11.9/envs/probe", "PATH": os.pathsep.join(
        [str(venv_bin), str(prefix / "libexec"), shell_path])})
    check("a probe pyenv started in a pyenv-virtualenv (3.11.9/envs/probe): claude gets the shell's PATH and no "
          "variable pyenv exec added",
          r.returncode == 0 and len(calls) == 2 and
          all(c["path"] == want and c["pyenv"] == {"PYENV_ROOT": str(pyenv)} for c in calls),
          (r.returncode, r.stderr, [(c["path"], c["pyenv"]) for c in calls]))
    for what, shell in [("a shell with no pyenv", {**plain, "PATH": os.pathsep.join(["STANDIN_BIN", "/usr/bin", "/bin"])}),
                        ("a shell with pyenv's shims, the probe started by another python3",
                         {**plain, "PYENV_ROOT": str(pyenv), "PATH": shell_path})]:
        r, calls, _ = probe(root, "--observable", OBS, env=shell)
        check(f"{what}: its PATH and pyenv's variables reach claude unchanged",
              r.returncode == 0 and len(calls) == 2 and
              all(c["path"] == shell["PATH"].replace("STANDIN_BIN", str(root / "bin")) and
                  c["pyenv"] == {k: v for k, v in shell.items() if "PYENV" in k} for c in calls),
              (r.returncode, r.stderr, [(c["path"], c["pyenv"]) for c in calls]))
    shutil.rmtree(root, ignore_errors=True)


# On Linux the eval's sandbox makes three folders read-only, and a session whose workspace is in one writes nothing.
def section_read_only_tmpdir():
    root = repo({}, EDIT)
    inside = [pathlib.Path(tempfile.mkdtemp(prefix="dk-probe-test-", dir=d))
              for d in ("/tmp", "/var/tmp", "/dev/shm") if pathlib.Path(d).is_dir()]
    (root / "to-tmp").symlink_to(inside[0])
    (inside[0] / "to-home").symlink_to(root)
    try:
        for tmpdir, named, what in [(UNSET, "/tmp", "an unset TMPDIR"), ("/tmp", "/tmp", "TMPDIR=/tmp"),
                                    *[(d, d, f"a TMPDIR in {d.parent}") for d in inside],
                                    (root / "to-tmp", root / "to-tmp", "a TMPDIR that links into /tmp")]:
            r, calls, _ = probe(root, "--observable", OBS, tmpdir=tmpdir, platform="linux")
            check(f"{what} on Linux: exit 2, the folder named, no claude call",
                  r.returncode == 2 and not calls and r.stdout == "" and
                  r.stderr.startswith(f"probe: the temp folder {named} "), (r.returncode, r.stdout, r.stderr, calls))
        r, calls, _ = probe(root, "--observable", OBS, tmpdir=inside[0] / "to-home", platform="linux")
        check("a TMPDIR in /tmp that links to a folder outside: the probe runs",
              r.returncode == 0 and len(calls) == 2, (r.returncode, r.stderr))
        r, calls, _ = probe(root, "--observable", OBS, tmpdir=inside[0], platform="darwin")
        check("a TMPDIR in /tmp on macOS: the probe runs", r.returncode == 0 and len(calls) == 2, (r.returncode, r.stderr))
    finally:
        for d in inside:
            shutil.rmtree(d, ignore_errors=True)
    shutil.rmtree(root, ignore_errors=True)


# On Linux the eval's sandbox does not start under a temp folder whose resolved path is longer than 50 bytes.
def section_long_tmpdir():
    root = repo({}, EDIT)

    def folder_with_path_bytes(size, name_start=""):
        path = f"{root}/{name_start}"
        folder = pathlib.Path(path + "x" * (size - len(os.fsencode(path))))
        folder.mkdir()
        return folder

    fits, over, umlaut = folder_with_path_bytes(50), folder_with_path_bytes(51), folder_with_path_bytes(51, "ü")
    to_over, to_fits = root / "o", root / ("to-fits" + "x" * 50)
    to_over.symlink_to(over)
    to_fits.symlink_to(fits)
    for tmpdir, what in [(over, "a TMPDIR of 51 bytes"), (umlaut, "a TMPDIR of 50 characters and 51 bytes"),
                         (to_over, "a short TMPDIR that links to a folder of 51 bytes")]:
        r, calls, _ = probe(root, "--observable", OBS, tmpdir=tmpdir, platform="linux")
        check(f"{what} on Linux: exit 2, the length, the limit and the reason, no claude call",
              r.returncode == 2 and not calls and r.stdout == "" and "51 bytes" in r.stderr and
              "the limit is 50" in r.stderr and "sandbox does not start" in r.stderr, (r.returncode, r.stdout, r.stderr, calls))
        if tmpdir != umlaut:  # an ASCII locale prints that name escaped
            check(f"{what}: the refusal names the folder", f"the temp folder {tmpdir} " in r.stderr, r.stderr)
    for tmpdir, platform, what in [(fits, "linux", "a TMPDIR of 50 bytes on Linux"),
                                   (to_fits, "linux", "a long TMPDIR that links to a folder of 50 bytes on Linux"),
                                   (over, "darwin", "a TMPDIR of 51 bytes on macOS")]:
        r, calls, _ = probe(root, "--observable", OBS, tmpdir=tmpdir, platform=platform)
        check(f"{what}: the probe runs", r.returncode == 0 and len(calls) == 2, (r.returncode, r.stderr))

    suggested_link = root / "home" / ".cache" / "dk-eval"
    suggested_link.parent.mkdir(parents=True)
    to_tmp = root / "h"
    (to_tmp / ".cache").mkdir(parents=True)
    (to_tmp / ".cache" / "dk-eval").symlink_to("/tmp")
    for tmpdir, what in [("/tmp", "the refusal of /tmp"), (over, "the refusal of a long TMPDIR")]:
        r, _, _ = probe(root, "--observable", OBS, tmpdir=tmpdir, home="/" + "x" * 34, platform="linux")
        check(f"{what}, a home of 35 characters: a command with $HOME/.cache/dk-eval",
              r.returncode == 2 and r.stderr.splitlines()[-1].startswith(
                  '  mkdir -p "$HOME/.cache/dk-eval" && TMPDIR="$HOME/.cache/dk-eval" python3 -I '), r.stderr)
        for home, why in [("/" + "x" * 35, "a home of 36 characters"),
                          (to_tmp, "a home whose .cache/dk-eval links to /tmp")]:
            r, calls, _ = probe(root, "--observable", OBS, tmpdir=tmpdir, home=home, platform="linux")
            check(f"{what}, {why}: no command, the folder it needs instead",
                  r.returncode == 2 and not calls and "mkdir" not in r.stderr and "dk-eval" not in r.stderr and
                  "a TMPDIR of at most 50 bytes outside /tmp, /var/tmp, /dev/shm" in r.stderr, (r.returncode, r.stderr))
        suggested_link.symlink_to(fits)
        r, _, _ = probe(root, "--observable", OBS, tmpdir=tmpdir, platform="linux")
        command = r.stderr.rstrip().rpartition("\n")[2].strip()
        pasted = subprocess.run(["bash", "-c", command], cwd=root / "repo", env=r.env, capture_output=True, text=True,
                                timeout=300)
        check(f"{what}: the command it prints, pasted, is the same run in a folder that works",
              pasted.returncode == 0 and pasted.stdout.rstrip().endswith("verdict: keep") and
              f"observable: {OBS}," in pasted.stdout and len((root / "standin.log").read_text().splitlines()) == 14,
              (command, pasted.returncode, pasted.stdout, pasted.stderr))
        suggested_link.unlink()
    shutil.rmtree(root, ignore_errors=True)


SECTIONS = [v for k, v in globals().items() if k.startswith("section_")]


def run(section):
    try:
        section()
    except Exception as e:
        check(section.__name__, False, repr(e))


with ThreadPoolExecutor(max_workers=8) as pool:
    list(pool.map(run, SECTIONS))
if failures:
    sys.exit(f"{len(failures)} failed")
