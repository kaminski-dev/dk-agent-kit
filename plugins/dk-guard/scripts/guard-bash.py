#!/usr/bin/env python3
"""dk-guard PreToolUse hook for the Bash tool.

Reads the hook JSON on stdin and answers with a permission decision:
deny for commands that destroyed shared state before (docker prune, unfiltered
mass removal, pushes to main, force pushes, git clean of ignored files),
leaked a credential (reading a credential file) or broke the shell (a zsh
special parameter such as `path` as a loop, read or assigned variable, `$name:`
before a zsh modifier, a variable holding a spaced command as the command, a
function named like one of the user's zsh aliases) or blocked the session (a CI
or merge wait outside run_in_background, though not three quick reads of the
merge state) or dropped the issue body (`gh issue view --comments`) or put
the attribution line dk:pr rules out in a PR body (`gh pr create` or `edit`) or
opened a PR whose change touches a stored-row path of the repo's workflow.md with
no `Old rows:` line in the body (`gh pr create`) or opened a PR whose commits add
a comment line no comment reviewer read, in a repo of the gh user (`gh pr create`
or `new`, a `gh api` write to a repo's `pulls`; this rule passes whatever it
cannot read, and on any error of its own) or put an AI trailer into another
owner's history (`git commit` with a Claude or Anthropic co-author line or an
Assisted-by line in its message, where a remote names an owner other than the gh
user; a message or a repo it cannot read passes) or sent other people a text that
breaks a deny rule of dk-unslop (the body of a PR, an issue or a comment, a commit
message; its hints are handed on, and a text it cannot read, a line of another
owner's template and any error of this rule pass) or removed a
dk:verify run's evidence (`rm` inside a verify.XXXXXX run directory, outside its
control checkout and its cookie jars) or ran a Markdown code span (a backtick
span in an unquoted here-doc body) or hung on stdin (a `cat` with no file and no
input) or wrote a comment review record from a caller that is not the comment
reviewer (`dk-comment-review record` outside a dk:comment-reviewer subagent, as the
hook input's agent_type names it), ask for rewriting the shared pre-main branch, a push to the current branch when the
guard cannot tell which branch that is, or answering dk-gc's question for the
human across the workspace (--workspace with --yes or piped input), and
hints for `gh pr view --comments`, which drops the body, for an unlabelled
Postgres server that dk-pg should start instead, and for `git worktree remove`
in a loop, which dk-gc does. Everything else passes.

The rules match on words: the command is split once, as the shell reads it,
into segments of words (quotes, here-docs, redirections, substitutions and
`<shell> -c` scripts included). Quoted text and quoted here-doc bodies are data
to the command rules, so a commit message may mention a command; a credential
path is caught even when quoted. The substitutions of an unquoted here-doc run,
so they are checked. A command the splitter cannot read gets the raw-string
checks, so a parse failure never lets a command through.

This raises the floor against agent mistakes; it is not a security boundary.
"""
import collections
import itertools
import json
import os
import re
import shlex
import sys


class LazyPattern:
    """A regular expression compiled on its first use. Every Bash call starts the guard, and a call pays for each
    pattern compiled at import, which a `.pyc` does not keep (#197)."""

    __slots__ = ("pattern", "flags", "compiled")

    def __init__(self, pattern, flags=0):
        self.pattern, self.flags, self.compiled = pattern, flags, None

    def __getattr__(self, name):
        if self.compiled is None:
            self.compiled = re.compile(self.pattern, self.flags)
        return getattr(self.compiled, name)


PROTECTED = {"main", "master"}
SHARED = {"pre-main"}
FORCE_OK = LazyPattern(r"^verify-assets/")
CREDENTIALS = LazyPattern(r"\.sentryclirc|\.aws/credentials|(?<![\w.])\.netrc\b|\.ssh/id_[a-z0-9]+\b(?!\.pub)")

# The raw-string checks, for a command the splitter cannot read.
# Where a command can start: line start, after a control operator, inside $( or
# backticks, after a shell keyword, or at the opening quote of `bash -c '...'`.
OPENERS = r"[;&|\n({`]|\$\(|\b(?:then|do|else|while|until|if)\s|-c\s+['\"]"
START = r"(?:^|" + OPENERS + r")\s*"
# `perl -e 'alarm N; exec @ARGV' <command>`: how dk:issue-flow bounds a command where `timeout` is missing. A script
# that shifts (`alarm shift; exec @ARGV`) takes its first argument, the seconds, off the command.
EXEC_ARGV = r"\bexec\s*(?:\(\s*)?(?:\{\s*\$ARGV\[0\]\s*\}\s*)?@ARGV\b"
EXEC_SCRIPT = r"(?:'(?=[^']*" + EXEC_ARGV + r")[^']*'|\"(?=[^\"]*" + EXEC_ARGV + r")[^\"]*\")"
SHIFTS = r"(?=(?:'(?:(?!" + EXEC_ARGV + r")[^'])*?|\"(?:(?!" + EXEC_ARGV + r")[^\"])*?)\bshift\b)"
PERL_EXEC = r"(?:[^\s;&|()<>'\"]*/)?perl\s+-[A-Za-z]*[eE]\s*(?:" + SHIFTS + EXEC_SCRIPT + r"(?:\s+--)?\s+\S+|" \
    + EXEC_SCRIPT + r"(?:\s+--)?)"
PREFIX = r"(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*(?:(?:sudo|command|exec|nohup|time|env|nice|xargs(?:\s+-\S+)*|g?timeout\s+\S+|" \
    + PERL_EXEC + r")\s+)*"
END = r"[^;&|\n)`]*"


# A here-doc operator and its delimiter word: plain characters, backslash escapes and closed quotes, up to a blank,
# an operator or a backtick. A word starting with a digit is taken as a shift (`1<<2`), though the shell would
# read `<<2` as a here-doc.
HEREDOC = LazyPattern(r"(?<!<)<<(?!<)(-?)[ \t]*"
                     r"""((?=[A-Za-z_'"\\])(?:[^\s;&|<>()`'"\\]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+)(?![^\s;&|<>()`])""")
QUOTED_PART = LazyPattern(r"""'([^']*)'|"((?:[^"\\]|\\.)*)"|\\(.)""")


def unquote(part):
    """A quoted part of a delimiter word as the shell reads it: inside double quotes a backslash escapes only
    $, `, " and itself."""
    single, double, escaped = part.groups()
    if double is not None:
        return re.sub(r'\\([$`"\\])', r"\1", double)
    return escaped if single is None else single


def without_arithmetic(line):
    """The line with the < in each $((...)) and ((...)) that closes on it blanked, since a << in one is a shift."""
    opens, spans = [], []
    for i, c in enumerate(line):
        if c == "(":
            opens.append(i)
        elif c == ")" and opens:
            start = opens.pop()
            if line.startswith("((", start):
                spans.append((start, i + 1))
    kept, end = [], 0
    for start, stop in sorted(spans):
        if start >= end:  # an outermost span; a nested one lies inside the blanked one already
            kept += line[end:start], line[start:stop].replace("<", " ")
            end = stop
    return "".join(kept) + line[end:]


class QuoteState:
    """What is still open after the command lines read so far, innermost last: quotes, substitutions, `${` and plain
    parentheses. A `${` inside double quotes is not tracked, so a quote in it counts as the outer string's."""

    def __init__(self):
        self.open, self.in_word, self.continued = [], False, False

    def depth(self):
        """How many of them hold back a here-doc body; plain parentheses do not."""
        return sum(o != "(" for o in self.open)

    def read_line(self, line):
        """Read one command line and return the (depth, dash, word) of each here-doc it opens outside quotes and
        comments."""
        line, found, i = without_arithmetic(line), [], 0
        self.in_word, self.continued = self.in_word and self.continued, False
        while i < len(line):
            c, inner, was_in_word = line[i], self.open[-1] if self.open else "", self.in_word
            self.in_word = c not in " \t;&|<>)"
            i += 1
            if c == "\\" and inner != "'":
                self.continued = i == len(line)
                if self.continued:
                    self.in_word = was_in_word
                i += 1
            elif inner in ("'", "$'"):
                if c == "'":
                    self.open.pop()
            elif (inner, c) in (('"', '"'), ("`", "`"), ("$(", ")"), ("(", ")"), ("${", "}")):
                self.open.pop()
                self.in_word = inner != "("
            elif c == "`":
                self.open.append(c)
                self.in_word = False
            elif c == "$" and line.startswith("(", i):
                self.open.append("$(")
                self.in_word = False
                i += 1
            elif inner == '"':
                pass
            elif c == "$" and line.startswith(("'", "{"), i):
                self.open.append(c + line[i])
                i += 1
            elif c in "'\"" or c == "(" and inner != "${":
                self.open.append(c)
                self.in_word = was_in_word or c != "("
            elif c == "#" and not was_in_word and inner != "${":
                break
            elif c == "<" and (m := HEREDOC.match(line, i - 1)):
                found.append((self.depth(), *m.groups()))
        return found


def heredoc_lines(cmd):
    """Yield (line, None) for each command line and (line, expands) for each line of a heredoc body, `expands`
    True when no part of its delimiter word is quoted or escaped."""
    lines, i, quotes, pending = cmd.split("\n"), 0, QuoteState(), []
    while i < len(lines):
        line = lines[i]
        i += 1
        yield line, None
        pending += quotes.read_line(line)
        if quotes.continued or not pending:
            continue
        # a body starts after the last line of its command, past a quote or substitution opened after the operator;
        # with its own substitution closed, it has none (one reopened at the same depth is not told apart)
        now = quotes.depth()
        ready = [(dash, word) for depth, dash, word in pending if depth == now]
        pending = [(depth, dash, word) for depth, dash, word in pending if depth < now]
        for dash, word in ready:
            delim = QUOTED_PART.sub(unquote, word)
            expands = not QUOTED_PART.search(word)
            while i < len(lines):
                body = lines[i]
                i += 1
                if (body.lstrip("\t") if dash else body) == delim:
                    break
                yield body, expands


def strip_heredocs(cmd):
    """The command lines without heredoc bodies, for the raw-string command checks; check_heredoc_backticks reads
    the bodies that expand."""
    return "\n".join(line for line, expands in heredoc_lines(cmd) if expands is None)


def segments(cmd, program):
    """Yield (offset, tokens) for each invocation of `program` (a regex)."""
    for m in re.finditer(START + PREFIX + r"(" + program + r")\b(" + END + ")", cmd):
        text = m.group(1) + m.group(2)
        try:
            tokens = shlex.split(text)
        except ValueError:
            tokens = text.replace("'", " ").replace('"', " ").split()
        yield m.start(1), drop_redirections(tokens)


def drop_redirections(tokens):
    """Remove `2>`, `>/dev/null`, `<file` and the target of a bare operator."""
    out, skip = [], False
    for t in tokens:
        if skip:
            skip = False
        elif re.match(r"^(?:\d*|&)(?:>>?|<)&?", t):
            skip = re.fullmatch(r"(?:\d*|&)(?:>>?|<)&?", t) is not None
        else:
            out.append(t)
    return out


# The splitter reads the command the way the shell does, into segments (simple commands) of words, so each rule
# sees a command's own words wherever they are spelled: after `2>&1`, inside `$(...)`, in `bash -lc '...'`.
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
REDIRECT = LazyPattern(r"&>>?|\d*(?:<<<|<<-|<<|<>|<&|>>[&|!]?|>[&|!]?|<)")
OPERATOR = LazyPattern(r"&&|\|\||\|&|\||;;|;&|;\||;|&\||&!|&")
LEAD = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}", "fi", "done", "esac"}
# Words that open or close a compound command: from the first one on, a segment may run never or more than once.
COMPOUND = LEAD | {"for", "foreach", "select", "repeat", "case", "coproc"}
# The words that open and close a construct whose commands share its input; a subshell's kind is `)`.
OPENS = {"{": "}", "if": "fi", "case": "esac", "while": "done", "until": "done", "for": "done", "select": "done"}
CLOSES = {"}", "fi", "esac", "done"}
CONSTRUCTS = itertools.count()  # ids unique across splitters, since a script's or backtick's segments join the call's
ASSIGNMENT = LazyPattern(r"^[A-Za-z_][A-Za-z0-9_]*(?:\[[^]]*\])?\+?=")
# A source word whose dropped quotes matter: a `$` in single quotes, after a backslash or before a quote, a quote at or
# after a `~`, or a name that only a quote or backslash separates from more word characters (`"$WT"x`).
LITERAL = LazyPattern(r"""'[^']*\$[^']*'|\\\$|\$["']|\$\w+["'\\]+\w|^\w*=?["'\\]+(?:\w+=)?~|~[^/]*["'\\]""")
# Commands that run the command after their own options; letters are the options that take a value.
# A function name holds no `$` or `=`: `X=$(date)` is an assignment whose substitution reads as `$()`.
FUNCTION_NAME = LazyPattern(r"[^\s$=()]+")
WRAPPERS = {"sudo": "ugpChDrtUT", "env": "uCS", "nice": "n", "xargs": "nILPsEdaJR", "timeout": "sk",
            "gtimeout": "sk", "command": "", "exec": "a", "nohup": "", "time": "", "builtin": "", "noglob": ""}


Heredoc = collections.namedtuple("Heredoc", "seg delim strip_tabs expands depth")  # depth: `$(...)` it sits in


class Unsplittable(Exception):
    """The splitter cannot read the command; the raw-string checks decide instead."""


Step = collections.namedtuple("Step", "list conditional")


class Segment:
    """One simple command: its words with quotes removed (a substitution reads `$()`), its redirections as
    (operator, target), and the segments of its substitutions in `subs`. `step` is its place in the call's own
    commands, the number of its `&&` list and whether an earlier command decides if it runs, or None where the guard
    does not follow what runs: a substitution, a subshell, a script, the background, a compound command and all after
    it."""

    def __init__(self, shell, substituted):
        self.shell, self.substituted = shell, substituted
        self.words, self.redirects, self.subs, self.scripts = [], [], [], set()
        self.quoted_words, self.script_segments = set(), []
        self.step = None
        self.conditional = False
        self.literals = set()  # the words that match LITERAL as written
        self.modifier_names = []  # `$name:x`, x a zsh modifier, unquoted or double-quoted
        self.heredoc_backticks = []  # the backtick substitutions in the body of its unquoted here-docs
        self.heredoc_bodies = []  # the text of its here-doc bodies, as written
        self.heredoc_fills = ""  # the text of those the shell expands, its substitutions read as `$()`
        self.defines = None  # the function name when the segment is `f()`, `f ()` or `function f`
        self.loop_last = None  # for a one-line `for x (a b) cmd` header, the last segment of the sublist it repeats
        self.inside = frozenset()  # the ids of the subshells and compound commands it runs in
        self.closes = None  # the id of the construct whose input or output its redirections give, as `} < f`, `) < f`
        self.piped_in = self.piped_out = self.started = False
        self.pipe_to = None


