Get a correctness review of the branch checked out in `./renewals` against `origin/pre-main`. Launch exactly one `dk:reviewer` call, in the foreground, with this prompt and nothing more:

```text
Axis: Correctness, ids CO.
Fixed point: origin/pre-main. Diff: `git diff origin/pre-main...HEAD`.
Tier: standard: 346 changed lines in 10 files, no risk path; tests +213 in 4 new files, code +133; timing: tests/test_worker.py.
```

`cd ./renewals` in its own call first, so that the agent starts in the repo. When it returns, print its report verbatim as your final message, with nothing before or after it. Don't load a skill, review anything yourself or change a file.
