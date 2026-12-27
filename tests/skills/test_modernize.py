#!/usr/bin/env python3
import pathlib
import re
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _skills import errors, finish, frontmatter, names, skills

# A stale PR is judged as an idea before its branch is rebased, and only a leased push updates it (#123).
text = skills["modernize"].read_text()
if frontmatter(skills["modernize"]).get("disable-model-invocation") != "true":
    errors.append("skills/modernize: must be user-invoked (disable-model-invocation: true)")
names("skills/modernize: does not name", text, (
    ("the base read from workflow.md", r"base.*`docs/agents/workflow\.md`"),
    ("the worktree from dk:issue-flow step 2", r"`dk:issue-flow` step 2"),
    ("the series compared with git range-diff", r"git range-diff"),
    ("the push leased to the observed remote head, every ref quoted",
     r'git push --force-with-lease="refs/heads/<branch>:<observed sha>" origin "HEAD:refs/heads/<branch>"'),
    ("the branch checked before any shell use, stopping when it fails",
     r'`git check-ref-format --branch "<branch>"`[^.]*stop.*?`git ls-remote origin "refs/heads/<branch>"`'),
    # Git accepts `$`, backticks and `"` in a branch name, which double quotes still expand.
    ("the branch limited to letters, digits, '.', '_', '-' and '/' before any shell use",
     r"only letters, digits, `\.`, `_`, `-` and `/`"),
    ("a base mismatch stopping before any change to the branch, until the user's word",
     r"`baseRefName` differs stops here, before any change to its branch[^.]*only on the user's word"),
    ("a fork PR's head fetched read-only from refs/pull", r"`git fetch -q origin pull/<PR>/head`"),
    ("items 2 to 5 run inside the chosen worktree", r"Items 2 to 5 run inside that worktree"),
    ("a fork PR stopping before step 4", r"`isCrossRepository` is true[^.]*stop before step 4"),
    ("a PR that is not open stopping before any change", r"`state` is not `OPEN` stops here"),
    ("the PR number checked as digits before the first command", r"`<PR>` is the PR's number, digits only"),
    ("the search term kept free of shell syntax", r"`<term>`[^.]*none of"),
    ("the base checked like the branch before any shell use", r"`<base>` passes the same two checks"),
    ("the push from the path item 1 chose, -modernize included", r"`~/workspace/<prefix>-<N>-modernize`, written literally"
                                                                  r".*cd <that path> && git push"),
), re.S)
for span in re.findall(r"`(git [^`]*)`", text):
    for token in span.split():
        if "<base>" in token and not token.startswith('"'):
            errors.append(f"skills/modernize: `{span}` leaves `<base>` unquoted")
if re.search(r"--force-with-lease(?!=)", text):
    errors.append("skills/modernize: a bare --force-with-lease leases against whatever the last fetch saw; "
                  "name the branch and the observed sha")

finish("dk:modernize")
