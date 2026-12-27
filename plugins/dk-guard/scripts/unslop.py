#!/usr/bin/env python3
"""dk-unslop: lint a text against the unslop rules a pattern can decide.

  dk-unslop check [--lang en|de] [--skip-lines <file>]… <file>…

`-` reads stdin. Each hit is one line, `<file>:<line>: rule <n>: <phrase>`, with the rule numbers of the `dk:unslop`
skill; a hit of a hint-level rule has `hint` in front. The rules:

<rules>

Never reported: fenced blocks, code spans, block quotes (the lines that start with `>`), URLs and link targets, HTML
comments, a table cell that holds only a dash, a commit message's trailer lines, and lines that start with `Closes #N`
or `Refs #N`. Rule 13 also skips what stands in double quotes on one line. Rule 19 skips a quotation in low quotes that
closes on its line and holds no other double quote mark, such as a German or Polish label. --skip-lines names a file,
such as a PR template, whose lines are skipped where the text holds them as they are; a ticked checkbox still counts as
the template's line.

A rule marked `en` is applied to an English text only. A text is taken for German when it holds more of German's common
words than of English's, what is skipped left out. In an English text those rules leave out each line that holds more of
Polish's common words than of English's. --lang overrides both for every file of the call.

Exit 0 with no hit of a deny-level rule, 1 with one, 2 on a usage error or a file that cannot be read as UTF-8 (the
other files are still reported).

A caller in Python (a hook) loads this file and calls lint(text, skip_lines=(), lang=None), which returns the
Hits in the text's order; skip_lines holds the template's lines, not a file name.
"""
import collections
import re
import sys

Hit = collections.namedtuple("Hit", "line rule level phrase")
# languages: "all", or "en" for English only. find: a pattern, matched without regard to case. context: how the
# phrase grows from the match, or from its named group, by the words beside it ("words") or not at all (""). A match in
# the group `passed` is no hit.
Rule = collections.namedtuple("Rule", "number level languages what find context skipped_quotes", defaults=[None])

# What stands in double quotes, which may be a page's or another person's words.
# On one line, so that a lone quote or an inch mark hides nothing after it.
QUOTED = (r"(?<![\w\"])\"(?=\S)[^\"\n]*(?<=\S)\"(?![\w\"])|\u201e[^\u201c-\u201e\n]*[\u201c\u201d]"
          r"|\u201c[^\u201c-\u201e\n]*\u201d")
# A quote mark after a space or an opening bracket opens the next quotation, so it closes none.
LOW_QUOTED = r"\u201e[^\"\u201c-\u201e\n]*(?<=[^\s(\[])[\"\u201c\u201d]"

MARKER = r"(?:[-*+]|\d+[.)])[^\S\n]+"
# A line break that ends a paragraph: before a blank line, a list item, a quote, a heading, a table row or a fence.
BLOCK_END = r"\n(?=[^\S\n]*(?:\n|\Z|>|\||#{1,6}\s|`{3}|~{3}|" + MARKER + "))"
GAP = r"(?:[^\S\n]+|[^\S\n]*\n[^\S\n]*)"  # a space between two words, or the line break a wrapped text has there


def words(pattern):
    """A pattern of whole words, where a space also matches a line break. A word inside a path, an address or a
    hyphenated name is part of that name."""
    return r"(?<![\w/.@#$-])(?:" + pattern.replace(" ", GAP) + r")(?![\w/]|[-.]\w)"


