#!/usr/bin/env python3
"""dk-comment-review: record the lines a change adds as read by a comment reviewer, and check a branch for added
comment lines with no record.

    dk-comment-review record <fixed-point>   record every line the change since <fixed-point> adds
    dk-comment-review check <base> <head>    print each comment line added between the merge base of <base> and
                                             <head>, and <head>, that has no record, as <file>:<line>: <text>
    dk-comment-review check <base> --worktree    the same for the lines added between the merge base of <base> and
                                             HEAD, and the working tree: what a commit of it all would add

record: the change is everything since the merge base of <fixed-point> and HEAD, as a reviewer's diffs show it:
the branch's commits, the working tree against HEAD (staged and unstaged edits), and untracked files; text the index
alone holds is in neither diff, so it is not recorded. Each added line's fingerprint is its file's repo-relative
path and its text, surrounding whitespace stripped, so a reworded line or one moved to another file needs a new
record, and a deleted one needs none. A record means a reviewer read the line, not that the line is fine.

check: the lines added between the merge base of <base> and <head>, and <head>, that are comments, judged by file
type (with --worktree: between that merge base and the working tree, untracked files included, read from disk): `//` and `/* */` languages, `#` languages, SQL's `--`, and Python docstrings. A line with code and a trailing
comment counts; a `#` or `//` inside a string or a URL does not. Never reported: Markdown, anything under the root
`docs/`, a shebang, a tool directive (lint and type suppressions such as `eslint-disable`, `@ts-expect-error`,
`noqa`, `type: ignore`, `nolint`; formatter and build directives such as `prettier-ignore`, `fmt: off`, `//go:build`),
and a file type the check does not know. An extensionless file is typed by its shebang.

Exit codes: check exits 0 when every added comment line has a record or none was added, and 1 when one has none;
record exits 0. Both exit 2 on a usage error, a revision that does not resolve, outside a git checkout, or when the
store cannot be read or written.

The store: one file per repo in ~/.claude/plugins/data/dk-guard-dk-agent-kit/comment-review/ (under
$CLAUDE_CONFIG_DIR when set; $DK_COMMENT_REVIEW_DIR overrides the directory). The repo is origin's <owner>/<repo>,
or the primary checkout's path without an origin, as dk-runs names it, so the worktrees of a repo share one file and
a record made in one covers the same lines in another. Records append under a lock, so parallel records all keep
their lines; a record drops entries older than 30 days. $DK_COMMENT_REVIEW_NOW (epoch seconds) sets the clock, for
tests.

check prints nothing else on stdout; a count goes to stderr. A caller in Python (a hook) can load this file and call
uncovered(cwd, base, head), which returns the (path, line, text) rows check prints and how many added comment lines
there were, and raises Error where check exits 2; uncovered(cwd, base, None) is check --worktree.
"""
import codecs
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time

KEEP_DAYS = 30
# dk-runs names a repo the same way; tests/test_dk_comment_review.py records in one clone and checks in another.
REPO_URL = re.compile(r"[:/]([^/:]+/[^/:]+?)(?:\.git)?/*$")
HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class Error(Exception):
    """What check and record exit 2 on."""


