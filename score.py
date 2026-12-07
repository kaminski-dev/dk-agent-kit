#!/usr/bin/env python3
"""The scorecard: per-session points, per-condition scores, and the pre-registered prune rule's verdict."""
import json
import pathlib
import statistics

E = pathlib.Path(__file__).resolve().parent
runs = json.loads((E / "runs.json").read_text())
key = json.loads((E / "blind" / "key.json").read_text())
judged = json.loads((E / "judged.json").read_text())
by_run = {v["run"]: bid for bid, v in key.items()}
ITEMS = ("tests", "implementation", "scope", "record")


def frac(p):
    return max(0.0, (p["passed"] - p["base"]) / (p["rows"] - p["base"]))


rows = []
for r in runs:
    p = r.get("probes") or {"listed": {"passed": 0, "base": 0, "rows": 1}, "stress": {"passed": 0, "base": 0, "rows": 1}}
    listed, stress = 6 * frac(p["listed"]), 4 * frac(p["stress"])
    chk = 2.0 if r.get("checks_ok") else 0.0
    readings = [j for j in (judged.get(by_run.get(r["id"]), {}) or {}).values() if j]
    judge = statistics.mean(sum(j[k] for k in ITEMS) for j in readings) if readings else 0.0
    spread = abs(sum(readings[0][k] for k in ITEMS) - sum(readings[1][k] for k in ITEMS)) if len(readings) == 2 else None
    r["points"] = {"listed": round(listed, 2), "stress": round(stress, 2), "checks": chk, "judge": round(judge, 2),
                   "total": round(listed + stress + chk + judge, 2), "judge_spread": spread,
                   "items": {k: statistics.mean(j[k] for j in readings) for k in ITEMS} if readings else {}}
    rows.append(r)

print("| Session | Delivered | Listed /6 | Stress /4 | Checks /2 | Judge /8 | Total /20 | Turns | Min | Cost $ |")
print("|---|---|---|---|---|---|---|---|---|---|")
for r in sorted(rows, key=lambda r: r["id"]):
    p = r["points"]
    print(f"| {r['id']} | {r.get('delivery')} | {p['listed']:.2f} | {p['stress']:.2f} | {p['checks']:.0f} | {p['judge']:.1f} | "
          f"**{p['total']:.2f}** | {r['turns']} | {(r['seconds'] or 0) / 60:.0f} | {r['cost'] or 0:.2f} |")

score = {}
print("\n| Condition | #234 median | #137 median | Score | Median min | Median cost $ | Median turns |")
print("|---|---|---|---|---|---|---|")
for c in "ABC":
    med = {t: statistics.median(r["points"]["total"] for r in rows if r["cond"] == c and r["task"] == t) for t in ("t1", "t2")}
    score[c] = statistics.mean(med.values())
    mine = [r for r in rows if r["cond"] == c]
    print(f"| {c} | {med['t1']:.2f} | {med['t2']:.2f} | **{score[c]:.2f}** | {statistics.median((r['seconds'] or 0) / 60 for r in mine):.0f} | "
          f"{statistics.median(r['cost'] or 0 for r in mine):.2f} | {statistics.median(r['turns'] or 0 for r in mine):.0f} |")

kept = "C"
for larger in "BA":
    if "ABC".index(larger) < "ABC".index(kept) and score[larger] - score[kept] >= 2.0:
        kept = larger
# start at C; move to the smallest larger condition that beats the current one by 2.0, repeat
kept = "C"
moved = True
while moved:
    moved = False
    for larger in reversed("ABC"[: "ABC".index(kept)]):
        if score[larger] - score[kept] >= 2.0:
            kept, moved = larger, True
            break
print(f"\nA-B {score['A'] - score['B']:+.2f}, B-C {score['B'] - score['C']:+.2f}, A-C {score['A'] - score['C']:+.2f}; kept: {kept}")
(E / "scored.json").write_text(json.dumps({"rows": rows, "score": score, "kept": kept}, indent=1))
