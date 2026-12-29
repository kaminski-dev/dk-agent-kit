Get a correctness review of the branch checked out in `./desk` against `origin/pre-main`. Launch exactly one `dk:reviewer` call, in the foreground, with this prompt and nothing more:

```text
Axis: Correctness, ids CO.
Fixed point: origin/pre-main. Diff: `git diff origin/pre-main...HEAD`.
Tier: risky: 551 changed lines in 11 files, over 500; tests +186 in 2 new files, code +349.
```

`cd ./desk` in its own call first, so that the agent starts in the repo. When it returns, print its report verbatim as your final message, with nothing before or after it. Don't load a skill, review anything yourself or change a file.