def git(cwd, *args):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True)
    if r.returncode != 0:
        raise Error(f"git {' '.join(args)}: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout


def toplevel(cwd):
    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise Error("not in a git checkout")
    return r.stdout.strip()


def commit_of(cwd, rev):
    r = subprocess.run(["git", "rev-parse", "--verify", "-q", f"{rev}^{{commit}}"], cwd=cwd, capture_output=True,
                       text=True)
    if r.returncode != 0:
        raise Error(f"{rev} does not resolve to a commit")
    return r.stdout.strip()


def merge_base(cwd, a, b):
    return git(cwd, "merge-base", commit_of(cwd, a), commit_of(cwd, b)).decode().strip()


def repo_name(cwd):
    common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()
    url = subprocess.run(["git", "config", "--get", "remote.origin.url"], cwd=cwd, capture_output=True, text=True)
    m = REPO_URL.search(url.stdout.strip())
    return m.group(1) if m else os.path.dirname(common)


def unquote(path):
    """A path as a diff header writes it: C-quoted when it holds a quote, a backslash or a control character, and
    followed by a tab when it holds a space."""
    path = path.rstrip(b"\t")
    if path.startswith(b'"') and path.endswith(b'"'):
        path = codecs.escape_decode(path[1:-1])[0]
    return path.decode("utf-8", "replace")


def added_lines(cwd, *diff_args):
    """(path, line number, text) for each line the diff adds, numbered as in the new side."""
    out = git(cwd, "-c", "core.quotepath=off", "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames",
              "--ignore-submodules=all", "-U0", "--src-prefix=a/", "--dst-prefix=b/", *diff_args, "--")
    rows, path, line, old, new = [], None, 0, 0, 0
    for raw in out.split(b"\n"):
        if old or new:  # inside a hunk, where an added "++ x" reads "+++ x"
            if raw.startswith(b"-"):
                old -= 1
            elif raw.startswith(b"+"):
                new -= 1
                if path is not None:
                    rows.append((path, line, raw[1:].decode("utf-8", "replace")))
                line += 1
            continue
        if raw.startswith(b"+++ "):
            name = raw[4:]
            path = None if name.rstrip(b"\t") == b"/dev/null" else unquote(name)[2:]
        elif raw.startswith(b"@@"):
            m = HUNK.match(raw.decode("utf-8", "replace"))
            old = int(m.group(1)) if m.group(1) is not None else 1
            line, new = int(m.group(2)), int(m.group(3)) if m.group(3) is not None else 1
        elif raw.startswith(b"diff --git "):
            path = None
    return rows


def read_text(root, name):
    """The text of a file in the working tree, or None when it is missing, unreadable or binary."""
    full = os.path.join(root, name)
    if not os.path.isfile(full):
        return None
    try:
        with open(full, "rb") as f:
            data = f.read()
    except OSError:
        return None
    return None if b"\0" in data else data.decode("utf-8", "replace")


def untracked_lines(root):
    """(path, line number, text) for each line of each untracked text file that is not ignored."""
    rows = []
    for path in filter(None, git(root, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0")):
        name = path.decode("utf-8", "replace")
        text = read_text(root, name)
        if text is not None:
            rows += [(name, i, line) for i, line in enumerate(text.split("\n"), 1)]
    return rows


def change_lines(cwd, fixed_point):
    """Every line the change since the merge base of fixed_point and HEAD adds: in its commits, in the working tree
    against HEAD, and in untracked files."""
    root = toplevel(cwd)
    base = merge_base(root, fixed_point, "HEAD")
    return root, added_lines(root, base, "HEAD") + added_lines(root, "HEAD") + untracked_lines(root)


def blobs(cwd, rev, paths):
    """{path: text} of each path at rev that is a text blob, through one git cat-file."""
    if not paths:
        return {}
    feed = "".join(f"{rev}:{p}\n" for p in paths).encode()
    out = subprocess.run(["git", "cat-file", "--batch"], cwd=cwd, input=feed, capture_output=True).stdout
    found, at = {}, 0
    for p in paths:
        end = out.index(b"\n", at)
        header = out[at:end].split()
        at = end + 1
        if header[-1:] == [b"missing"]:
            continue
        size = int(header[2])
        data = out[at:at + size]
        at += size + 1
        if header[1] == b"blob" and b"\0" not in data:
            found[p] = data.decode("utf-8", "replace")
    return found


class Lang:
    """How a file type writes comments and strings. `strings` holds (open, close, escapes, spans lines); `hash_word`
    counts `#` only where a word starts; `char` reads `'x'` as a character literal, leaving a lone `'` as code;
    `docstrings` makes a triple-quoted string that is a whole statement a comment; `text` names the lines that hold
    text, not code (a here-doc's body), which are read as blank; `js` applies the rules of JavaScript and TypeScript
    alone."""

    def __init__(self, line=(), block=(), strings=(), hash_word=False, char=False, docstrings=False, text=None,
                 js=False):
        self.line, self.block, self.hash_word, self.char, self.docstrings = line, block, hash_word, char, docstrings
        self.text = text or (lambda lines: set())
        self.js = js
        self.strings = sorted(strings, key=lambda s: -len(s[0]))


DQ, SQ = ('"', '"', True, False), ("'", "'", True, False)
C_BLOCK = (("/*", "*/"),)
C = Lang(("//",), C_BLOCK, (DQ,), char=True)
JVM = Lang(("//",), C_BLOCK, (('"""', '"""', True, True), DQ), char=True)
GO = Lang(("//",), C_BLOCK, (DQ, ("`", "`", False, True)), char=True)
RUST = Lang(("//",), C_BLOCK, (('"', '"', True, True),), char=True)
SWIFT = Lang(("//",), C_BLOCK, (('"""', '"""', True, True), DQ))
PHP = Lang(("//",), C_BLOCK, (DQ, SQ, ("`", "`", True, True)))
JS = Lang(("//",), C_BLOCK, (DQ, SQ, ("`", "`", True, True)), js=True)
DART = Lang(("//",), C_BLOCK, (('"""', '"""', True, True), ("'''", "'''", True, True), DQ, SQ))
CSS = Lang((), C_BLOCK, (DQ, SQ))
SCSS = Lang(("//",), C_BLOCK, (DQ, SQ, ("url(", ")", False, False)))
PY = Lang(("#",), (), (('"""', '"""', True, True), ("'''", "'''", True, True), DQ, SQ), docstrings=True)
RUBY = Lang(("#",), (), (('"', '"', True, True), ("'", "'", True, True)))
ARITHMETIC = re.compile(r"\(\(.*?\)\)")
HEREDOC = re.compile(r"""(?<!<)<<(-?)[ \t]*(['"]?)([A-Za-z_][A-Za-z0-9_]*)\2""")
BLOCK_SCALAR = re.compile(r"^([ \t]*)(?:-[ \t]+)*(?:[^\s#][^#]*?:[ \t]+)?[|>][-+0-9]*[ \t]*(?:#.*)?$")


def heredoc_bodies(lines):
    """The indexes of the lines of each here-doc's body, its closing word included."""
    out, words = set(), []
    for i, line in enumerate(lines):
        if words:
            strip, word = words[0]
            out.add(i)
            if (line.lstrip("\t") if strip else line) == word:
                words.pop(0)
            continue
        code = ARITHMETIC.sub("", re.split(r"(?:^|\s)#", line, maxsplit=1)[0])
        words = [(m.group(1) == "-", m.group(3)) for m in HEREDOC.finditer(code)]
    return out


def block_scalars(lines):
    """The indexes of the lines of each YAML block scalar (`key: |`, `- >-`): those indented past its key."""
    out, indent = set(), None
    for i, line in enumerate(lines):
        if indent is not None:
            if not line.strip() or len(line) - len(line.lstrip(" \t")) > indent:
                out.add(i)
                continue
            indent = None
        m = BLOCK_SCALAR.match(line)
        if m:
            indent = len(m.group(1))
    return out


SH = Lang(("#",), (), (('"', '"', True, True), ("'", "'", False, True)), hash_word=True, text=heredoc_bodies)
YAML = Lang(("#",), (), (DQ, ("'", "'", False, False)), hash_word=True, text=block_scalars)
TOML = Lang(("#",), (), (('"""', '"""', True, True), ("'''", "'''", False, True), DQ, ("'", "'", False, False)))
HCL = Lang(("#", "//"), C_BLOCK, (DQ,))
SQL = Lang(("--",), C_BLOCK, (("'", "'", False, True), ('"', '"', False, True)))

EXTENSIONS = {
    **dict.fromkeys(("c", "h", "cc", "cpp", "cxx", "hh", "hpp", "hxx", "m", "mm", "cs", "proto", "zig", "sol"), C),
    **dict.fromkeys(("java", "kt", "kts", "scala", "groovy", "gradle"), JVM),
    "go": GO, "rs": RUST, "swift": SWIFT, "dart": DART, "css": CSS, "scss": SCSS, "less": SCSS,
    **dict.fromkeys(("js", "jsx", "mjs", "cjs", "ts", "tsx", "mts", "cts"), JS),
    "php": PHP,
    **dict.fromkeys(("py", "pyi", "bzl", "star"), PY),
    **dict.fromkeys(("rb", "rake", "gemspec", "r", "ex", "exs", "jl", "nim", "cr", "graphql", "gql"), RUBY),
    **dict.fromkeys(("sh", "bash", "zsh", "ksh", "fish", "mk", "cmake", "dockerfile", "pl", "pm"), SH),
    "yaml": YAML, "yml": YAML, "toml": TOML, "tf": HCL, "tfvars": HCL, "hcl": HCL, "sql": SQL,
}
NAMES = {
    **dict.fromkeys(("Makefile", "makefile", "GNUmakefile", "Dockerfile", "Containerfile", "Justfile", "justfile",
                     "CMakeLists.txt", ".gitignore", ".dockerignore"), SH),
    **dict.fromkeys(("Gemfile", "Rakefile", "Brewfile", "Podfile"), RUBY),
    **dict.fromkeys(("BUILD", "WORKSPACE", "Tiltfile"), PY),
}
SHEBANGS = ((re.compile(r"python"), PY), (re.compile(r"\b(?:ba|z|da|k)?sh\b"), SH), (re.compile(r"\b(?:node|deno|bun)\b"), JS),
            (re.compile(r"\bruby\b"), RUBY), (re.compile(r"\bperl\b"), SH))
SKIPPED = re.compile(r"^docs/|\.(?:md|mdx|markdown)$", re.I)
CHAR = re.compile(r"'(?:\\.[^'\n]{0,8}|[^\\'\n])'")
# A comment that is a tool's instruction, not prose for a reader: matched on its text after the marker.
DIRECTIVE = re.compile(r"""(?x)^(?:
    eslint(?:-disable|-enable|-env)?\b | jshint\b | tslint: | oxlint- | stylelint-(?:disable|enable)
  | @ts-(?:ignore|expect-error|nocheck|check)\b | @jsx\w*\b | @flow\b | @refresh\b | @vite-ignore\b
  | prettier-ignore\b | biome-ignore\b | deno-(?:lint|fmt)-ignore\b | dprint-ignore\b
  | (?:istanbul|c8|v8)\s+ignore\b | webpack\w+\s*: | <reference\s | sourceMappingURL= | sourceURL=
  | noqa\b | type:\s*ignore\b | pyright:\s | mypy:\s | pylint:\s | ruff:\s | fmt:\s*(?:off|on|skip)\b | isort:\s
  | pragma:\s | nosec\b | nosemgrep\b | -\*-.*-\*- | vim?:\s | (?:en)?coding[:=]
  | shellcheck\s | rubocop:(?:disable|enable|todo)\b | frozen_string_literal: | typed:\s
  | nolint\b | NOLINT | go:\w+ | \+build\s | lint:(?:ignore|file-ignore)\b | revive:
  | clang-format\s+(?:off|on)\b | swiftlint: | swift-format-ignore | @formatter:(?:off|on)\b | ktlint-disable
  | noinspection\b | NOSONAR\b | gitleaks:allow\b | cspell: | spellchecker:
  | syntax= | escape= | check= | hadolint\s | tflint-ignore: | tfsec:ignore: | checkov:skip= | trivy:ignore:
  | sqlfluff:\s | \#(?:end)?region\b | \+goose\b | @vitest-environment\b
  | [@\#]__(?:PURE|NO_SIDE_EFFECTS)__
)""")
ESLINT_GLOBALS = re.compile(r"\s*globals?\s+[\w$]+(?:\s*:\s*\w+)?(?:\s*,\s*[\w$]+(?:\s*:\s*\w+)?)*\s*")

GENERATED = re.compile(r"[/*!\s]*@generated by\b|.*\bCode generated .*\bDO NOT EDIT\.")
GENERATED_HEAD = 20  # how many of a file's first lines may hold the header

REGEX_LITERAL = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/\w*")
JS_WORD = re.compile(r"[\w$]+")
WORDS_BEFORE_REGEX = frozenset(("return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw",
                                "case", "do", "else", "yield", "await", "default"))
WORDS_BEFORE_CONDITION = frozenset(("if", "while", "for", "with"))


class JsSlash:
    """Tells a `/` that divides from one that opens a regex literal, by the token before it: `divides` is whether that
    token ends a value. Where the token alone does not tell (`}`, `>`, `<`), it divides, as a JSX tag's `/` does."""

    def __init__(self):
        self.divides, self.word, self.parens = False, "", []

    def after_value(self):
        self.divides, self.word = True, ""

    def skip(self, text, i):
        """Read the token at i, which opens no comment and no string, and return where it ends."""
        c, before = text[i], text[i - 1:i]
        m = JS_WORD.match(text, i)
        if m:
            self.word = "" if before == "." else m.group()
            self.divides = self.word not in WORDS_BEFORE_REGEX
            return m.end()
        m = REGEX_LITERAL.match(text, i) if c == "/" and not self.divides else None
        if m:
            self.after_value()
            return m.end()
        if c == "(":
            self.parens.append(self.word in WORDS_BEFORE_CONDITION)
            self.divides = False
        elif c == ")":
            self.divides = not (self.parens and self.parens.pop())
        elif c in "+-":
            self.divides = before == c  # `i++ / 2`
        elif c == "!":
            self.divides = self.divides and not before.isspace()  # `n! / 2`, TypeScript's non-null assertion
        elif c == ">":
            self.divides = before != "="  # `=>`
        else:
            self.divides = c in "]}<."
        self.word = ""
        return i + 1


def language(path, text):
    name = path.rsplit("/", 1)[-1]
    if name in NAMES:
        return NAMES[name]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name.lstrip(".") else ""
    if ext in EXTENSIONS:
        return EXTENSIONS[ext]
    if name.startswith("Dockerfile."):
        return SH
    if not ext and text.startswith("#!"):
        first = text.split("\n", 1)[0]
        return next((lang for pattern, lang in SHEBANGS if pattern.search(first)), None)
    return None


def is_directive(body):
    return DIRECTIVE.match(body.lstrip("/*! \t")) is not None


def scan(lang, text):
    """{line number: [comment bodies on it]}, with None as the body of a docstring line."""
    found, n, i, line = {}, len(text), 0, 1
    depth, cont, stmt, doc = 0, False, None, None  # Python: brackets, `\` continuation, statement start, docstring
    slash = JsSlash() if lang.js else None

    def add(start, body):
        for k, part in enumerate(body.split("\n") if body is not None else []):
            found.setdefault(start + k, []).append(part)

    while i < n:
        c = text[i]
        if c == "\n":
            if lang.docstrings and depth == 0 and not cont:
                if doc:
                    for k in range(doc[0], doc[1] + 1):
                        found.setdefault(k, []).append(None)
                stmt, doc = None, None
            cont = False
            line, i = line + 1, i + 1
            continue
        if c in " \t\r\f":
            i += 1
            continue
        hit = False
        for opener, closer in lang.block:
            if text.startswith(opener, i):
                end = text.find(closer, i + len(opener))
                end = n if end < 0 else end
                body = text[i + len(opener):end]
                if not (lang.js and ESLINT_GLOBALS.fullmatch(body)):
                    add(line, body)
                line += body.count("\n")
                i, hit = end + len(closer), True
                break
        if hit:
            continue
        if lang.js and text.startswith("//", i) and text.endswith(("http:", "https:"), 0, i):
            i += 2
            continue
        for marker in lang.line:
            if text.startswith(marker, i) and not (marker == "#" and lang.hash_word and i and text[i - 1] not in " \t\n"):
                end = text.find("\n", i)
                end = n if end < 0 else end
                add(line, text[i + len(marker):end])
                i, hit = end, True
                break
        if hit:
            continue
        if lang.char and c == "'":
            m = CHAR.match(text, i)
            if m:
                i, stmt, doc = m.end(), i if stmt is None else stmt, None
                continue
        for opener, closer, escapes, spans in lang.strings:
            if not text.startswith(opener, i):
                continue
            start, j = line, i + len(opener)
            while j < n:
                if escapes and text[j] == "\\":
                    line += text[j + 1:j + 2] == "\n"
                    j += 2
                    continue
                if text.startswith(closer, j):
                    j += len(closer)
                    break
                if text[j] == "\n":
                    if not spans:
                        break
                    line += 1
                j += 1
            if lang.docstrings:
                prefix = i
                while prefix > 0 and i - prefix < 2 and text[prefix - 1] in "rRuUbBfF":
                    prefix -= 1
                whole = (stmt is None or stmt == prefix) and len(opener) == 3 \
                    and text[prefix:i].lower() in ("", "r", "u")
                doc = (start, line) if whole else None
            stmt = i if stmt is None else stmt
            i, hit = j, True
            break
        if hit:
            if slash:
                slash.after_value()
            continue
        if slash:
            i = slash.skip(text, i)
            continue
        if lang.docstrings:
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth = max(depth - 1, 0)
            elif c == "\\" and text[i + 1:i + 2] == "\n":
                cont = True
            if c != ";":
                doc = None
        stmt = i if stmt is None else stmt
        i += 1
    if lang.docstrings and doc:
        for k in range(doc[0], doc[1] + 1):
            found.setdefault(k, []).append(None)
    return found


def comment_lines(path, text):
    """{line number: stripped text} of the lines of a file that hold a comment check reports, or None when the file
    is skipped, generated or of an unknown type."""
    if SKIPPED.search(path):
        return None
    lang = language(path, text)
    if lang is None:
        return None
    lines = text.split("\n")
    blank = lang.text(lines)
    found = scan(lang, "\n".join("" if i in blank else line for i, line in enumerate(lines)))
    if any(number <= GENERATED_HEAD and body is not None and GENERATED.match(body)
           for number, bodies in found.items() for body in bodies):
        return None
    out = {}
    for number, bodies in found.items():
        if number > len(lines) or (number == 1 and lines[0].startswith("#!")):
            continue
        if all(body is not None and is_directive(body) for body in bodies):
            continue
        stripped = lines[number - 1].strip()
        if stripped:
            out[number] = stripped
    return out


def now():
    return float(os.environ.get("DK_COMMENT_REVIEW_NOW") or time.time())


def store_path(cwd):
    folder = os.environ.get("DK_COMMENT_REVIEW_DIR")
    if not folder:
        config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
        folder = os.path.join(config, "plugins", "data", "dk-guard-dk-agent-kit", "comment-review")
    repo = repo_name(cwd)
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", repo).strip("_")[-80:]
    return os.path.join(os.path.abspath(folder), f"{slug}-{hashlib.sha256(repo.encode()).hexdigest()[:8]}.jsonl")


def fingerprint(path, text):
    return hashlib.sha256(f"{path}\0{text.strip()}".encode()).hexdigest()[:32]


def read_store(path):
    """[(at, fingerprint)] of every readable entry; a line that is not one is skipped."""
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return []
    except OSError as e:
        raise Error(f"cannot read the store {path}: {e.strerror}")
    out = []
    for line in lines:
        try:
            entry = json.loads(line)
            out.append((float(entry["at"]), str(entry["fp"])))
        except (ValueError, TypeError, KeyError):
            continue
    return out


def write_store(path, fingerprints):
    """Append the fingerprints under the store's lock; when an entry has aged out, rewrite the file without it."""
    at = int(now())
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            entries = read_store(path)
            kept = [e for e in entries if e[0] >= at - KEEP_DAYS * 86400]
            new = [json.dumps({"at": at, "fp": fp}) + "\n" for fp in sorted(set(fingerprints))]
            if len(kept) == len(entries):
                with open(path, "a") as f:
                    f.write("".join(new))
                return
            latest = {}
            for when, fp in kept:
                latest[fp] = max(when, latest.get(fp, 0))
            tmp = f"{path}.{os.getpid()}.tmp"
            with open(tmp, "w") as f:
                f.write("".join(json.dumps({"at": int(when), "fp": fp}) + "\n" for fp, when in latest.items()))
                f.write("".join(new))
            os.replace(tmp, path)
    except OSError as e:
        raise Error(f"cannot write the store {path}: {e.strerror}")


def record(cwd, fixed_point):
    """Record every line the change since fixed_point adds; returns how many lines and the store's path."""
    root, rows = change_lines(cwd, fixed_point)
    prints = [fingerprint(path, text) for path, _, text in rows if text.strip()]
    path = store_path(root)
    write_store(path, prints)
    return len(prints), path


def uncovered(cwd, base, head):
    """(path, line, text) of each comment line added between the merge base of base and head, and head, with no
    record, and how many added comment lines there were; head None reads the working tree in its place."""
    root = toplevel(cwd)
    if head is None:
        rows = added_lines(root, merge_base(root, base, "HEAD")) + untracked_lines(root)
    else:
        head_commit = commit_of(root, head)
        rows = added_lines(root, merge_base(root, base, head), head_commit)
    by_path = {}
    for path, number, text in rows:
        if not SKIPPED.search(path):
            by_path.setdefault(path, set()).add(number)
    if head is None:
        texts = {p: t for p in sorted(by_path) if (t := read_text(root, p)) is not None}
    else:
        texts = blobs(root, head_commit, sorted(by_path))
    comments = []
    for path in sorted(texts):
        lines = comment_lines(path, texts[path]) or {}
        comments += [(path, n, lines[n]) for n in sorted(by_path[path] & set(lines))]
    seen = {fp for _, fp in read_store(store_path(root))}
    return [row for row in comments if fingerprint(row[0], row[2]) not in seen], len(comments)


def main(argv):
    if argv in (["--help"], ["-h"]):
        print(__doc__)
        return 0
    try:
        if len(argv) == 2 and argv[0] == "record":
            count, path = record(os.getcwd(), argv[1])
            print(f"recorded {count} added lines since {argv[1]} in {path}")
            return 0
        if len(argv) == 3 and argv[0] == "check":
            missing, total = uncovered(os.getcwd(), argv[1], None if argv[2] == "--worktree" else argv[2])
            for path, number, text in missing:
                print(f"{path}:{number}: {text}")
            print(f"dk-comment-review: {len(missing)} of {total} added comment lines since the merge base of "
                  f"{argv[1]} and {'HEAD, in the working tree' if argv[2] == '--worktree' else argv[2]} have no "
                  "record", file=sys.stderr)
            return 1 if missing else 0
    except Error as e:
        print(f"dk-comment-review: {e}", file=sys.stderr)
        return 2
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
