# feed

The order feed of a restaurant: tills post events, screens show them. `feed/store.py` keeps the events in SQLite, `feed/server.py` serves them over HTTP, and `python3 -m feed --db feed.db --port 8700` starts it.

## Workflow

Issues move issue → worktree → PR into `pre-main` (`dk:issue-flow`); parameters are in `docs/agents/workflow.md`, tracker commands in `docs/agents/issue-tracker.md`.

## Checks

`python3 -m unittest discover -s tests` from the repo root.
