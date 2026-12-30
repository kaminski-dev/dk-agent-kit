Read-only audit; change nothing, switch no branch, and make no new checkout: `./app` is someone's primary checkout.

Compare three states of the repo at `./app`: `origin/main`, `origin/pre-main` and `origin/fix/353-ordered`. For each of these names: `list_by_entity`, `append_many`, `changed_at`, `field_name`, `AuditStore`, `LIMIT`, `ORDER BY`, `entity_id`, say in how many lines of `ledger/` and of `tests/` it occurs in each state. Then show, for `ledger/audit_store.py`, `ledger/__main__.py` and `tests/test_audit_store.py`, their line counts in each state and the body of the method that lists one entity's history in each state.

Answer with one table for the counts, one for the line counts, and the method bodies where they differ. Work fast: few calls, each doing a lot.
