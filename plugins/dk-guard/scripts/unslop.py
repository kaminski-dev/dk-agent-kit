#!/usr/bin/env python3
"""dk-unslop: lint a text against the unslop rules a pattern can decide.

  dk-unslop check [--skip-lines <file>]… <file>…

`-` reads stdin. Each hit is one line, `<file>:<line>: rule <n>: <phrase>`, with the rule numbers of the `dk:unslop`
skill; a hit of a hint-level rule has `hint` in front. The rules:

<rules>

Never reported: fenced blocks, code spans, block quotes (the lines that start with `>`), URLs and link targets, HTML
comments, a commit message's trailer lines, and lines that start with `Closes #N` or `Refs #N`. --skip-lines names a
file, such as a PR template, whose lines are skipped where the text holds them as they are; a ticked checkbox still
counts as the template's line.

Exit 0 with no hit of a deny-level rule, 1 with one, 2 on a usage error or a file that cannot be read as UTF-8 (the
other files are still reported).

A caller in Python (a hook) loads this file and calls lint(text, skip_lines), which returns the Hits in the text's
order; skip_lines holds the template's lines, not a file name.
"""
import collections
import re
import sys

Hit = collections.namedtuple("Hit", "line rule level phrase")
# find: a pattern. context: how the phrase grows from the match, by the words beside it ("words") or not at all ("").
Rule = collections.namedtuple("Rule", "number level what find context")

RULES = [
    Rule(13, "deny", "em dashes, en dashes, and hyphens used as dashes",
         # Between two digits a hyphen is a minus, after or before `|` it is an empty table cell.
         r"[\u2013\u2014\u2015]+|(?<=[^\s|\d-][ \t])-{1,3}(?=[ \t]+[^\s|]|[ \t]*$)"
         r"|(?<=\d[ \t])-{1,3}(?=[ \t]+[^\s|\d]|[ \t]*$)|(?<=[^\W\d_])--(?=[^\W\d_])", "words"),
]
LONGEST = 80

MARKER = r"(?:[-*+]|\d+[.)])[ \t]+"
# A line break that ends a paragraph: before a blank line, a list item, a quote, a heading, a table row or a fence.
BLOCK_END = r"\n(?=[ \t]*(?:\n|\Z|>|\||#{1,6}[ \t]|`{3}|~{3}|" + MARKER + "))"
# What is skipped, tried from left to right, so the one that opens first wins: a fence inside a comment opens nothing.
SKIPPED = (
    r"^(?P<block>[ \t]*(?:" + MARKER + r")*(?P<fence>`{3,}(?=[^`\n]*$)|~{3,})[\s\S]*?(?:^[ \t]*(?P=fence)[`~]*[ \t]*$|\Z)"
    r"|[ \t]*(?:" + MARKER + r")*>.*"
    r"|[A-Za-z]+(?:-[A-Za-z]+)*-[Bb]y:.*"
    r"|[ \t]*(?:" + MARKER + r")?(?:[Cc]loses|[Rr]efs):?[ \t]+(?:[\w.-]+/[\w.-]+)?#\d.*)"
    r"|(?P<comment><!--[\s\S]*?-->)"
    r"|(?<![`\\])(?P<ticks>`+)(?!`)(?:(?!" + BLOCK_END + r")[\s\S])*?(?<!`)(?P=ticks)(?!`)"
    r"|(?<=\]\()[^\s)]+|\bhttps?://[^\s<>|]+")
TRAILER = r"[A-Za-z][A-Za-z0-9-]*:[ \t]"
# `Change-Id` or `Signed-off-by`: `Note:` or `Follow-up:` alone does not make a last paragraph a trailer block.
TRAILER_KEY = r"(?:[A-Z][A-Za-z0-9]*(?:-[A-Z][A-Za-z0-9]*)+|[A-Za-z-]+-[Bb]y):"
TICKED = r"^([ \t]*[-*+][ \t]+)\[[xX]\]"