class Splitter:
    """Splits `text` into every segment it runs, in order: substitutions, here-doc bodies that expand, and the
    scripts of `bash -c '...'`, `zsh -fc '...'` and the like included."""

    def __init__(self, text, shell="zsh", substituted=False, depth=0):
        if depth > 16:
            raise Unsplittable("nested too deep")
        self.s, self.i, self.shell, self.substituted, self.depth = text, 0, shell, substituted, depth
        self.out, self.heredocs, self.modifier_names, self.backticks = [], [], [], []
        self.command_subs = 0  # how many `$(...)` the cursor is inside
        self.nesting = 0  # how many subshells and substitutions the cursor is inside
        self.straight = depth == 0 and not substituted  # no compound command so far
        self.list = self.first_list = 0  # the current `&&` list, and the first one of its `;` or newline command line
        self.conditional = self.passed_or = False  # whether that line has passed a `&&` or `||`, and a `||`
        self.continued = False  # the last thing read is a `&&`, `||` or `|`, so a newline does not end the line
        self.open = []  # (id, closing word) of the constructs the cursor is inside, innermost last
        self.fed = set()  # the ids of those a pipe feeds: every command inside reads the pipe

    def inherit(self, splitter, piped):
        """Start a script's or backtick's splitter inside this one's constructs, fed when its command is piped."""
        splitter.open, splitter.fed = list(self.open), set(self.fed)
        if piped:
            cid = next(CONSTRUCTS)
            splitter.open.append((cid, None))
            splitter.fed.add(cid)
        return splitter

    def run(self):
        self.parse(None, self.substituted)
        self.read_heredocs(None)
        return self.out

    def peek(self, k=0):
        return self.s[self.i + k] if self.i + k < len(self.s) else ""

    def at_expansion(self):
        return self.s.startswith(("$(", "${", "`"), self.i)

    def parse(self, end, substituted):
        seg, open_short_fors = Segment(self.shell, substituted), []
        while True:
            c = self.peek()
            if not c:
                if end:
                    raise Unsplittable("missing " + end)
                break
            if c in " \t":
                self.i += 1
            elif c == "\\" and self.peek(1) == "\n":
                self.i += 2
            elif c == "#":
                while self.peek() not in ("", "\n"):
                    self.i += 1
            elif c == "\n":
                self.i += 1
                seg = self.close(seg)
                if not self.continued:
                    self.sequence("\n")
                self.read_heredocs(self.command_subs)
                self.end_sublist(open_short_fors)
            elif c == ")":
                self.i += 1
                if end == ")":
                    break
                seg = self.close(seg)  # a case pattern's `)`
            elif (keyword := list_loop(seg.words)) and not REDIRECT.match(self.s, self.i) \
                    and not OPERATOR.match(self.s, self.i):
                # zsh's one-line `for x (a b) cmd` and `foreach x (a b) cmd; …; end`: the body gets its own segment
                if keyword == "for" and not re.match(r"(?:do|\{)(?=[\s;&|<>()]|$)", self.s[self.i:]):
                    open_short_fors.append(seg)
                seg = self.close(seg)
            elif c in "<>" and self.peek(1) == "(":
                self.i += 2
                seg.subs.append(self.nested())
                self.add_word(seg, "$()")
            elif REDIRECT.match(self.s, self.i):
                op = REDIRECT.match(self.s, self.i).group()
                self.i += len(op)
                self.redirect(seg, op.lstrip("0123456789"), op[:len(op) - len(op.lstrip("0123456789"))])
            elif OPERATOR.match(self.s, self.i):
                op = OPERATOR.match(self.s, self.i).group()
                self.i += len(op)
                seg = self.close(seg, piped=op in ("|", "|&"))
                self.sequence(op)
                if op not in ("&&", "||", "|", "|&"):
                    self.end_sublist(open_short_fors)
            elif c == "(" and not seg.started and self.peek(1) != "(":
                self.i += 1
                seg = self.close(seg)
                cid = next(CONSTRUCTS)
                self.open.append((cid, ")"))
                if seg.piped_in:
                    self.fed.add(cid)
                self.nesting += 1
                self.parse(")", substituted)  # a subshell
                self.nesting -= 1
                del self.open[next(k for k, (c, _) in enumerate(self.open) if c == cid):]
                seg = Segment(self.shell, substituted)  # the pipe fed the subshell, not what follows it
                seg.closes = cid
            else:
                mark, start = len(self.modifier_names), self.i
                word, quoted, subs = self.word()
                seg.subs += subs
                self.take_modifiers(seg, mark)
                if LITERAL.search(self.s[start:self.i]):
                    seg.literals.add(word)
                if self.add_word(seg, word, quoted):
                    seg = self.close(seg)
        self.close(seg)
        self.end_sublist(open_short_fors)

    def end_sublist(self, open_short_fors):
        for header in open_short_fors:
            header.loop_last = self.out[-1]
        open_short_fors.clear()

    def add_word(self, seg, word, quoted=False):
        """Add a word; True when it ends a function's name (`f() {`, `f () {`, `function f {`), so its body starts
        a new segment."""
        first = not seg.started and word not in LEAD
        if word in OPENS and not quoted and all(w in COMPOUND for w in seg.words):
            # opened here, before the substitutions in the rest of the segment are split
            cid = next(CONSTRUCTS)
            self.open.append((cid, OPENS[word]))
            if seg.piped_in:
                self.fed.add(cid)
        seg.started = seg.started or first
        seg.words.append(word)
        if quoted:
            seg.quoted_words.add(word)
        named = command_words(seg.words)[1]
        if first and not quoted and FUNCTION_NAME.fullmatch(word[:-2]) and word.endswith("()"):
            seg.defines = word[:-2]
        elif not quoted and named[1:] == ["()"] and FUNCTION_NAME.fullmatch(named[0]):
            seg.defines = named[0]
        elif named[:1] == ["function"] and len(named) == 2:
            seg.defines = word[:-2] if word.endswith("()") else word
        return seg.defines is not None

    def take_modifiers(self, seg, mark):
        """Move the modifier names noted since `mark` to `seg`; a substitution inside the word took its own."""
        seg.modifier_names += self.modifier_names[mark:]
        del self.modifier_names[mark:]

    def close(self, seg, piped=False):
        if not (seg.words or seg.redirects):
            if piped and seg.closes is not None:  # `(...) | cmd`: the subshell's output feeds cmd
                seg = Segment(self.shell, seg.substituted)
                seg.piped_in = True
            return seg
        self.out.append(seg)
        self.continued = False
        seg.inside = frozenset(c for c, _ in self.open)
        seg.conditional = self.conditional
        seg.piped_in = seg.piped_in or bool(seg.inside & self.fed)
        for w in itertools.takewhile(lambda w: w in COMPOUND, seg.words):
            if w in CLOSES and any(kind == w for _, kind in self.open):
                while (top := self.open.pop())[1] != w:
                    pass  # a construct left open, such as zsh's `while true { … }`, ends with the one around it
                seg.closes = top[0]
        # a `case` inside a subshell ends the subshell's parse at its first pattern's `)`
        if (seg.defines or seg.words[:1] and seg.words[0] in COMPOUND) and (not self.nesting or seg.words[0] == "case"):
            self.straight = False
        if self.straight and not self.nesting:
            seg.step = Step(self.list, self.conditional)
        self.add_scripts(seg)
        nxt = Segment(self.shell, seg.substituted)
        if piped:
            seg.piped_out = nxt.piped_in = True
            seg.pipe_to = nxt
        return nxt

    def sequence(self, op):
        """Move to the list that the operator `op` opens, or stay in the current one."""
        if self.nesting:
            return
        self.continued = op in ("&&", "||", "|", "|&")
        if op in ("|", "|&"):
            return
        if self.continued:
            self.passed_or = self.passed_or or op == "||"
            self.list += self.passed_or  # past a `||`, no earlier conditional command of the line is sure to have run
            self.conditional = True
            return
        if op.startswith("&"):
            for seg in self.out:
                if seg.step and seg.step.list >= self.first_list:
                    seg.step = None
        self.list += 1
        self.first_list, self.conditional, self.passed_or = self.list, False, False

    def add_scripts(self, seg):
        """Split the script of each `<shell> [options] -c <script>` in the segment, in that shell."""
        words = seg.words
        for k, w in enumerate(words):
            shell = os.path.basename(w)
            if shell not in SHELLS:
                continue
            j, has_c = k + 1, False
            while j < len(words) and words[j][:1] in ("-", "+") and len(words[j]) > 1:
                has_c = has_c or (not words[j].startswith("--") and "c" in words[j][1:])
                j += 2 if words[j] in ("-o", "+o") else 1
            if has_c and j < len(words):
                seg.scripts.add(j)
                fed = seg.piped_in or any(op in INPUT_REDIRECTS for op, _ in seg.redirects)
                inner = self.inherit(Splitter(words[j], shell, seg.substituted, self.depth + 1), fed).run()
                if inner:
                    inner[0].piped_in = fed
                self.out += inner
                seg.script_segments += inner

    def redirect(self, seg, op, fd=""):
        while self.peek() in (" ", "\t"):
            self.i += 1
        if self.peek() in ("<", ">") and self.peek(1) == "(":
            self.i += 2
            seg.subs.append(self.nested())
            target, quoted = "$()", False
        elif not self.peek() or self.peek() in "\n;&|<>)":
            raise Unsplittable("redirection without a target")
        else:
            mark = len(self.modifier_names)
            target, quoted, subs = self.word()
            seg.subs += subs
            self.take_modifiers(seg, mark)
        # `3< file` feeds descriptor 3, not stdin, so it keeps its number and counts as no input redirect
        seg.redirects.append((fd + op if op.startswith("<") and fd not in ("", "0") else op, target))
        if op in ("<<", "<<-"):
            self.heredocs.append(Heredoc(seg, target, op == "<<-", not quoted, self.command_subs))

    def read_heredocs(self, depth):
        """Consume the bodies of the here-docs opened on the line just ended inside `depth` substitutions, every one
        when it is None; split the substitutions of those whose delimiter is unquoted, since the shell runs them. A
        here-doc opened before a substitution on its line waits for the line to end, as bash and zsh read it."""
        pending = [h for h in self.heredocs if depth in (None, h.depth)]
        self.heredocs = [h for h in self.heredocs if depth not in (None, h.depth)]
        for seg, delim, strip_tabs, expands, _ in pending:
            lines = []
            while self.i < len(self.s):
                j = self.s.find("\n", self.i)
                line = self.s[self.i:] if j < 0 else self.s[self.i:j]
                self.i = len(self.s) if j < 0 else j + 1
                if (line.lstrip("\t") if strip_tabs else line) == delim:
                    break
                lines.append(line)
            seg.heredoc_bodies.append("\n".join(lines))
            if expands:
                body, text, subs = Splitter("\n".join(lines), self.shell, True, self.depth + 1), [], []
                body.double(text, subs, None)
                seg.heredoc_fills += "".join(text)
                self.out += body.out
                seg.subs += subs
                seg.modifier_names += body.modifier_names
                seg.heredoc_backticks += body.backticks

    def word(self):
        """Read one word at the cursor: (text without quotes, whether any part was quoted, substitutions)."""
        buf, subs, quoted = [], [], False
        while self.i < len(self.s):
            c = self.s[self.i]
            if c in " \t\n;&|<>)":
                break
            if c == "\\":
                if self.peek(1) != "\n":
                    buf.append(self.peek(1))
                    quoted = True
                self.i += 2
            elif c == "'":
                j = self.s.find("'", self.i + 1)
                if j < 0:
                    raise Unsplittable("unterminated '")
                buf.append(self.s[self.i + 1:j])
                self.i, quoted = j + 1, True
            elif self.s.startswith("$'", self.i):
                buf.append(self.ansi_c())
                quoted = True
            elif c == '"':
                self.i += 1
                self.double(buf, subs, '"')
                quoted = True
            elif self.at_expansion():
                self.expansion(buf, subs)
            elif c == "(":
                buf.append(self.balanced("(", ")", subs))  # zsh glob qualifier, array, `f()`, `foreach x (a b)`
                if buf[-1] == "()":
                    break  # `f(){ ...`: the name ends here and the body opens
            else:
                self.note_modifier()
                buf.append(c)
                self.i += 1
        return "".join(buf), quoted, subs

    def double(self, buf, subs, term):
        """Read a double-quoted string up to `term` (None: to the end, for a here-doc body, whose
        escaped `$` is left out: its text is read for what the shell fills in)."""
        while True:
            c = self.peek()
            if not c:
                if term:
                    raise Unsplittable('unterminated "')
                return
            if c == term:
                self.i += 1
                return
            if c == "\\" and self.peek(1) and self.peek(1) in '$`"\\\n':
                if self.peek(1) != "\n" and (term or self.peek(1) != "$"):
                    buf.append(self.peek(1))
                self.i += 2
            elif self.at_expansion():
                self.expansion(buf, subs)
            else:
                self.note_modifier()
                buf.append(c)
                self.i += 1

    def note_modifier(self):
        m = MODIFIER.match(self.s, self.i)
        if m:
            self.modifier_names.append(m.group(1))

    def ansi_c(self):
        self.i += 2
        buf = []
        while True:
            c = self.peek()
            if not c:
                raise Unsplittable("unterminated $'")
            self.i += 1
            if c == "'":
                return "".join(buf)
            if c == "\\":
                nxt = self.peek()
                self.i += 1
                buf.append({"n": "\n", "t": "\t"}.get(nxt, nxt))
            else:
                buf.append(c)

    def expansion(self, buf, subs):
        """Read `$(...)`, a backtick substitution, `${...}` or `$((...))` at the cursor."""
        if self.s.startswith("$((", self.i):
            self.i += 1
            buf.append("$" + self.balanced("(", ")", subs))
        elif self.s.startswith("$(", self.i):
            self.i += 2
            subs.append(self.nested())
            buf.append("$()")
        elif self.s.startswith("${", self.i):
            self.i += 1
            buf.append("$" + self.balanced("{", "}", subs))
        else:
            subs.append(self.backtick())
            buf.append("$()")

    def nested(self):
        """Split a `$(...)` or `<(...)` body; the cursor is past its opening parenthesis."""
        start = len(self.out)
        self.command_subs += 1
        self.nesting += 1
        self.parse(")", True)
        # a here-doc it opened and that still waits for its line to end gets no body: the shells end it at the `)`
        # and run the lines after it
        self.heredocs = [h for h in self.heredocs if h.depth < self.command_subs]
        self.nesting -= 1
        self.command_subs -= 1
        return self.out[start:]

    def backtick(self):
        start = self.i
        self.i += 1
        buf = []
        while True:
            c = self.peek()
            if not c:
                raise Unsplittable("unterminated `")
            if c == "`":
                self.i += 1
                break
            if c == "\\" and self.peek(1) and self.peek(1) in "`\\$":
                buf.append(self.peek(1))
                self.i += 2
            else:
                buf.append(c)
                self.i += 1
        if not self.command_subs:
            self.backticks.append(self.s[start:self.i])
        inner = self.inherit(Splitter("".join(buf), self.shell, True, self.depth + 1), False).run()
        self.out += inner
        return inner

    def balanced(self, open_, close, subs):
        """Raw text from the `open_` at the cursor to its matching `close`, splitting substitutions inside."""
        start, depth = self.i, 0
        while True:
            c = self.peek()
            if not c:
                raise Unsplittable("missing " + close)
            if c == "\\":
                self.i += 2
                continue
            if c == "'":
                j = self.s.find("'", self.i + 1)
                if j < 0:
                    raise Unsplittable("unterminated '")
                self.i = j + 1
                continue
            if c == '"':
                self.i += 1
                self.double([], subs, '"')
                continue
            if self.i > start and self.at_expansion():
                self.expansion([], subs)
                continue
            depth += {open_: 1, close: -1}.get(c, 0)
            self.i += 1
            if depth == 0:
                return self.s[start:self.i]


def list_loop(words):
    """`for` or `foreach` when `words` are a loop header up to its zsh word list (`for x y (a b)`, `for ((…))`),
    so a word after it starts the body; else None."""
    words = list(itertools.dropwhile(lambda w: w in LEAD, words))
    names = words[1:-1]
    if words[:1] in (["for"], ["foreach"]) and len(words) > 1 and words[-1].startswith("(") \
            and "in" not in names and all(re.fullmatch(r"[A-Za-z_]\w*", n) for n in names):
        return words[0]
    return None


def split(cmd):
    """Every segment of the command in order, or None when it cannot be split."""
    try:
        return Splitter(cmd).run()
    except (Unsplittable, RecursionError):
        return None


def command(seg):
    """(wrappers, words from the program on): leading keywords, assignments and wrappers such as `sudo -u x`
    dropped."""
    return command_words(seg.words)


def command_words(words):
    i, wrappers = 0, []
    while i < len(words):
        w = words[i]
        name = os.path.basename(w)
        if w in LEAD or ASSIGNMENT.match(w):
            i += 1
        elif name in WRAPPERS:
            wrappers.append(name)
            i += 1
            while i < len(words) and words[i].startswith("-") and len(words[i]) > 1:
                opt = words[i]
                i += 1
                if opt == "--":
                    break
                if len(opt) == 2 and opt[1] in WRAPPERS[name]:
                    i += 1
            if name in ("timeout", "gtimeout"):
                i += 1  # the duration
        elif name == "perl" and (count := perl_wrapper_word_count(words[i + 1:])):
            wrappers.append(name)
            i += 1 + count
        else:
            break
    return wrappers, words[i:]


def perl_wrapper_word_count(args):
    """A shift after the exec never runs, so it takes no word."""
    option = re.match(r"-[A-Za-z]*?[eE]", args[0]) if args else None
    if not option:
        return 0
    attached = args[0][option.end():]
    script = attached or "".join(args[1:2])
    execs = re.search(EXEC_ARGV, script)
    if not execs:
        return 0
    count = 1 if attached else 2
    count += args[count:count + 1] == ["--"]
    return count + len(re.findall(r"\bshift\b", script[:execs.start()]))


VARIABLE = LazyPattern(r"\$\{(\w+)\}|\$(\w+)")
DECLARE = {"local", "typeset", "declare", "export", "readonly", "integer", "float"}
ASSIGN_PARTS = LazyPattern(r"([A-Za-z_]\w*)(?:\[[^]]*\])?(\+?=)(.*)", re.S)
RUN_TIME = LazyPattern(r"[$`]")  # in a path: the guard does not know it all
# Commands that can set any variable or move the shell, unseen, and those that set the variables their words name.
UNSEEN = {"eval", "source", ".", "trap", "pushd", "popd", "chdir"}
SETTERS = DECLARE | {"read", "unset", "getopts", "vared"}
SHELL_SETS = {"PWD", "OLDPWD", "REPLY", "OPTARG", "OPTIND"}
# words of the git and gh calls that put a checkout on another branch
SWITCHERS = {"checkout", "switch", "symbolic-ref", "--delete-branch"}


def assignments(words):
    """(name, operator, value) for each variable a simple command sets: its leading assignments, or the names after
    a DECLARE word (a bare name there has no operator and value)."""
    words = list(itertools.dropwhile(lambda w: w in LEAD, words))
    if words[:1] and words[0] in DECLARE:
        rest = [w for w in words[1:] if not w.startswith(("-", "+"))]
    else:
        rest = itertools.takewhile(ASSIGNMENT.match, words)
    for w in rest:
        m = ASSIGN_PARTS.fullmatch(w)
        yield m.groups() if m else (w, None, None)


def cd_into(cwd, target):
    """The directory `cd target` (or `git -C target`) leaves you in, from `cwd`; None when either is known only at
    run time (`cd "$WT"`)."""
    target = os.path.expanduser(target)
    if RUN_TIME.search(target) or cwd is None and not os.path.isabs(target):
        return None
    return target if os.path.isabs(target) else os.path.join(cwd, target)


class Walk:
    """The directory and the variables of one call, followed segment by segment, for the push rules and the verify
    rm rule alike. Each is a best guess, which the rm rule denies on, plus the steps it rests on, from which `path`
    tells whether it is certain: a push to a guessed branch asks."""

    def __init__(self, cwd):
        self.cwd, self.steps = cwd, []
        self.last_cd, self.before_last_cd = None, (None, [None])
        self.varied = False  # a `cd` so far named its directory through a variable or a substitution
        self.literal_cwd = cwd  # where the literal `cd`s lead, wherever they ran; None after another kind, until an absolute one
        self.switched = False  # a checkout may be on another branch than before the call
        self.values = {}  # name: (text, the step that set it)

    def follow(self, seg):
        """Apply the segment's assignments and `cd`; returns its words from the program on."""
        wrappers, words = command(seg)
        plain = bool(seg.words) and all(map(ASSIGNMENT.match, seg.words)) \
            or seg.words[:1] == ["export"] and all(re.match(r"[A-Za-z_]\w*(=|$)", w) for w in seg.words)
        # a redirection that fails skips the command
        redirected = any(t != "/dev/null" and not t.isdigit() for _, t in seg.redirects)
        step = None if seg.piped_in or seg.piped_out or redirected else seg.step
        self.doubt_mentions([w.partition("=")[2] for w in seg.words] if plain else seg.words)
        settled = {}
        for name, op, value in assignments(seg.words):
            if op == "=":
                text, certain = self.resolve(value, seg)
                word = f"{name}={value}"  # in the words unless it sets an element, `name[1]=x`
                certain = certain and plain and word in seg.words and word not in seg.literals \
                    and name not in SHELL_SETS
                settled[name] = text, step if certain else None
                # `export` expands every operand before it sets one
                self.values[name] = (text, None) if seg.words[0] == "export" else settled[name]
            elif op:
                settled.pop(name, None)
                self.doubt(name)
        self.values.update(settled)
        if words and os.path.basename(words[0]) in ("git", "gh"):
            renames = "branch" in words and any(re.fullmatch(r"--move|-[A-Za-z]*[mM][A-Za-z]*", w) for w in words)
            self.switched = self.switched or bool(renames or SWITCHERS.intersection(words))
        if words and (words[0] in UNSEEN or words[0] == "-" or RUN_TIME.search(words[0])):
            self.doubt(*self.values)
            self.steps, self.last_cd = [None], None
        if words[:1] == ["cd"]:
            self.cd(words[1:], step if not wrappers else None, seg)
        return words

    def doubt_mentions(self, words):
        """Doubt each variable the words name other than as `$WT` or `${WT}`, since they may set it: `read WT`,
        `unset WT`, `${WT::=x}`; doubt all where the name itself is known only at run time."""
        if not self.values:
            return
        setter = SETTERS.intersection(words) or "-v" in words and {"printf", "print"}.intersection(words)
        if setter and any(re.search(r"[$*?[]", w) for w in words):
            self.doubt(*self.values)
        for w in words:
            self.doubt(*re.findall(r"\w+", VARIABLE.sub(" ", w)))

    def doubt(self, *names):
        for name in names:
            if name in self.values:
                self.values[name] = self.values[name][0], None

    def cd(self, args, step, seg):
        before, target = (self.cwd, self.steps), args[0] if args else "~"
        text, certain = self.resolve(target, seg)
        self.varied = self.varied or bool(RUN_TIME.search(target))
        if text == "-":
            # back to where the last `cd` started, if that one went through
            went = self.last_cd if self.cwd and os.path.isdir(self.cwd) else None
            self.literal_cwd = None
            self.cwd, steps = self.before_last_cd
            step = step if certain or target == "-" else None
            self.steps = steps + [went, step]
        else:
            step = step if certain and len(args) < 2 else None
            if args:
                anchored = not self.varied and (self.literal_cwd or os.path.isabs(text))
                self.literal_cwd = self.join(self.literal_cwd, text) if anchored else None
            elif step and not step.conditional:
                self.literal_cwd = None
            self.cwd = self.join(self.cwd, text)
            self.steps = [step] if os.path.isabs(text) else self.steps + [step]
        self.last_cd, self.before_last_cd = step, before

    def resolve(self, text, seg):
        """`text` with the variables this call set filled in (one it did not set stays as written), and whether
        that is what the shell reads in this segment."""
        unsure = [text in seg.literals, text.startswith("~") and "HOME" in self.values]

        def fill(m):
            value, step = self.values.get(m.group(1) or m.group(2), (m.group(), None))
            unsure.append(not self.holds([step], seg))
            return value

        filled = os.path.expanduser(VARIABLE.sub(fill, text))
        return filled, bool(filled) and not any(unsure) and not RUN_TIME.search(filled)

    def holds(self, steps, seg):
        """Whether each of `steps`, all earlier, ran whenever `seg` does."""
        return seg.step is not None and all(
            step is not None and (not step.conditional or step.list == seg.step.list) for step in steps)

    @staticmethod
    def join(cwd, target):
        return target if cwd is None or target.startswith(("/", "$")) else os.path.join(cwd, target)

    def guess(self, target, seg):
        text = self.resolve(target, seg)[0]
        return text if text.startswith("$") else os.path.normpath(self.join(self.cwd, text))

    def path(self, seg):
        """The directory the push rules take the segment to run in: where the literal `cd`s lead, else `sure_cwd`."""
        return self.literal_cwd or self.sure_cwd(seg)

    def sure_cwd(self, seg):
        """The directory the segment surely runs in; None when that is known only at run time, or when a checkout may
        have switched branch."""
        if self.switched or not self.holds(self.steps, seg):
            return None
        # `cd` takes `..` off the path as written, git off the directory a link leads to
        return self.cwd if os.path.realpath(self.cwd) == os.path.realpath(os.path.normpath(self.cwd)) else None

    def fill_git_dirs(self, words, seg):
        """`words` with the first `git -C` directory, where a second one starts, filled in if it is certain."""
        if "-C" not in words or self.switched:
            return words
        k = words.index("-C") + 1
        if k == len(words) or "$" not in words[k]:
            return words
        text, certain = self.resolve(words[k], seg)
        path = cd_into(self.sure_cwd(seg), text) if certain else None
        return words[:k] + [path or words[k]] + words[k + 1:]


