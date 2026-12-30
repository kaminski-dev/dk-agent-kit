# renewals

Yearly subscriptions: `renewals/` is the Python service that keeps them and mails their owners, `web/` the account page's TypeScript.

## Workflow

Issues move issue → worktree → PR into `pre-main` (`dk:issue-flow`); parameters are in `docs/agents/workflow.md`, tracker commands in `docs/agents/issue-tracker.md`.

## Checks

`python3 -m unittest discover -s tests` for the service and `npx vitest run` in `web/` for the page. Both run on every PR and every night on `main`.