# Characters that are drawn as emoji on their own, then those that only extend the emoji before them.
EMOJI_BASE = (r"\U0001F1E6-\U0001F1FF\U0001F300-\U0001F3FA\U0001F400-\U0001F64F\U0001F680-\U0001F6FF\U0001F7E0-\U0001F7EB"
              r"\U0001F90C-\U0001F9FF\U0001FA70-\U0001FAFF\U0001F004\U0001F0CF\U0001F18E\U0001F191-\U0001F19A"
              r"\u231A\u231B\u23E9-\u23EC\u23F0\u23F3\u25FD\u25FE\u2614\u2615\u2648-\u2653\u267F\u2693\u26A0\u26A1\u26AA"
              r"\u26AB\u26BD\u26BE\u26C4\u26C5\u26CE\u26D4\u26EA\u26F2\u26F3\u26F5\u26FA\u26FD\u2705\u270A\u270B\u2728\u274C"
              r"\u274E\u2753-\u2755\u2757\u2764\u2795-\u2797\u27B0\u27BF\u2B1B\u2B1C\u2B50\u2B55")
EMOJI_MORE = r"\uFE0F\u20E3\u200D\U0001F3FB-\U0001F3FF"
# A run of emojis matches in one way only, or a line that holds a run takes time exponential in its length. So any other
# character told to be an emoji is none of the characters above.
EMOJI = rf"(?:[{EMOJI_BASE}]|[^\s{EMOJI_BASE}{EMOJI_MORE}]\uFE0F)[{EMOJI_MORE}]*"

SMALL_WORD = r"(?:an?|the|and|or|of|in|to|for|with|on|at|by|from|as|vs|but|nor|via|per|into|is)\b"
# What follows a noun at the start of a sentence: a preposition, a conjunction or a verb.
NOUN_FOLLOWS = (r"of|in|on|at|for|from|with|to|by|over|per|vs|than|as|and|or|but|not|is|are|was|were|has|had|can|could|will"
                r"|would|may|might|must|should|comes?|matters|means|gives|makes|helps|grows")
# Of dk:pr, dk:triage and dk:to-spec.
KIT_HEADINGS = ("Merge Danger|Agent Brief|Triage Notes|Problem Statement|User Stories|Implementation Decisions"
                "|Testing Decisions|Out of Scope|Further Notes")

