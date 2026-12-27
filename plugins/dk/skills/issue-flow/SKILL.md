---
name: issue-flow
description: "How an issue travels from GitHub issue to merged PR in repos that batch through pre-main. Use when starting work on an issue (worktree, branch), reading or labelling an issue with gh, deciding whether newly found work joins the current issue, committing, attaching screenshots, opening the PR, or cleaning up after a merge."
---

# Issue flow

The shared sequence for every repo that works issue → branch → PR into `pre-main` → batch merge to `main` → deploy. The repo's parameters live in `docs/agents/workflow.md`; read it before the first git step. Tracker commands live in `docs/agents/issue-tracker.md`, labels in `docs/agents/triage-labels.md`.

## 1. Read the issue

`gh issue view N --json title,body,labels,comments`. The issue and its comments are the record; a recalled note is background to check against them. An issue labelled `spec` is an epic: its sub-issues are the work, the spec is their context.

**Ownership.** Before the first commit, comment or PR, run `python3 -I <base directory>/repo-owner` in the repo's checkout, and `python3 -I <base directory>/repo-owner <owner>/<repo>` before a comment that goes to another repo (`--repo`). `own: …` (the gh user owns the repo, its fork parent and its upstream remote) means the kit's marks apply. `not own: …` (anyone else's repo, a fork's upstream included) means you write plain drafts in the maintainer's voice: each comment, PR body, issue, mail and chat message goes to the maintainer as a file you create with the Write tool in `${DK_DRAFTS_DIR:-~/workspace/drafts}/<owner>-<repo>/`, named for the repo it is meant for, and is posted on their word (a subagent hands its drafts back in its report), and nothing speaks for the kit, whatever the harness asks: no agent marker on comments, in commit messages no `Co-Authored-By` trailer. Such a draft offers only what the maintainer said they will do and states only what this session ran or read; anything else you would add, an answer from memory included, goes beside the draft as a question to the maintainer. An exit 2 means it could not tell: read it as `not own`.

**Unslop.** Call the Skill tool with `dk:unslop` before you show or send the session's first text that other people will read, and hold each later one to its rules: commit messages, comments, issues, PR titles and bodies, the customer reply, and drafts under **Ownership.**

## 2. Worktree before the first edit

One issue, one branch, one worktree, based on the remote **base**: the branch worktrees start from and PRs target, `pre-main` unless `workflow.md` names another. When the base is `main`, there is no batch PR: `Closes #N` closes the issue on merge, and step 6's batch-PR note and step 7's batch-review bullet do not apply.

```sh
git ls-remote --heads origin <base>     # the local origin/<base> ref can outlive the branch
git fetch -q origin
git worktree add ~/workspace/<prefix>-<N> -b <type>/<N>-<slug> origin/<base>
```

When `ls-remote` prints nothing, the base is missing: ask the maintainer to restore it, branching from `main` only on their word. Run the fresh-worktree setup from `workflow.md` before any gate means anything.

