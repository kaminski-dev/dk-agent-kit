#!/usr/bin/env python3
"""Checks that a failing check or case in a test file built on tests/_lib.py prints its name and exits 1, which every
script and hook test relies on. It uses plain asserts, so a broken _lib.py cannot pass its own test."""
import pathlib
import subprocess
import sys

TESTS = str(pathlib.Path(__file__).resolve().parent)
CASES = ("def case_good(folder):\n    open(folder + '/made', 'x').close()\n"
         "def case_also_good(folder):\n    open(folder + '/made', 'x').close()\n"
         "def case_no_folder():\n    pass\n")
BAD = "def case_bad():\n    assert False, 'why it broke'\n"


def run(body):
    out = subprocess.run([sys.executable, "-I", "-c", f"import sys\nsys.path.append({TESTS!r})\nfrom _lib import *\n{body}"],
                         capture_output=True, text=True)
    return out.returncode, out.stdout


code, out = run("check('good', True, 'unused')\nfinish()")
assert code == 0 and out.startswith("PASS good\n") and "FAIL" not in out, (code, out)
code, out = run("check('bad', False, 'why it broke')\ncheck('good', True)\nfinish()")
assert code == 1 and "FAIL bad: why it broke\nPASS good\n" in out and out.endswith("FAILED: bad\n"), (code, out)
code, out = run(CASES + "run_cases(globals())")
assert code == 0 and [line[:4] for line in out.splitlines()[:3]] == ["PASS"] * 3 and "FAIL" not in out, (code, out)
for how in ("workers=1", "workers=3", "alone=[case_bad]"):
    code, out = run(CASES + BAD + f"run_cases(globals(), {how})")
    assert code == 1 and "FAIL bad: AssertionError('why it broke')\n" in out and out.count("PASS ") == 3 \
        and out.endswith("FAILED: bad\n"), (how, code, out)
code, out = run("git('.', 'no-such-command')")
assert code == 1, (code, out)
print("PASS a failing check, case or git command fails the test file")
