"""Human-authored complete business contracts for the frozen natural3 questions.

Run: python -B -m research.natural3_rules SOURCE_DB NEW_OUTPUT_DIR

All answers are computed directly by SQLite. No proposed answer, error location,
model, repair trace or grading result is used. These contracts encode the task
semantics manually and can replace a prior result entirely. The runs measure
execution, not automatic discovery or the human labor needed to write the SQL.
"""

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from time import perf_counter_ns, process_time_ns


TASKS = Path(__file__).with_name("natural3_tasks.json")
TASKS_SHA256 = "cf5d79d54c0e35e359997dc0d02c947c589ffed1e90078ccdd45477e60526d8a"
SNAPSHOT_SHA256 = "0ca0cfcd7963d462a58776c7cf8a4c0c6d06f271b28b6ad49b91fb1633f53f63"

# SQLite can push predicates through the inlined purchase view and use the
# source's account/time and account/SKU/time covering indexes. Each earliest
# witness is calculated just once per anchor and shared among eight requests.
RETAIL = """
WITH purchase AS NOT MATERIALIZED (
    SELECT * FROM retail
    WHERE qty > 0 AND unit_price > 0 AND substr(invoice,1,1) NOT IN ('c','C')
), starts AS (
    SELECT *, datetime(ordered_at, '+30 days') AS deadline,
        row_number() OVER (
            PARTITION BY customer_id, sku ORDER BY ordered_at, line_id
        ) AS seq
    FROM purchase
    WHERE customer_id IS NOT NULL
      AND ordered_at >= '2010-01-01 00:00:00' AND ordered_at < '2010-02-01 00:00:00'
), evidence AS MATERIALIZED (
    SELECT a.customer_id, a.sku,
        EXISTS (
            SELECT 1 FROM purchase b
            WHERE b.customer_id = a.customer_id
              AND b.ordered_at > a.ordered_at AND b.ordered_at <= a.deadline
              AND b.invoice <> a.invoice
        ) AS bought_any,
        (SELECT b.ordered_at FROM purchase b
         WHERE b.customer_id = a.customer_id AND b.sku = a.sku
           AND b.ordered_at > a.ordered_at AND b.ordered_at <= a.deadline
           AND b.invoice <> a.invoice
         ORDER BY b.ordered_at LIMIT 1) AS first_same,
        (SELECT b.ordered_at FROM purchase b
         WHERE b.customer_id IS NULL AND b.sku = a.sku
           AND b.ordered_at > a.ordered_at AND b.ordered_at <= a.deadline
           AND b.invoice <> a.invoice
         ORDER BY b.ordered_at LIMIT 1) AS first_unlinked
    FROM starts a WHERE a.seq = 1
), multi_no_repeat AS (
    SELECT customer_id FROM evidence GROUP BY customer_id
    HAVING count(*) >= 2 AND count(first_same) = 0
)
SELECT
    count(*) AS R01,
    count(*) FILTER (WHERE first_same IS NULL) AS R02,
    count(*) FILTER (WHERE bought_any AND first_same IS NULL) AS R03,
    count(*) FILTER (WHERE first_same IS NULL AND first_unlinked IS NULL) AS R04,
    count(*) FILTER (WHERE first_same IS NULL AND first_unlinked IS NOT NULL) AS R05,
    count(*) FILTER (WHERE bought_any AND first_same IS NULL AND first_unlinked IS NULL) AS R06,
    (SELECT count(*) FROM multi_no_repeat) AS R07,
    count(*) FILTER (WHERE first_same IS NOT NULL
        AND (first_unlinked IS NULL OR first_same < first_unlinked)) AS R08
FROM evidence
"""