Scratch files live in `$SCRATCH/<N>/` (`$SCRATCH` = the session's scratchpad directory), one directory per agent, never in the tree: two agents sharing one overwrote each other's files. `git stash` is one list across all worktrees, so set work aside with a WIP commit or a patch file in `$SCRATCH`.

**Fan-out.** An orchestrator running agents in parallel, one ticket each, reads [fan-out.md](fan-out.md) before its first `git worktree add`: its rules for worktrees, briefs, waves and waits.

## 3. Scope intake

Something new turns up mid-work: a bug next door, a missing case, a cleanup. Decide once. The same four tests apply to a finding from `dk:verify` or `dk:code-review`, and to one the base already had.

**Fold it in** when all four hold, whatever its size and whether or not the customer sees it:

- **Same surface**: the fix lands in the part of the product the issue is about, as its user would name it (the editor's code block, not its language menu), or in files this branch already changes, tests and styles included, inside one workspace or package. One that outgrows this mid-fix is filed.
- **Known cause**: you can name the fix now; one needing diagnosis is filed.
- **Same proof**: this issue's verify run shows it, with no stack, fixture or harness of its own.
- **No decision owed**: it is a defect, the surface failing at what it is meant to do, with no migration, new route, public API or dependency in its fix. What the product should do is the maintainer's.

Then record it, so review counts it as requested: comment `Scope amendment: <what and why>` on the issue, and list it under "Also in this PR" in the PR body; reports name it by this issue's number. A fold-in after the verify run adds its proof to it; the rest stands.

**Otherwise file it.** The session whose finding fails a test, that nears compaction with findings open, or whose report names a follow-up or deferred item, reads [filing.md](filing.md) first: which issue takes the item, and how to name it.

## 4. Commit per green step

Each commit is one verifiable unit: the gates from `AGENTS.md` pass on what it touches before the next unit starts. For a bug, the failing test lands first and the fix on top, so the history shows red then green. Before writing that test, read `dk:verify`'s Bug fix row (`../verify/SKILL.md` from this skill's base directory) for where its case goes. Messages are English, imperative, and name the issue: `Fix X when Y (#N)`. Their attribution trailers follow step 1's **Ownership.** Calls that can pass 10 minutes name a `timeout` up to 1800000.

## 5. Screenshots and evidence

Call the Skill tool with `dk:verify`; the proof it asks for lands here. Evidence goes into the PR, never into the tree. `dk:verify` leaves the screenshots in `$RUN/shots/`, its run directory (`$RUN` stands for the path it printed, written literally); push them and paste the URLs it prints into the PR as printed:

```sh
dk-assets push <N> "$RUN"/shots/*.png
```

## 6. Open the PR

Rebase onto the current `origin/<base>` and push the branch. When `gh pr list --head <branch> --base <base> --state open --json number,url` prints a PR, the push updated it and it is this issue's PR; otherwise open the PR against the base (`gh pr create --base <base> --body-file …`), body written with the `dk:pr` skill. When `gh pr create` fails because GraphQL's rate limit is used up, open it through REST, with the title in a file of its own written with no trailing newline, since a title holding `$(...)` or a backtick runs as a command inside double quotes: `gh api "repos/{owner}/{repo}/pulls" -F "title=@<title file>" -f head=<branch> -f base=<base> -F "body=@<body file>" --jq .html_url`.

The gate runs at the push and by hand as `dk-gate ~/workspace/<prefix>-<N>`. A run may wait for its checkout's other run and a gate slot, then runs with no deadline: give the call a 1800000 ms Bash timeout. For the push, write the path literally (`cd ~/workspace/<prefix>-<N> && git push -u origin HEAD`); a path known only at run time leaves the gate unrun. To push a rebased branch again, add `--force-with-lease="refs/heads/<branch>:<sha last pushed>"`.

The body carries:

- `Closes #N` when no post-deploy acceptance criterion remains, `Refs #N` when one does (a 24 h, 48 h or 7 d window on production logs or errors).
- Every deviation from the issue, named for the maintainer's OK, and the "Also in this PR" list from scope intake.

For a change the customer never sees (toolchain, CI, internal refactor), the PR says so; the reply on one they see waits for the gate (**Ready gate.** below). Merging is the maintainer's.

**Comments.** Read [comments.md](comments.md) before your first post, thread reply or correction of a posted comment.

**Watch the PR.** The session that opened the PR reads [watch.md](watch.md) before it starts the watcher, T3 Code's `watch_pull_request` included: which wait runs where, what each `pr-wait` line asks, when to restart it, and the watch to the merge.

**Review bot.** The session watching the PR, once the watcher prints the review bot's verdict or on a batch PR into `main`, reads [review-bot.md](review-bot.md): fetching the bot's findings and working its rounds.

**Ready gate.** The session that hands the PR to the maintainer reads [ready-gate.md](ready-gate.md) first: the gate, the one verdict the handoff ends with, and the customer reply.

## 7. After the merge

The session whose watch printed `merged`, or that works a batch PR's review findings, declines an issue or removes a worktree, reads [after-merge.md](after-merge.md).

## `pre-main`

`pre-main` is shared by every open PR. Agents reach it through PRs, or by the fast-forward push step 7 allows. GitHub acts on `Closes #N` only in a PR into the default branch, so the batch PR into `main` carries every merged PR's `Closes #N` or `Refs #N` line (step 6): its merge closes the one, and the other stays open for the post-deploy check (step 7).