RULES = [
    Rule(3, "hint", "en", "a trailing `-ing` phrase that adds no fact (rough)", words(
        r"(?<=,\s)(?:(?:thus|thereby|further) )?(?:highlight|ensur|emphasi[sz]|underscor|showcas|reflect|demonstrat"
        r"|symboli[sz]|foster|enhanc|reinforc|illustrat|enabl|allow|improv|provid)ing(?: \w+){0,2}"
        r"(?=[^.!?,;\n]*(?:\n[^.!?,;\n]+)*(?:[.!?]|\n|\Z))"), ""),
    Rule(7, "deny", "en", "AI vocabulary", words(
        r"additionally|crucial(?:ly)?|delv(?:e|es|ed|ing)|enhanc(?:e|es|ed|ing)|foster(?:s|ed|ing)?"
        # A photo in landscape is no metaphor.
        r"|(?:evolving|changing|shifting|competitive|digital|modern|current|broader|vibrant) landscapes?|landscapes? of"
        r"|pivotal|showcas(?:e|es|ed|ing)"
        r"|(?<!old\s)(?<!new\s)testaments?|vibrant"
        # `an underscore` is a character.
        r"|underscor(?:ed|ing)|underscores? (?:the|that|this|how|why|our|its|their)"), ""),
    Rule(8, "hint", "en", "`serves as`, `stands as`, `boasts`, `features` for `is` or `has`", words(
        # `the soup is served as a starter` is the verb.
        r"(?:serves?|(?<!is\s)(?<!are\s)(?<!was\s)(?<!were\s)(?<!be\s)(?<!been\s)served|serving|stands?|stood) as"
        r"(?! (?:many|much|few|of))|boast(?:s|ed|ing)?"
        # `the features a user sees` is a noun.
        r"|(?<!the\s)(?<!new\s)(?<!all\s)(?<!of\s)features (?:an?|several|many|multiple|two|three)"), ""),
    Rule(9, "deny", "en", "`not just X, but Y`",
         words(r"(?:not|\w{2,8}n['\u2019]t) (?:just|only|merely|simply) (?:(?!" + BLOCK_END + r")[^.!?;]){1,120}?\sbut"),
         ""),
    Rule(13, "deny", "all", "em dashes, and en dashes and double hyphens used as dashes",
         # An en dash with no space beside it joins a range: `4\u20137`, `Q2\u2013Q4`. So does one between two dates.
         r"[\u2014\u2015]+|(?-i:(?<=[a-z\u00df-\u00ff])\u2013+(?=[a-z\u00df-\u00ff]))"
         r"|(?:(?<!\S)\u2013+|\u2013+(?!\S))"
         r"(?!(?<=\d[ \t]\u2013)[ \t]+(?:\d|(?-i:[A-Z])[a-z]{2,8}\.?[ \t]\d))"
         # After or before `|` it is an empty table cell, between two digits a minus.
         r"|(?<=[^\s|\d-][ \t])-{2,3}(?=[ \t]+[^\s|]|[ \t]*$)"
         r"|(?<=\d[ \t])-{2,3}(?=[ \t]+[^\s|\d]|[ \t]*$)|(?<=[^\W\d_])--(?=[^\W\d_])", "words", skipped_quotes=QUOTED),
    Rule(13, "hint", "all", "a spaced hyphen, which may be a dash or name the character (rough)",
         r"(?<=[^\s|-][ \t])-(?=[ \t]+[^\s|\d]|[ \t]*$)", "words", skipped_quotes=QUOTED),
    Rule(16, "hint", "en", "a bold label and colon whose line repeats the label (rough)",
         # The label's last word, up to its ending, is among the line's first four. guard-bash.py requires `Old rows:`.
         r"\*\*(?!Old rows:)[^*:\n]{0,40}?\b(\w{4,}?)\w{0,3}[^\w*:\n]*(?::\*\*|\*\*:)(?!\W*!\[)(?:[^\w\n]+\w+){0,3}?[^\w\n]+\1\w*", ""),
    Rule(17, "hint", "en", "a heading in title case (rough)",
         # The skills of the kit prescribe these headings as they are.
         r"(?-i:^#{1,6}[^\S\n]+(?!(?:" + KIT_HEADINGS + r")[^\S\n]*$)(?=[^\n]*\w[^\S\n]+[A-Z][a-z]+\b)(?![^\n]*\s(?!" + SMALL_WORD + r")[a-z])[^\n]*\S)",
         ""),
    Rule(18, "deny", "all", "decorative emojis: one that opens or ends a line, or opens a list item, a heading or a cell",
         # Inside a sentence it is what a page shows or a test sends.
         r"(?:^[^\S\n]*(?:(?:" + MARKER + r"|#{1,6}[^\S\n]+)(?:\[[ xX]\][^\S\n]+)?)?|\|[^\S\n]*)(?:\*\*|__)?"
         r"(?P<phrase>(?:" + EMOJI + r")+)"
         r"|(?P<last>(?:" + EMOJI + r"[^\S\n]*)+)$"
         # Taken whole, or each later emoji of the run would read the rest of it again.
         r"|(?P<passed>(?:" + EMOJI + r"[^\S\n]*)+)", ""),
    Rule(19, "deny", "en", "curly quotes and apostrophes",
         r"[\u201c\u201e][^\u201c\u201d\u201e\n]*[\u201c\u201d]|\u2018[^\u2018\u2019\n]*\u2019(?!\w)"
         r"|\w{0,30}[\u201c-\u201f\u2018-\u201b]\w{0,30}", "", skipped_quotes=LOW_QUOTED),
    Rule(20, "deny", "en", "chatbot phrases", words(
        r"(?:i )?hope (?:this|that|it) helps|let me know if|happy to help|feel free to (?:ask|reach out|contact)"
        r"|(?:do not|don['\u2019]t) hesitate to (?:ask|reach out|contact)|is there anything else"), ""),
    Rule(22, "hint", "en", "a paragraph that opens with praise or agreement (rough)",
         r"(?<!\S\n)^[^\S\n]*" + words(
             r"(?:(?:that is|that['\u2019]s|this is|what) an? )?(?:great|good|excellent|nice|fantastic|fair|amazing|awesome)"
             r" (?:question|catch|point|idea|call|find|work|job|spot|suggestion)(?=\s*(?:[!.,:]|\Z))"
             r"|you(?: are|['\u2019]re) (?:(?:absolutely|completely|totally|quite|so) )?right"
             r"|(?:absolutely|certainly|definitely|sure|of course|agreed|perfect)(?=[!,.])|i (?:\w+ )?agree"), ""),
    Rule(23, "deny", "en", "filler", words(
        # `from a heap in order to each player` is no purpose.
        r"in order to(?! (?:each|every|the|an?|its|their)\b)|(?:it is|it['\u2019]s) (?:important|worth|crucial|useful) (?:to note|noting) that"
        r"|it should be noted that|due to the fact that|at this point in time"), ""),
    Rule(26, "hint", "en", "abstract metaphor nouns", words(
        r"substrates?|wedges?|vectors?|nexus|primitives?|harness(?:es)?|surfaces?|scaffolding|paradigms?|ratchets?"
        r"|north star|flywheels?"), ""),
    Rule(31, "deny", "en", "`utilize` and `leverage` for `use`", words(
        # `more leverage` is a noun.
        r"utili[sz](?:e|es|ed|ing)|leverag(?:es|ed|ing)"
        r"|(?:to|we|you|they|can|could|will|would|should|may|might|must) leverage"
        r"|leverage (?:the|an?|our|its|their|this|that|these|existing|your)"
        # `Leverage caching here.` opens a sentence, a list item or a commit subject; `Leverage is low.` is a noun.
        r"|(?:(?:(?<![^\n])|(?<=[-*+#.!?)]\s))(?-i:L)|(?<=:\s)l)everage (?!(?:" + NOUN_FOLLOWS + r")\b)\w+"), ""),
    Rule(33, "deny", "en", "arrows",
         r"[\u2190-\u21ff\u27f0-\u27ff\u2794\u2798-\u27af\u27b1-\u27be\u2900-\u297f\u2b05-\u2b0d](?!\ufe0f)"
         r"|(?<!\S)(?:<?-{1,2}>|<-{1,2}|<?={1,2}>)(?!\S)", "words"),
]
LONGEST = 80
LANGUAGES = ("en", "de")
# Common words of one language that the other lacks or rarely uses. `in` and `an` are common in both, so in neither list;
# `was` counts as English.
GERMAN = frozenset("""aber auch auf aus bei bitte da\u00df danke das dass dem den der des die doch durch ein eine einem einen
    einer es f\u00fcr haben hat ich ihr ihre im ist jetzt kann k\u00f6nnen mit nach nicht noch nur oder schon sein sich sie
    sind und uns vom von waren wenn werden wie wir wird wurde wurden zu zum zur \u00fcber""".split())
