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
    out = subprocess.run([str(CMD), *args], cwd=DIR, capture_output=True, input=stdin, timeout=10)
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

# What is skipped, each beside a line that is not.
D = "one \u2014 two"
HIT = "rule 13: one \u2014 two"
for name, text, line in [
    ("a fenced block", f"```text\n{D}\n```\n{D}\n", 4),
    ("a tilde fence that holds backticks", f"~~~\n```\n{D}\n~~~\n{D}\n", 5),
    ("a longer fence that holds a shorter one", f"````\n```\n{D}\n```\n{D}\n````\n{D}\n", 7),
    ("a fence in a list item", f"- ```\n  {D}\n  ```\n- {D}\n", 4),
    ("a fence with no end", f"{D}\n\n```\n{D}\n", 1),
    ("three backticks around a word are a code span", f"```{D}```\n{D}\n", 2),
    ("a code span", f"Call `{D}` now.\n{D}\n", 2),
    ("a code span of two backticks", f"Call ``{D} ` {D}`` now.\n{D}\n", 2),
    ("a code span over a line break", f"Call `x\n{D}` now.\n{D}\n", 3),
    ("a lone backtick opens nothing", f"A ` here.\n{D}\n\nA ` there.\n", 2),
    ("a block quote", f"> {D}\n  > {D}\n- > {D}\n\n{D}\n", 5),
    ("a URL", f"See https://example.com/a\u2014b and <http://example.com/a--b>.\n{D}\n", 2),
    ("a link's target", f"See [the page](docs/a--b.md) and [this](a\u2014b.md 'title').\n{D}\n", 2),
    ("an HTML comment", f"<!-- {D} -->\n<!--\n{D}\n\n{D}\n-->\n{D}\n", 7),
    ("a fence inside an HTML comment opens nothing", f"<!--\n```\n-->\n{D}\n", 4),
    ("a comment's start in a code span opens nothing", f"Write `<!--` first.\n{D}\n\nThen `-->`.\n", 2),
    ("a trailer line", f"{D}\n\nCo-Authored-By: {D} <a@example.com>\nChange-Id: {D}\n", 1),
    ("a -by trailer above the last paragraph", f"Reviewed-by: {D}\n\n{D}\n", 3),
    ("Closes #N and Refs #N", f"{D}\n\nCloses #12 {D}\nRefs #13 {D}\n- Refs a/b#13 {D}\n", 1),
    ("a last line with a colon is no trailer", f"Fine.\n\nNote: {D}\n", 3),
]:
    expect(f"skipped: {name}", text, [f"t.md:{line}: {HIT}"])
expect("a dash beside a code span is reported with it", "Run `a b` \u2014 then stop.\n",
       ["t.md:1: rule 13: b` \u2014 then"])
(DIR / "template.md").write_text(f"## {D}\n\n- [ ] {D}\n")
(DIR / "form.md").write_text(f"{D}\n")
FILLED = f"## {D}\n\n- [x] {D}\n{D}\nAnd {D}\n"
expect("--skip-lines: a template's lines as they are, a ticked box included", FILLED,
       [f"t.md:4: {HIT}", f"t.md:5: {HIT}"], "--skip-lines", "template.md")
expect("--skip-lines twice: the lines of both", FILLED, [f"t.md:5: {HIT}"],
       "--skip-lines", "template.md", "--skip-lines", "form.md")
got = run("check", "--skip-lines", "none.md", "a.md")
check("--skip-lines with a file it cannot read: exit 2", got[0] == 2 and "none.md" in got[2], got)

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
for args in ([], ["check"], ["lint", "a.md"], ["check", "--strict", "a.md"], ["check", "--skip-lines"]):
    got = run(*args)
    check(f"{args}: exit 2 with the usage", got[:2] == (2, []) and "dk-unslop check" in got[2], got)
expect("a CRLF text", "Fine.\r\n\r\nOne \u2014 two.\r\n", ["t.md:3: rule 13: One \u2014 two."])

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
