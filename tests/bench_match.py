"""Round-trip benchmark for match.py (run by hand, takes minutes; not part of the test suite).

  python tests/bench_match.py [recipe ...] [--seeds 3] [--budget 150] [--out results.jsonl] [--summary results.jsonl]

For each recipe and seed: the target is the recipe mutated (sfx.mutate_patch, amount 0.3) and rendered with that seed; the
start is match.py analyze's draft of that target (no hand-written structure), fitted back. The floor is the distance of
the true patch rendered with fit's seed: noise layers alone keep it above 0 (about 3 for a whoosh), so a fit is judged by
its gap to the floor, not by 0. One JSON line per run: floor, start and end distance, renders, renders until the end was
within 1 of the floor, check metric before and after. Then a summary per recipe.
"""
import argparse
import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "skills", "game-sfx", "scripts"))
import match  # noqa: E402
import sfx  # noqa: E402

CLOSE = 3.0
RECIPES = ["metal_drop", "glass_clink", "chest_knock_wood", "whoosh_swing"]


def run(name, seed, budget):
    with open(os.path.join(HERE, "..", "skills", "game-sfx", "recipes", name + ".json"), encoding="utf-8") as f:
        recipe = json.load(f)
    true = sfx.mutate_patch(recipe, 0.3, seed)
    x = sfx.render(true, seed=seed)
    draft = match.analyze(x, sfx.SR)["draft"]
    target = match.Target(x, sfx.SR)
    floor = match.distance(sfx.render(true, seed=0), sfx.SR, target)
    seen = []
    inner = match.distance

    def logged(y, sr, t):
        d = inner(y, sr, t)
        seen.append(d)
        return d

    match.distance = logged
    t0 = time.time()
    try:
        r = match.fit_patches([draft], target, budget)[0]
    finally:
        match.distance = inner
    best, to_close = float("inf"), None
    for i, d in enumerate(seen, 1):
        best = min(best, d)
        if to_close is None and best < floor + 1:
            to_close = i
    return {"recipe": name, "seed": seed, "floor": round(floor, 2), "start": round(r["start"], 2), "end": round(r["end"], 2),
            "renders": r["evals"], "to_close": to_close, "seconds": round(time.time() - t0),
            "check_start": round(match.check(sfx.render(draft, seed=0), sfx.SR, target), 2),
            "check_end": round(match.check(sfx.render(r["patch"], seed=0), sfx.SR, target), 2)}


def summary(rows):
    out = []
    for name in sorted({r["recipe"] for r in rows}):
        rs = [r for r in rows if r["recipe"] == name]
        close = [r["to_close"] for r in rs if r["to_close"]]
        med = statistics.median
        out.append(f"{name:18} floor {med(r['floor'] for r in rs):4.1f}  start {med(r['start'] for r in rs):5.1f}  "
                   f"end {med(r['end'] for r in rs):5.2f}  within 1 of floor: {len(close)}/{len(rs)}  "
                   f"renders to it: {med(close) if close else '-'}  under {CLOSE:g}: "
                   f"{sum(r['end'] < CLOSE for r in rs)}/{len(rs)}  "
                   f"check {med(r['check_start'] for r in rs):.2f} -> {med(r['check_end'] for r in rs):.2f}")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recipes", nargs="*", default=RECIPES)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--budget", type=int, default=150)
    ap.add_argument("--out", help="append one JSON line per run here")
    ap.add_argument("--summary", help="only summarize this JSONL file")
    args = ap.parse_args()
    if args.summary:
        with open(args.summary, encoding="utf-8") as f:
            print(summary([json.loads(line) for line in f if line.strip()]))
        return
    rows = []
    for name in args.recipes:
        for seed in range(1, args.seeds + 1):
            r = run(name, seed, args.budget)
            rows.append(r)
            print(json.dumps(r), flush=True)
            if args.out:
                with open(args.out, "a", encoding="utf-8") as f:
                    f.write(json.dumps(r) + "\n")
    print(summary(rows))


if __name__ == "__main__":
    main()
