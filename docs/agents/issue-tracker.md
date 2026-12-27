# Issue tracker: GitHub

Issues, specs and PRs for this repo live on GitHub (`kaminski-dev/dk-agent-kit`, also set as `GH_REPO` in `.claude/settings.json`). Use `gh`, always with `--json` for reads: plain output drops fields when piped.

## Issues

- **Read**: `gh issue view N --json number,title,body,labels,comments,state`.
- **List**: `gh issue list --state open --label <label> --limit 1000 --json number,title,labels`. Same files or area: add `--search "<term>"`.
- **Ready** (first cut): `gh issue list --state open --label ready-for-agent --search "-is:blocked" --limit 1000 --json number,title,labels,body`. `is:blocked` counts only open native blockers; GitHub does not document it, and it was checked by hand on 2026-11-02. `/dk:triage` also leaves out an issue whose body names an open blocker, on a `Blocked by: #n` line or under a `## Blocked by` heading.
- **Create**: `gh issue create --title "…" --body-file <file> --label <label>`.
- **Comment**: `gh issue comment N --body-file <file>`.
- **Labels**: `gh issue edit N --add-label <a> --remove-label <b>`.
- **Close**: comment with `gh issue comment N --body-file <file>`, then `gh issue close N`, since on an already-closed issue `gh issue close` drops its `--comment` and still exits 0; declined work also gets `wontfix`.

## Epics and links

- **Spec (epic)**: an issue labelled `spec`. Its tickets are sub-issues: `gh issue create --parent <spec> …`, or `gh issue edit <spec> --add-sub-issue <child>`.
- **Blocking**: native dependencies. With `gh` 2.94+, `gh issue create --blocked-by <n>,<n> …` or `gh issue edit <child> --add-blocked-by <blocker>`. Older `gh`: `gh api --method POST repos/kaminski-dev/dk-agent-kit/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`, where the database id is `gh api repos/kaminski-dev/dk-agent-kit/issues/<n> --jq .id`. Read an issue's blockers with `gh api --paginate repos/kaminski-dev/dk-agent-kit/issues/<n>/dependencies/blocked_by --jq '.[] | "#\(.number) \(.state)"'`. Without native dependencies, a `Blocked by: #n` line at the top of the body.
- **Scope amendment**: a comment on the issue starting `Scope amendment:` records work folded into the current PR; the PR lists it under "Also in this PR".

## Pull requests

- **Read**: `gh pr view N --json title,body,comments,reviews,files` and `gh pr diff N`.
- **Create**: `gh pr create --base main --body-file <file>`.
- PRs are triaged only when the maintainer names one.

## Agents

Background sub-agents report back through a notification; wait for it instead of polling their output.