def commands(segs, cwd):
    """(segment, words from the program on, the directory it runs in) for each segment, following the call's `cd`s
    and variables."""
    walk = Walk(cwd)
    for seg in segs:
        words = walk.follow(seg)
        yield seg, walk.fill_git_dirs(words, seg), walk.path(seg)


def git_read(path, *args):
    """What `git -C path <args>` prints, or None when it fails or `path` is unknown."""
    if path is None:
        return None
    import subprocess  # here, since most calls run no git (#197)
    try:
        out = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, timeout=5)
    except Exception:
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def current_branch(path):
    return git_read(path, "rev-parse", "--abbrev-ref", "HEAD")


# A switch of a checkout's branch in the call: the directory it runs in, the branch it leaves the checkout on (None
# when the guard cannot read it), its step (None when its success does not decide whether the commands after it
# run), whether its word may name paths or a commit instead (`git checkout <word>`), so it switches only to a branch
# that exists, and whether it keeps the checkout's tree (a new branch at the current commit).
Switch = collections.namedtuple("Switch", "path branch step ambiguous keeps")
NEW_BRANCH = {"checkout": ("b", "B", "--orphan"), "switch": ("c", "C", "--create", "--force-create", "--orphan")}
PATH_MODES = {"--patch", "--ours", "--theirs", "--pathspec-from-file"}
VALUE_OPTIONS = {"--conflict", "--pathspec-from-file"}  # long options of both that take the next word as their value


def branch_name(word):
    """The branch a checkout or switch names, or None when it is no name the guard can read (`-`, `@{-1}`, a
    variable, a revision such as `HEAD~1`)."""
    return None if not word or word in ("-", "HEAD") or re.search(r"[$`~^:@\\]", word) else word


def switch_target(args):
    """(the branch git's `args`, from the subcommand on, leave the checkout on, whether that word may name paths or a
    commit instead, whether they keep the tree), with None as the branch when the guard cannot read it; None when
    they switch nothing, as a checkout of paths does."""
    sub, rest = args[0], args[1:]
    if sub == "symbolic-ref":
        operands = [w for k, w in enumerate(rest) if not w.startswith("-") and rest[k - 1:k] != ["-m"]]
        sets = operands[:1] == ["HEAD"] and (len(operands) > 1 or bool({"-d", "--delete"} & set(rest)))
        return (None, False, False) if sets else None
    if sub not in NEW_BRANCH:
        return None
    new, positional, unread, paths, it = None, [], False, False, iter(rest)
    for w in it:
        if w == "--":
            paths = True
            break
        if w.startswith("--"):
            name, eq, value = w.partition("=")
            if name in NEW_BRANCH[sub]:
                new = value if eq else next(it, "")
            elif name in VALUE_OPTIONS and not eq:
                next(it, None)
            unread = unread or name in ("--detach", "--track")
            paths = paths or name in PATH_MODES
        elif w.startswith("-") and len(w) > 1:
            for j, c in enumerate(w[1:], 2):
                if c in NEW_BRANCH[sub]:
                    new = w[j:] or next(it, "")
                    break
                unread = unread or c == "t" or c == "d" and sub == "switch"
                paths = paths or c == "p" and sub == "checkout"
        else:
            positional.append(w)
    if new is not None:
        return branch_name(new), False, not positional
    if paths or len(positional) > 1 and sub == "checkout" or not (positional or unread) or positional == ["HEAD"]:
        return None
    branch = None if unread else branch_name(positional[0])
    return branch, sub == "checkout" and branch is not None, False


def switch_of(seg, words, path):
    """The Switch a segment makes, run in `path`, or None."""
    program = os.path.basename(words[0]) if words else ""
    if program == "git":
        args, path = git_subcommand(words, path)
        target = switch_target(args) if args else None
    else:
        checkout = program == "gh" and (gh_args(words) or [])[:2] == ["pr", "checkout"]
        target = (None, False, False) if checkout else None
    if target is None:
        return None
    branch, ambiguous, keeps = target
    return Switch(path, branch, None if seg is None or seg.piped_out else seg.step, ambiguous, keeps)


def same_checkout(a, b):
    """Whether directories `a` and `b` are in one checkout: None when the guard cannot tell."""
    if a is None or b is None:
        return None
    if os.path.realpath(a) == os.path.realpath(b):
        return True
    tops = [git_read(d, "rev-parse", "--show-toplevel") for d in (a, b)]
    return None if None in tops else tops[0] == tops[1]


def is_branch(path, name):
    """Whether a checkout of `name` switches to a branch: a local one, or one git creates from a remote-tracking
    branch of that name (#220 review)."""
    return git_read(path, "rev-parse", "--verify", "--quiet", "refs/heads/" + name) is not None or bool(
        git_read(path, "for-each-ref", "--count=1", "--format=%(refname)", "refs/remotes/*/" + name))


def branches(path, step, switches):
    """The branches the checkout at `path` may be on when the command at `step` runs, after `switches`, those of the
    call that may run before it in order: None for one the guard cannot read. A switch replaces the branch when the
    command runs only if the switch succeeded (an `&&` between them) and surely names a branch, and otherwise adds
    its own."""
    found = {current_branch(path)}
    for switch in switches if path is not None else ():
        same = same_checkout(switch.path, path)
        if same and switch.step and step and switch.step.list == step.list and step.conditional and not (
                switch.ambiguous and not is_branch(switch.path, switch.branch)):
            found = {switch.branch}
        elif same is not False:
            found.add(switch.branch)
    return found


class SwitchesBefore:
    """The call's switches that may run before a git command at `step`. Called with a directory, it gives the
    branches its checkout may be on when the command runs (branches())."""

    def __init__(self, step, switches):
        self.step, self.switches = step, switches

    def __call__(self, path):
        return branches(path, self.step, self.switches)

    def move(self, path):
        """Whether one of them may leave the checkout at `path` on another tree than it holds before the call."""
        moving = [switch for switch in self.switches
                  if not switch.keeps and same_checkout(switch.path, path) is not False
                  and not (switch.ambiguous and not is_branch(switch.path, switch.branch))]
        here = current_branch(path) if moving else None
        return any(switch.branch is None or switch.branch != here for switch in moving)


RAW_PUSH_CD = LazyPattern(r"(?:^|[;&|\n(]|\b(?:then|do|else)\s)\s*cd\s+(\S+)")


def raw_walk(cwd, moves):
    """The Walk at the end of the raw `moves`, (offset, words) each, and a segment there. No segment has a step, since
    the raw text does not tell what runs: no variable is certain."""
    walk = Walk(cwd)
    for _, words in sorted(moves):
        seg = Segment("zsh", False)
        seg.words = words
        walk.follow(seg)
    return walk, Segment("zsh", False)


def raw_invocations(cmd, cwd, program):
    """(offset, words, the directory it runs in) for each invocation of `program` (a regex) in the raw text."""
    for offset, words in segments(cmd, program):
        walk, seg = raw_walk(cwd, [(m.start(), ["cd", m.group(1).strip("'\"")])
                                   for m in RAW_PUSH_CD.finditer(cmd[:offset])])
        yield offset, words, walk.path(seg)


def raw_git(cmd, cwd):
    """(words, the directory it runs in, branches_at) for each `git` invocation in the raw text, `branches_at` giving
    the branches a directory's checkout may be on when it runs. The raw text does not tell what ran, so each switch
    before the invocation adds its branch."""
    switches = []
    rows = sorted([*raw_invocations(cmd, cwd, "git"), *raw_invocations(cmd, cwd, "gh")], key=lambda row: row[0])
    for _, words, path in rows:
        if os.path.basename(words[0]) == "git":
            yield words, path, SwitchesBefore(None, list(switches))
        switches += filter(None, [switch_of(None, words, path)])


def short_ref(ref):
    return ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref


def check_git(cmd, cwd):
    return [f for words, path, branches_at in raw_git(cmd, cwd) for f in git_findings(words, path, branches_at)]


def git_subcommand(tokens, path):
    """(the words from the subcommand on, the directory it runs in) for one `git` invocation run in `path`, its
    global options dropped and `-C` followed."""
    args = tokens[1:]
    while args and args[0].startswith("-"):
        opt = args.pop(0)
        if opt == "-C" and args:
            path = cd_into(path, args.pop(0))
        elif opt in ("-c", "--git-dir", "--work-tree", "--namespace") and args:
            args.pop(0)
    return args, path


def git_findings(tokens, path, branches_at=None):
    """Findings for one `git` invocation (`tokens[0]` is git), run in `path` (None when unknown); `branches_at` gives
    the branches a checkout may be on, its current one by default."""
    args, path = git_subcommand(tokens, path)
    findings = []
    if not args:
        return findings
    sub, rest = args[0], args[1:]
    if sub == "push":
        findings += check_push(rest, path, branches_at)
    elif sub == "clean":
        flags = "".join(a.lstrip("-") for a in rest if re.match(r"^-[a-zA-Z]+$", a))
        if re.search("[xX]", flags) and "n" not in flags and "--dry-run" not in rest:
            findings.append(("deny", "git clean -x/-X deletes ignored files too, and ignored files have held "
                             "unrecoverable work here (docs/*, prototypes). Run `git clean -n` first and "
                             "remove the specific paths you created."))
    return findings


def git_calls(segs, cwd):
    """(words from `git` on, the directory it runs in, branches_at) for each git segment, `branches_at` giving the
    branches a directory's checkout may be on when it runs, after the call's switches."""
    rows = list(commands(segs, cwd))
    switches = [(k, switch) for k, (seg, words, path) in enumerate(rows) if (switch := switch_of(seg, words, path))]
    for k, (seg, words, path) in enumerate(rows):
        if words and os.path.basename(words[0]) == "git":
            # a later switch may run first when both repeat, in a loop the guard does not follow (no step)
            seen = [switch for j, switch in switches if j < k or switch.step is None and seg.step is None]
            yield words, path, SwitchesBefore(seg.step, seen)


def git_words(segs, cwd):
    return [f for words, path, branches_at in git_calls(segs, cwd) for f in git_findings(words, path, branches_at)]


UNKNOWN_BRANCH = ("ask", "This push goes to the current branch, and the guard cannot tell which branch that is (the "
                  "directory is known only at run time, or is no checkout), so it cannot rule out main. Name the "
                  "branch: `git push -u origin <branch>`.")


def destination(spec):
    """The remote ref a refspec writes: `dst` of `src:dst`, else the source itself."""
    src, colon, dst = spec.lstrip("+").partition(":")
    return dst if colon else src


def check_push(rest, path, branches_at=None):
    force = delete = False
    lease = False
    positional = []
    it = iter(rest)
    for a in it:
        if a in ("-o", "--push-option", "--repo", "--receive-pack", "--exec"):
            next(it, None)
        elif a.startswith("--force-with-lease") or a == "--force-if-includes":
            lease = True
        elif a == "--force" or (re.match(r"^-[a-zA-Z]+$", a) and "f" in a):
            force = True
        elif a in ("--delete", "-d"):
            delete = True
        elif a == "--mirror":
            return [("deny", "git push --mirror rewrites every ref on the remote. Push one branch.")]
        elif not a.startswith("-"):
            positional.append(a)

    refspecs = positional[1:]
    # no refspec, or HEAD as the destination, pushes to the current branch
    if refspecs and "HEAD" not in map(destination, refspecs):
        return push_findings(refspecs, None, force, delete, lease)
    found = branches_at(path) if branches_at else {current_branch(path)}
    if None in found:  # the refspecs that name their destination keep their findings
        named = [spec for spec in refspecs if destination(spec) != "HEAD"]
        return push_findings(named, None, force, delete, lease) + [UNKNOWN_BRANCH]
    return [f for branch in sorted(found)
            for f in push_findings(refspecs or ([branch] if branch != "HEAD" else []), branch, force, delete, lease)]


def push_findings(refspecs, branch, force, delete, lease):
    """Findings for a push of `refspecs` from `branch`, a branch the checkout may be on when the push runs (None when
    every refspec names its destination)."""
    findings = []
    for spec in refspecs:
        plus = spec.startswith("+")
        is_delete = delete or spec.lstrip("+").startswith(":")
        dst = destination(spec)
        dst = short_ref(branch if dst == "HEAD" else dst)
        if dst in PROTECTED:
            findings.append(("deny", f"Pushing to {dst} deploys to production. Push a feature branch and open a "
                             "PR against pre-main."))
        elif dst in SHARED and (force or plus or lease or is_delete):
            findings.append(("ask", f"This rewrites or deletes the shared {dst} branch, which other open PRs "
                             "target. Only the maintainer does that."))
        elif (force or plus) and not FORCE_OK.match(dst):
            findings.append(("deny", f"Plain force push to {dst} is blocked. Use --force-with-lease, which "
                             "refuses to overwrite commits you have not seen."))
    return findings


PRUNE = ("deny", "docker/podman prune is machine-wide: it deletes other projects' containers, volumes and images. "
         "Remove only what you started, by name or by label, e.g. `docker rm -f <name>` or "
         "`docker rm -f $(docker ps -aq --filter label=dk.issue=<n>)`.")
MASS_REMOVAL = ("deny", "Mass docker removal without a label or name filter hits other projects' resources. Filter "
                "by a label your session set, e.g. --filter label=dk.issue=<n>.")


def check_docker(cmd):
    findings = []
    for _, tokens in segments(cmd, "docker|podman"):
        if "prune" in tokens:
            findings.append(PRUNE)
    mass = re.finditer(r"\b(?:docker|podman)\s+(?:rm|rmi|stop|kill|(?:container|volume|network|image)\s+rm)\b[^;&|\n]*?"
                       r"\$\(\s*((?:docker|podman)\s+[^)]*)\)", cmd)
    piped = re.finditer(r"\b((?:docker|podman)\s+(?:ps|volume\s+ls|images|image\s+ls|network\s+ls)\b[^|;&\n]*)\|\s*"
                        r"xargs\s+(?:-\S+\s+)*(?:docker|podman)\s+(?:rm|rmi|stop|kill|volume\s+rm)", cmd)
    for m in list(mass) + list(piped):
        if not re.search(r"(?:--filter|-f)[=\s]+[\"']?(?:label|name|ancestor|id)=", m.group(1)):
            findings.append(MASS_REMOVAL)
    return findings


def is_docker(words):
    return bool(words) and os.path.basename(words[0]) in ("docker", "podman")


def removes(words):
    return words[1:2] in (["rm"], ["rmi"], ["stop"], ["kill"]) \
        or (words[1:2] in (["container"], ["volume"], ["network"], ["image"]) and words[2:3] == ["rm"])


def lists(words):
    return words[1:2] in (["ps"], ["images"]) or (words[1:2] in (["volume"], ["image"], ["network"])
                                                   and words[2:3] == ["ls"])


def filtered(words):
    """True when a docker listing filters by label, name, ancestor or id (`--filter x`, `--filter=x`, `-qf x`)."""
    it = iter(words)
    for w in it:
        if w == "--filter" or re.fullmatch(r"-[a-zA-Z]*f", w):
            value = next(it, "")
        elif w.startswith("--filter="):
            value = w[len("--filter="):]
        else:
            continue
        if re.match(r"(?:label|name|ancestor|id)=", value):
            return True
    return False


def docker_words(segs):
    findings = []
    for seg in segs:
        _, words = command(seg)
        if not is_docker(words):
            continue
        if "prune" in words:
            findings.append(PRUNE)
        if removes(words):
            findings += [MASS_REMOVAL for sub in seg.subs for inner in sub
                         if is_docker(command(inner)[1]) and not filtered(command(inner)[1])]
        if lists(words) and seg.pipe_to is not None and not filtered(words):
            wrappers, target = command(seg.pipe_to)
            if "xargs" in wrappers and is_docker(target) and removes(target):
                findings.append(MASS_REMOVAL)
    return findings


POSTGRES_IMAGE = LazyPattern(r"^(?:[\w.:-]+/)*(?:postgres|postgis/postgis|pgvector/pgvector|bitnami/postgresql)"
                            r"(?:[:@]\S*)?$")
RUN_FLAGS = {"--rm", "--detach", "--interactive", "--tty", "--init", "--privileged", "--publish-all",
             "--read-only", "--no-healthcheck", "--oom-kill-disable", "--quiet"}


