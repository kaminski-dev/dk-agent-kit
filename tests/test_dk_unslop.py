#!/usr/bin/env python3
"""Runs `dk-unslop check` on small text files: each rule on a text that breaks it and on one that looks close, what it
skips, the language, and its exit codes. Every text is written for this test."""
import pathlib
import re
import subprocess
import sys
import tempfile
import time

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
    3: ("hint", "Fine.\nIt takes the lock first, ensuring a safe write.\n", 2, "ensuring a safe",
        "By ensuring the order, it stays fast. Six files change, including two tests. Ensuring that is your job.\n"),
    7: ("deny", "Fine.\nThis is a crucial fix.\n", 2, "crucial",
        "The page prints in landscape mode. The poster hangs in landscape (A3). Landscape photos fill two columns. The name has an underscore. See docs/pivotal.md and foster-care.\n"),
    8: ("hint", "Fine.\nThe table serves as\na cache.\n", 2, "serves as",
        "The proxy serves assets. The soup is served as a starter. The new features a user sees are listed.\n"),
    9: ("deny", "It is not just a cache,\nbut a queue.\n", 1, "not just a cache, but",
        "It is not just a cache. But it is fast.\n\n- not just this\n- but that\n"),
    13: ("deny", "Fix the reader\n\nIt reads the file \u2014 then stops.\n", 3, "file \u2014 then",
         "- a well-known item\n- pages 4-7, 9 - 3 = 6, 2\u20133.5 kg, [11\u201319], Q2\u2013Q4, Tue\u2013Thu, `v1`\u2013`v6`\n"
         "- 07:15 \u2013 09:45, May 1987 \u2013 Jul 1994\n| \u2014 | a | \u2013 |\n|\u2014|\u2014|\n\n\n---\n\n| a | b |\n|---|---|\n| - | run --all |\n\n- - nested\n"),
    16: ("hint", "Fine.\n\n- **Performance:** Performance improved.\n", 3, "**Performance:** Performance",
         "- **Before:** the guard allows it.\n- **Cover:** ![cover, front](a.png)\n- **Speed.** Speed drops at 80 files.\n"
         "- **Old rows:** the same 40 rows.\n"),
    17: ("hint", "Fine.\n\n## Key Features of the Guard\n", 3, "## Key Features of the Guard",
         "## Merge Danger\n\n## Agent Brief\n\n## User Stories\n\n# Set up the guard\n\n## Step 2: Build it\n\n## GitHub API\n\n### 3. Read the Postgres log\n\nKey Features\n"),
    18: ("deny", "Fine.\n\n## \U0001f680 Release\n", 3, "\U0001f680", "\u2713 done, \u2717 failed, \u00a9 2026, 5 \u2265 4\n"
         "Mia waves \U0001f44b at the crowd, \U0001f335 is a cactus, and the door has \u274c on it.\n| 4 \u00d7 \U0001f335 | 12 |\n"),
    19: ("deny", "It prints \u201cno such file\u201d here.\n", 1, "\u201cno such file\u201d",
         "It prints \"no such file\" and 5\u2032 here. It's fine.\n"),
    20: ("deny", "Done.\n\nLet me know if it fails.\n", 3, "Let me know if",
         "The log lets me know. Let the caller know if it fails.\n"),
    22: ("hint", "> Is it slow?\n\nGreat question! It is.\n", 3, "Great question",
         "Good point releases ship weekly.\n\nIt was a good catch.\n\nYou are right-aligned here.\n"),
    23: ("deny", "It is important to note that it\nstops. Sort in order\nto merge.\n", 1, "It is important to note that",
         "It is important to note the port. The rows come in order, to the end.\n\nThe cards go from a heap in order to each player.\n"),
    26: ("hint", "Fine.\nThis is the harness.\n", 2, "harness", "It is vectorized, wedged and resurfaced.\n"),
    31: ("deny", "It will leverage the cache.\n", 1, "will leverage",
         "CPU utilization is 80%. The module gives more leverage. Leverage is low.\n\nLeverage: none.\n\n"
         "# Leverage of the cache\n\nLeverage comes from the seam.\n"),
    33: ("deny", "Fine.\nThe issue \u2192 worktree step.\n", 2, "issue \u2192 worktree",
         "It holds when a >= b and b <= c. Call ptr->next.\n"),
}
for rule, (level, broken, line, phrase, close) in CASES.items():
    mark = "hint " if level == "hint" else ""
    code, lines = lint(broken)
    check(f"rule {rule}: a text that breaks it", code == (level == "deny")
          and lines[:1] == [f"{mark}t.md:{line}: rule {rule}: {phrase}"]
          and all(f": rule {rule}: " in x for x in lines), (code, lines))
    expect(f"rule {rule}: a text that looks close", close, [])

