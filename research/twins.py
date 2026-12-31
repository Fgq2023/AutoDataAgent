"""Exploratory falsification after E1. All strategies get the same correct patch.

Same request, code, cached key aggregates, first group and row counts. An
unobserved contribution is placed on opposite sides of the threshold. The
adaptive algorithm can inspect the first 32 raw lines, charged within timing.
Both full scans are correct even if the sample is entirely misleading.
"""
import csv
import json
import random
import sqlite3
import statistics
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from time import perf_counter_ns

from research.actions import Request, run_action

ARMS = ("keep", "distance", "spot", "code", "direct", "delta", "adaptive")


def twins(seed, groups, size, dense):
    rng = random.Random(seed)
    names = sorted(f"G{n}" for n in rng.sample(range(1000, 9999), groups))
    target = rng.choice(names[1:])
    threshold = rng.choice([60, 80, 100, 120])
    high = threshold+20
    # The first group is always unchanged. The other groups may contain
    # offsetting changes, so the raw scan can be sparse or dense.
    fixed = [(n, high if j == 0 else 0,
              (1 if j % 2 else -1) if dense and n != names[0] else 0)
             for n in names for j in range(size)]
    rng.shuffle(fixed)
    slot = next(i for i, (g, _, _) in enumerate(fixed) if g == target)
    for sign in (1, -1):
        rows = [(g, z+offset+(-20+sign if i == slot else 0), z)
                for i, (g, z, offset) in enumerate(fixed)]
        correct = Counter()
        for g, x, _ in rows:
            correct[g] += x
        yield rows, threshold, {g: x >= threshold for g, x in correct.items()}


def stage(db, rows):
    db.executescript("CREATE TABLE facts(g TEXT,x INTEGER,z INTEGER);"
                     "CREATE TABLE terminal(g TEXT PRIMARY KEY,x INTEGER);")
    db.executemany("INSERT INTO facts VALUES (?,?,?)", rows)
    db.execute("CREATE INDEX group_index ON facts(g)")
    db.execute("INSERT INTO terminal SELECT g,SUM(z) FROM facts GROUP BY g")
    db.commit()
    db.execute("PRAGMA query_only=ON")


def decide(arm, db, goal):
    if arm == "adaptive":
        # A sample estimates route cost only, never correctness.
        n = db.execute("SELECT SUM(x<>z) FROM (SELECT x,z FROM facts ORDER BY rowid LIMIT 32)").fetchone()[0]
        arm = "direct" if n >= 2 else "delta"
    if arm != "delta":
        return run_action(arm, db, ("z", "x"), goal)
    # Exact additive correction for this particular, known patch. No gold.
    totals = dict(db.execute("SELECT g,x FROM terminal"))
    for group, correction in db.execute(
            "SELECT g,SUM(x-z) FROM facts WHERE x<>z GROUP BY g"):
        totals[group] += correction
    return json.dumps({g: x >= goal.threshold for g, x in totals.items()},
                      sort_keys=True, separators=(",", ":")), ["delta"]


def run(out):
    out.mkdir(parents=True, exist_ok=False)
    order = random.Random(20261230)
    metrics = defaultdict(dict)
    routes = Counter()
    with (out / "twins.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow("pair groups size dense sibling threshold rep order strategy route correct wall_ns".split())
        for i in range(32):
            groups, size, dense = (8, 64)[i%2], (16, 128)[(i//2)%2], bool((i//4)%2)
            for j, (rows, t, truth) in enumerate(twins(1600+i, groups, size, dense)):
                with closing(sqlite3.connect(":memory:")) as db:
                    stage(db, rows)
                    goal = Request("flag", t)
                    samples = defaultdict(list)
                    for rep in range(6):
                        arms = list(ARMS)
                        order.shuffle(arms)
                        for rank, arm in enumerate(arms):
                            start = perf_counter_ns()
                            answer, route = decide(arm, db, goal)
                            ns = perf_counter_ns()-start
                            correct = json.loads(answer) == truth
                            if rep:
                                samples[arm].append((correct, ns))
                            if rep == 1 and arm == "adaptive":
                                routes[route[-1]] += 1
                            writer.writerow([i, groups, size, int(dense), j, t, rep, rank, arm,
                                             "/".join(route), int(correct), ns])
                    for arm, records in samples.items():
                        metrics[arm][i,j] = (all(r[0] for r in records), statistics.median(r[1] for r in records))
    summary = dict(pairs=32, cases=64, seed=1600, adaptive_routes=routes)
    for arm, data in metrics.items():
        summary[arm] = dict(correct=sum(c for c, _ in data.values()), ns=sum(t for _, t in data.values()),
                           by_density_ns=[sum(t for (i,j), (_,t) in data.items() if (i//4)%2 == d)
                                          for d in (0,1)])
    (out/"summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    import sys
    run(Path(sys.argv[1]))
