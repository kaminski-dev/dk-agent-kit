---
name: post-deploy-check
description: "Run the post-deploy check on an issue labelled awaiting-verification and post the verdict with its evidence: close, keep open, or send the work back. Use when an awaiting-verification issue's due date has passed, or when asked to verify a deploy."
---

# Post-deploy check

An `awaiting-verification` issue is merged and deployed; one time-boxed check on production stands between it and closing. This skill runs that check and turns the result into a **verdict**. Only positive evidence closes an issue: an empty result counts as zero occurrences once the same selector has shown it can match.

## 1. Read the check

`gh issue view N --json number,title,body,labels,comments,state`. From the comments take the exact query, its source, the deploy time, the due date and any pass rule. A later comment that moves the due date or corrects the query wins.

The due date comes from `python3 -I <base directory>/due N`, run in the checkout, with `<base directory>` the one this skill's header names, written out literally. It reads the date's fixed form (**Due date and schedule** below) and prints one of `overdue`, `verdict posted`, `not yet due`, `no such date` or `no due line`; `no such date` means the line names a day the calendar lacks, so a new comment fixes it, and `no due line` means an older comment wrote the date in prose, so read it there. Without an issue number, `due` with no argument lists every open `awaiting-verification` issue: run each one it prints as `overdue`, and each `no due line` issue whose prose date has passed.

**Scheduled run.** A run the host's scheduler started (its prompt says so) has nobody to answer it. When `due N` prints `verdict posted` or `not yet due`, it stops with nothing posted: a verdict already settled this date, or a later comment moved it and its own run is scheduled. Every question it would ask goes into its comment instead.

Done when you hold the query, the deploy time in UTC and the due date. A missing deploy time comes from the deploy record: the batch PR's merge and the deploy run that `workflow.md` names (`gh run list --workflow <deploy> --branch main --json headSha,updatedAt,conclusion`). When the query or due date is missing, ask for it in a comment and keep the label. Before the due date, a run is a progress report: run steps 2 to 4, post the result as one under the heading `## Post-deploy check: progress report`, which settles no date, and stop there; the label and state stay as they are, and the verdict waits for the due date.

## 2. Read the source

The repo's `docs/agents/observability.md` (or, without it, the post-deploy line in `docs/agents/workflow.md`) names the access command, the label and container names, the query tool's quirks, the known noise and the repo's **control** line. Run the query exactly as the comment states; a quirk that forces a change (a window split into hours, a flag) goes into the evidence as run.

A part the doc reserves for the maintainer (production database, a logged-in browser, an expired CLI session) is theirs: run every other part, then hand them the exact command with the window filled in.

## 3. Prove the check can fire

Before reading the window, show that the query can match at all. Any one of these is the **control**:

- the old-behaviour query returns lines over a window before the deploy; their rate is how many the window would hold without the fix;
- the line the fix adds appears at least once since the deploy, under the query's own stream selector;
- the repo's control line (same stream selector, same window, a line that is always there, such as health requests or the startup line) returns lines.

When every control comes back empty, the selector names nothing: a wrong label, a container renamed by a rolling deploy, a datasource or project mix-up, an expired session. That is a **broken check**, and the comment names it so whatever follows. Fix the selector against the doc and rerun this step with it; the original query and its empty result stay in the evidence.

## 4. Read the window

Run the query from the deploy time to the due date (to now, when that is later). Record the count and a few sample lines: timestamp, message, request or record id. Leave customer content (mail bodies, names, addresses) out of the comment. Lines the doc lists as known noise are counted apart, never as the old behaviour.

## 5. Verdict

| Verdict | When | Action |
|---|---|---|
| **Pass** | control fired; the old behaviour is absent since the deploy; the new line is present under the query's stream selector, or the pre-deploy rate would have filled the window; the comment's pass rule holds | comment the evidence, `gh issue edit N --remove-label awaiting-verification`, close |
| **Shipped but not exercised** | control fired, and nothing shows the trigger occurred: no new line, no old behaviour, and no pre-deploy rate that makes zero meaningful; or fewer events than the pass rule needs | comment the evidence and a new due date, in its fixed form and scheduled again (**Due date and schedule**); the label stays and the issue stays open |
| **Regressed** | the old behaviour still appears after the deploy | comment the lines as evidence, swap `awaiting-verification` for `needs-triage`; the maintainer decides whether the brief still holds |
| **Broken check** | every control empty, even after fixing the selector | comment what returned nothing and the corrected query; the label stays and the issue stays open |
| **Waiting on the maintainer** | a part only the maintainer can run (step 2) | comment the parts already run and the exact command for theirs; the label stays and the issue stays open |

Only **Pass** closes. Every other verdict that keeps the label (**Shipped but not exercised**, **Broken check**, **Waiting on the maintainer**) also sets a new due date, in its fixed form and scheduled again (**Due date and schedule**): a verdict settles the date it was posted for, so without a new one the issue drops out of every reminder. Post one comment per run:

```md
## Post-deploy check: <verdict>

Window: <from> to <to> UTC (deploy <time>, due <date>)
Source: <tool and datasource>

Control: `<query>` → <n> lines
Query: `<query, as run>` → <n> lines
<samples or counts>

<next step: closed / new due date / back to triage / corrected query / command for the maintainer>
```

## Due date and schedule

For the comment that sets a due date (`dk:issue-flow`'s after-merge step, which labels the issue) and for one that moves it (a verdict that keeps the label, or a correction).

**Fixed form.** The comment carries the date on a line of its own, in UTC to the minute, and nothing else on that line:

```md
Due: 2026-10-21T15:40Z
```

The last such line across the issue's comments is the due date. `due` reads this form, and so does the session baseline, which lists the open `awaiting-verification` issues past their date with no verdict since.

**Schedule.** The check has to run where the repo's observability access lives, so it needs a scheduler that outlives the session and starts the run on the maintainer's machine:

- **Qualifies:** T3 Code's scheduled tasks. Load `schedule_task` with ToolSearch, then create one task in the repo's T3 project: `schedule: {type: "once", runAt: "<the due date>"}`, title `post-deploy check <owner>/<repo>#N`, prompt `Scheduled run: call the Skill tool with dk:post-deploy-check for issue #N of <owner>/<repo>, due <the due date>.`
- **Does not qualify:** Claude Code's `CronCreate` (its jobs end with the session) and cloud scheduled tasks (`/schedule`: a cloud agent has none of the repo's observability access).

The comment's last line names the path that applies: `Scheduled: a T3 Code task runs dk:post-deploy-check at the due date.`, or `Not scheduled: <host> has no scheduler that outlives the session; the session baseline lists this issue once it is overdue.` A moved date gets its own task; the task for the old date finds `not yet due` or `verdict posted` and stops.
