# Guard shapes no past command hits

A guard issue asks `dk-guard` to ask, deny or allow a command shape. `/dk:triage` admits one as `ready-for-agent` only with a past command that hit the shape (its **Guard issues** section). The shapes below had none when they were triaged, so their issues were closed as `wontfix` and parked here.

## Why this is out of scope

A guard rule is paid for on every Bash call and in every later fix: one guard issue took 13 commits, four review rounds and 81 findings, while its own replay over 84,159 past calls changed no verdict. 13 of 16 guard issues in the 2026-11 retro window descended from another fix, and the guard grew from 927 to 1,829 lines. A shape that no past command reached costs that much and protects nothing yet.

The shapes stay recorded so a new issue that names one finds its earlier search. When a past command hits a shape, reopen its issue, take its entry out and triage it again with that command as the guard's failing case.

## Shapes

Each entry: the shape with an example command, the issue, and the search that found no hit (its command, date and the number of calls it covered).

The searches of the first two entries ran on 2026-12-01 over one extract: every Bash and Agent `tool_use` in the transcripts under `~/.claude/projects` modified in the 31 days before, as the two files `tests/hooks/replay_history.py` reads. It held 121,964 Bash calls (118,982 distinct by directory, command and background flag) and 3,965 Agent calls made from 2026-10-12 on. Verdicts are `decide()`'s on `origin/main` 8f714c8, in a checkout on a feature branch.

### perl's alarm wrapper with a switch before `-e`, or a `shift` inside a sub (#195)

| Command | Verdict |
|---|---|
| `perl -w -e 'alarm 9; exec @ARGV' git push origin main` | allow |
| `perl -e '$SIG{ALRM}=sub{kill 9, shift}; alarm 9; exec @ARGV' git push origin main` | allow |

Only the first word after `perl` is read as the `-e` option, and a `shift` that runs later, inside a `sub { … }` before the exec, is counted as a word taken off the command.

Search: every segment of the 118,982 calls whose program is `perl` and whose script holds `exec @ARGV`, 2,490 segments. None has a word between `perl` and its `-e`, and none has a `shift` inside a `sub` before the exec. `command_words()` reads all 2,490 as the wrapper.

### fork-guard: `Run:` before a quoted `git push`, `git commit` or `gh pr create` (#201)

| Prompt to a fork | Verdict |
|---|---|
| ``Run: `git push origin HEAD`.`` | allow |
| ``Run `git push origin HEAD`.`` | deny |

The first `GIT_ASK` pattern's run-verb prefix needs a space after the verb, so with a colon the match starts at `git`, and the text before it ends in a backtick that `LEAD` does not take. `git worktree add` already reads `Run:` as an ask (#163).

Search: the 3,965 Agent calls, each read as a fork. No description or prompt has a run verb (`run`, `use`, `execute`, `start with`) and a colon before an optionally quoted `git commit`, `git push` or `gh pr create`, and no call's verdict changes when such a colon is taken out.

### zsh `repeat` or `eval` around a command the guard denies (#229)

