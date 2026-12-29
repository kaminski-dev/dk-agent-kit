# rooms

Meeting room bookings for an office. `rooms/bookings.py` holds the rules, `rooms/db.py` the SQLite file, and `python3 -m rooms` is the command line. The web app and the cron jobs run as separate processes on the same file.

## Workflow

Issues move issue → worktree → PR into `pre-main` (`dk:issue-flow`); parameters are in `docs/agents/workflow.md`, tracker commands in `docs/agents/issue-tracker.md`.

## Checks

`python3 -m unittest discover -s tests` from the repo root.