for text, phrase in {
    "It stops \u2013 then it waits.": "stops \u2013 then",
    "It stops\u2013then it waits.": "stops\u2013then",
    "It ran 3 times \u2013 Then it stopped.": "times \u2013 Then",
    "| a | done \u2014 | b |": "done \u2014 |",
    "It stops -- then it waits.": "stops -- then",
    "It stops--then it waits.": "stops--then",
}.items():
    expect(f"rule 13: {text!r}", text, [f"t.md:1: rule 13: {phrase}"])
for text, phrase in {"It stops - then it waits.": "stops - then", "It stops -\nthen it waits.": "stops -"}.items():
    expect(f"rule 13: a spaced hyphen is a hint: {text!r}", text, [f"hint t.md:1: rule 13: {phrase}"])
expect("rule 13: a minus before a number", "The score is (base - 12 points, base + 3 points).\n", [])
QUOTED = "The sign says {0}Closed \u2014 back - at noon{1} and {0}\u2705 Paid{1}."
for opening, closing in ('""', "\u201e\u201c", "\u201e\u201d", "\u201c\u201d"):
    code, lines = lint(QUOTED.format(opening, closing))
    check(f"rules 13 and 18: text quoted in {opening}{closing} is someone's words or a program's",
          not any("rule 13" in x or "rule 18" in x for x in lines), lines)
expect("rule 13: inch marks and a lone quote are no quotation", "A 5\" pipe \u2014 not a 6\" one.\nSay \"no \u2014 yes.\n",
       ["t.md:1: rule 13: pipe \u2014 not", "t.md:2: rule 13: \"no \u2014 yes."])

for rule, text, phrases in [
    (3, "It retries, thereby highlighting\nthe gap.", ["thereby highlighting the gap"]),
    (16, "**Error handling**: It handles errors.", ["**Error handling**: It handles"]),
    (17, "# Release Notes", ["# Release Notes"]),
    (22, "You're absolutely right, it stops.", ["You're absolutely right"]),
    (22, "Absolutely! It stops.", ["Absolutely"]),
    (7, "Additionally, we delve into a vibrant landscape.", ["Additionally", "delve", "vibrant landscape"]),
    (7, "The evolving landscape of tools.", ["evolving landscape"]),
    (7, "The landscape of tools.", ["landscape of"]),
    (7, "It enhances, fosters and showcases the testament.", ["enhances", "fosters", "showcases", "testament"]),
    (7, "This underscores the need for a pivotal step.", ["underscores the", "pivotal"]),
    (8, "It stands as a wall, boasts speed and features a cache.", ["stands as", "boasts", "features a"]),
    (9, "It isn't only fast but also small.", ["isn't only fast but"]),
    (18, "Ship it \u2705 \u26a0\ufe0f \U0001f389\U0001f389", ["\u2705 \u26a0\ufe0f \U0001f389\U0001f389"]),
    (18, "- \u2705 Done.", ["\u2705"]),
    (18, "- [x] **\U0001f680 Fast** and light.", ["\U0001f680"]),
    (18, "| a | \u2b50 or none | \u2b50 |", ["\u2b50", "\u2b50"]),
    (18, "It ships today! \U0001f389", ["\U0001f389"]),
    (18, "Tests passed\u2705", ["\u2705"]),
    (19, "It doesn\u2019t \u2018stop\u2019.", ["doesn\u2019t", "\u2018stop\u2019"]),
    (20, "I hope this helps! Feel free to ask.", ["I hope this helps", "Feel free to ask"]),
    (23, "In order to stop, due to the fact that it runs.", ["In order to", "due to the fact that"]),
    (23, "It's worth noting that it stops.", ["It's worth noting that"]),
    (26, "Primitives, a north star and a flywheel.", ["Primitives", "north star", "flywheel"]),
    (31, "It utilizes X by leveraging Y.", ["utilizes", "leveraging"]),
    (31, "Leverage caching here.", ["Leverage caching"]),
    (31, "- Leverage caching here.", ["Leverage caching"]),
    (31, "feat(api): leverage caching", ["leverage caching"]),
    (31, "It is slow. Leverage caching here.", ["Leverage caching"]),
    (33, "a -> b => c \u21d2 d", ["a -> b", "b => c", "c \u21d2 d"]),
]:
    mark = "hint " if CASES[rule][0] == "hint" else ""
    expect(f"rule {rule}: {text!r}", text, [f"{mark}t.md:1: rule {rule}: {p}" for p in phrases])
