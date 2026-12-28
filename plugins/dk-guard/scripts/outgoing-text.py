"""dk-guard's check of a text that goes to other people, against the deny rules of dk-unslop (#274).

A hook loads this file by path and calls check(texts), which lints them with unslop.py beside it and words the answer.
It fails open: check() gives None for any error, its own or the lint's, and once SECONDS have passed.
"""
import collections
import importlib.util
import json
import os
import re
import signal

SECONDS = 5  # for all of a call's texts; the lint's slowest known text of 64 KiB takes 2.3 s
SHOWN = 5
# what: how the answer names the text, as in `commit message`. on_disk: whether a hook read it from a file the call only
# names. template: a function that gives the lines to skip, asked only when the text has a hit, or None.
# before: the text as it was before an edit, whose hits are not the edit's, or None.
Text = collections.namedtuple("Text", "what text on_disk template before", defaults=[False, None, None])
TEMPLATE = r"(?i)(?:pull_request|issue)_template(?:\.\w+)?"


class TimeUp(BaseException):
    """No Exception, so that no handler inside the lint takes it for an error of its own."""


def check(texts):
    """("deny" or "hint", the reason) for the Texts a call sends, or None when none breaks a rule. A text of None is
    one the hook could not read, and passes, as does one that did not decode."""
    def stop(*_):
        raise TimeUp

    try:
        before = signal.signal(signal.SIGALRM, stop)
        try:
            signal.setitimer(signal.ITIMER_REAL, SECONDS)
            return answer(texts)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, before)
    except (Exception, TimeUp, SystemExit):
        return None


def answer(texts):
    texts = [t for t in texts if t.text and "\ufffd" not in t.text]
    if not texts:
        return None
    spec = importlib.util.spec_from_file_location(
        "unslop", os.path.join(os.path.dirname(os.path.abspath(__file__)), "unslop.py"))
    unslop = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(unslop)
    names = {(rule.number, rule.level): rule.what for rule in unslop.RULES}
    found = [(t, hit) for t in texts for hit in hits(unslop, t)]
    level = "deny" if any(hit.level == "deny" for _, hit in found) else "hint"
    found = [(t, hit) for t, hit in found if hit.level == level]
    if not found:
        return None
    shown = [f"- {t.what}, line {hit.line}: rule {hit.rule} "
             f"({names[hit.rule, hit.level]}): `{hit.phrase}`" for t, hit in found[:SHOWN]]
    if len(found) > SHOWN:
        shown.append(f"- and {len(found) - SHOWN} more")
    listed = "\n" + "\n".join(shown) + "\n"
    if level == "hint":
        return level, f"This text may break a rule of the `dk:unslop` skill. The call goes through:{listed}" \
            "Change what the rule is right about in the next text, or leave it."
    return level, (f"This text breaks rules of the `dk:unslop` skill for text that other people read:{listed}"
                   "Rewrite those lines and send the call again in this same turn, with no question to the maintainer. "
                   "Someone else's words belong in a block quote (`> `), and code or output in a code span or a fenced "
                   "block: the check skips both."
                   + (" Edit the file in a call of its own: the guard reads it before this call runs."
                      if any(t.on_disk for t, _ in found) else ""))


def hits(unslop, text):
    found = unslop.lint(text.text)
    lines = found and text.template and text.template()
    if lines:
        found = unslop.lint(text.text, lines)
    if not (found and text.before):
        return found
    # A hit is known by its rule and its phrase, so one whose phrase the edit rewords is the edit's.
    had, has = (collections.Counter(hit[1:] for hit in some) for some in (unslop.lint(text.before, lines or ()), found))
    added = has - had
    return [hit for hit in found if hit[1:] in added]


def template_lines(root):
    """The lines of the PR and issue templates and issue forms in the checkout at `root`, a form's labels and options as
    GitHub writes them into the body."""
    folders, found = [os.path.join(root, name) for name in ("", ".github", "docs")], []
    for folder in folders:
        for name in os.listdir(folder) if os.path.isdir(folder) else ():
            path = os.path.join(folder, name)
            if folder in folders[:3] and not re.fullmatch(TEMPLATE, name):
                continue
            if os.path.isdir(path):
                folders.append(path)
                continue
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
            found += form_lines(lines) if name.lower().endswith((".yml", ".yaml")) else lines
    return found


def form_lines(lines):
    for k, line in enumerate(lines):
        item = line.strip()
        label = re.fullmatch(r"(?:- +)?label:\s*(.+)", item)
        value = label[1] if label else item.removeprefix("- ")
        if re.fullmatch(r"[|>][-+\d]*", value):  # the label stands on the deeper lines below
            indent, value = len(line) - len(line.lstrip(" -")), ""
            for below in lines[k + 1:]:
                if len(below) - len(below.lstrip()) <= indent:
                    break
                value = f"{value} {below.strip()}".strip()
        value = unquoted(value)
        yield from (item, value, f"### {value}", f"- [ ] {value}")


def unquoted(value):
    if len(value) > 1 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    if len(value) > 1 and value[0] == value[-1] == '"':
        try:
            return json.loads(value)
        except ValueError:
            return value[1:-1]
    return value