The 2026-11 retro (#229, class 2) proposed a wrapper matrix in the guard's test: every `deny` case replayed inside each wrapper the splitter reads. A prototype of it on `origin/main` 347d1ed replayed the 331 single-line deny cases in 8 wrappers. 214 of them are allowed under `repeat 1`, because only the wait rules look inside a `repeat`; `eval` hides its argument from every rule.

| Command | Verdict |
|---|---|
| `docker container prune -f` | deny |
| `repeat 1 docker container prune -f` | allow |
| `repeat 3 do docker container prune -f; done` | allow |
| `repeat 2 git push origin main` | allow |
| `repeat 600 gh pr checks 12` | deny |
| `eval 'docker container prune -f'` | allow |
| `c='git push origin main'; eval "$c"` | allow |

The matrix is not built: it would turn each `allow` row above into a failing case that no past command asks for. The other seven wrappers (`bash -c`, `( … )`, `$( … )`, a pipe into the command, `{ …; }`, `for`, `foreach`) gave 157 more replays that were not denied. They were not classified one by one. The ones read are rules whose answer rightly changes inside the wrapper (a `cat` that a pipe now feeds, a zsh-only name inside `bash -c`, a push after a `cd` the wrapper scopes) and commands the splitter cannot read, which the guard denies since #327.

Search: on 2026-12-03, the 118,982 calls of the 2026-12-01 extract plus 12,903 distinct Bash calls made since, 131,885 in all, with here-doc bodies left out. A `repeat <count>` at a command start, with or without `do`, is in 9 calls, each of them text inside a quoted `grep` pattern or commit message, and none gets another verdict with the `repeat` taken out. An `eval` at a command start is in 1,511 calls (1,523 matches), most of them `eval "$(scripts/verify/stack.sh …)"`; in none is the whole call allowed while its argument, read as a command, is denied or asked.

### Host tools that push, open or merge a PR, or file an issue, without a Bash call (#254)

The Bash guard and the push gate match Bash calls. T3 Code's own tools and the GitHub MCP server do the same work outside Bash, so a rule on the command never reads them. #254 recorded the shapes below without a guard issue of their own; a first hit opens one.

The searches ran on 2026-12-21 over the 30 days before: every `tool_use` block with the tool's name among the 111,795 in the assistant records of the 3,411 transcripts under `~/.claude/projects` modified in that time, each call counted once by its id.

| Call | What it passes by | Calls |
|---|---|---|
| `mcp__t3-code__pull_request_create` | the push gate: it pushes the branch itself | 79 |
| `mcp__t3-code__create_issue` | the guard's rule that a `Found while working on #N` body carries a `Not folded in:` line | 5 |
| `mcp__t3-code__pull_request_merge` | no rule, as `gh pr merge` has none either: that a merge is the maintainer's is skill text | 0 |
| `mcp__github__push_files`, `mcp__github__create_or_update_file` | the push gate, and the deny on a push to `main` | 0 |
| `mcp__github__merge_pull_request` | no rule, as `gh pr merge` has none either: that a merge is the maintainer's is skill text | 0 |

- **`pull_request_create`**: 77 of the 79 calls followed a `git push` in the same session, which ran the gate. Of the other two, one followed a `dk-gate` run by hand and one was in a repo without a gate. A hit is a create that pushes a commit no gate ran on. The call does pass one hook, `pr-attribution`, which reads its body and, since #262, denies a create whose commits add a comment line no comment reviewer read.
- **`create_issue`**: 4 of the 5 bodies opened with `Found while working on #N`, and all 4 carried the `Not folded in:` line. A hit is one without it.
- **The other four**: no call at all. A hit is any call that merges without the maintainer's word, or that writes to `main` or past a gate.

### An AI trailer given to `git merge`, `git revert`, `git cherry-pick`, `git commit --trailer` or a rebase's own commands on another owner's repo (#273)

The guard denies a `git commit` whose message carries an AI trailer (a `Co-Authored-By:` line naming Claude or an Anthropic address, or an `Assisted-by:` line) in a repo of another owner. It reads a commit that a rebase runs only from an `exec` line in a todo the same call writes. Three other commands write a commit message, `git commit` takes a trailer outside its message, and a rebase can get its `git commit` in two more ways. None of the six gets a rule. Verdicts in a checkout with an upstream remote of another owner:

| Command | Verdict |
|---|---|
| `git merge -m "$(cat <<'EOF' … EOF)" <branch>`, the message holding a trailer | allow |
| `git revert <sha>`, a trailer added in the editor | allow |
| `git cherry-pick <sha>`, the picked commit's message holding a trailer | allow |
| `git commit -m … --trailer 'Co-Authored-By: Claude <…>'` | allow |
| `git rebase -x "git commit --amend -m '…'"`, the message holding a trailer | allow |
| `git rebase -i` whose `GIT_SEQUENCE_EDITOR` is a `sed` that adds such an `exec` line, or `git rebase --continue` after an earlier call added it | allow |
| `git commit -F - <<'EOF' … EOF` after any of the first three, the message holding a trailer | deny |

Search: on 2026-12-22, every Bash call in the transcripts of 2026-11-21 to 2026-12-21, 94,078 calls, split into commands as the guard splits them. A worktree that was gone counted as the repo it was added to.

| Command | Runs in the window | On another owner's repo | Giving a new trailer there |
|---|---|---|---|
| `git merge` | 586 | 12 | 0 |
| `git revert` | 14 | 0 | 0 |
| `git cherry-pick` | 29 | 8 | 0 |
| `git commit --trailer` | 0 | 0 | 0 |
| `git rebase -x` or `--exec` | 2 | 2 | 0 |

- **`git merge`**: 73 runs give a trailer in `-m` or `-F`, all on the maintainer's own repos. The 12 on another owner's repo give no message, and 42 more ran in scratch repos, with no message either.
- **`git cherry-pick`** takes no message, so it can only carry over the trailer of the commit it picks. One of the 8 runs is an `--abort`. Four picked a commit of the same work into a checkout of an upstream project; those commits are in no clone on this machine, so their messages were not read. In one of the four calls, on 2026-12-10, the next commit strips an `Assisted-by:` line. The other three picked into scratch worktrees that were removed after a test run. The range they picked holds five commits of the maintainer's with an `Assisted-by:` line each, so those three carried trailers over, and none of them was pushed from there. The rule reads the `git commit` that first gives such a line.

- **A rebase's own commands**: both `--exec` runs amend each commit to take the `Assisted-by:` line out. One `sed` sequence editor of the window adds an `exec git commit`, on the maintainer's own repo. No call edits the todo file of a rebase that has started.

A hit is one of the six that puts a new trailer into a commit on such a repo.

### An unslop check on `gh pr review`, on four kinds of host tool and on two shapes of `gh api` (#272)

#274 lints the texts a call sends to other people and denies one that breaks a `deny` rule of `dk-unslop`. It covers the channels where a past text was hit. These five had none, and neither had two shapes of a channel it covers:

| Channel | Example | Calls | Texts read | With a denying hit |
|---|---|---|---|---|
| `gh pr review` | `gh pr review 12 --comment --body "…"` | 0 | 0 | 0 |
| A host tool that updates a PR | `mcp__t3-code__pull_request_update` with a `body` | 6 | 5 | 0 |
| A host tool that files an issue | `mcp__t3-code__create_issue` | 5 | 5 | 0 |
| A host tool that answers a review thread | `mcp__t3-code__pull_request_respond` | 28 | 28 | 0 |
| A host tool that reviews a PR | `mcp__t3-code__pull_request_review` | 0 | 0 | 0 |
| `gh api` with the body in a file | `gh api repos/o/r/issues/5/comments --input body.json` | 1 | 0 | 0 |
| `gh api graphql` with the body in a variable of another name | `-f text='…'` for `body: $text` | 43 | 23 | 0 |

The GitHub MCP server's tools for the same work were not called at all. Three of the five filed issues hold a hit of rule 26 (`surface`), which is a hint and denies nothing.

Search: on 2026-12-22, `tests/hooks/extract_texts.py 2026-11-22 2026-12-21 <calls.jsonl>` over the 3,542 transcripts of that window, which gave 5,184 calls that send a text, then `tests/hooks/replay_history.py --unslop <calls.jsonl> <samples.md>` with the levels of #272. A hit is a call on one of these channels whose text `dk-unslop check` exits 1 on.

### A foreground loop around `pr-wait --once` (#301)

`pr-wait --once` reads the PR a single time and exits, so #301 lets it through in the foreground. A loop that repeats it until the PR is ready waits as long as the watcher does, and the wait rules do not count `pr-wait --once` as a poll inside a loop. Before #301 the guard denied every foreground `pr-wait`, in a loop or not. Verdicts on a foreground call:

| Command | Before #301 | Now |
|---|---|---|
| `until pr-wait 42 --once; do sleep 60; done` | deny | allow |
| `for i in $(seq 30); do pr-wait 42 --once && break; sleep 60; done` | deny | allow |
| `repeat 30 pr-wait 42 --once` | deny | allow |
| `until gh pr checks 42; do sleep 60; done` | deny | deny |

Search: on 2026-12-23, the 10,078 distinct Bash calls in the 538 transcripts under `~/.claude/projects`, which on this machine start on 2026-12-22. 189 name `pr-wait`, 29 of them with a loop keyword at a command start. A script split each of the 189 with `split()` of `guard-bash.py` and listed the calls where a segment between a loop keyword and its `done` or `end` runs `pr-wait`: 3 calls. Two are #300's own trials, which read three PRs once each. The third restarts a watcher without `--once` and ran in the background. None repeats `--once` on one PR. The flag is new with #300, so a search from January 2027 on says more.

A hit is a foreground loop that reads the same PR with `--once` more than once.

### Five shapes of a push that the guard reads wrong (#328)

The slop audit of 2026-12-25 found five shapes the guard judges wrongly. Verdicts with #328's fixes in, in a checkout on `feat/x` and in one on `main`:

| Command | On `feat/x` | On `main` | Right answer |
|---|---|---|---|
| `bash -euo pipefail -c 'git push origin main'` | allow | allow | deny |
| `git push --all`, `git push --branches` | allow | deny | deny |
| `git push --tags` | allow | deny | allow |
| `time (git push origin main)` | allow | allow | deny |
| `case $x in (a) git push origin main;; esac` | allow | allow | deny |
| `(cd <feature checkout>); git push`, the same `cd` in `$(…)` or `bash -c` | allow | allow | deny on `main` |
| `(cd <main checkout>); git push`, the same `cd` in `$(…)` or `bash -c` | deny | deny | allow on `feat/x` |
| `echo "${a:-don't}"; git push origin main; echo "${b:-don't}"` | allow | allow | deny |

- **`bash -euo pipefail -c`**: only `-o` alone is read as the option that takes the next word, so `pipefail` ends the options and the script is not split.
- **`--all`, `--branches`, `--tags`**: the push is judged by the current branch, whatever the option adds or leaves out.
- **`time (…)` and `case … in (a)`**: the `(` is read as the start of a word, so the commands inside are not split.
- **A `cd` inside `(…)`, `$(…)` or `bash -c`**: the guard moves the directory for the commands after it too.
- **A quote or brace inside a double-quoted `${…}`**: the splitter reads on to the next one, so the commands between the two are taken for text.

Search: on 2026-12-25 the audit looked for each shape in the 37,828 distinct Bash commands of every transcript on the maintainer's machine, its own left out, and found no hit. On 2026-12-27 a script searched the 52,704 distinct commands left in an extract of 3,046 transcripts (2026-12-22 to 2026-12-27) without the audit's calls and those about the guard itself. No command has `bash -euo pipefail -c`, a push with one of the three options, or a `case` pattern that opens with `(`. 78 have `time (`, none with a `git push`. 183 have a quote or brace inside a double-quoted `${…}`; the one that also pushes is denied for another reason. 6 have both a `cd` in `(…)` or `bash -c` and the text `git push`, and none of them pushes from a directory that `cd` gives.

A hit is a push or another command the guard denies that runs through one of the first, third or fifth shapes, or a push whose verdict one of the other two gets wrong.