def phrase_at(text, start, end, context):
    """The match as one line, with the word on each side of it on the same line when the rule asks for them."""
    if context == "words":
        start = re.search(r"\S{0,30}[ \t]*\Z", text[max(0, start - 40):start]).start() + max(0, start - 40)
        end += re.match(r"[ \t]*\S{0,30}", text[end:end + 40]).end()
    phrase = " ".join(text[start:end].split())
    return phrase if len(phrase) <= LONGEST else phrase[:LONGEST - 3] + "..."


def blank(text, fill=" "):
    return re.sub(r"[^\n]", fill, text)


def as_template(line):
    return re.sub(TICKED, r"\1[ ]", line.rstrip())


def readable(text, skip_lines=()):
    """The text with what is skipped blanked out, so every offset stays: a code span, a URL and a link target become
    NULs, which are part of the sentence but no word, and the rest spaces."""
    text = re.sub(SKIPPED, lambda m: blank(m[0], " " if m["block"] or m["comment"] else "\0"), text, flags=re.M)
    lines = text.split("\n")
    end = len(lines)
    while end and not lines[end - 1].strip():
        end -= 1
    start = end
    while start and lines[start - 1].strip():
        start -= 1
    last = lines[start:end]
    if all(re.match(TRAILER, x) for x in last) and any(re.match(TRAILER_KEY, x) for x in last):
        lines[start:end] = map(blank, last)
    template = {as_template(line) for line in skip_lines}
    return "\n".join(blank(line) if as_template(line) in template else line for line in lines)


def lint(text, skip_lines=()):
    """The Hits in a text, in its order: the line (from 1), the rule's number, its level and the phrase."""
    text = text.replace("\r\n", "\n")
    shown, text = text, readable(text, skip_lines)
    found = []
    for rule in RULES:
        for m in re.finditer(rule.find, text, re.M | re.I):
            hit = Hit(text.count("\n", 0, m.start()) + 1, rule.number, rule.level,
                      phrase_at(shown, m.start(), m.end(), rule.context))
            found.append((m.start(), hit))
    return [hit for _, hit in sorted(found)]


class Usage(Exception):
    pass


UNREADABLE = (OSError, UnicodeDecodeError)


def usage():
    return __doc__.replace("<rules>", "\n".join(f"  {r.number:>2}  {r.level}  {r.what}" for r in RULES))


def read(name):
    if name == "-":
        return sys.stdin.buffer.read().decode("utf-8-sig")
    with open(name, "rb") as f:
        return f.read().decode("utf-8-sig")


def arguments(argv):
    """The files to check, and those --skip-lines names."""
    if argv[:1] != ["check"]:
        raise Usage
    files, skip, rest = [], [], iter(argv[1:])
    for arg in rest:
        if arg == "--skip-lines":
            skip.append(next(rest, None))
        elif arg.startswith("-") and arg != "-":
            raise Usage
        else:
            files.append(arg)
    if not files or None in skip:
        raise Usage
    return files, skip


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="surrogateescape")
    if argv in (["--help"], ["-h"]):
        print(usage())
        return 0
    try:
        files, skip = arguments(argv)
        skip_lines = [line for name in skip for line in read(name).splitlines()]
    except Usage:
        print(usage(), file=sys.stderr)
        return 2
    except UNREADABLE as e:
        print(f"dk-unslop: cannot read a --skip-lines file: {e}", file=sys.stderr)
        return 2
    denied = unread = False
    for name in files:
        try:
            text = read(name)
        except UNREADABLE as e:
            print(f"dk-unslop: cannot read {name}: {e}", file=sys.stderr)
            unread = True
            continue
        for hit in lint(text, skip_lines):
            print(f"{'hint ' * (hit.level == 'hint')}{name}:{hit.line}: rule {hit.rule}: {hit.phrase}")
            denied |= hit.level == "deny"
    return 2 if unread else int(denied)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
