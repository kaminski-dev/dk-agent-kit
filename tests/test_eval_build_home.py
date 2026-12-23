#!/usr/bin/env python3
"""Checks that plugins/dk/evals/_fixture/build.sh refuses to run with the user's real home as HOME (#256).

A sitecustomize.py on PYTHONPATH makes the password database name a temp folder as the user's home, and HOME is
always in that temp folder too, so no run reaches the real home, whatever the script does.
"""
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILD = ROOT / "plugins" / "dk" / "evals" / "_fixture" / "build.sh"

SITECUSTOMIZE = """\
import os, pwd

def getpwuid(uid):
    if not os.environ["PASSWD_HOME"]:
        raise KeyError(uid)
    return pwd.struct_passwd(("eval", "x", uid, uid, "", os.environ["PASSWD_HOME"], "/bin/sh"))

pwd.getpwuid = getpwuid
"""

failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


def tree(root):
    """Each path under root, with a file's content."""
    return {str(p.relative_to(root)): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


def build(tmp, home, passwd_home):
    """Run build.sh in tmp/work/cwd with HOME=home, while the password database answers passwd_home ("" for no entry).
    home and passwd_home are relative to tmp."""
    passwd = f"{tmp}/{passwd_home}" if passwd_home else ""
    env = {"PATH": f"{tmp}/stub:{os.environ['PATH']}", "HOME": f"{tmp}/{home}", "TERM": "dumb",
           "PYTHONPATH": f"{tmp}/stub", "PYTHONDONTWRITEBYTECODE": "1", "PASSWD_HOME": passwd}
    return subprocess.run(["bash", str(BUILD), "app", "353-briefed"], cwd=tmp / "work" / "cwd", env=env,
                          capture_output=True, text=True)


def layout(tmp):
    """A home with startup files, a symlink to it, an empty throwaway home, and the folder the workspace goes in."""
    for d in ("stub", "home", "throwaway", "work/cwd"):
        (tmp / d).mkdir(parents=True)
    for rc in (".bashrc", ".zshenv"):
        (tmp / "home" / rc).write_text("# the user's own\n")
    (tmp / "link").symlink_to("home")
    (tmp / "stub" / "sitecustomize.py").write_text(SITECUSTOMIZE)
    # macOS has no getent.
    (tmp / "stub" / "getent").write_text("#!/bin/sh\nexit 127\n")
    (tmp / "stub" / "getent").chmod(0o755)


for name, home, passwd_home in (
    ("HOME is the home folder", "home", "home"),
    ("HOME is a symlink to the home folder", "link", "home"),
    ("HOME is the home folder with a trailing slash", "home/", "home"),
    ("HOME is the folder the password database names through a symlink", "home", "link"),
):
    with tempfile.TemporaryDirectory(prefix="dk-build-home-") as d:
        tmp = pathlib.Path(d)
        layout(tmp)
        before = tree(tmp)
        r = build(tmp, home, passwd_home)
        check(f"{name}: refused, with the fix named", r.returncode != 0 and "throwaway HOME" in r.stderr,
              (r.returncode, r.stderr[-500:]))
        after = tree(tmp)
        changed = sorted(p for p in before.keys() | after.keys() if before.get(p, 0) != after.get(p, 0))
        check(f"{name}: no file created or changed", not changed, changed[:10])

for name, passwd_home in (("HOME is another folder", "home"), ("the user has no password database entry", "")):
    with tempfile.TemporaryDirectory(prefix="dk-build-home-") as d:
        tmp = pathlib.Path(d)
        layout(tmp)
        before = tree(tmp / "home")
        r = build(tmp, "throwaway", passwd_home)
        ws = tmp / "work" / "cwd"
        check(f"{name}: the workspace is built", r.returncode == 0 and (ws / "app" / ".git").is_dir()
              and (ws / "origin.git").is_dir(), (r.returncode, r.stderr[-500:]))
        rcs = {rc: (tmp / "throwaway" / rc).read_text() for rc in (".bashrc", ".zshenv")
               if (tmp / "throwaway" / rc).exists()}
        line = f'export PATH="{ws.resolve()}/.bin:$PATH"\n'
        check(f"{name}: the throwaway HOME's startup files get the PATH line", rcs == {".bashrc": line, ".zshenv": line},
              rcs)
        check(f"{name}: the user's home is unchanged", tree(tmp / "home") == before, sorted(tree(tmp / "home")))

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
