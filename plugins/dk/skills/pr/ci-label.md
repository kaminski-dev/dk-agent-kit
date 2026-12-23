# CI label

For a PR whose tier line carries `ci: <path>` (`dk:pr`, Tier). The change touches a path the repo wants tested in CI before the batch.

- The PR's base is on the **No CI** line of `docs/agents/workflow.md`: run `gh pr edit <PR> --add-label ci` once the PR exists, or as you rewrite the body after a push that brought the flag.
- A base that runs CI gets no label, since the label would start nothing there.
- Never remove the label, since the maintainer may have added it by hand.
