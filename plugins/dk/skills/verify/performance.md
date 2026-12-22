# Performance claim

The proof a claim of a speedup, a regression, a throughput or a latency owes.

**Before the first run**

- **The limiter**, named from a profile or system counters taken in a run you do not report (why is it not twice as fast?).
- **The decision rule**, written before the first run: the result that changes the decision, the noise floor, and an error threshold (normally zero wrong outputs) past which the change rejects the claim whatever its speed.

**The runs**

- Both sides run tuned as production runs them, with errors counted (failed requests, wrong outputs).
- At least 5 runs per side, alternating the control (`SKILL.md` step 4) and the change, reported as median and range, with each side's error count beside the threshold.
- The work confirmed to have happened inside the timed region (requests served, rows written, results used).

**The verdict**

Spread is the wider of the two sides' ranges (max minus min) and effect the absolute difference of the medians, both in the metric's own unit: a spread larger than the effect makes the verdict **inconclusive**, whatever the medians say.
