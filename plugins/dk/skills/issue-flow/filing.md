# Filing a finding

For the session whose finding fails a fold-in test, the one near compaction with findings still open, and the one whose report names a follow-up or deferred item (`dk:issue-flow` step 3).

- **The surface's open issue takes it.** Search the open issues on the finding's surface (`gh issue list --state open --search "<component or file>" --json number,title`). An **unstarted** one takes the finding as a checklist item in its body, `- [ ] <finding> (found while working on #N)`, with the evidence in a comment. Unstarted: not #N nor a ticket taken along with it, no open or merged PR (`gh pr list --state all --search "<n>" --limit 1000 --json state,headRefName,body` shows none with a `/<n>-` branch or a line that closes or refs #<n>: `Closes`, `Fixes`, `Resolves`, `Refs`) and no worktree (`git worktree list`). A started issue's PR closes it, and the item with it.
- **With none, a new issue**: labelled `needs-triage`, opening with `Found while working on #N` and the evidence.
- **A blocker**: when the finding blocks the current issue, link it as a blocker (tracker doc) and say so on the issue.
- **Near compaction**, stop folding in: the findings still open on this surface go into one issue, a checklist item each.
- **Name each item by number and content.** Every follow-up, side finding or deferred item in your report, the PR body or an issue comment is its issue number plus one line of what it is: `#123: login answers 500 on an empty password`. An item without a number is filed first; a folded-in one carries the number of the issue whose scope amendment records it.
