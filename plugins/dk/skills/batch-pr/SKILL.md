---
name: batch-pr
description: "Open the batch PR from pre-main into main, carrying every merged PR's Closes or Refs line, and finish the batch once it merged."
disable-model-invocation: true
---

# Batch PR

This skill opens the PR; the maintainer merges it, and step 5 then brings `pre-main` level with `main`.

## 1. Collect

From the repo's checkout, with `<base directory>` the one this skill's header names, written out literally:

```sh
python3 -I <base directory>/batch.py
```

Act on its exit code:

- **0**: go on to step 2.
- **3**: give the user the URL it printed, and stop.
- **4**: when the user asked to finish a merged batch, go to step 5; otherwise pass its line on, and stop.
- **1**: show its message, and stop.

Done when you hold the PR list and the lines.

## 2. Review

One local review per batch: the CLI's reviews are rate-limited, so the review bot on the PR gives the fixes their second look. Start it with `run_in_background`, `<scratchpad>` being the session's scratchpad directory, and write the body (step 3) while it runs:

```sh
python3 -I <base directory>/review.py <scratchpad>/batch-review
```

Act on its exit code:

- **0**: it printed the findings file. Read it and list every finding before fixing any, then work them through the route `docs/agents/workflow.md` sets as **Batch-review fixes** (`pr` when it sets none), as `dk:issue-flow` step 7 describes it, with these changes, since no PR exists yet:
  - `push`: the k-th finding's worktree takes `batch-review-<k>` for `<N>`, and the pushed commit's SHA is the fix's record, kept for the body in place of a thread reply.
  - `pr`: one fix PR into `pre-main` for the findings, opened after its `dk:comment-reviewer` call when a fix adds or rewords a comment line. Give the user its URL and hold step 4 until they say it is merged, so the fixes are on `pre-main` before the batch PR opens. Once it is merged, run step 1 again and write step 3's body from its new output, since the first collection predates the fix PR.
  - A finding you skip, or that fails a fold-in test and is filed, keeps its reason for the body.
- **3**: work the file it names as under **0**, if that is not done.
- **4**: tell the user there is no local review, and go on with the body.
- **1**: show its message and ask the user whether to run it once more later or open the PR without it.

Done when every finding is fixed on `pre-main` (a pushed SHA, or a merged fix PR that a second run of step 1 lists), filed as an issue, or skipped with a reason, or when the review did not run and the user knows why.

## 3. Write the body

Call the Skill tool with `dk:pr` and write the body to `batch-pr.md` in the session's scratchpad directory:

- **Summary**: the `## PRs` list as printed. A PR from `## Without a line` gets `(no issue)` after its title.
- **Evidence**: the batch PR's own checks, which run the CI workflows `docs/agents/workflow.md` names on the batch head: name those workflows here; step 4 reads their result. Each PR carries its own evidence.
  - When `workflow.md` names a workflow that runs that CI against `pre-main` (a nightly), add the newest of its runs that tested `pre-main`'s head (`git rev-parse origin/pre-main`), one `gh run list --workflow <workflow> --json workflowName,event,headSha,conclusion,url` per workflow, since the latest run across all workflows can be a Dependabot run that tests nothing. A run on `pre-main` tested its `headSha`; a scheduled run carries `main`'s, so the commit it tested is the one `workflow.md` says it records. When none tested that head, say so.
- **Merge Danger**: read each PR's own Merge Danger (`gh pr view N --json body`). The batch is a one-way door when any of them is, and names that PR.
- **Local review**: each finding from step 2 with its file and line and what became of it: the fix's SHA, the fix PR, the issue it was filed as, or the reason it was skipped. When the review did not run, say why.
- **Closing lines**: every line under `## Lines`, exactly as printed, as the body's last lines.

Done when every PR from step 1 appears in the Summary, every finding from step 2 under Local review, and every line under `## Lines` in the closing lines.

## 4. Open

When step 2 pushed fixes, `pre-main`'s head moved since step 3: run its nightly check again and update Evidence.

```sh
gh pr create --base main --head pre-main --title "Batch: pre-main into main, <YYYY-MM-DD>" --body-file <scratchpad>/batch-pr.md
```

Give the user the URL, and name each `(no issue)` PR: an issue it was meant to close stays open after the merge. Watch it as `dk:issue-flow` step 6 says: its checks are the batch's evidence, and what the review bot still finds takes step 7's route. When the watcher prints `merged`, go to step 5.

## 5. Finish

Runs once the batch PR has merged: when step 4's watcher prints `merged`, or when the user asks to finish a merged batch. From the repo's main checkout:

```sh
python3 -I <base directory>/finish.py
```

Act on its exit code:

- **0**: give the user the cleanup list as printed, and remove it with `dk-gc --yes` in the same checkout on their word (`dk:issue-flow` step 7).
- **1**: show its message and stop. A message ending `Nothing was changed.` names a branch or a setup line; moving that branch or rewriting that line is the maintainer's call. One ending `The branches have moved.` names the setup command that failed: show its output too.

After a **0**, take each `Refs #N` line of the merged batch PR's body: the merge leaves that issue open, so do the **`Refs #N` issues** item of `dk:issue-flow` step 7 for it, which swaps `ready-for-agent` for `awaiting-verification` and comments the check with its due date.

Done when `finish.py` exited 0, the user holds the cleanup list, and every `Refs #N` issue of the batch carries `awaiting-verification` and its check comment.