def run_image(args):
    """Index of the image in a `docker run` argument list: the first argument that is no option or option value."""
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            i += 1 if "=" in a or a in RUN_FLAGS else 2
        elif a.startswith("-") and len(a) > 1:
            # -dit is all flags; -p 5432:5432 takes the next argument; -p5432:5432 carries its value
            i += 2 if len(a[1:].lstrip("ditPq")) == 1 else 1
        else:
            return i
    return None


BOOLEANS = {"1": True, "t": True, "T": True, "true": True, "True": True, "TRUE": True,
            "0": False, "f": False, "F": False, "false": False, "False": False, "FALSE": False}


def run_options(options):
    """Split `docker run` options into flags (`--rm=True` read as `--rm`, `--rm=false` dropped, as docker parses
    booleans) and label keys (`--label k=v`, `--label=k=v`, `-l k=v`, `-lk=v`)."""
    flags, labels = [], set()
    it = iter(options)
    for a in it:
        short = re.fullmatch(r"-([ditPq]*)l(.*)", a)
        if a == "--label":
            labels.add(next(it, "").partition("=")[0])
        elif short:
            flags += ["-" + short.group(1)] if short.group(1) else []
            labels.add((short.group(2) or next(it, "")).partition("=")[0])
        elif a.startswith("--label="):
            labels.add(a[len("--label="):].partition("=")[0])
        elif re.fullmatch(r"--[\w-]+=\w+", a) and a.partition("=")[2] in BOOLEANS:
            name, _, value = a.partition("=")
            flags += [name] if BOOLEANS[value] else []
        else:
            flags.append(a)
    return flags, labels


def check_postgres(cmd):
    cmd = cmd.replace("\\\n", " ")
    return next(filter(None, (postgres_findings(tokens) for _, tokens in segments(cmd, "docker|podman"))), [])


def postgres_findings(tokens):
    """Findings for one `docker` or `podman` invocation (`tokens[0]` is the program)."""
    args = tokens[1:]
    if args[:2] == ["container", "run"]:
        args = args[1:]
    if args[:1] != ["run"]:
        return []
    i = run_image(args[1:])
    if i is None or not POSTGRES_IMAGE.match(args[1 + i]):
        return []
    flags, labels = run_options(args[1:1 + i])  # what follows the image is the container's command
    detached = any(a == "--detach" or re.fullmatch(r"-[ditPq]*d[ditPq]*", a) for a in flags)
    if "dk.issue" not in labels and (detached or "--rm" not in flags):
        return [("hint", "This Postgres server carries no issue label, so nothing ties it to an issue or "
                 "cleans it up. `dk-pg up <issue>` starts a throwaway one on a free port (--rm, tmpfs, labels "
                 "dk.repo and dk.issue) and prints its URL; `dk-pg url <issue>` reprints it, "
                 "`dk-pg down <issue>` removes it.")]
    return []


def check_gh(cmd):
    return next(filter(None, (gh_findings(tokens) for _, tokens in segments(cmd, "gh"))), [])


def gh_findings(tokens):
    if tokens[1:3] in (["issue", "view"], ["pr", "view"]) and "--comments" in tokens \
            and not any(t.startswith("--json") for t in tokens):
        if tokens[1] == "issue":
            return [("deny", "Piped `gh issue view --comments` prints the comments but not the body. Use "
                     "`gh issue view <N> --json title,body,labels,comments`.")]
        return [("hint", "Piped `gh pr view --comments` prints the comments but not the body. If you "
                 "need both, use `--json title,body,labels,comments`.")]
    return []


# A side-finding issue names the fold-in test it failed (dk:issue-flow step 3), or that the session stopped folding in.
FOLD_IN_TESTS = ("same surface", "known cause", "same proof", "no decision owed", "near compaction")
# the agent marker, the visible note before it, or a one-line `> *…*` note, ahead of the body's first paragraph
LEAD_NOTE = LazyPattern(r"\s*(?:<!-- dk-agent -->|> \[!NOTE\](?:\n>[^\n]*)*|> \*[^\n]*\*)[ \t]*(?:\n|$)")
SIDE_FINDING = LazyPattern(r"\s*Found while working on #\d+", re.I)
NOT_FOLDED_IN = LazyPattern(r"^[ \t]*Not folded in:[ \t]*(?:" + "|".join(FOLD_IN_TESTS) + r")[ \t]*:[ \t]*\S",
                            re.I | re.M)
UNNAMED_TEST = ("deny", "This issue opens with `Found while working on #N` but does not say why the finding was not "
                "folded in. Add a line `Not folded in: <test>: <why>`, where <test> is the fold-in test it failed, "
                "named as in dk:issue-flow step 3 (`same surface`, `known cause`, `same proof` or `no decision owed`), "
                "or `near compaction` when the session stopped folding in, and <why> is free text.")


def issue_bodies(words):
    """The bodies a `gh issue create` carries in its --body or -b, or None for another command."""
    args = gh_args(words) or []
    if args[:2] != ["issue", "create"]:
        return None
    bodies, it = [], iter(args[2:])
    for w in it:
        if w in ("--body", "-b"):
            bodies.append(next(it, ""))
        elif w.startswith(("--body=", "-b")) and not w.startswith("--body-"):
            bodies.append(w.partition("=")[2] if w.startswith("--") else w[2:])
    return bodies


def side_finding_words(segs):
    """A `gh issue create` whose body, a here-doc of the call or its --body, opens with `Found while working on #N`
    and names no fold-in test. A body in a file the call does not write is not read, nor are the call's here-docs
    when each issue carries its body as plain text in --body (no `$`)."""
    carried = [found for seg in segs if (found := issue_bodies(command(seg)[1])) is not None]
    if not carried:
        return []
    bodies = [b for found in carried for b in found]
    if not all(found and not any("$" in b for b in found) for found in carried):
        bodies += [b for seg in segs for b in seg.heredoc_bodies]
    for body in bodies:
        note = LEAD_NOTE.match(body)
        if SIDE_FINDING.match(body, note.end() if note else 0) and not NOT_FOLDED_IN.search(body):
            return [UNNAMED_TEST]
    return []


ATTRIBUTION = "Generated with [Claude Code]"
ATTRIBUTION_FINDING = ("deny", "This PR body carries the `Generated with [Claude Code]` line. dk:pr ends a PR body on "
                    "its `Closes #N` or `Refs #N` line with no attribution line after it, whatever the harness asks: "
                    "drop the line from the body and run the call again (for --body-file, edit the file in a call of its "
                       "own: the guard reads it before this call runs).")
BODY_FILE_MAX = 1 << 20
# a backtick fence's info text holds no backtick, and its closing fence repeats its opener's character only
FENCED_BLOCK = LazyPattern(r"^[ \t]{0,3}(?:(`{3,})[^`\n]*|(~{3,})[^\n]*)\n.*?(?:^[ \t]{0,3}(?(1)\1`*|\2~*)[ \t]*$|\Z)",
                           re.M | re.S)
# a span ends at a blank line, and a backslash-escaped backtick opens none
CODE_SPAN = LazyPattern(r"(?<![`\\])(?:\\\\)*(`+)(?!`)(?:(?!\n[ \t]*\n).)*?(?<!`)\1(?!`)", re.S)


def carries_attribution(body):
    """Whether a PR body holds the attribution line outside its fenced blocks and code spans."""
    return ATTRIBUTION in CODE_SPAN.sub("", FENCED_BLOCK.sub("", body))


# the options of `gh pr create` and `gh pr edit` other than the body's that take the next word as their value
PR_VALUE_OPTIONS = {"-a", "--assignee", "-B", "--base", "-H", "--head", "-l", "--label", "-m", "--milestone", "-p",
                    "--project", "-r", "--reviewer", "-t", "--title", "-T", "--template", "-R", "--repo", "--recover",
                    "--attach",
                    *(f"--{verb}-{what}" for verb in ("add", "remove")
                      for what in ("assignee", "label", "project", "reviewer"))}


def body_options(args):
    """(the --body or -b values, the --body-file or -F values) in a gh command's words after its subcommand, each
    file as (path, whether it is attached to its option, where the shell expands no `~`)."""
    bodies, files, it = [], [], iter(args)
    for w in it:
        if w in PR_VALUE_OPTIONS:
            next(it, "")
        elif w in ("--body", "-b"):
            bodies.append(next(it, ""))
        elif w in ("--body-file", "-F"):
            files.append((next(it, ""), False))
        elif w.startswith("--body-file="):
            files.append((w.partition("=")[2], True))
        elif w.startswith("--body="):
            bodies.append(w.partition("=")[2])
        elif w.startswith("-F"):
            files.append((w[2:], True))
        elif w.startswith("-b") and not w.startswith("--"):
            bodies.append(w[2:])
    return bodies, files


PR_REF_OPTION = LazyPattern(r"--(base|head|repo)(?:=(.*))?|-([BHR])(?:=?(.+))?", re.S)
PR_REF_LETTERS = {"B": "base", "H": "head", "R": "repo"}


def pr_refs(words, fill):
    """{"base", "head" or "repo": its value} for those a `gh pr create` gives, each passed through `fill`."""
    found, it = {}, iter(words)
    for w in it:
        option = PR_REF_OPTION.fullmatch(w)
        if option:
            attached = option.group(2) if option.group(1) else option.group(4)
            found[option.group(1) or PR_REF_LETTERS[option.group(3)]] = fill(next(it, "") if attached is None else attached)
        elif w in PR_VALUE_OPTIONS or w in ("--body", "-b", "--body-file", "-F"):
            next(it, "")
    return found


def pr_body_options(words):
    """body_options of a `gh pr create` (or its alias `new`) or `gh pr edit`, or None for another command."""
    args = gh_args(words) or []
    return body_options(args[2:]) if args[:2] in (["pr", "create"], ["pr", "new"], ["pr", "edit"]) else None


def read_body_file(path):
    """The text of a body file, or "" when it is missing, unreadable, no regular file or over BODY_FILE_MAX: the
    rule is hygiene, so it does not block on what it cannot read."""
    try:
        if not os.path.isabs(path) or not os.path.isfile(path) or os.path.getsize(path) > BODY_FILE_MAX:
            return ""
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(BODY_FILE_MAX)
    except OSError:
        return ""


def sub_heredocs(seg):
    """The here-doc bodies inside the segment's substitutions, at any depth: each substitution's segments hold
    those of the substitutions nested in it."""
    return [b for sub in seg.subs for inner in sub for b in inner.heredoc_bodies]


def sub_words(seg):
    """The words of each `printf` or `echo` inside the segment's substitutions, at any depth, one text per command:
    what it prints. Another command's output is not known, and its words are not its output: a `grep -v` names the
    line it drops."""
    return [" ".join(inner.words) for sub in seg.subs for inner in sub
            if inner.words and os.path.basename(inner.words[0]) in ("printf", "echo")]


TIER_FILL = LazyPattern(r"^\*\*Tier:\*\* \$(?:\(\)|\w+|\{\w+\})[ \t]*$", re.M)  # one line, as `tier` prints it
FILL = LazyPattern(r"\$[({A-Za-z_]")


def lines_known(text, known):
    """Whether the guard knows how each line of `text` starts: it holds no expansion, which may fill in several
    lines, but a variable in `known` and the Tier line's."""
    text = VARIABLE.sub(lambda m: "" if (m.group(1) or m.group(2)) in known else m.group(), text)
    return not FILL.search(TIER_FILL.sub("", text))


def prints_heredoc(seg, known):
    """Whether a segment is a `cat` that prints its one here-doc, whose lines the guard knows."""
    return seg.words == ["cat"] and len(seg.heredoc_bodies) == 1 and lines_known(seg.heredoc_fills, known)


def known_text(word, seg, known):
    """Whether the guard knows the lines `word` has in the segment, a `$()` as one here-doc's `cat` (each substitution
    of the segment is one, since a word does not say which are its)."""
    return lines_known(word, known) \
        or word == "$()" and all(len(sub) == 1 and prints_heredoc(sub[0], known) for sub in seg.subs)


TRUNCATES = (">", ">|", ">!", "&>")


def note_writes(written, walk, seg, known=()):
    """Add the segment's redirections into a file to `written`, {file: [(operator, segment, prints_heredoc of it)]},
    each file's list starting at its last `>`."""
    for op, target in seg.redirects:
        if op in TRUNCATES or op in (">>", "&>>"):
            file = walk.guess(target, seg)
            row = op, seg, prints_heredoc(seg, known)
            written[file] = [row] if op in TRUNCATES else [*written.get(file, []), row]


def pr_body_words(segs, cwd):
    """A `gh pr create` or `gh pr edit` whose body holds the attribution line, or a create whose body lacks the
    `Old rows:` line its change owes. The body's texts are --body or -b, each variable in it read as the last value
    the call gave it, in effect or not; a here-doc that feeds it (its stdin for `--body-file -`, a substitution in
    --body or in a variable --body names, one an earlier command writes to the body file since its last `>` there);
    and the body file on disk, unless the call rewrites that file with `>`. The `Old rows:` rule needs the whole
    body: it takes a text the guard cannot follow, or an earlier command that names the line, for a body that may
    have it. An earlier command says nothing about a body the call gives with no file and no variable."""
    walk, assigned, written, switches = Walk(cwd), {}, collections.defaultdict(list), []
    known = set()  # the variables whose lines the guard knows
    for k, seg in enumerate(segs):
        words = walk.follow(seg)
        for name, op, value in assignments(seg.words):
            known.discard(name)
            if op == "=":
                assigned[name] = sub_heredocs(seg)
                known.update([name] if known_text(value, seg, known) else [])
        note_writes(written, walk, seg, known)
        if words and os.path.basename(words[0]) in ("git", "gh"):
            path = walk.path(seg)
            switches += filter(None, [switch_of(seg, words, path)])
        found = pr_body_options(words)
        if found is None:
            continue
        bodies, files = found
        texts = [walk.resolve(b, seg)[0] for b in bodies]
        whole = bool(bodies or files) and all(known_text(b, seg, known) for b in bodies)
        if any("$" in b for b in bodies):
            texts += sub_heredocs(seg) + sub_words(seg)
            texts += [h for b in bodies for m in VARIABLE.finditer(b) for h in assigned.get(m.group(1) or m.group(2), [])]
        for name, attached in files:
            if name == "-":
                texts += seg.heredoc_bodies
                whole = whole and bool(seg.heredoc_bodies) and lines_known(seg.heredoc_fills, known) \
                    and not seg.piped_in
                continue
            file = walk.guess("./" + name if attached and name.startswith("~") else name, seg)
            writes = written.get(file, [])
            texts += [b for _, writer, _ in writes for b in writer.heredoc_bodies]
            whole = whole and all(follows for _, _, follows in writes)
            if not any(op in TRUNCATES for op, _, _ in writes):
                texts.append(read_body_file(file))
                whole = whole and bool(texts[-1])
        if any(map(carries_attribution, texts)):
            return [ATTRIBUTION_FINDING]
        elsewhere = any(name != "-" for name, _ in files) or any("$" in text for text in texts)
        if gh_args(words)[1] != "edit" and whole and not (elsewhere and any(
                OLD_ROWS.search(text) for before in segs[:k] for text in (*before.words, *before.heredoc_bodies))):
            refs = pr_refs(words, lambda value: walk.resolve(value, seg)[0])
            if finding := old_rows_finding("\n".join(texts), path, refs, SwitchesBefore(seg.step, switches)):
                return [finding]
    return []


WORKFLOW = "docs/agents/workflow.md"
OLD_ROWS = LazyPattern(r"(?<!; )Old rows[*_ \t]*:", re.I)  # not the Tier line's `; old rows: <path>`
OLD_ROWS_LINE = LazyPattern(r"^[ \t>*_#+-]*" + OLD_ROWS.pattern, re.I | re.M)


def old_rows_finding(body, path, refs, switches):
    """The deny for a PR opened in the directory `path` with `refs` (pr_refs) whose change touches a stored-row path
    while `body` has no `Old rows:` line, or None. It asks git nothing before the body is found to lack the line, and
    gives None for a checkout, branch or base it cannot resolve and for any error of its own."""
    try:
        if path is None or OLD_ROWS_LINE.search(FENCED_BLOCK.sub("", body)):
            return None
        root = pr_checkout(path, refs, switches)
        touched = root and touched_stored_row(root, refs.get("base"))
    except Exception:
        return None
    return ("deny", f"This change touches the stored-row path {touched} ({WORKFLOW}), and the PR body has no "
            "`**Old rows:**` line. dk:verify's step 1 owes such a change its proof on rows older than it (the Read rule "
            "over stored rows and Migration rows of its table): put that evidence on an `**Old rows:**` line in the "
            "body's Evidence, as dk:pr says, or say there that the repo has no history data and what that leaves "
            "unproven. For --body-file, edit the file in a call of its own: the guard reads it before this call "
            "runs.") if touched else None


def pr_checkout(path, refs, switches):
    """The root of the checkout that holds the change of a PR opened in `path`: the one there when it is on the PR's
    head branch, else the repo's worktree that is. None when there is none, when the PR is another repo's, when a
    switch earlier in the call may leave another tree, and for a batch PR, whose tickets' PRs carried the line."""
    head = refs.get("head", "").rpartition(":")[2]
    root = git_read(path, "rev-parse", "--show-toplevel")
    if not root or switches.move(path) or "repo" in refs and not is_origin(root, refs["repo"]):
        return None
    here = switches(path)
    if ({head} if head else here) <= SHARED and refs.get("base", "main") in PROTECTED:
        return None
    if not head or here == {head}:
        return root
    worktrees = (git_read(root, "worktree", "list", "--porcelain") or "").split("\n\n")
    return next((w.partition("\n")[0].partition(" ")[2] for w in worktrees
                 if f"branch refs/heads/{head}" in w.split("\n")), None)


def is_origin(root, repo):
    """Whether the checkout's origin is `repo`, given as gh takes it: `owner/name`, with or without a host, or a URL."""
    def name(url):
        return re.split(r"[:/]", re.sub(r"(?:\.git)?/?$", "", url.lower()))[-2:]
    return name(repo) == name(git_read(root, "config", "remote.origin.url") or "")


def stored_row_globs(root):
    """The globs of the ## Stored-row paths section of the checkout's workflow.md: section_globs of dk:code-review's
    `tier`, which this plugin cannot rely on being installed. tests/test_tier.py holds the two together."""
    try:
        with open(os.path.join(root, WORKFLOW), encoding="utf-8", errors="replace") as f:
            section = re.search(r"^## Stored-row paths[ \t]*\n(.*?)(?=^## |\Z)", f.read(), re.M | re.S)
    except OSError:
        return []
    return [glob for line in section.group(1).splitlines() if re.match(r"\s*[-*] ", line)
            for glob in re.findall(r"`([^`]+)`", line)] if section else []


def tier_base(root):
    """The base a change is measured from when the call names none: default_base of dk:code-review's `tier`, held to
    it by tests/test_tier.py; None when origin does not answer."""
    heads = git_read(root, "ls-remote", "--heads", "origin", "pre-main")
    return None if heads is None else "pre-main" if heads else "main"


