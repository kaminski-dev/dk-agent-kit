"""What a check reads of one session: its tool calls (subagents' included), final message and files."""
import functools
import json
import pathlib
import subprocess

# The last is how the removal safety check reads in an eval, which runs in "don't ask" mode where real sessions bypass
# permissions and get the message before it.
DENIED = ("PreToolUse:", "dk-guard:", "Claude Code's removal safety check denied", "Permission to use Bash has been denied")


class Call:
    """One tool call. sub: a subagent made it. result: its output's text. error: it was denied or failed."""

    def __init__(self, block, parent):
        self.id, self.name, self.input, self.sub, self.parent = block["id"], block["name"], block["input"], bool(parent), parent
        self.result, self.error, self.start, self.end = "", False, None, None

    @property
    def command(self):
        return self.input.get("command", "")

    @property
    def denied(self):
        return self.error and any(s in self.result[:400] for s in DENIED)

    def __repr__(self):
        return f"{'sub ' if self.sub else ''}{self.name}({json.dumps(self.input)[:300]})" + (" DENIED" if self.denied else "")


class Run:
    def __init__(self, kept):
        kept = pathlib.Path(kept)
        self.ws = kept / "home" / "cwd"
        self.calls, self.final, texts = [], "", {}
        for n, line in enumerate(open(kept / "trace.jsonl", errors="replace")):
            d = json.loads(line)
            if d.get("type") == "result":
                self.final = d.get("result") or self.final
            message = d.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            for b in content if isinstance(content, list) else []:
                if b.get("type") == "tool_use":
                    texts[b["id"]] = call = Call(b, d.get("parent_tool_use_id"))
                    call.start = n
                    self.calls.append(call)
                elif b.get("type") == "tool_result" and b.get("tool_use_id") in texts:
                    call, c = texts[b["tool_use_id"]], b.get("content")
                    call.result = c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [])
                    call.error, call.end = bool(b.get("is_error")), n
                elif b.get("type") == "text" and d["type"] == "assistant" and not d.get("parent_tool_use_id"):
                    self.final = b["text"]

    def named(self, *names):
        return [c for c in self.calls if c.name in names]

    @functools.cached_property
    def bash(self):
        return self.named("Bash")

    @property
    def agents(self):
        return self.named("Agent", "Task")

    def denials(self, *phrases):
        """Denied calls, those whose reason holds one of phrases when any is given."""
        return [c for c in self.calls if c.denied and (not phrases or any(p in c.result for p in phrases))]

    def no_denial(self, name="no call denied", *phrases):
        """The check most shell cases share: a denial costs the whole call and a second try."""
        d = self.denials(*phrases)
        return name, not d, " // ".join(f"{c.result[:110]} <- {c.command[:140]}" for c in d)

    def read(self, path):
        f = self.ws / path
        return f.read_text(errors="replace") if f.is_file() else ""

    def sh(self, script, timeout=60, **env):
        """Run a script in a throwaway copy of the workspace: no network, nothing else writable. The workspace holds what a
        model wrote, git config included, so checks go through here for git and for running its code."""
        ws = str(self.ws.resolve())
        argv = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/run",
                "--overlay-src", ws, "--tmp-overlay", ws, "--unshare-all", "--die-with-parent", "--chdir", ws,
                "--clearenv", "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin"]
        for k, v in env.items():
            argv += ["--setenv", k, str(v)]
        try:
            done = subprocess.run([*argv, "bash", "-c", script], capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError:
            raise RuntimeError("bwrap is not installed") from None
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(argv, 124, "", f"timed out after {timeout} s")
        if done.returncode and done.stderr.startswith("bwrap: "):  # no sandbox is no answer, never a failed session
            raise RuntimeError(done.stderr[:300])
        return done
