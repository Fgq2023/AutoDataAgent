"""Post-hoc parent-ASIN audit for the eight frozen natural3 V first answers only.

This is an offline diagnostic. The reference sets depend on the task definitions
and must never be exposed to the planner, reviewers or repair policies.
"""

import re
from collections import defaultdict


def _key_sql(task, sql):
    # Preserve the exact predicates and counting unit of each recorded plan.
    # COUNT(DISTINCT expression) skips NULL and collapses repeated witnesses.
    if task in {"V02", "V07"}:
        match = re.fullmatch(
            r"SELECT COUNT\(DISTINCT (CASE WHEN [^;]+ THEN parent_asin END)\) AS value FROM reviews",
            sql,
        )
        if match:
            return f"SELECT DISTINCT {match[1]} FROM reviews"
    else:
        match = re.fullmatch(
            r"SELECT COUNT\(\*\) AS value FROM "
            r"\((SELECT parent_asin FROM reviews GROUP BY parent_asin HAVING [^;]+)\) "
            r"AS (?:eligible_parents|qualified_parents|qualified_products|uncertain_parents)",
            sql,
        )
        if match:
            return match[1]
    raise ValueError(f"Unrecognized first-answer SQL shape for {task}")


def audit(db, plans):
    """Compare counted keys to an independent row-wise interpretation of V01–V08."""
    expected = {f"V{i:02d}": set() for i in range(1, 9)}
    reviews = defaultdict(list)
    for row in db.execute("SELECT parent_asin, rating, verified, F03, F05, F06, F08, F21 FROM reviews"):
        reviews[row["parent_asin"]].append(row)

    for parent, rows in reviews.items():
        low = [r for r in rows if r["rating"] < 3]
        through_three = [r for r in rows if r["rating"] <= 3]
        high = [r for r in rows if r["rating"] in (4, 5)]
        issues = {r[field] for r in rows for field in ("F03", "F06")}
        late = any(r["F08"] == "true" for r in rows)

        # Empty filtered sets satisfy "none", except V08 explicitly requires a low review.
        if all(r["F06"] == "false" for r in low):
            expected["V01"].add(parent)
        if late:
            expected["V02"].add(parent)
        if late and all(r["F08"] == "false" for r in through_three):
            expected["V03"].add(parent)
        if sum(r["F21"] == "true" for r in low) >= 5:
            expected["V04"].add(parent)
        if "true" not in issues and "uncertain" in issues:
            expected["V05"].add(parent)
        if all(r["F06"] == r["F08"] == "false" for r in through_three if r["verified"] == 1):
            expected["V06"].add(parent)
        if any(r["F03"] == "true" and r["F05"] == "false" for r in rows):
            expected["V07"].add(parent)
        if (low and all(r["F21"] == "false" for r in low)
                and any(r["F21"] in ("true", "uncertain") for r in high)):
            expected["V08"].add(parent)

    result = {}
    for task, reference in expected.items():
        keys = [r[0] for r in db.execute(_key_sql(task, plans[task])) if r[0] is not None]
        unique = set(keys)
        result[task] = dict(size=len(unique), duplicate=len(keys) - len(unique),
                            difference=len(unique ^ reference))
    return result