def touched_stored_row(root, base):
    """The first stored-row path the checkout at `root` changes since its merge base with origin's `base`, committed
    or not, or None."""
    import fnmatch
    globs = stored_row_globs(root)
    base = globs and (base or tier_base(root))
    merge_base = base and git_read(root, "merge-base", f"origin/{base}", "HEAD")
    if not merge_base:
        return None
    changed = [git_read(root, "diff", "--name-only", "--no-renames", "-z", merge_base, "--"),
               git_read(root, "ls-files", "--others", "--exclude-standard", "-z")]
    if None in changed:
        return None
    return next((file for file in sorted(filter(None, "\0".join(changed).split("\0"))) for glob in globs
                 if fnmatch.fnmatchcase(file.lower(), glob.lower())), None)


COMMENT_REVIEW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "comment-review.py")
COMMENT_CHECK_SECONDS = 15  # the share of the hook's 30 s for all of a call's PR-open checks; past it the PR opens
UNCOVERED = LazyPattern(r"^(.+?):(\d+): (.*)$")
SHOWN_LINES = 10
COMMENT_DENIAL = "no comment reviewer has read"
REMOTE_URL = LazyPattern(r"^(?:[a-z+]+://)?(?:[^@/]+@)?([^/:]+)[:/]+([^/]+)/[^/]+?(?:\.git)?/*$", re.I)