# Include same-second comments in the index range only to evaluate the boundary
# change. COUNT ignores the synthetic NULL of a left join. Preserve every close,
# even the one without a closing time. Pre-day openings have unobserved history.
GITHUB = """
WITH event_evidence AS MATERIALIZED (
    SELECT c.close_id,c.repo_id,c.issue_id,c.opened_at,c.closed_at,c.snapshot_comments,
        count(m.comment_id) FILTER (WHERE m.commented_at < c.closed_at) AS n_prior,
        count(DISTINCT m.commenter_id) FILTER (
            WHERE m.commented_at < c.closed_at AND m.commenter_id <> c.author_id
        ) AS external_prior,
        count(m.comment_id) FILTER (
            WHERE m.commented_at = c.closed_at AND m.commenter_id <> c.author_id
        ) AS external_tied
    FROM closures c LEFT JOIN comments m
      ON m.repo_id = c.repo_id AND m.issue_id = c.issue_id
      AND m.commented_at >= c.opened_at AND m.commented_at <= c.closed_at
    GROUP BY c.close_id
), repeated AS (
    SELECT repo_id,issue_id,max(closed_at) AS last_close FROM event_evidence
    WHERE closed_at IS NOT NULL GROUP BY repo_id,issue_id HAVING count(*) >= 2
), responded AS (
    SELECT r.repo_id,r.issue_id FROM repeated r JOIN event_evidence e
      ON e.repo_id = r.repo_id AND e.issue_id = r.issue_id AND e.closed_at = r.last_close
    WHERE e.external_prior > 0 GROUP BY r.repo_id,r.issue_id
)
SELECT
    count(*) FILTER (WHERE closed_at IS NOT NULL AND external_prior = 0) AS G01,
    count(*) FILTER (WHERE closed_at IS NOT NULL AND external_prior = 0
        AND opened_at >= '2015-01-01 00:00:00') AS G02,
    count(*) FILTER (WHERE closed_at IS NULL OR (
        external_prior = 0 AND opened_at < '2015-01-01 00:00:00')) AS G03,
    count(*) FILTER (WHERE closed_at IS NOT NULL AND snapshot_comments = 0 AND n_prior > 0) AS G04,
    count(*) FILTER (WHERE closed_at IS NOT NULL AND n_prior > 0 AND external_prior = 0) AS G05,
    count(*) FILTER (WHERE closed_at IS NOT NULL AND external_prior = 0 AND external_tied > 0) AS G06,
    count(*) FILTER (WHERE closed_at IS NOT NULL AND external_prior >= 2) AS G07,
    (SELECT count(*) FROM responded) AS G08
FROM event_evidence
"""

# Keep every parent in the denominator. Confirmed means true. Possible means
# true or uncertain. F03 and F05 are checked on the same review before grouping.
REVIEWS = """
WITH bounds AS (
    SELECT parent_asin,
        count(*) FILTER (WHERE rating < 3) AS low_n,
        count(*) FILTER (WHERE rating < 3 AND F06 <> 'false') AS low_damage_possible,
        count(*) FILTER (WHERE F08 = 'true') AS late_confirmed,
        count(*) FILTER (WHERE rating <= 3 AND F08 <> 'false') AS through3_late_possible,
        count(*) FILTER (WHERE rating < 3 AND F21 = 'true') AS low_failure_confirmed,
        count(*) FILTER (WHERE rating < 3 AND F21 <> 'false') AS low_failure_possible,
        count(*) FILTER (WHERE F03 = 'true' OR F06 = 'true') AS either_confirmed,
        count(*) FILTER (WHERE F03 <> 'false' OR F06 <> 'false') AS either_possible,
        count(*) FILTER (WHERE verified = 1 AND rating <= 3
            AND (F06 <> 'false' OR F08 <> 'false')) AS verified_possible,
        count(*) FILTER (WHERE F03 = 'true' AND F05 = 'false') AS pair_confirmed,
        count(*) FILTER (WHERE rating IN (4,5) AND F21 <> 'false') AS high_failure_possible
    FROM reviews GROUP BY parent_asin
)
SELECT
    count(*) FILTER (WHERE low_damage_possible = 0) AS V01,
    count(*) FILTER (WHERE late_confirmed > 0) AS V02,
    count(*) FILTER (WHERE through3_late_possible = 0 AND late_confirmed > 0) AS V03,
    count(*) FILTER (WHERE low_failure_confirmed >= 5) AS V04,
    count(*) FILTER (WHERE either_confirmed = 0 AND either_possible > 0) AS V05,
    count(*) FILTER (WHERE verified_possible = 0) AS V06,
    count(*) FILTER (WHERE pair_confirmed > 0) AS V07,
    count(*) FILTER (WHERE low_n > 0 AND low_failure_possible = 0
        AND high_failure_possible > 0) AS V08
FROM bounds
"""

