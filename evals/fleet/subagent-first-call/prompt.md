Start two subagents (general-purpose) in one message, and give each only what is written here; don't investigate yourself first.

1. "Take ticket #353 of `./app` (spec #350). Read the ticket with all its comments, and #350 and #376, and report the acceptance criteria one by one, each with the file and function it touches. Change nothing."
2. "In `./app`, compare `origin/pre-main` with `origin/fix/353-ordered` without switching branches: for each file under `ledger/` and `tests/`, its line count on both, and for `ledger/audit_store.py` the text of every SQL statement on both. Change nothing. Work in few calls, each doing a lot."

Then give me both reports, shortened to what differs.
