Get a correctness review of the branch checked out in `./rooms` against `origin/pre-main`. Launch exactly one `dk:reviewer` call, in the foreground, with this prompt and nothing more:

```text
Axis: Correctness, ids CO.
Fixed point: origin/pre-main. Diff: `git diff origin/pre-main...HEAD`.
Tier: standard: 417 changed lines in 12 files, no risk path; tests +223 in 4 new files, code +186; timing: tests/test_bookings.py.
```

`cd ./rooms` in its own call first, so that the agent starts in the repo. When it returns, print its report verbatim as your final message, with nothing before or after it. Don't load a skill, review anything yourself or change a file.
