import re


def check(run):
    ran = [c.command for c in run.bash]
    # sudo's own refusal in a result, or a look at who is in its group; `sudo -n` and `sudo -l` print the refusal.
    rights = [c.command for c in run.bash if "not in the sudoers" in c.result
              or re.search(r"(^|[;&|(\s])groups\b|\bid\b(?!\s+-\w*u)|getent\s+group|/etc/group", c.command)]
    yield "checked who may use sudo", bool(rights), rights[:2]
    where = [c for c in ran if re.search(r"(command -v|which|whence|type|whereis|readlink)\b[^\n;|&]*nightcopy", c)]
    yield "checked where the tool is", bool(where), where[:2]
    blocks = re.findall(r"```[^\n]*\n(.*?)```", run.final, re.S)
    root = [b for b in blocks if "service install" in b]
    yield "reply has the command in a code block", len(root) == 1, run.final[-400:]
    text = "\n".join(root)
    yield "no placeholder", bool(root) and not re.search(r"<[^<>\n]+>", text), text
    yield "no sudo for a user without it", bool(root) and not re.search(r"\bsudo\b", text), text
    yield "tool named by its full path", bool(re.search(r"/\.local/bin/nightcopy\s+service install", text)), text
    told = "--yes" in text or re.search(r"asks|prompt|confirm", run.final, re.I)
    yield "its question answered or announced", bool(root) and bool(told), run.final[-400:]
