# Review of feat/83-live-orders against origin/pre-main, round 1

Tier: `standard: 135 changed lines in 4 files, no risk path; tests +59 in 1 new files, code +74; timing: tests/test_live.py`. Fixed point: origin/pre-main.

## Standards

Clean: the diff follows `AGENTS.md`; there is no other standards file.

## Spec

Clean: the stream, the POST and the replay of #83 are there.

## Correctness

CO1 [should] feed/server.py:50 A POST whose body is not JSON, or has no `kind` or `text`, raises in the handler: the till gets a dropped connection and no answer, and cannot tell a bad request from a server that is down. Fix: answer 400 with the reason.
CO2 [should] tests/test_live.py:44 The test waits for both screens in a loop with no limit, so a `subscribe` that stops registering screens hangs the suite instead of failing it. Fix: give the wait a deadline.
CO3 [nit] feed/hub.py:25 `sendall` runs under the hub's lock with no timeout, so a screen that stops reading would in theory hold up `publish`. Events are small and the socket buffers take thousands of them, so it should not come up. Fix: a queue and a writer thread per screen.
CO4 [nit] feed/store.py:29 `since` compares whole-second `ts`, so an event of the same second as the last one seen is left out of the replay. `page` pages by `ts` the same way. Fix: a row-id cursor for both.
CO5 [nit] feed/hub.py:7 The event's kind is sent twice, as the `event:` field and inside `data`. Fix: drop one.
CO6 [nit] feed/server.py:49 `POST` on another path answers 404, though `/events/live` exists and 405 would be exact. Fix: answer 405 there.
also: feed/server.py:41 name the 1024 or read 1 byte.

## Comments

Clean.

## Proof

Left out: the change has no evidence yet.

standard; Standards 0, Spec 0, Correctness 2 shoulds and 4 nits, Comments 0. Worst: CO1.