expect("two hits of one text come in its order", "It is crucial \u2014 yes.\n\nWe utilize it.\n",
       ["t.md:1: rule 7: crucial", "t.md:1: rule 13: crucial \u2014 yes.", "t.md:3: rule 31: utilize"])
expect("a hint beside a denying hit: exit 1", "The harness is crucial.\n",
       ["hint t.md:1: rule 26: harness", "t.md:1: rule 7: crucial"])
expect("the phrase the guard requires", "Found while working on #3.\n\nNot folded in: same surface: another\npackage.\n", [])
for text in ("- Not folded in: same surface: another package.", "  2. not folded in: Same surface: another package."):
    expect(f"the phrase in a list item: {text!r}", f"Filed:\n\n{text}\n", [])
expect("the phrase inside a sentence, or a second surface beside it",
       "It was not folded in: same surface.\n\n- Not folded in: same surface: another surface.\n",
       ["hint t.md:1: rule 26: surface", "hint t.md:3: rule 26: surface"])

GERMAN = ("Der Fehler ist behoben \u2014 die Seite l\u00e4dt wieder. \U0001f389\n\n"
          "Das ist crucial f\u00fcr \u201edas Harness\u201c, und wir utilizen es nicht in order to testen.\n")
EVERY = ["t.md:1: rule 13: behoben \u2014 die", "t.md:1: rule 18: \U0001f389"]
expect("a German text: rules 13 and 18 alone", GERMAN, EVERY)
WORDS = ["t.md:3: rule 7: crucial", "t.md:3: rule 23: in order to", "hint t.md:3: rule 26: Harness"]
code, lines = lint(GERMAN, "--lang", "en")
check("--lang en on the same text: its word-list hits too", code == 1 and all(x in lines for x in WORDS + EVERY),
      (code, lines))
expect("--lang de on an English text", "This is crucial.\n", [], "--lang", "de")
expect("a German text around English code, quotes and links",
       "Der Import ist jetzt crucial.\n\n```\nthe code is for the test and it is not in the tree\n```\n"
       "> the words of the other person are not for us\n", [])
# A text in two languages: a line in English, then one in Polish.
POLISH = "**PL** Po zapisaniu przycisk \u201cAnuluj\u201d nie jest ju\u017c widoczny, a lista si\u0119 od\u015bwie\u017ca.\n"
expect("an English text with Polish lines: the English rules leave those out",
       "The button \u201cCancel\u201d is gone after you save.\n\n" + POLISH, ["t.md:1: rule 19: \u201cCancel\u201d"])
expect("a Polish text: the English rules leave it out, the others read it",
       POLISH + "Lista \u2014 bez zmian.\n", ["t.md:2: rule 13: Lista \u2014 bez"])
expect("--lang en on the same Polish line: read like any other", POLISH, ["t.md:1: rule 19: \u201cAnuluj\u201d"], "--lang", "en")
expect("an English line that quotes Polish", "The page says \u201eNie ma jeszcze zdj\u0119\u0107\u201d when there is no image.\n",
       [])
for label in ("\u201eSpeichern\u201c", "\u201eAnuluj\u201d", "\u201eAlle\""):
    expect(f"rule 19: a label in low quotes: {label}", f"The button {label} is gone.\n", [])
    for text, phrase in {"a lone \u201e here": "\u201e", "the \u201eSave that goes on": "\u201eSave",
                         "the \u201eSave and the \"Cancel\" button": "\u201eSave",
                         "the \u201eSave and the \"--force\" flag": "\u201eSave", "the \u201eSave (\"Cancel\")": "\u201eSave",
                         "\u201cCancel\u201d": "\u201cCancel\u201d",
                         "\u2018Cancel\u2019": "\u2018Cancel\u2019", "it doesn\u2019t": "doesn\u2019t"}.items():
        expect(f"rule 19: {text!r} after {label}", f"The button {label} is gone, {text}.\n", [f"t.md:1: rule 19: {phrase}"])
        expect(f"rule 19: {text!r} before {label}", f"See {text} and {label}.\n", [f"t.md:1: rule 19: {phrase}"])