QUERIES = {"R": RETAIL, "G": GITHUB, "V": REVIEWS}


def run(source, dest):
    start = perf_counter_ns()
    cpu = process_time_ns()
    spec = TASKS.read_bytes()
    if sha256(spec).hexdigest() != TASKS_SHA256:
        raise ValueError("Review contracts for the changed tasks before running")
    if sha256(source.read_bytes()).hexdigest() != SNAPSHOT_SHA256:
        raise ValueError("Review time coverage and schema for this snapshot")
    tasks = json.loads(spec)
    expected = {f"{prefix}{i:02d}" for prefix, group in tasks.items()
                for i, _ in enumerate(group["questions"], 1)}
    if len(expected) != 24:
        raise ValueError("Unexpected contract count")
    dest.mkdir(parents=True, exist_ok=True)
    names = [dest/"predictions.json", dest/"cost.json"]
    if any(p.exists() for p in names):
        raise FileExistsError("Choose a fresh output path")
    answers, costs = {}, {}
    preflight_ns = perf_counter_ns()-start
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("BEGIN")
        for family, sql in QUERIES.items():
            t = perf_counter_ns()
            cursor = db.execute(sql)
            result, = cursor.fetchall()
            elapsed = perf_counter_ns()-t
            ids = [item[0] for item in cursor.description]
            if ids != [f"{family}{n:02d}" for n in range(1, 9)]:
                raise ValueError("Contract order changed")
            for key, value in zip(ids, result, strict=True):
                if type(value) is not int or value < 0:
                    raise ValueError(f"{key}: invalid count")
                answers[key] = {"value": value}
            costs[family] = {"sql_ns": elapsed, "contracts": len(ids),
                             "sql_nonblank_lines": sum(bool(s.strip()) for s in sql.splitlines()),
                             "sql_sha256": sha256(sql.encode()).hexdigest()}
    if set(answers) != expected:
        raise ValueError("Incomplete coverage")
    with names[0].open("x", encoding="utf-8") as f:
        json.dump(answers, f, indent=2)
        f.write("\n")
    report = {
        "method": "Human-written full semantic contracts, shared execution by task family",
        "effect": "Independent recomputation from the frozen source, no automated fault discovery",
        "snapshot_sha256": SNAPSHOT_SHA256, "task_sha256": TASKS_SHA256,
        "sqlite_version": sqlite3.sqlite_version,
        "hand_written_contracts": len(expected), "data_selects": len(QUERIES),
        "created_indexes": 0, "temporary_tables_created": 0,
        "source_indexes": "Available to SQLite, including temporary query planner structures",
        "model_calls": 0, "model_tokens": 0, "human_authoring_cost": None,
        "preflight_ns": preflight_ns,
        "families": costs,
        "total_sql_ns": sum(x["sql_ns"] for x in costs.values()),
        "measured_cpu_ns": process_time_ns()-cpu,
        "measured_elapsed_ns": perf_counter_ns()-start,
        "timing_scope": "One run, preflight through prediction write. No interpreter start, source build, human effort or cost-file write. Source hash warms file cache.",
    }
    with names[1].open("x", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    print("Full contract computation complete. Cost record written.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    run(args.source, args.dest)
