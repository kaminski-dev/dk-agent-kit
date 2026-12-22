#!/usr/bin/env python3
"""dk-unslop: lint a text against the unslop rules a pattern can decide.

  dk-unslop check <file>…

`-` reads stdin. Each hit is one line, `<file>:<line>: rule <n>: <phrase>`, with the rule numbers of the `dk:unslop`
skill; a hit of a hint-level rule has `hint` in front. The rules:

<rules>

Exit 0 with no hit of a deny-level rule, 1 with one, 2 on a usage error or a file that cannot be read as UTF-8 (the
other files are still reported).

A caller in Python (a hook) loads this file and calls lint(text), which returns the Hits in the text's order.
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


def phrase_at(text, start, end, context):
    """The match as one line, with the word on each side of it on the same line when the rule asks for them."""
    if context == "words":
        start = re.search(r"\S{0,30}[ \t]*\Z", text[max(0, start - 40):start]).start() + max(0, start - 40)
        end += re.match(r"[ \t]*\S{0,30}", text[end:end + 40]).end()
    phrase = " ".join(text[start:end].split())
    return phrase if len(phrase) <= LONGEST else phrase[:LONGEST - 3] + "..."


def lint(text):
    """The Hits in a text, in its order: the line (from 1), the rule's number, its level and the phrase."""
    text = text.replace("\r\n", "\n")
    found = []
    for rule in RULES:
        for m in re.finditer(rule.find, text, re.M | re.I):
            hit = Hit(text.count("\n", 0, m.start()) + 1, rule.number, rule.level,
                      phrase_at(text, m.start(), m.end(), rule.context))
            found.append((m.start(), hit))
    return [hit for _, hit in sorted(found)]


def usage():
    return __doc__.replace("<rules>", "\n".join(f"  {r.number:>2}  {r.level}  {r.what}" for r in RULES))


def read(name):
    if name == "-":
        return sys.stdin.buffer.read().decode("utf-8-sig")
    with open(name, "rb") as f:
        return f.read().decode("utf-8-sig")


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="surrogateescape")
    if argv in (["--help"], ["-h"]):
        print(usage())
        return 0
    files = argv[1:]
    if argv[:1] != ["check"] or not files or any(f.startswith("-") and f != "-" for f in files):
        print(usage(), file=sys.stderr)
        return 2
    denied = unread = False
    for name in files:
        try:
            text = read(name)
        except (OSError, UnicodeDecodeError) as e:
            print(f"dk-unslop: cannot read {name}: {e}", file=sys.stderr)
            unread = True
            continue
        for hit in lint(text):
            print(f"{'hint ' * (hit.level == 'hint')}{name}:{hit.line}: rule {hit.rule}: {hit.phrase}")
            denied |= hit.level == "deny"
    return 2 if unread else int(denied)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
