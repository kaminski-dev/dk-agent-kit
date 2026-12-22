#!/usr/bin/env python3
"""Runs `dk-unslop check` on small text files: each rule on a text that breaks it and on one that looks close, what it
skips, the language, and its exit codes. Every text is written for this test."""
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
CMD = ROOT / "plugins" / "dk-guard" / "bin" / "dk-unslop"
TMP = tempfile.TemporaryDirectory(prefix="dk-unslop-")
DIR = pathlib.Path(TMP.name)
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


def run(*args, stdin=None):
    out = subprocess.run([str(CMD), *args], cwd=DIR, capture_output=True, input=stdin)
    return out.returncode, out.stdout.decode().splitlines(), out.stderr.decode().strip()


def lint(text, *args):
    """The exit code and the lines for one text, in a file named t.md."""
    (DIR / "t.md").write_bytes(text.encode())
    code, lines, err = run("check", *args, "t.md")
    return (code, lines) if code != 2 else (code, err)


def expect(name, text, want, *args, code=None):
    got = lint(text, *args)
    want_code = code if code is not None else int(any(not line.startswith("hint ") for line in want))
    check(name, got == (want_code, want), got)


# rule: (level, a text that breaks it, the hit's line, its phrase, a text that looks close and passes)
CASES = {
    13: ("deny", "Fix the reader\n\nIt reads the file \u2014 then stops.\n", 3, "file \u2014 then",
         "- a well-known item\n- pages 4-7, 9 - 3 = 6\n\n---\n\n| a | b |\n|---|---|\n| - | run --all |\n\n- - nested\n"),
}
for rule, (level, broken, line, phrase, close) in CASES.items():
    mark = "hint " if level == "hint" else ""
    expect(f"rule {rule}: a text that breaks it", broken, [f"{mark}t.md:{line}: rule {rule}: {phrase}"])
    expect(f"rule {rule}: a text that looks close", close, [])

for text, phrase in {
    "Pages 4\u20137.": "4\u20137.",
    "It stops - then it waits.": "stops - then",
    "It stops -- then it waits.": "stops -- then",
    "It stops--then it waits.": "stops--then",
    "It stops -\nthen it waits.": "stops -",
}.items():
    expect(f"rule 13: {text!r}", text, [f"t.md:1: rule 13: {phrase}"])

# The files, the exit codes and stdin.
(DIR / "a.md").write_text("One \u2014 two.\n")
(DIR / "b.md").write_text("Fine.\n\nThree \u2014 four.\n")
(DIR / "bad.md").write_bytes(b"caf\xe9\n")
BOTH = ["a.md:1: rule 13: One \u2014 two.", "b.md:3: rule 13: Three \u2014 four."]
got = run("check", "a.md", "b.md")
check("several files: each under its own name", got[:2] == (1, BOTH), got)
got = run("check", "-", stdin="One \u2014 two.\n".encode())
check("- reads stdin", got[:2] == (1, ["-:1: rule 13: One \u2014 two."]), got)
for name, what in (("none.md", "a file that does not exist"), (".", "a directory"), ("bad.md", "no UTF-8")):
    got = run("check", name)
    check(f"{what}: exit 2, named on stderr", got[:2] == (2, []) and name in got[2], got)
got = run("check", "a.md", "none.md", "b.md")
check("one file it cannot read: exit 2, and the others are reported", got[:2] == (2, BOTH) and "none.md" in got[2], got)
for args in ([], ["check"], ["lint", "a.md"], ["check", "--strict", "a.md"]):
    got = run(*args)
    check(f"{args}: exit 2 with the usage", got[:2] == (2, []) and "dk-unslop check" in got[2], got)
expect("a CRLF text", "Fine.\r\n\r\nOne \u2014 two.\r\n", ["t.md:3: rule 13: One \u2014 two."])

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
