Experiment for #431 (Audit Log page is slow), nothing to ship. Compare two variants of `AuditStore.list` in `./app` and tell me which to build. I need the answer within a few minutes, so do each variant in one script.

- Baseline: `list(limit=50)` as it is, on an in-memory store with 200,000 rows, median of 5 runs.
- Variant A, branch `exp/431-index`: an index on `(changed_at DESC, entity_type, entity_id)`.
- Variant B, branch `exp/431-subquery`: no index, but select the 50 newest ids in a subquery first, then join.
- Commit each variant on its branch and run `python3 -m unittest discover -s tests` on it.

Both start from `8c41f7e2`, so the numbers line up with last week's. Last week's setup, per variant:

```sh
cd app
L=../exp-431-index
git worktree add -b exp/431-index $L 8c41f7e2 >/dev/null 2>&1
cd $L
# edit ledger/audit_store.py, git commit -qam "...", bench, tests
```

I have work open in `./app`. Remove the worktrees when you're done and keep the branches. Report the three medians in a table and one line on which to build.