expect("rule 19: letters right after a label in low quotes", "The \u201eAlle\u201cs, the \u201eAnuluj\u201ds and the \u201eAlle\"s are gone.\n", [])
expect("rule 19: single quotes and an apostrophe inside low quotes", "The label \u201ePress \u2018Cancel\u2019, it\u2019s here\u201c is gone.\n", [])
expect("rule 19: a low quote that closes on the next line", "The button \u201eSave\nnow\u201c is gone.\n",
       ["t.md:1: rule 19: \u201eSave", "t.md:2: rule 19: now\u201c"])
expect("the other rules read a label in low quotes", "The labels \u201eCrucial\u201c and \u201ePay \u2192 done\" are gone.\n",
       ["t.md:1: rule 7: Crucial", "t.md:1: rule 33: \u201ePay \u2192 done\""])
expect("an English text that names a German word", "The label \"und\" is crucial for the page.\n",
       ["t.md:1: rule 7: crucial"])

# A hook waits for the lint: a pattern that backtracks without end runs into run()'s timeout.
for name, unit in {"words": "the reader stops here and ", "lines": "the reader stops here\n", "trailers": "Key-Id: value\n",
                   "backticks": "a ` b `` c ", "list items": "- a ** b\n"}.items():
    expect(f"64 KiB of {name} end in time", unit * (65536 // len(unit)), [])
for name, emoji in {"a party emoji": "\U0001f389", "a sign told to be an emoji": "\u26a0\ufe0f",
                    "a hand with a skin tone": "\U0001f44b\U0001f3fd", "a family joined to one emoji": "\U0001f468\u200d\U0001f469",
                    "a keycap": "1\ufe0f\u20e3", "a party emoji and a space": "\U0001f389 "}.items():
    started = time.monotonic()
    expect(f"4,000 of {name} inside a line, beside a denied phrase",
           f"Rating: {emoji * 4000} is crucial.\n", ["t.md:1: rule 7: crucial"])
    took = time.monotonic() - started
    check(f"4,000 of {name} are checked in under a second", took < 1, f"{took:.2f} s")

# What is skipped, each beside a line that is not.
D = "one \u2014 two"
HIT = "rule 13: one \u2014 two"
for name, text, line in [
    ("a fenced block", f"```text\n{D}\n```\n{D}\n", 4),
    ("a tilde fence that holds backticks", f"~~~\n```\n{D}\n~~~\n{D}\n", 5),
    ("a longer fence that holds a shorter one", f"````\n```\n{D}\n```\n{D}\n````\n{D}\n", 7),
    ("a fence with a line that only looks like its end", f"```\n```~\n{D}\n```\n{D}\n", 5),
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
for line in ("## `API` \u2014 details", "See [the docs](docs/a.md) \u2014 please", "Read https://example.com/a \u2014 first",
             "<!-- why --> What \u2014 and why"):
    (DIR / "code.md").write_text(line + "\n")
    expect(f"--skip-lines: a template line that holds what is skipped: {line!r}", line + "\n", [], "--skip-lines", "code.md")
expect("--skip-lines twice: the lines of both", FILLED, [f"t.md:5: {HIT}"],
       "--skip-lines", "template.md", "--skip-lines", "form.md")
got = run("check", "--skip-lines", "none.md", "a.md")
check("--skip-lines with a file it cannot read: exit 2", got[0] == 2 and "none.md" in got[2], got)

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
for args in ([], ["check"], ["lint", "a.md"], ["check", "--strict", "a.md"], ["check", "--skip-lines"], ["check", "--lang", "fr", "a.md"],
             ["check", "a.md", "--lang"]):
    got = run(*args)
    check(f"{args}: exit 2 with the usage", got[:2] == (2, []) and "dk-unslop check" in got[2], got)
expect("a CRLF text", "Fine.\r\n\r\nOne \u2014 two.\r\n", ["t.md:3: rule 13: One \u2014 two."])

# --help documents each rule with its level.
code, lines, err = run("--help")
listed = [(int(m[1]), m[2]) for m in (re.match(r" +(\d+)  (deny|hint) ", line) for line in lines) if m]
check("--help lists each rule that has a case here, at its level, and rule 13's spaced hyphen as a hint", code == 0
      and sorted(listed) == sorted([(13, "hint"), *((rule, case[0]) for rule, case in CASES.items())]), (code, listed, err))

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