ENGLISH = frozenset("""a and are as at be been but by can did does for from has have if into is it its no not now of on or
    our should so than that the their then there these they this to was we were when which will with would you
    your""".split())

# `do`, `to` and `a` are English words too.
POLISH = frozenset("""ale aby ani bez by\u0142 by\u0142a by\u0142o b\u0119dzie co czy dla gdy go ich ju\u017c jak jako jest jej jego jeszcze kt\u00f3ra kt\u00f3re
    kt\u00f3ry lub ma mo\u017cna na nad nie od oraz po pod przed przez przy si\u0119 s\u0105 tak te\u017c tego tej ten tylko tym w we z za ze
    \u017ce""".split())

# What is skipped, tried from left to right, so the one that opens first wins: a fence inside a comment opens nothing.
SKIPPED = (
    r"^(?P<block>[ \t]*(?:" + MARKER + r")*(?P<fence>`{3,}(?=[^`\n]*$)|~{3,})[\s\S]*?(?:^[ \t]*(?P=fence)(?:(?<=`)`*|(?<=~)~*)[ \t]*$|\Z)"
    r"|[ \t]*(?:" + MARKER + r")*>.*"
    r"|[A-Za-z]+(?:-[A-Za-z]+)*-[Bb]y:.*"
    r"|[ \t]*(?:" + MARKER + r")?(?:[Cc]loses|[Rr]efs):?[ \t]+(?:[\w.-]+/[\w.-]+)?#\d.*)"
    r"|(?P<comment><!--[\s\S]*?-->)"
    r"|(?<![`\\])(?P<ticks>`+)(?!`)(?:(?!" + BLOCK_END + r")[\s\S])*?(?<!`)(?P=ticks)(?!`)"
    r"|(?i:^[ \t]*(?:" + MARKER + r")*not folded in:[ \t]*same surface\b)"  # guard-bash.py requires the phrase
    r"|(?<=\|)[ \t]*[\u2013\u2014-]+[ \t]*(?=\|)"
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
    given = text.split("\n")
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
    return "\n".join(blank(line) if as_template(as_given) in template else line for line, as_given in zip(lines, given))


def language(text):
    """de when a text holds more of German's common words than of English's, else en."""
    return "de" if holds_more_than_english(text, GERMAN) else "en"


def holds_more_than_english(text, common):
    found = re.findall(r"[^\W\d_]+", text.lower())
    return sum(w in common for w in found) > sum(w in ENGLISH for w in found)


def lint(text, skip_lines=(), lang=None):
    """The Hits in a text, in its order: the line (from 1), the rule's number, its level and the phrase. lang is one of
    LANGUAGES; without it the text's common words decide."""
    text = text.replace("\r\n", "\n")
    shown, text = text, readable(text, skip_lines)
    english = text if lang else "\n".join(
        blank(x) if holds_more_than_english(x, POLISH) else x for x in text.split("\n"))
    lang = lang or language(text)
    found = []
    for rule in RULES:
        if rule.languages not in ("all", lang):
            continue
        source = english if rule.languages == "en" else text
        if rule.skipped_quotes:
            source = re.sub(rule.skipped_quotes, lambda m: blank(m[0], "\0"), source)
        for m in re.finditer(rule.find, source, re.M | re.I):
            if m.lastgroup == "passed":
                continue
            start, end = m.span(m.lastgroup or 0)
            hit = Hit(text.count("\n", 0, start) + 1, rule.number, rule.level,
                      phrase_at(shown, start, end, rule.context))
            found.append((start, hit))
    return [hit for _, hit in sorted(found)]


class Usage(Exception):
    pass


UNREADABLE = (OSError, UnicodeDecodeError)


def usage():
    return __doc__.replace("<rules>", "\n".join(f"  {r.number:>2}  {r.level}  {r.languages:<3}  {r.what}" for r in RULES))


def read(name):
    if name == "-":
        return sys.stdin.buffer.read().decode("utf-8-sig")
    with open(name, "rb") as f:
        return f.read().decode("utf-8-sig")


def arguments(argv):
    """The files to check, those --skip-lines names, and --lang's value or None."""
    if argv[:1] != ["check"]:
        raise Usage
    files, skip, lang, rest = [], [], None, iter(argv[1:])
    for arg in rest:
        if arg == "--skip-lines":
            skip.append(next(rest, None))
        elif arg == "--lang":
            lang = next(rest, None)
            if lang not in LANGUAGES:
                raise Usage
        elif arg.startswith("-") and arg != "-":
            raise Usage
        else:
            files.append(arg)
    if not files or None in skip:
        raise Usage
    return files, skip, lang


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="surrogateescape")
    if argv in (["--help"], ["-h"]):
        print(usage())
        return 0
    try:
        files, skip, lang = arguments(argv)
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
        for hit in lint(text, skip_lines, lang):
            print(f"{'hint ' * (hit.level == 'hint')}{name}:{hit.line}: rule {hit.rule}: {hit.phrase}")
            denied |= hit.level == "deny"
    return 2 if unread else int(denied)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
