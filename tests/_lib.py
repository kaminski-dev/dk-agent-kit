"""What the script and hook tests share: check() and finish() for a file of top-level checks, run_cases() for a file of
case_ functions, git(), write(), commit() and git_repo() for fixture repos, and load() for a script.

`python3 -I` keeps a test's folder off sys.path, so a test adds this one before it imports from _lib. tests/run.py maps
no check to this file, so a change to it runs every check.
"""
import importlib.machinery
import importlib.util
import os
import pathlib
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
failures = []


def check(name, ok, detail=""):
    # One write per line: print's own newline is a second one, which another thread's line can get in front of.
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}") + "\n", end="", flush=True)
    if not ok:
        failures.append(name)


def finish():
    """The last line of a test file: names the failed checks and exits 1 when there are any."""
    print(f"\n{'FAILED: ' + ', '.join(failures) if failures else 'all passed'}")
    sys.exit(1 if failures else 0)


def run_cases(names, before=None, workers=1, alone=()):
    """Runs each case_ function in names, a test file's globals(), as a check, then finishes. A case that takes an
    argument gets a temp folder of its own; before(folder) runs first, in the case's thread. `workers` cases run at
    once, but those in `alone` run one at a time after the others."""
    def error(case):
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                folder = os.path.realpath(folder)
                if before:
                    before(folder)
                case(*[folder][:case.__code__.co_argcount])
        except Exception as e:
            return repr(e)

    together = [case for name, case in names.items() if name.startswith("case_") and case not in alone]
    with ThreadPoolExecutor(workers) as pool:
        for cases, errors in ((together, pool.map(error, together)), (alone, map(error, alone))):
            for case, e in zip(cases, errors):
                check(case.__name__[5:], e is None, e)
    finish()


def git(path, *args):
    """git's output, stripped, for a command in `path`. It reads neither the user's git config nor the GIT_ variables a
    git hook sets, which would send a fixture's commit to the caller's repo."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    out = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", path, *args], text=True,
                         capture_output=True, env={**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
    if out.returncode != 0:
        raise RuntimeError(f"git {' '.join(map(str, args))}: {out.stderr}")
    return out.stdout.strip()


def write(folder, files, executable=False):
    """Writes files, {path under folder: text}; None deletes the file."""
    for rel, text in files.items():
        path = pathlib.Path(folder, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        if text is None:
            path.unlink()
            continue
        path.write_text(text)
        if executable:
            path.chmod(0o755)


def commit(repo, message="change", files=None):
    """Commits files, as write() takes them, with everything else that changed in repo; returns the SHA."""
    write(repo, files or {})
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def git_repo(files, branch="main"):
    """A repo in a new temp folder, as a Path, whose branch holds files in one commit."""
    repo = pathlib.Path(tempfile.mkdtemp(prefix="dk-repo-"))
    git(repo, "init", "-q", "-b", branch)
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    commit(repo, "base", files)
    return repo


def load(path):
    """The module in the script at path, whose name need not be importable (guard-bash.py, tier)."""
    path = pathlib.Path(path)
    loader = importlib.machinery.SourceFileLoader(path.stem.replace("-", "_"), str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module