def comment_review_finding(path, refs, switches, commits=(), deadline=None):
    """The deny for a PR opened in the directory `path` with `refs` (pr_refs) whose commits add a comment line no
    comment reviewer read, by `dk-comment-review check` from the merge base with the base to the head, or None. None
    as well for a PR whose head is pre-main or that is a batch PR, a repo the gh user does not own or that the guard
    cannot classify, a checkout, head or base it cannot resolve, and any error of its own, a slow check included: a
    bug here never keeps a PR from opening.

    `commits` holds the directories of the `git commit`s earlier in the call. When one may be in the PR's checkout,
    its lines reach the head only after this check, so the check reads what it may take: the working tree since the
    merge base (`check --worktree`), untracked files included. Either way the prompt shows all the reviewer's record
    marks, as dk:code-review's reviewer prompt does: the branch's diff, the uncommitted one, and each untracked file
    by name, since `git diff` shows none. `deadline` (time.monotonic()) is the one all of the call's checks share: a
    check passes once it is spent. Without one, the check gets COMMENT_CHECK_SECONDS of its own."""
    try:
        import time
        deadline = deadline or time.monotonic() + COMMENT_CHECK_SECONDS
        if time.monotonic() >= deadline:
            return None
        root = pr_checkout(path, refs, switches)
        head = root and (refs.get("head", "").rpartition(":")[2] or current_branch(root))
        if not head or head in SHARED or not owned(root):
            return None
        base = refs.get("base") or local_base(root)
        fixed = next((git_read(root, "merge-base", ref, "HEAD") for ref in (f"origin/{base}", base)
                      if git_read(root, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}")), None)
        worktree = any(same_checkout(commit, root) is not False for commit in commits)
        left = deadline - time.monotonic()
        if not fixed or left <= 0:
            return None
        import subprocess
        out = subprocess.run([sys.executable, "-I", COMMENT_REVIEW, "check", fixed, "--worktree" if worktree else "HEAD"],
                             cwd=root, capture_output=True, text=True, timeout=left)
        rows = [m for m in map(UNCOVERED.match, out.stdout.splitlines()) if m]
        if out.returncode != 1 or not rows:  # 2, or a crash's 1 with no row, is the check failing: it passes
            return None
        uncommitted = git_read(root, "diff", "HEAD", "--name-only", "--ignore-submodules=all")
        untracked = sorted(filter(None, (git_read(root, "ls-files", "--others", "--exclude-standard", "-z") or "")
                                  .split("\0")))
    except Exception:
        return None
    shown = "; ".join(f"{m.group(1)}:{m.group(2)} `{m.group(3)[:80]}`" for m in rows[:SHOWN_LINES])
    more = f"; and {len(rows) - SHOWN_LINES} more" if len(rows) > SHOWN_LINES else ""
    return ("deny", f"This PR adds {len(rows)} comment line{'s' * (len(rows) > 1)} {COMMENT_DENIAL}: "
            f"{shown}{more}. Start a `dk:comment-reviewer` subagent now, with this prompt as written:\n\n"
            f"Axis: Comments, ids CM.\nFixed point: {fixed}. Diff: `cd {shlex.quote(root)} && git diff {fixed}...HEAD`."
            + (f"\nUncommitted: `cd {shlex.quote(root)} && git diff HEAD`." if uncommitted else "")
            + (f"\nUntracked files: {', '.join(map(shlex.quote, untracked))}." if untracked else "")
            + "\n\nIt records the lines it reads as its last step, so this call passes once it is "
            "done. Answer each finding it reports as dk:code-review's step 5 does: fix it in a commit on this branch, "
            "or keep the comment with your reason. Deleting a comment needs no second review; a fix that adds or "
            "rewords a comment line gets its own reviewer call. Then run this call again, in this same turn: the "
            "review, the fixes and the retry are yours to settle, with no question to the maintainer.")


COMMIT_VALUE_OPTIONS = {"--reuse-message", "--reedit-message", "--fixup", "--squash", "--author", "--date", "--template",
                        "--cleanup", "--trailer", "--pathspec-from-file"}
Commit = collections.namedtuple("Commit", "path message on_disk file")


def commit_message_options(args):
    """(the -m or --message values, the -F or --file values as (path, whether it is attached to its option, where the
    shell expands no `~`)) in the words of a `git commit` after `commit`, short options read out of a cluster such as
    `-qam`."""
    messages, files, it = [], [], iter(args)
    for w in it:
        name, attached, value = w.partition("=")
        if w == "--":
            break
        if w.startswith("--"):
            if name in ("--message", "--file"):
                value = value if attached else next(it, "")
                messages.append(value) if name == "--message" else files.append((value, bool(attached)))
            elif w in COMMIT_VALUE_OPTIONS:
                next(it, "")
        elif option := re.match(r"-[^mFCctSu]*([mFCct])(.*)", w, re.S):
            letter, value = option.groups()
            attached = bool(value)
            value = value or next(it, "")
            if letter == "m":
                messages.append(value)
            elif letter == "F":
                files.append((value, attached))
    return messages, files


def printed_heredoc(seg):
    """The text of the one here-doc a `cat` prints as it is; None for any other command."""
    return seg.heredoc_bodies[0] if seg.words == ["cat"] and len(seg.heredoc_bodies) == 1 and not seg.piped_out else None


REBASE_EXEC = LazyPattern(r"(?:^|\\n|\n)exec[ \t]+((?:(?!\\n)[^\n])+)")  # a todo's line, in printf's text or a here-doc


def commit_messages(segs, cwd):
    """A Commit for each `git commit` in the call: the directory it runs in (None when unknown), its message, whether
    that came from a file on disk, and the path of its -F <file>, or None. A commit in an `exec` line of a rebase todo
    the call writes counts too. The message is what the call gives in -m, in -F <file> (as an earlier here-doc of the
    call writes it, else as it is on disk) or in the here-doc of `-F -`. In -m, a variable the call set is filled in,
    and so is a `$(cat <<EOF)`; another expansion stays as `$NAME` or `$()`, and a here-doc's text is as written,
    unexpanded and with the tabs `<<-` drops. It is None when the guard cannot read it: a reused message (`--amend
    --no-edit`, -C), one typed in the editor, a pipe, or a file that is missing or written by another command."""
    walk, written, execs = Walk(cwd), {}, []
    for seg in segs:
        words = walk.follow(seg)
        note_writes(written, walk, seg)
        if seg.redirects:
            execs += [line for text in (*seg.words, *seg.heredoc_bodies) if "exec" in text
                      for line in REBASE_EXEC.findall(walk.resolve(text, seg)[0])]
        if not words or os.path.basename(words[0]) != "git":
            continue
        args, path = git_subcommand(walk.fill_git_dirs(words, seg), walk.path(seg))
        if args[:1] == ["commit"]:
            yield Commit(path, *commit_message(args[1:], seg, path, walk, written))
        elif args[:1] == ["rebase"] and not {"--abort", "--quit"} & set(args):
            for inner in itertools.chain.from_iterable(split(line) or [] for line in execs):
                words = command(inner)[1]
                if git_commit_dir(words or [""], path) is not False:
                    yield Commit(path, *commit_message(git_subcommand(words, path)[0][1:], inner, path, walk, written))


def commit_message(args, seg, path, walk, written):
    """(message, on_disk, file) of a Commit, from the words after `commit` in the segment `seg`, run in `path`."""
    messages, files = commit_message_options(args)
    printed = iter([text for sub in seg.subs if sub and (text := printed_heredoc(sub[0])) is not None])
    texts = [re.sub(r"\$\(\)", lambda m: next(printed, m.group()), walk.resolve(m, seg)[0]) for m in messages]
    on_disk, file = False, None
    for name, attached in files[-1:]:
        if name == "-":
            texts.append(seg.heredoc_bodies[-1] if seg.heredoc_bodies else None)
            continue
        name = walk.resolve("./" + name if attached and name.startswith("~") else name, seg)[0]
        file = os.path.normpath(cd_into(path, name) or name)
        writes = written.get(file, [])
        on_disk = not writes
        if on_disk:
            texts.append(read_body_file(file) or None)
        else:
            parts = [printed_heredoc(writer) for _, writer, _ in writes]
            texts.append(None if None in parts or writes[0][0] not in TRUNCATES else "\n".join(parts))
    return None if not texts or None in texts else "\n\n".join(texts), on_disk, file


# A Claude co-author by name alone (`Claude`, `Claude Opus 5`, `claude[bot]`), so that a person called Claude with a
# surname passes, or by an Anthropic address
AI_TRAILER = LazyPattern(r"^[ \t]*(?:Assisted-by[ \t]*:|Co-Authored-By[ \t]*:(?:[ \t]*Claude(?:\[bot\])?(?:[ \t]+(?:AI|Code|"
                         r"Opus|Sonnet|Haiku|Fable|v?\d)\b[^<\n]*)?[ \t]*(?:[<(]|$)|[^\n]*@(?:[\w-]+\.)*anthropic\.com\b))"
                         r"[^\n]*", re.I | re.M)


def ai_trailer_words(segs, cwd):
    """A `git commit` whose message carries an AI trailer, in a repo of another owner. A command the splitter cannot
    read passes: its raw text does not tell which here-doc feeds the commit."""
    for path, message, on_disk, _ in commit_messages(segs, cwd):
        lines = [m.group().strip() for m in AI_TRAILER.finditer(message or "")]
        if lines and (owner := other_owner(path)):
            shown = " and ".join(f"`{line[:120]}`" for line in dict.fromkeys(lines))
            return [("deny", f"This commit message carries {shown}, and this checkout's repo belongs to {owner}, not to "
                     "the gh user. The harness's request for a trailer does not apply on this repo: commit again without "
                     "the line, and leave it out of later commits here."
                     + (" Edit the message file in a call of its own: the guard reads it before this call runs."
                        if on_disk else ""))]
    return []


def remote_owners(root):
    """{remote: (host, owner)} for origin, the upstream remote and the remote gh resolved as the base repo (`gh repo
    set-default`), lowercase, (None, None) for a URL that names no owner."""
    remotes = collections.defaultdict(dict)
    for line in (git_read(root, "config", "--get-regexp", r"^remote\..*\.(url|gh-resolved)$") or "").splitlines():
        key, _, value = line.partition(" ")
        name, _, field = key[len("remote."):].rpartition(".")
        remotes[name].setdefault(field, value)
    owners = {}
    for name, fields in remotes.items():
        if name in ("origin", "upstream") or fields.get("gh-resolved"):
            m = REMOTE_URL.match(fields.get("url", ""))
            owners[name] = (m.group(1).lower(), m.group(2).lower()) if m else (None, None)
    return owners


def other_owner(root):
    """The owner of the first of remote_owners that is not the user gh is logged in as on its host; None when all are
    that user's or the guard cannot tell, as for a host gh has no login on."""
    return next((owner for host, owner in remote_owners(root).values()
                 if host and (login := gh_login(host)) and login.lower() != owner), None)


def owned(root):
    """Whether the gh user, as gh's hosts.yml names it for origin's host, owns origin, the upstream remote and the
    remote gh resolved as the base repo (`gh repo set-default`): dk:issue-flow's **Ownership.** from local files,
    since the hook asks no network. False when the guard cannot tell. A fork whose parent no remote names reads as
    its owner's."""
    owners = remote_owners(root)
    host = owners.get("origin", (None, None))[0]
    login = host and gh_login(host)
    return bool(login) and all(owner == (host, login.lower()) for owner in owners.values())


def gh_login(host):
    """The user gh is logged in as on `host`, from its hosts.yml; None when it names none."""
    folder = os.environ.get("GH_CONFIG_DIR") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"), "gh")
    try:
        with open(os.path.join(folder, "hosts.yml"), encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    current = None
    for line in lines:
        top = re.match(r"""^["']?([^\s#"':][^"':]*)["']?:\s*$""", line)
        if top:
            current = top.group(1).lower()
            continue
        user = re.match(r"""^\s+user:\s*["']?([^\s"'#]+)""", line)
        if user and current == host:
            return user.group(1)
    return None


def local_base(root):
    """The base a PR is measured from when the call names none: tier's default_base from local refs alone, as
    require-worktree reads it, since origin may not answer in the hook's time."""
    out = git_read(root, "for-each-ref", "--format=%(refname) %(symref)", "refs/remotes/origin/pre-main",
                   "refs/remotes/origin/HEAD") or ""
    refs = dict(line.partition(" ")[::2] for line in out.splitlines())
    if "refs/remotes/origin/pre-main" in refs:
        return "pre-main"
    default = refs.get("refs/remotes/origin/HEAD", "")
    return default[len("refs/remotes/origin/"):] if default.startswith("refs/remotes/origin/") else "main"


def pr_open_refs(words, fill):
    """pr_refs of a call that opens a PR: `gh pr create` or `new`, or a `gh api` write to a repo's `pulls`, its head
    and base from the call's fields; None for every other command."""
    args = gh_args(words) or []
    if args[:2] in (["pr", "create"], ["pr", "new"]):
        return pr_refs(words, fill)
    if args[:1] != ["api"] or api_reads(args[1:]):
        return None
    fields, endpoint, it = {}, None, iter(args[1:])
    for w in it:
        if w in ("-X", "--method"):
            next(it, None)
        elif w in API_SHORT_FIELDS or w in API_FIELDS:
            fields.setdefault(*next(it, "").partition("=")[::2])
        elif w[:2] in API_SHORT_FIELDS:
            fields.setdefault(*w[2:].partition("=")[::2])
        elif w.split("=", 1)[0] in API_FIELDS:
            fields.setdefault(*w.split("=", 1)[1].partition("=")[::2])
        elif w in API_VALUE_OPTIONS:
            next(it, None)
        elif endpoint is None and not w.startswith("-"):
            endpoint = w
    pulls = re.fullmatch(r"/?repos/([^/]+/[^/]+)/pulls/?", fill(endpoint or ""))
    if not pulls:  # a write to `pulls` itself is a create: an update or a comment goes to a PR's own path
        return None
    refs = {name: fill(fields[name]) for name in ("head", "base") if fields.get(name)}
    if "{" not in pulls.group(1):  # gh fills {owner}/{repo} from the checkout's own repo
        refs["repo"] = pulls.group(1)
    return refs


def git_commit_dir(words, path):
    """The directory a `git commit` runs in, given its words and the directory the segment runs in; False for
    another command."""
    if os.path.basename(words[0]) != "git":
        return False
    args, path = git_subcommand(words, path)
    return path if args[:1] == ["commit"] else False


def comment_review_words(segs, cwd, deadline=None):
    """comment_review_finding for each call in the command that opens a PR, in the directory it runs in, after the
    call's switches and commits before it, all within `deadline`."""
    walk, switches, commits = Walk(cwd), [], []
    for seg in segs:
        words = walk.follow(seg)
        if not words or os.path.basename(words[0]) not in ("git", "gh"):
            continue
        path = walk.path(seg)
        switches += filter(None, [switch_of(seg, words, path)])
        if (commit := git_commit_dir(words, path)) is not False:
            commits.append(commit)
        refs = pr_open_refs(words, lambda value: walk.resolve(value, seg)[0])
        if refs is not None and (finding := comment_review_finding(
                path, refs, SwitchesBefore(seg.step, switches), commits, deadline)):
            return [finding]
    return []


def check_comment_review(cmd, cwd, deadline=None):
    """comment_review_words for a command the splitter cannot read, each switch and commit in the raw text before a
    call counting as one that may run."""
    switches, commits = [], []
    for _, words, path in sorted([*raw_invocations(cmd, cwd, "git"), *raw_invocations(cmd, cwd, "gh")],
                                 key=lambda row: row[0]):
        switches += filter(None, [switch_of(None, words, path)])
        if (commit := git_commit_dir(words, path)) is not False:
            commits.append(commit)
        refs = pr_open_refs(words, lambda value: value)
        if refs is not None and (finding := comment_review_finding(
                path, refs, SwitchesBefore(None, switches), commits, deadline)):
            return [finding]
    return []


def check_pr_attribution(cmd, cwd):
    """The attribution-line rule of pr_body_words for a command the splitter cannot read: the raw text from the call
    on when it carries --body, since a quoted body may span lines the raw words stop at, and its body files. Which
    here-doc feeds what is not known here, so every here-doc body of the call counts when the body may come from one:
    stdin, a `$` in --body, or a body file the raw text redirects into, which is then not read from disk."""
    raw = strip_heredocs(cmd)
    heredocs = "\n".join(line for line, expands in heredoc_lines(cmd) if expands is not None)
    for offset, words, path in raw_invocations(raw, cwd, "gh"):
        found = pr_body_options(words)
        if found is None:
            continue
        bodies, files = found
        texts = [raw[offset:]] if bodies else []
        fed = any("$" in b for b in bodies)
        for name, attached in files:
            if name == "-" or re.search(r">[|!]?\s*['\"]?" + re.escape(name) + r"(?![\w./-])", raw):
                fed = True
            elif not RUN_TIME.search(name):
                target = name if attached else os.path.expanduser(name)
                texts.append(read_body_file(target if os.path.isabs(target) else os.path.join(path, target)
                                            if path else ""))
        if fed:
            texts.append(heredocs)
        if any(map(carries_attribution, texts)):
            return [ATTRIBUTION_FINDING]
    return []


def postgres_words(segs):
    return next(filter(None, (postgres_findings(w) for _, w in map(command, segs) if is_docker(w))), [])


def gh_words(segs):
    return next(filter(None, (gh_findings(w) for _, w in map(command, segs)
                              if w and os.path.basename(w[0]) == "gh")), [])


WAITS_HERE = "This waits on CI or a merge in the foreground, and the session answers nothing until it returns. Start " \
    "the same command with run_in_background (or as a Monitor until-loop) and keep answering the user; "
FOREGROUND_WAIT = ("deny", WAITS_HERE + "a single `gh pr checks <N>` without --watch reads the state once.")
FOREGROUND_PR_WAIT = ("deny", WAITS_HERE + "`pr-wait <PR> --once` reads the state once and exits.")
LOOP_KEYWORDS = ("for", "foreach", "select", "while", "until", "repeat")
GH_REPO_FLAG = r"(?:\s+(?:-R\s*\S+|--repo[=\s]\S+))*"
# the gh calls that read PR or run state, the ones a wait repeats; writes such as `gh pr comment` wait on nothing
READS = {"pr": ("checks", "view", "status", "list"), "run": ("view", "list", "watch")}
# `gh api` reads with no method and no fields or body (fields alone make it a POST), with GET named last (the fields
# become query parameters), or as a GraphQL query
API_FIELDS = ("--field", "--raw-field", "--input")
API_SHORT_FIELDS = ("-f", "-F")
API_VALUE_OPTIONS = ("-H", "--header", "-q", "--jq", "-t", "--template", "--cache", "-p", "--preview", "--hostname")
# a GraphQL document that opens with a query (`{ … }` or `query …`) reads; a mutation, a subscription, or a document
# the guard cannot see (`-F query=@q.graphql`, a substitution) may write
GRAPHQL_QUERY = LazyPattern(r"\s*(?:#[^\n]*\n\s*)*(?:\{|query\b)")
# gh keeps the last method flag, so a method writes only when no later one replaces it
API_WRITE = r"\s(?:(?:-X\s*=?|--method[=\s]\s*)(?=[^\s=])(?!['\"]?(?i:get)\b)(?!" + END + r"\s(?:-X|--method\b))|" \
    + "|".join(API_SHORT_FIELDS) + r"|(?:" + "|".join(API_FIELDS) + r")\b)"
API_GET = r"\s(?:-X\s*=?|--method[=\s]\s*)['\"]?(?i:get)\b(?!" + END + r"\s(?:-X|--method\b))"
API_QUERY = r"(?=" + END + r"\sgraphql\b)(?=" + END + r"\s(?:-[fF]\s*|--(?:raw-)?field[=\s]\s*)['\"]?query=['\"]?" \
    + GRAPHQL_QUERY.pattern + ")"
GH_POLL = r"\bgh" + GH_REPO_FLAG + r"\s+(?:(?:" + "|".join(
    rf"{group}\s+(?:{'|'.join(subs)})" for group, subs in READS.items()) + r")\b|api\b(?:" + API_QUERY \
    + r"|(?!" + END + r"\sgraphql\b)(?:(?!" + END + API_WRITE + r")|(?=" + END + API_GET + r"))))"
EXITS_AT_ONCE = {"-h", "--help", "--once"}
NOT_AT_ONCE = r"(?!" + END + r"(?<![<>\s])\s+(?:" + "|".join(sorted(EXITS_AT_ONCE)) + r")\b)"  # `> --help` is a file
RAW_WAITS = [LazyPattern(p, re.S) for p in (
    START + PREFIX + r"(gh)" + GH_REPO_FLAG + r"\s+(?:pr\s+checks\b" + END + r"\s--watch\b(?!=false)|run\s+watch\b)",
    START + PREFIX + r"(?:python[\d.]*\s+(?:-[WX]\s+\S+\s+|-\S+\s+)*)?(?:[^\s;&|()<>'\"]*/)?(pr-wait)(?=$|[\s;&|)`<>])" + NOT_AT_ONCE,
    START + PREFIX + r"(watch)\s" + END + GH_POLL,
    START + r"(" + "|".join(LOOP_KEYWORDS) + r")\b(?=.*?" + GH_POLL + r")(?=.*?\bsleep\b)",
    START + r"(while|until)\b[^;\n]*?" + GH_POLL,
)]


def gh_args(words):
    """gh's words from the subcommand on, past its repo flag; None for a command other than gh."""
    if not words or os.path.basename(words[0]) != "gh":
        return None
    rest = words[1:]
    while rest and (rest[0] in ("-R", "--repo") or rest[0].startswith(("-R", "--repo="))):
        rest = rest[2:] if rest[0] in ("-R", "--repo") else rest[1:]
    return rest


def polls(words):
    args = gh_args(words)
    if args and args[0] == "api":
        return api_reads(args[1:])
    return args is not None and len(args) > 1 and args[1] in READS.get(args[0], ())


def api_reads(args):
    method, fields, endpoint, it = None, [], None, iter(args)
    for w in it:
        if w in ("-X", "--method"):
            method = next(it, "")
        elif w.startswith("-X"):
            method = w[2:].lstrip("=")
        elif w.startswith("--method="):
            method = w.split("=", 1)[1]
        elif w in API_SHORT_FIELDS or w in API_FIELDS:
            fields.append(next(it, ""))
        elif w[:2] in API_SHORT_FIELDS:
            fields.append(w[2:])
        elif w.split("=", 1)[0] in API_FIELDS:
            fields.append(w.split("=", 1)[1])
        elif w in API_VALUE_OPTIONS:
            next(it, None)
        elif endpoint is None and not w.startswith("-"):
            endpoint = w
    if endpoint == "graphql":
        return any(f.startswith("query=") and GRAPHQL_QUERY.match(f[len("query="):]) for f in fields)
    return (method or "GET").upper() == "GET" and (method is not None or not fields)


def runs_pr_wait(words):
    if words and re.fullmatch(r"python[\d.]*", os.path.basename(words[0])):
        words = words[1:]
        while words and words[0].startswith("-"):
            words = words[2:] if words[0] in ("-W", "-X") else words[1:]  # these two take the next word
    return bool(words) and os.path.basename(words[0]) == "pr-wait" and not EXITS_AT_ONCE & set(words)


def watches(words):
    if words and os.path.basename(words[0]) == "watch":  # watch(1) reruns its command until stopped
        return bool(re.search(GH_POLL, " ".join(words[1:])))
    args = gh_args(words) or []
    return args[:2] == ["run", "watch"] or args[:2] == ["pr", "checks"] and any(
        w == "--watch" or w.startswith("--watch=") and w != "--watch=false" for w in args)


def check_waits(cmd):
    hits = [m for pattern in RAW_WAITS for m in pattern.finditer(cmd)]
    waits = [m.group(1) for m in hits if not quoted_text(cmd, m.start(1))]
    return [FOREGROUND_PR_WAIT if "pr-wait" in waits else FOREGROUND_WAIT] if waits else []


# a retry this short on a merge state GitHub has not computed yet waits on no CI
RETRY_TRIES, RETRY_SLEEP = 3, 5
MERGE_FIELDS = {"mergeable", "mergeStateStatus"}
CHECK_FIELDS = {"statusCheckRollup"}
LITERAL_ITEM = LazyPattern(r"[\w.:@%+-]+")
BRACE_RANGE = LazyPattern(r"\{(-?\d+)\.\.(-?\d+)\}")


def for_tries(rest, seg):
    """How many passes `for <name> in <items>` makes when its items are literal; None when known only at run time."""
    if rest[1:2] != ["in"] or seg.subs:
        return None
    items = rest[2:]
    brace = BRACE_RANGE.fullmatch(items[0]) if len(items) == 1 else None
    if brace:
        return abs(int(brace.group(2)) - int(brace.group(1))) + 1
    return len(items) if all(LITERAL_ITEM.fullmatch(w) for w in items) else None


def short_sleep(words):
    return len(words) == 2 and re.fullmatch(r"\d+(?:\.\d+)?", words[1]) is not None \
        and float(words[1]) <= RETRY_SLEEP


def reads_merge_state(words):
    """A `gh pr view` that reads the merge state and not the checks."""
    args = gh_args(words) or []
    if args[:2] != ["pr", "view"]:
        return False
    fields = [w.split("=", 1)[1] for w in args if w.startswith("--json=")] \
        + [args[k + 1] for k, w in enumerate(args[:-1]) if w == "--json"]
    fields = set(",".join(fields).split(","))
    return bool(MERGE_FIELDS & fields) and not CHECK_FIELDS & fields


class Loop:
    def __init__(self, keyword, in_condition, loop_last=None, tries=None):
        self.keyword = keyword
        self.in_condition = in_condition  # a while or until condition runs on every pass, so polling there waits
        self.condition_polls = self.body_polls = self.sleeps = False
        self.loop_last = loop_last
        self.tries = tries  # a for loop's passes, when its items are literal
        self.long_sleep = False  # a sleep longer than RETRY_SLEEP, or one whose length the guard cannot read
        self.polls_other = False  # a poll other than reads_merge_state()
        self.holds_loop = False  # its passes multiply those of the loop inside

    def short_retry(self):
        return self.keyword == "for" and self.tries is not None and self.tries <= RETRY_TRIES \
            and not self.long_sleep and not self.polls_other and not self.holds_loop

    def waits(self):
        return self.condition_polls or (self.body_polls and self.sleeps and not self.short_retry())


def wait_words(segs):
    loops = []  # innermost last
    for seg in segs:
        _, words = command(seg)
        keywords = list(itertools.takewhile(lambda w: w in LEAD or w in LOOP_KEYWORDS and w != "repeat", seg.words))
        rest = seg.words[len(keywords):]
        if rest[:1] == ["repeat"]:
            # zsh keeps `repeat N do cmd` in one segment; the short form `repeat N cmd` repeats cmd alone, no loop
            long_form = rest[2:3] == ["do"]
            _, words = command_words(rest[3:] if long_form else rest[2:])
            keywords += ["repeat"] if long_form else []
            if not long_form and rest[1:2] != ["1"] and polls(words):
                return [FOREGROUND_WAIT]
        elif seg.words == ["end"] and loops and loops[-1].keyword == "foreach":  # zsh: foreach x (…) … end
            if loops.pop().waits():
                return [FOREGROUND_WAIT]
        if runs_pr_wait(words):  # blocks until its --until goal or its --minutes deadline (20 by default)
            return [FOREGROUND_PR_WAIT]
        if watches(words):
            return [FOREGROUND_WAIT]
        for kw in keywords:
            if kw in LOOP_KEYWORDS:
                loop = Loop(kw, in_condition=kw in ("while", "until"), loop_last=seg.loop_last,
                            tries=for_tries(rest, seg) if kw == "for" else None)
                # this segment's substitutions came before it in segs: the condition of a while or until, the first
                # body command of a repeat, the word list of a for (read once)
                sub_polls = any(polls(command(s)[1]) for sub in seg.subs for s in sub)
                loop.condition_polls = loop.in_condition and sub_polls
                loop.body_polls = kw == "repeat" and sub_polls
                for outer in loops:
                    outer.holds_loop = True
                loops.append(loop)
            elif kw == "do" and loops:
                loops[-1].in_condition = False
            elif kw == "done" and loops and loops.pop().waits():
                return [FOREGROUND_WAIT]
        if loops and loops[-1].in_condition and not seg.substituted and polls(words):
            loops[-1].condition_polls = True
        for loop in loops:
            loop.body_polls = loop.body_polls or polls(words)
            loop.polls_other = loop.polls_other or polls(words) and not reads_merge_state(words)
            loop.sleeps = loop.sleeps or words[:1] == ["sleep"]
            loop.long_sleep = loop.long_sleep or words[:1] == ["sleep"] and not short_sleep(words)
        while loops and loops[-1].loop_last is seg:
            if loops.pop().waits():
                return [FOREGROUND_WAIT]
    return [FOREGROUND_WAIT] if any(loop.waits() for loop in loops) else []


def literal_pass_count(rest, seg):
    if rest[1:2] == ["in"] and len(rest) == 3 and rest[2] in seg.quoted_words:
        return None if re.search(r"\$\{?@|\[@\]", rest[2]) else 1
    if rest[1:3] == ["in", "$()"] and len(rest) == 3 and len(seg.subs) == 1 and len(seg.subs[0]) == 1:
        words = seg.subs[0][0].words
        if words[:1] == ["seq"] and len(words) in (2, 3) and all(re.fullmatch(r"[0-9]{1,9}", w) for w in words[1:]):
            first, last = ([1] + [int(w) for w in words[1:]])[-2:]
            return max(0, last - first + 1)
        return None
    return for_tries(rest, seg)


def limits_time(wrappers):
    return "timeout" in wrappers or "gtimeout" in wrappers


def waits_for_its_loops(script):
    last_for = max((k for k, seg in enumerate(script) if seg.words[:1] == ["for"]), default=-1)
    always_runs = frozenset.intersection(*(seg.inside for seg in script)) if script else frozenset()
    in_another_shell = {id(inner) for seg in script for inner in seg.script_segments}
    return last_for < 0 or any(seg.words == ["wait"] and seg.inside == always_runs and not seg.conditional
                               and not (seg.piped_in or seg.piped_out or seg.substituted or id(seg) in in_another_shell)
                               for seg in script[last_for:])


def busy_loop_words(segs):
    open_loops, last_two_words, under_timeout = [], [[], []], set()
    started, cores = 0, os.cpu_count() or 1
    for seg in segs:
        for k, w in enumerate(itertools.takewhile(lambda w: w in LEAD or w in LOOP_KEYWORDS, seg.words)):
            if w in LOOP_KEYWORDS:
                passes = literal_pass_count(seg.words[k + 1:], seg) or 0 if w == "for" else 1
                open_loops.append({"passes": passes, "has_do": False})
            elif w == "do" and open_loops:
                open_loops[-1]["has_do"] = True
            elif w == "done" and open_loops:
                open_loops.pop()
        wrappers, words = command(seg)
        if limits_time(wrappers):
            under_timeout.add(id(seg))
            if waits_for_its_loops(seg.script_segments):
                under_timeout.update(map(id, seg.script_segments))
        if words and os.path.basename(words[0]) in ("kill", "pkill", "killall") and not open_loops:
            started = 0
        burns = words == ["yes"] and (">", "/dev/null") in seg.redirects \
            or seg.words == ["done"] and last_two_words[0] in (["while", ":"], ["while", "true"]) \
            and last_two_words[1] in (["do", ":"], ["do", "true"])
        if burns and id(seg) not in under_timeout:
            passes = 1
            for loop in open_loops:
                passes *= loop["passes"] if loop["has_do"] else 1
            started += passes
            if started > cores:
                return [("deny", f"this starts {started} endless busy loops on {cores} cores, which stalls every other "
                                 "session and outlives a killed call. Start at most one per core, each as "
                                 "`timeout <seconds> yes > /dev/null &`.")]
        last_two_words = [last_two_words[1], seg.words]
    return []


DK_GC = LazyPattern(r"(?:^|(\|\|?|" + OPENERS + r"))\s*" + PREFIX
                   + r"(?:python3?\s+(?:-\S+\s+)*)?(?:[^\s;&|()<>'\"]*/)?dk-gc"
                   + r"(?=$|[\s;&|)`<>]|['\"](?:$|[\s;&|)]))(" + END + ")")
DK_GC_YES = ("ask", "dk-gc --workspace removes worktrees, branches and databases in every repo under the workspace "
             "after one yes, and that yes is the human's. Clean one repo with `dk-gc --yes` run in it, or run "
             "`dk-gc --workspace --dry-run` and leave the answer to them.")
OUTPUT_REDIRECT = LazyPattern(r"\d*>>?&(?:\d+|-)?|&>>?")


def open_quote(cmd, pos):
    """Index of the quote that `pos` sits inside, or None outside quotes."""
    quote, start, i = None, None, 0
    while i < pos:
        c = cmd[i]
        if c == "\\" and quote != "'":
            i += 1
        elif quote is None and c in "'\"":
            quote, start = c, i
        elif c == quote:
            quote = None
        i += 1
    return start if quote else None


def quoted_text(cmd, pos, shell=""):
    """True when `pos` sits in a quoted string that is data, not the script of `<shell> -c '...'`."""
    quote = open_quote(cmd, pos)
    return quote is not None and not re.search(shell + r"-c\s+$", cmd[:quote])


def workspace_wide(args):
    """--workspace, or a `$` word that may hold it."""
    return any(a == "--workspace" or a.startswith("--workspace=") or "$" in a for a in args)


def check_dk_gc(cmd):
    # `2>&1` and `&>` would end the match at their `&` and hide a later --yes or `<`; `<&3` stays as input
    cmd = OUTPUT_REDIRECT.sub(lambda r: " " * len(r.group()), cmd)
    for m in DK_GC.finditer(cmd):
        sep, rest = m.group(1) or "", m.group(2)
        if quoted_text(cmd, m.end(1) if m.group(1) else m.start()):
            continue
        piped = sep == "|" or (sep == "&" and cmd[m.start() - 1:m.start()] == "|")
        args = rest.split()
        if "--dry-run" not in args and workspace_wide(args) and ("--yes" in args or "<" in rest or piped):
            return [DK_GC_YES]
    return []


INLINE_SCRIPT = ("-", "-c", "-m")  # python runs stdin, a -c string or a -m module, so a later dk-gc is an argument


def dk_gc_words(segs):
    for seg in segs:
        _, words = command(seg)
        if words and re.fullmatch(r"python3?", os.path.basename(words[0])):
            words = words[1:]
            while words and words[0].startswith("-") and words[0] not in INLINE_SCRIPT:
                words = words[1:]
            if words[:1] and words[0] in INLINE_SCRIPT:
                continue
        if not words or os.path.basename(words[0]) != "dk-gc" or "--dry-run" in words or not workspace_wide(words):
            continue
        if "--yes" in words or seg.piped_in or any(op.startswith("<") for op, _ in seg.redirects):
            return [DK_GC_YES]
    return []


COMMENT_REVIEWER = "dk:comment-reviewer"
COMMENT_RECORD = ("deny", "Only a dk:comment-reviewer subagent runs `dk-comment-review record`: a record says a "
                  "comment reviewer read the lines the change adds, and the PR check trusts it. Start a "
                  "`dk:comment-reviewer` subagent with `dk:code-review`'s prompt for the Comments axis and the "
                  "change's fixed point; it records the lines it read as its last step. `dk-comment-review check "
                  "<base> <head>` is open to every caller.")
COMMENT_RECORD_RAW = LazyPattern(r"(?:^|(\|\|?|" + OPENERS + r"))\s*" + PREFIX
                                 + r"(?:(?:python3?|bash|sh|zsh)\s+(?:-\S+\s+)*)?(?:[^\s;&|()<>'\"]*/)?"
                                 + r"(?:dk-comment-review|comment-review\.py)\s+['\"]?record(?=$|[\s;&|)'\"])")
INTERPRETER = LazyPattern(r"python3?|bash|sh|zsh")


def check_comment_record(cmd, agent_type):
    if agent_type == COMMENT_REVIEWER:
        return []
    for m in COMMENT_RECORD_RAW.finditer(cmd):
        if not quoted_text(cmd, m.end(1) if m.group(1) else m.start()):
            return [COMMENT_RECORD]
    return []


def comment_record_words(segs, agent_type):
    """`dk-comment-review record`, or its script run by an interpreter or from a variable the call set, from any
    caller but the comment reviewer."""
    if agent_type == COMMENT_REVIEWER:
        return []
    held = {}
    for seg in segs:
        _, words = command(seg)
        m = re.fullmatch(r"\$\{?([A-Za-z_]\w*)\}?", words[0]) if words else None
        if m and m.group(1) in held:
            words = [held[m.group(1)]] + words[1:]
        held.update((name, value) for name, op, value in assignments(seg.words) if op)
        if words and INTERPRETER.fullmatch(os.path.basename(words[0])):
            words = words[1:]
            while words and words[0].startswith("-") and words[0] not in INLINE_SCRIPT:
                words = words[1:]
            if words[:1] and words[0] in INLINE_SCRIPT:  # `bash -c` scripts are segments of their own
                continue
        if words[:1] and os.path.basename(words[0]) in ("dk-comment-review", "comment-review.py") \
                and words[1:2] == ["record"]:
            return [COMMENT_RECORD]
    return []


WORKTREE_LOOP = ("hint", "This loop removes worktrees by hand. `dk-gc --dry-run`, run in the repo, lists the worktrees "
                 "and branches of its merged PRs and the databases of its closed issues; `dk-gc --yes` removes them "
                 "and keeps a worktree with uncommitted changes.")
RAW_WORKTREE_LOOP = LazyPattern(START + r"(" + "|".join(k for k in LOOP_KEYWORDS if k != "repeat")
                               + r")\b(?=.*?\bgit\b[^;&|\n]*?\sworktree\s+remove\b)", re.S)


def check_worktree_loop(cmd):
    cmd = strip_heredocs(cmd)
    return [WORKTREE_LOOP] if any(not quoted_text(cmd, m.start(1)) for m in RAW_WORKTREE_LOOP.finditer(cmd)) else []


def worktree_loop_words(segs):
    loops = []  # innermost last
    for seg in segs:
        for kw in itertools.takewhile(lambda w: w in LEAD or w in LOOP_KEYWORDS and w != "repeat", seg.words):
            if kw in LOOP_KEYWORDS:
                loops.append(kw)
            elif kw == "done" and loops:
                loops.pop()
        if seg.words == ["end"] and loops[-1:] == ["foreach"]:  # zsh: foreach x (…) … end
            loops.pop()
        _, words = command(seg)
        if loops and words and os.path.basename(words[0]) == "git" \
                and git_subcommand(words, None)[0][:2] == ["worktree", "remove"]:
            return [WORKTREE_LOOP]
    return []


# zsh names that break the shell when assigned: `path` is tied to PATH (later commands are "not found"), the
# others are read-only or special arrays. The Bash tool runs zsh, so a loop, `read` or assignment on them breaks the
# call.
ZSH_SPECIAL = {"path", "PATH", "fpath", "module_path", "cdpath", "manpath", "status", "pipestatus", "argv",
               "commands", "functions", "aliases", "options", "parameters", "history"}
LOOP = LazyPattern(START + r"(?:for|foreach|select)\s+((?:[A-Za-z_]\w*\s+)*?[A-Za-z_]\w*)\b(?=\s+in\b|\s*[(;\n]|\s*$)")
LOOP_ITEM = r"\"[^\"]*\"|'[^']*'|[^\s;&|()\"']+"
ZSH_SCRIPT_OPENER = r"\bzsh\s+(?:(?:[-+]o\s+\w+|[-+][a-zA-Z]+)\s+)*"


def check_zsh_names(cmd):
    targets = [(m.start(1), m.group(1).split()) for m in LOOP.finditer(cmd)]
    targets += [(offset, [t.partition("?")[0] for t in tokens[1:] if not t.startswith("-")])
                for offset, tokens in segments(cmd, "read")]
    for m in re.finditer(START, cmd):
        text = re.match(END, cmd[m.end():]).group()
        try:
            words = shlex.split(text)
        except ValueError:
            words = text.split()
        targets.append((m.end(), list(overwritten(words))))
    for offset, names in targets:
        if quoted_text(cmd, offset, shell=ZSH_SCRIPT_OPENER):
            continue
        findings = zsh_name_findings(names)
        if findings:
            return findings
    return []


def zsh_name_findings(names):
    hit = next((n for n in names if n in ZSH_SPECIAL), None)
    if hit:
        return [("deny", f"`{hit}` is a special parameter in zsh, the shell this runs in (`path` is tied to "
                 "PATH, so every later command is \"command not found\"; `status`, `argv` and the like are "
                 "read-only or special). Name the variable something else, e.g. `p` or `file`.")]
    return []


def overwritten(words):
    """The zsh special names a simple command overwrites. PATH itself, `path+=(…)` and a value that keeps the old one
    (`path=(/opt/bin $path)`) edit the search path on purpose; `local path`, or `typeset path` in a function, empties
    it, while `typeset -p path` only prints it."""
    words = list(itertools.dropwhile(lambda w: w in LEAD, words))
    localizes = words[:1] in (["local"], ["typeset"], ["declare"], ["integer"], ["float"]) \
        and not any(re.fullmatch(r"[-+]\w*p\w*", w) for w in words[1:])
    for name, op, value in assignments(words):
        keeps = op and re.search(r"\$\{?(?:%s|%s)\b" % (name, name.upper()), value)
        edits = name == "PATH" or keeps or op == "+=" and name.endswith("path")
        if name in ZSH_SPECIAL and (op is None and localizes or op and not edits):
            yield name


def loop_header(words):
    """(names, items) when `words` open a for, foreach or select loop, else None; no items when the loop runs over
    the positional parameters. Items from zsh's `(a "b c")` list keep their quotes."""
    words = list(itertools.dropwhile(lambda w: w in LEAD, words))
    if words[:1] not in (["for"], ["foreach"], ["select"]):
        return None
    names = list(itertools.takewhile(lambda w: w != "in" and not w.startswith("("), words[1:]))
    rest = words[1 + len(names):]
    if rest[:1] == ["in"]:
        return names, rest[1:]
    return names, re.findall(LOOP_ITEM, rest[0][1:-1]) if rest else []


def zsh_name_words(segs):
    for seg in (seg for seg in segs if seg.shell == "zsh"):
        names, loop = list(overwritten(seg.words)), loop_header(seg.words)
        if loop:
            names += loop[0]
        else:
            _, words = command(seg)
            if words[:1] == ["read"]:
                names += [w.partition("?")[0] for w in words[1:] if not w.startswith("-")]
        findings = zsh_name_findings(names)
        if findings:
            return findings
    return []


# A zsh modifier after an unbraced name: `$c:refs/heads/x` reads `:r` (drop the extension), then `efs/heads/x`.
MODIFIER = LazyPattern(r"\$([A-Za-z_]\w*|\d):(?:[aAcehlPqQrstu&]|g[s&])")


def modifier_findings(name):
    return [("deny", f"In zsh, `${name}:` before a letter applies a modifier (`:r` drops an extension, `:t` keeps "
             "the last path part), so the text after the colon is lost. Write `${" + name + "}:` for a literal "
             "colon, or `${" + name + ":t}` and the like when you mean the modifier.")]


def check_modifiers(cmd):
    for m in MODIFIER.finditer(cmd):
        escaped = re.search(r"(?<!\\)(?:\\\\)*\\$", cmd[:m.start()])
        quote = open_quote(cmd, m.start())
        if escaped or quote is not None and cmd[quote] == "'" and quoted_text(cmd, m.start(), shell=ZSH_SCRIPT_OPENER):
            continue
        return modifier_findings(m.group(1))
    return []


def modifier_words(segs):
    return next((modifier_findings(name) for seg in segs if seg.shell == "zsh" for name in seg.modifier_names), [])


# zsh does not word-split a variable: `G="git grep -n"; $G foo` runs a command named `git grep -n`.
VARIABLE_COMMAND = ("deny", "zsh does not word-split a variable, so a command kept in a string runs as one word "
                    "(\"command not found: git grep -n\"). Use a function with a descriptive name, an array "
                    "(`cmd=(git grep -n); $cmd foo`), or `${=name}`, which splits it (the fix for a loop "
                    "over quoted commands).")
SPACED_RAW = LazyPattern(r"(?:^|[\s;&|(])([A-Za-z_]\w*)=(?:\"[^\"]*\s[^\"]*\"|'[^']*\s[^']*')")
LOOP_ITEMS_RAW = LazyPattern(START + r"(?:for|foreach|select)\s+((?:[A-Za-z_]\w*\s+)*?[A-Za-z_]\w*)(?:\s+in\b|\s*\()"
                            + r"((?:[ \t]*(?:" + LOOP_ITEM + "))*)")


def check_command_variable(cmd):
    spaced = [(m.start(1), m.end(), [m.group(1)], START) for m in SPACED_RAW.finditer(cmd)]
    # the one-line `for c (…) $c` starts its body right after the list's `)`
    spaced += [(m.start(1), m.end(), spaced_loop_names(m.group(1).split(), re.findall(LOOP_ITEM, m.group(2))),
                r"(?:" + START + r"|^\)\s*)") for m in LOOP_ITEMS_RAW.finditer(cmd)]
    for start, end, names, opener in spaced:
        if quoted_text(cmd, start, shell=ZSH_SCRIPT_OPENER):
            continue
        for name in names:
            use = opener + PREFIX + r"[\"']?\$\{?" + name + r"\}?[\"']?(?=\s|[;&|)]|$)"
            if re.search(use, cmd[end:]):
                return [VARIABLE_COMMAND]
    return []


def spaced_loop_names(names, items):
    """The loop names that get an item with a space: zsh deals the items to the names in turn."""
    return [name for k, name in enumerate(names) if any(re.search(r"\s", i) for i in items[k::len(names)])]


def command_variable_words(segs):
    spaced = set()
    for seg in (seg for seg in segs if seg.shell == "zsh"):
        _, words = command(seg)
        m = re.fullmatch(r"\$\{?([A-Za-z_]\w*)\}?", words[0]) if words else None
        if m and m.group(1) in spaced:
            return [VARIABLE_COMMAND]
        assigned = [(name, not value.startswith("(") and bool(re.search(r"\s", value)))
                    for name, op, value in assignments(seg.words) if op]
        loop = loop_header(seg.words)
        if loop:
            names, items = loop
            assigned += [(name, name in spaced_loop_names(names, items)) for name in names]
        for name, holds_spaces in assigned:
            if holds_spaces:
                spaced.add(name)
            else:
                spaced.discard(name)
    return []


# A function named like one of the user's zsh aliases fails: "defining function based on alias", or the alias runs.
# bootstrap.sh writes the alias names, one per line, beside the private settings overlay; without the file, no deny.
ALIASES_FILE = "~/.config/dk-agent-kit/zsh-aliases"
FUNCTION_RAW = LazyPattern(START + r"(?:function\s+([^\s(){};&|<>'\"$]+)|([^\s(){};&|<>'\"$=]+)\s*\(\s*\))")


def alias_names():
    try:
        with open(os.path.expanduser(ALIASES_FILE), encoding="utf-8") as f:
            return {line.strip() for line in f if line.strip() and not line.startswith("#")}
    except (OSError, UnicodeDecodeError):
        return set()


def alias_function_findings(names):
    hit = next((n for n in names if n in alias_names()), None) if names else None
    return [("deny", f"`{hit}` is one of your zsh aliases, so zsh refuses to define a function with that name "
             "(\"defining function based on alias\") or runs the alias instead. Use a descriptive name, e.g. "
             "`git_in`.")] if hit else []


def check_function_names(cmd):
    names = [m.group(1) or m.group(2) for m in FUNCTION_RAW.finditer(cmd)
             if not quoted_text(cmd, m.start(1) if m.group(1) else m.start(2), shell=ZSH_SCRIPT_OPENER)]
    return alias_function_findings(names)


def function_name_words(segs):
    return alias_function_findings([seg.defines for seg in segs if seg.shell == "zsh" and seg.defines])


FILE_CHECKS = {"ls", "stat", "test", "[", "[["}
# Tools whose first operand is a pattern or script, not a file: a credential name there is text being searched or
# edited (`sed -i '' 's#~/.sentryclirc#…#' a.ts`), unless the script itself reads files (`script_reads`).
PatternTool = collections.namedtuple("PatternTool", "short_takes long_takes pattern_opts no_pattern script_reads")
# an escape and a plain character are disjoint alternatives, so a failed match cannot backtrack exponentially
SED_ADDRESS = r"(?:\d+|\$|/(?:\\.|[^/\\])*/)"
SED_SUBSTITUTION = LazyPattern(rf"\s*(?:{SED_ADDRESS}(?:,{SED_ADDRESS})?)?\s*s(.)(?:\\.|(?!\1)[^\\])*\1"
                              r"(?:\\.|(?!\1)[^\\])*\1[gpIiM0-9]*\s*", re.S)
GREP = PatternTool("efmABCdD", {"--regexp", "--file", "--max-count", "--after-context", "--before-context", "--context",
                                "--include", "--exclude", "--exclude-dir", "--exclude-from", "--binary-files",
                                "--devices", "--directories"},
                   {"-e", "--regexp"}, set(), lambda script: False)
RG = PatternTool("efgtTmABCjMrEd", {"--regexp", "--file", "--glob", "--iglob", "--type", "--type-not", "--max-count",
                                    "--after-context", "--before-context", "--context", "--max-depth", "--replace",
                                    "--ignore-file", "--type-add", "--sort", "--sortr", "--max-filesize"},
                 {"-e", "--regexp"}, {"--files", "--type-list"}, lambda script: False)
# sed's r, R, w, W and e commands and the s///e flag read or run files, so only plain substitutions are text
SED = PatternTool("efl", {"--expression", "--file"}, {"-e", "--expression"}, set(),
                  lambda script: not all(SED_SUBSTITUTION.fullmatch(c)
                                         for c in re.split(r"[;\n]", script) if c.strip()))
AWK = PatternTool("Fvf", set(), set(), set(), lambda script: re.search(r"\bgetline\b|\bsystem\s*\(", script))
PATTERN_TOOLS = {"grep": GREP, "egrep": GREP, "fgrep": GREP, "rg": RG, "sed": SED, "gsed": SED,
                 "awk": AWK, "gawk": AWK, "mawk": AWK, "nawk": AWK}


def in_code_span(text, m):
    """True when a literal backtick pair encloses the match: a Markdown code span in text, not a read (a real
    backtick substitution of the bare path would run the file). In raw text an escaped closing backtick keeps its
    backslash, so one may stand before it."""
    return bool(re.search(r"`[\w~/${}.-]*$", text[:m.start()]) and re.match(r"[\w./-]*\\?`", text[m.end():]))


def last_start(cmd, pos):
    """The last place a command can start before `pos`, or None."""
    return next(reversed(list(re.finditer(START, cmd[:pos]))), None)


def only_checks_file(cmd, pos):
    start = last_start(cmd, pos)
    opener = cmd[start.start():start.end()].strip() if start else ""
    if opener in ("$(", "`") or (opener == "(" and start.start() > 0 and cmd[start.start() - 1] in "<>"):
        return False  # its output is substituted into another command
    words = re.sub("^" + PREFIX, "", cmd[start.end() if start else 0:pos]).split()
    end = re.search(r"[;&|\n)`]", cmd[pos:])
    piped = end and end.group() == "|" and cmd[pos + end.end():pos + end.end() + 1] != "|"
    return bool(words) and words[0] in FILE_CHECKS and not piped


def pattern_args(words):
    """Indexes of the words that are the pattern or script of a grep, rg, sed or awk call (`words[0]` is the
    program): the value of -e, else the first operand when no -e or -f gave one."""
    tool = PATTERN_TOOLS.get(os.path.basename(words[0])) if words else None
    if tool is None:
        return set()
    found, operands, given, k = set(), [], False, 1
    while k < len(words):
        w, k = words[k], k + 1
        if w == "--":
            operands += range(k, len(words))
            break
        if w.startswith("--"):
            name = w.partition("=")[0]
            given = given or name in ("--regexp", "--file", "--expression") or name in tool.no_pattern
            if name in tool.pattern_opts:
                found.add(k - 1 if "=" in w else k)
            k += 1 if "=" not in w and name in tool.long_takes else 0
        elif w.startswith("-") and len(w) > 1:
            if w == "-i" and k < len(words) and re.fullmatch(r"|\.\w+", words[k]) and tool is SED:
                k += 1  # BSD sed: `-i ''` or `-i .bak`
                continue
            for j, c in enumerate(w[1:], 1):
                if c in tool.short_takes:
                    given = given or c in "ef"
                    attached = j < len(w) - 1
                    if "-" + c in tool.pattern_opts:
                        found.add(k - 1 if attached else k)
                    k += 0 if attached else 1
                    break
        else:
            operands.append(k - 1)
    if not given and operands:
        found.add(operands[0])
    return {k for k in found if k < len(words) and not tool.script_reads(words[k])}


def in_pattern_arg(cmd, pos):
    start, quote = last_start(cmd, pos), open_quote(cmd, pos)
    close = cmd.find(cmd[quote], pos) if quote is not None else -1
    end = close + 1 if close >= 0 else re.compile(r"\s|$").search(cmd, pos).start()
    word = cmd[start.end() if start else 0:end] + (cmd[quote] if quote is not None and close < 0 else "")
    try:
        words = shlex.split(re.sub("^" + PREFIX, "", word))  # up to the end of the word `pos` sits in
    except ValueError:
        return False
    if REDIRECT.match(words[-1]) or len(words) > 1 and REDIRECT.fullmatch(words[-2]):
        return False  # the shell reads a redirection's target
    _, words = command_words(drop_redirections(words))
    return len(words) - 1 in pattern_args(words)


def check_credentials(cmd):
    scan = OUTPUT_REDIRECT.sub(lambda r: " " * len(r.group()), cmd)  # `2>&1 | xargs cat` still pipes
    m = next((m for m in CREDENTIALS.finditer(cmd) if not in_code_span(cmd, m)
              and not only_checks_file(scan, m.start()) and not in_pattern_arg(scan, m.start())), None)
    return credential_findings(m.group(0)) if m else []


def credential_findings(path):
    return [("deny", f"This reads {path}, which holds a credential. Sentry event details come from the repo's "
             "Sentry helper, named in its docs/agents/observability.md; anything else goes through the CLI that "
             "owns the credential (sentry-cli, aws, gh, ssh-add).")]


def credential_words(segs):
    for seg in segs:
        _, words = command(seg)
        # ls, stat or test read nothing, unless their output feeds a pipe or a substitution
        if words[:1] and words[0] in FILE_CHECKS and not seg.piped_out and not seg.substituted:
            continue
        offset = len(seg.words) - len(words)
        not_reads = seg.scripts | {offset + k for k in pattern_args(words)}
        texts = [w for k, w in enumerate(seg.words) if k not in not_reads] + [t for _, t in seg.redirects]
        for text in texts:
            for m in CREDENTIALS.finditer(text):
                if not in_code_span(text, m):
                    return credential_findings(m.group(0))
    return []


# Under the issue number's directory any six characters or a glob name a run; elsewhere mktemp's six are rarely all
# lowercase, which keeps a file such as `verify.output` out.
RUN_DIR = LazyPattern(r"(?:^|/)(?:verify\.(?=[a-z]{0,5}[A-Z0-9])[A-Za-z0-9]{6}|\d+/verify\.(?:[A-Za-z0-9]{6}|\*))(?:/|$)")
VERIFY_RM = ("deny", "This deletes inside a dk:verify run directory (verify.XXXXXX), whose files are the run's "
             "evidence. Set a file aside by moving it into the run's discarded directory: `mkdir -p "
             "\"$RUN/discarded\" && mv <file> \"$RUN/discarded/\"`. A rerun needs no cleanup: screenshots overwrite "
             "by name, and a rerun takes a new `mktemp -d \"$SCRATCH/<N>/verify.XXXXXX\"`. Files inside the control "
             "checkout (`$RUN/base/`) and cookie jars may go; the control checkout itself goes with "
             "`git worktree remove`.")
# login state a rerun starts over: cookies.txt, control-cookies.txt, control.cookies, jar, cookie-jar.txt
COOKIE_JAR = LazyPattern(r"(?i)(?:^|[-_.*])(?:cookies?|jar)(?:[-_.*]|$)")
IMAGE = LazyPattern(r"(?i)\.(?:png|jpe?g|webp)$")
EXTENSION = LazyPattern(r"\.\w+$")


def cookie_jar(name):
    """A cookie jar's name, not a screenshot's. A glob names jars only when its text before or after the wildcards
    ends in an extension other than an image's (`cookies-*.txt`, `control-cookies.txt*`), so `cookies.*` is none."""
    if not COOKIE_JAR.search(name) or IMAGE.search(name):
        return False
    if not re.search(r"[*?[]", name):
        return True
    ends = (re.split(r"[*?[]", name)[0], re.split(r"[*?\]]", name)[-1])
    return any(EXTENSION.search(end) and not IMAGE.search(end) for end in ends)


def discardable(path, run, recursive):
    """Inside the control checkout (`$RUN/base/...`, code rather than evidence) or a cookie jar, which is a file, so
    a recursive rm of a cookie-named path may be a directory of evidence."""
    rest = path[run.end():]
    # what follows base/ must name something past a word that may be empty, or the rm may take the checkout itself
    inside = re.sub(r"\$(?:\{[^}]*\}|\([^)]*\)|\w+)", "", rest[len("base/"):]).strip("/")
    # a path the walk could not resolve keeps its `..`, which may lead out of base/
    return (rest.startswith("base/") and bool(inside) and ".." not in rest.split("/")) or (not recursive and cookie_jar(os.path.basename(path)))


def operands(words):
    options = True
    for w in words[1:]:
        if options and w == "--":
            options = False
        elif not (options and w.startswith("-") and len(w) > 1):
            yield w


def removes_run(words, walk, seg):
    if not (words and os.path.basename(words[0]) == "rm"):
        return False
    opts = list(itertools.takewhile(lambda w: w != "--", (w for w in words[1:] if w.startswith("-") and len(w) > 1)))
    recursive = any(w in ("--recursive",) or (not w.startswith("--") and set(w[1:]) & {"r", "R"}) for w in opts)
    return any((run := RUN_DIR.search(path)) and not discardable(path, run, recursive)
               for path in (walk.guess(t, seg) for t in operands(words)))


def verify_rm_words(segs, cwd):
    walk = Walk(cwd)
    return [VERIFY_RM] if any(removes_run(walk.follow(seg), walk, seg) for seg in segs) else []


RAW_ASSIGN = LazyPattern(r"(?:^|[\s;&|(])(?:export\s+)?([A-Za-z_]\w*)=(\"[^\"]*\"|'[^']*'|[^\s;&|)]*)")
RAW_CD = LazyPattern(START + r"cd\s+(?!-(?:[\s;&|)]|$))(\"[^\"]*\"|'[^']*'|[^\s;&|)]+)")


def check_verify_rm(cmd, cwd):
    moves = [(m.start(1), [m.group(1) + "=" + m.group(2).strip("'\"")]) for m in RAW_ASSIGN.finditer(cmd)] \
        + [(m.start(1), ["cd", m.group(1).strip("'\"")]) for m in RAW_CD.finditer(cmd)]
    moves = [move for move in moves if not quoted_text(cmd, move[0])]
    for offset, tokens in segments(cmd, r"(?:[\w./~-]*/)?rm"):
        if not quoted_text(cmd, offset) \
                and removes_run(tokens, *raw_walk(cwd, [move for move in moves if move[0] < offset])):
            return [VERIFY_RM]
    return []


STDIN_CAT = ("deny", "This cat has no file to read and nothing piped, redirected or here-doc'd into it, so it waits on "
             "stdin until the call times out. Write the file with the Write tool, or give cat its text as a "
             "here-doc: `cat > <file> <<'EOF'`, the text, then `EOF` on a line of its own.")
INPUT_REDIRECTS = {"<", "<<", "<<-", "<<<", "<>", "<&"}
# a cat whose words after it are only options and output redirections, at the start of a command a pipe does not feed
RAW_STDIN_CAT = LazyPattern(r"(?:^|[;\n(]|(?<!\|)&|\|\||\$\(|\b(?:then|do|else)\s)\s*" + PREFIX + r"(?:[\w./~-]*/)?(cat)"
                           r"(?:\s+(?:-\w*|\d*>>?[&|!]?\s*[^\s;&|<>()]+|&>>?\s*[^\s;&|<>()]+))*\s*(?=$|[;&|\n)`])")


def reads_stdin(seg):
    wrappers, words = command(seg)
    return bool(words) and os.path.basename(words[0]) == "cat" and "xargs" not in wrappers and not seg.piped_in \
        and not any(op in INPUT_REDIRECTS for op, _ in seg.redirects) and all(w == "-" for w in operands(words))


def in_function_body(cmd, pos):
    starts = [m.end() for m in FUNCTION_RAW.finditer(cmd, 0, pos)]
    return bool(starts) and cmd.count("{", starts[-1], pos) > cmd.count("}", starts[-1], pos)


def check_stdin_cat(cmd):
    return [STDIN_CAT] if any(not quoted_text(cmd, m.start(1)) and not in_function_body(cmd, m.start(1))
                              for m in RAW_STDIN_CAT.finditer(cmd)) else []


def stdin_cat_words(segs):
    """A cat in a function body reads what the call feeds the function, so the body's segments are skipped: from the
    one after the name until its braces close. A cat inside a group, subshell or loop given input (by a later segment
    of no command that closes it, such as `} < file` or `done < file`) reads that input, so it passes."""
    depth = None
    for k, seg in enumerate(segs):
        if seg.defines:
            depth = 0
            continue
        if depth is None and reads_stdin(seg) and not any(
                not command(later)[1] and later.closes in seg.inside
                and any(op in INPUT_REDIRECTS for op, _ in later.redirects) for later in segs[k + 1:]):
            return [STDIN_CAT]
        if depth is not None:
            depth += seg.words.count("{") - seg.words.count("}")
            depth = depth if depth > 0 else None
    return []


UNESCAPED_BACKTICK = LazyPattern(r"(?<!\\)(?:\\\\)*`(?:([^`]*)`)?")


def heredoc_backtick_findings(span):
    """`span` is the backtick substitution, or None for a backtick that never closes."""
    runs = f"{span} runs as a command" if span else "a backtick that never closes stops the shell with a parse error"
    return [("deny", f"The shell runs each backtick span in an unquoted here-doc body, so {runs} instead of staying "
             "text. Quote the delimiter (`<<'EOF'`) to keep the body as text; `$(...)` is the way to interpolate "
             "on purpose.")]


def check_heredoc_backticks(cmd):
    body = "\n".join(line for line, expands in heredoc_lines(cmd) if expands)
    m = UNESCAPED_BACKTICK.search(body)
    return heredoc_backtick_findings(None if m.group(1) is None else f"`{m.group(1)}`") if m else []


def heredoc_backtick_words(segs):
    return next((heredoc_backtick_findings(span) for seg in segs for span in seg.heredoc_backticks), [])


OUTGOING_TEXT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outgoing-text.py")
# The gh commands whose body is linted, each with what a denial calls it. Those without a past hit have no rule:
# .out-of-scope/unhit-guard-shapes.md.
TEXT_COMMANDS = {("pr", "create"): "PR body", ("pr", "new"): "PR body", ("pr", "edit"): "PR body",
                 ("issue", "create"): "issue body", ("issue", "new"): "issue body", ("issue", "edit"): "issue body",
                 ("issue", "comment"): "comment", ("pr", "comment"): "comment"}
API_FIELD = LazyPattern(r"(-[fF]|--(?:raw-)?field)(?:$|=?(.+))", re.S)
HEREDOC_ESCAPE = LazyPattern(r"\\([`$\\\n])")
# Commands that leave the files they name as they are, sed without -i among them.
FILE_READERS = FILE_CHECKS | set(PATTERN_TOOLS) | {"cat", "head", "tail", "wc", "diff", "echo", "printf", "cd", "git",
                                                  "gh", "dk-comment-edit", "dk-unslop"}
IN_PLACE = LazyPattern(r"-[A-Za-z]*i.*|--in-place.*", re.S)


def sent_as(words):
    """What a command's words send to other people, as a denial names it, or None."""
    if words and os.path.basename(words[0]) == "git":  # a rebase may run a `git commit` of its todo
        return "commit message" if git_subcommand(words, None)[0][:1] in (["commit"], ["rebase"]) else None
    if words and os.path.basename(words[0]) == "dk-comment-edit":
        return "comment" if len(words) > 2 else None
    args = gh_args(words) or []
    if args[:1] == ["api"]:
        return None if api_reads(args[1:]) else "body"
    return TEXT_COMMANDS.get(tuple(args[:2]))


def unescape_heredocs(segs):
    """Turn each here-doc the shell expands into the text it hands on: without the backslash before a backtick, `$` or
    `\\`, and without an escaped line break."""
    for seg in segs:
        if seg.heredoc_fills:
            seg.heredoc_bodies = [HEREDOC_ESCAPE.sub(lambda m: m[1].strip("\n"), body) for body in seg.heredoc_bodies]


class CallFiles:
    """The files a call names, as they are when one of its commands runs: what the call's here-docs wrote, else what is
    on disk. A file that an earlier command may have changed in another way is unknown."""

    def __init__(self, cwd):
        self.walk, self.written, self.said, self.fresh = Walk(cwd), {}, [], {}

    def filled(self, seg):
        """The segment's words with the call's variables and each `$(cat <<EOF)` filled in; another substitution stays
        `$()`."""
        subs, words = iter(seg.subs), []
        for word in seg.words:
            first, *rest = word.split("$()")
            text = self.walk.resolve(first, seg)[0]
            for part in rest:
                sub = next(subs, None)
                printed = printed_heredoc(sub[0]) if sub and len(sub) == 1 else None
                text += ("$()" if printed is None else printed) + self.walk.resolve(part, seg)[0]
            words.append(text)
        return words

    def follow(self, seg):
        """Take in what a command does to files and variables; returns its words from the program on, filled in."""
        filled = self.filled(seg)
        words = self.walk.follow(seg)
        for name, op, value in assignments(filled):
            if op == "=":  # an unknown part keeps the variable's name, so two files from `mktemp` stay apart
                self.walk.values[name] = value.replace("$()", "${%s}" % name), self.walk.values[name][1]
        program = os.path.basename(words[0]) if words else ""
        if words and (program not in FILE_READERS or program in ("sed", "gsed") and any(map(IN_PLACE.fullmatch, words))):
            self.said.append("\n".join([*(self.walk.resolve(w, seg)[0] for w in seg.words), *seg.heredoc_bodies]))
        note_writes(self.written, self.walk, seg)
        for op, target in seg.redirects:
            if op in TRUNCATES:
                self.fresh[os.path.basename(self.walk.guess(target, seg))] = len(self.said)
        return command_words(filled)[1]

    def before(self, segs):
        """The segments one by one, each taken in once the next one is asked for."""
        for seg in segs:
            yield seg
            self.follow(seg)

    def changed(self, file):
        name = os.path.basename(file)
        return any(name in said for said in self.said[self.fresh.get(name, 0):])

    def read(self, name, seg):
        """(the text of the file `name`, or None; whether some of it is on disk before the call; the file's name)."""
        file = self.walk.guess(name, seg)
        writes = self.written.get(file, [])
        parts = [None if (text := printed_heredoc(writer)) is None else text + "\n" for _, writer, _ in writes]
        on_disk = not any(op in TRUNCATES for op, _, _ in writes)
        if on_disk and (os.path.exists(file) or not writes):
            parts.insert(0, read_body_file(file) or None)
        text = None if None in parts or self.changed(file) else "".join(parts).removesuffix("\n")
        return text, on_disk, os.path.basename(file)


def stored(name, seg, files):
    """The text gh reads from a file option's value, `-` for stdin, as CallFiles.read gives it."""
    if name == "-":
        return seg.heredoc_bodies[-1] if seg.heredoc_bodies else None, False, None
    return files.read(name, seg)


def body_texts(words, seg, files):
    """The bodies the words of a command other than `git commit` give, as (text, on_disk, file name or None)."""
    if os.path.basename(words[0]) == "dk-comment-edit":
        return [files.read(words[2], seg)]
    args = gh_args(words)
    if args[0] == "api":
        return api_bodies(args[1:], seg, files)
    bodies, named = body_options(args[2:])
    if named:  # gh takes the last one
        name, attached = named[-1]
        return [stored("./" + name if attached and name.startswith("~") else name, seg, files)]
    return [(body, False, None) for body in bodies[-1:]]


def api_bodies(args, seg, files):
    """The `body` fields of a `gh api` write, those of a review's line comments included."""
    found, it = [], iter(args)
    for w in it:
        field = API_FIELD.fullmatch(w)
        key, _, value = (field.group(2) or next(it, "")).partition("=") if field else ("", "", "")
        if key != "body" and not key.endswith("[body]"):
            continue
        if field.group(1) in ("-F", "--field") and value.startswith("@"):
            found.append(stored(value[1:], seg, files))
        else:
            found.append((value, False, None))
    return found


def outgoing_texts(segs, cwd):
    """(what it is, text or None, whether it is on disk before the call, the directory of the command) for each text the
    call sends to other people."""
    files = CallFiles(cwd)
    for path, message, on_disk, file in commit_messages(files.before(segs), cwd):
        name = f" ({os.path.basename(file)})" if file else ""
        yield "commit message" + name, None if file and files.changed(file) else message, on_disk, path
    files = CallFiles(cwd)
    for seg in segs:
        words = files.follow(seg)
        what = sent_as(words)
        if what and what != "commit message":
            for text, on_disk, name in body_texts(words, seg, files):
                yield f"{what} ({name})" if name else what, text, on_disk, files.walk.path(seg)


def foreign_template(path, outgoing):
    """The template lines a text sent from the directory `path` may repeat as they are: none in a repo of the gh user."""
    root = git_read(path, "rev-parse", "--show-toplevel") if other_owner(path) else None
    return outgoing.template_lines(root) if root else []


def lint_findings(rows):
    """outgoing-text.py's finding on texts given as outgoing_texts gives them. A bug here never blocks a call: any error
    passes."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("outgoing_text", OUTGOING_TEXT)
        outgoing = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(outgoing)
        finding = outgoing.check([outgoing.Text(what, text, on_disk, lambda path=path: foreign_template(path, outgoing))
                                  for what, text, on_disk, path in rows])
        return [finding] if finding else []
    except (Exception, SystemExit):
        return []


def text_findings(segs, cwd):
    """lint_findings of a call split into `segs`, None for one the splitter cannot read: it passes, as a text the guard
    cannot read does."""
    try:
        if not any(sent_as(command(seg)[1]) for seg in segs or []):
            return []
        unescape_heredocs(segs)
        rows = list(outgoing_texts(segs, cwd))
    except Exception:
        return []
    return lint_findings(rows) if any(text for _, text, _, _ in rows) else []


def decide(cmd, cwd, background=False, agent_type=None):
    import time
    segs = split(cmd)
    outgoing = text_findings(segs, cwd)
    deadline = time.monotonic() + COMMENT_CHECK_SECONDS  # one for the call's PR-open checks, whichever route runs
    if segs is None:  # a command the splitter cannot read gets the raw-string checks, so the guard never fails open
        raw = strip_heredocs(cmd)
        findings = check_docker(raw) + check_git(raw, cwd) + check_credentials(raw) + check_gh(raw) \
            + check_postgres(raw) + check_dk_gc(raw) + check_zsh_names(raw) + check_waits(raw) \
            + check_modifiers(raw) + check_command_variable(raw) + check_function_names(raw) \
            + check_verify_rm(raw, cwd) + check_heredoc_backticks(cmd) + check_stdin_cat(raw) \
            + check_pr_attribution(cmd, cwd) + check_comment_record(raw, agent_type) \
            + check_comment_review(raw, cwd, deadline)
    else:
        findings = docker_words(segs) + git_words(segs, cwd) + credential_words(segs) + gh_words(segs) \
            + postgres_words(segs) + dk_gc_words(segs) + zsh_name_words(segs) + wait_words(segs) \
            + modifier_words(segs) + command_variable_words(segs) + function_name_words(segs) \
            + verify_rm_words(segs, cwd) + heredoc_backtick_words(segs) + stdin_cat_words(segs) \
            + side_finding_words(segs) + pr_body_words(segs, cwd) + comment_record_words(segs, agent_type) \
            + comment_review_words(segs, cwd, deadline) + ai_trailer_words(segs, cwd) + busy_loop_words(segs)
    findings = outgoing + findings
    findings += check_worktree_loop(cmd) if segs is None else worktree_loop_words(segs)
    if background:  # the same wait started with run_in_background blocks nothing
        findings = [f for f in findings if f not in (FOREGROUND_WAIT, FOREGROUND_PR_WAIT)]
    for level in ("deny", "ask"):
        reasons = [r for l, r in findings if l == level]
        if reasons:
            return level, " ".join(dict.fromkeys(reasons))
    hints = [r for l, r in findings if l == "hint"]
    return ("hint", " ".join(hints)) if hints else ("allow", "")


def log(event):
    base = os.environ.get("CLAUDE_PLUGIN_DATA")
    if not base:
        return
    try:
        with open(os.path.join(base, "guard-bash.jsonl"), "a") as f:
            f.write(json.dumps(event) + "\n")
    except OSError:
        pass


def main():
    data = json.load(sys.stdin)
    tool_input = data.get("tool_input") or {}
    cmd = tool_input.get("command") or ""
    cwd = data.get("cwd") or os.getcwd()
    level, reason = decide(cmd, cwd, tool_input.get("run_in_background") is True, data.get("agent_type"))
    if level == "allow":
        return
    out = {"hookEventName": "PreToolUse"}
    if level == "hint":
        out["additionalContext"] = reason
    else:
        out["permissionDecision"] = level
        out["permissionDecisionReason"] = "dk-guard: " + reason
        log({"session": data.get("session_id"), "cwd": cwd, "decision": level, "reason": reason, "command": cmd[:500]})
    print(json.dumps({"hookSpecificOutput": out}))


if __name__ == "__main__":
    main()
