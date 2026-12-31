"""Independent assessor for the offline, unmodified phase-3 snapshots.

Only the assessor may read the output of this module. No planner, SQL supplied
by a participant, previous result artifact or generated program is executed.
Queries are evaluated over rows of the source in Python; see cross-checks.

From data-agent:
    .venv/Scripts/python -B -m research.natural3_grade
    .venv/Scripts/python -B -m research.natural3_grade --predictions P.json --name eval_arm
"""
from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import NamedTuple


ROOT = Path(__file__).resolve().parents[2] / "work" / "natural3"
SOURCE_SHA256 = "0ca0cfcd7963d462a58776c7cf8a4c0c6d06f271b28b6ad49b91fb1633f53f63"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stored(path, value):
    """Never silently overwrite a reference or change a scored arm."""
    encoded = (json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False)
               + "\n").encode("utf-8")
    if path.exists():
        require(path.read_bytes() == encoded, f"Existing result differs: {path}")
    else:
        with path.open("xb") as target:
            target.write(encoded)


def _valid(entry):
    return isinstance(entry, dict) and set(entry) == {"value"} and type(entry["value"]) is int


def score(gold, predictions):
    """Count all assigned tasks; missing, malformed or surplus answers never add successes."""
    require(len(gold) == 24 and all(_valid(v) for v in gold.values()), "Invalid reference format")
    require(isinstance(predictions, dict), "Predictions must be a JSON object keyed by task ID")
    counts = {"correct": 0, "wrong": 0, "invalid": 0, "missing": 0}
    rows = {}
    for key, entry in sorted(gold.items()):
        truth = entry["value"]
        prediction = predictions.get(key)
        actual = delta = None
        if key not in predictions:
            status = "missing"
        elif not _valid(prediction):
            status = "invalid"
        else:
            actual = prediction["value"]
            delta = actual - truth
            status = "correct" if delta == 0 else "wrong"
        counts[status] += 1
        rows[key] = {"expected": truth, "actual": actual, "delta": delta, "status": status}
    return {"total": len(gold), **counts, "unassigned": sorted(set(predictions)-set(gold)),
            "accuracy": counts["correct"] / len(gold), "items": rows}


def unambiguous(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result, f"Ambiguous JSON, repeated key {k!r}")
        result[k] = v
    return result


class Sale(NamedTuple):
    at: datetime
    line: int
    invoice: str
    customer: int | None
    sku: str


JAN = datetime(2010, 1, 1)
FEB = datetime(2010, 2, 1)
SPAN = timedelta(days=30)
DAY0 = datetime(2015, 1, 1)
DAY1 = DAY0 + timedelta(days=1)


def retail(db):
    """R01--08. Enumerate future invoice rows, then verify every anchor via sorted indexes."""
    events = []
    by_account = defaultdict(list)
    by_sku_unlinked = defaultdict(list)
    anchors = {}
    lines = 0
    for row in db.execute("SELECT * FROM retail"):
        lines += 1
        t = datetime.fromisoformat(row["ordered_at"])
        require(JAN <= t < FEB + SPAN, "Unexpected retail range")
        if row["qty"] <= 0 or row["unit_price"] <= 0 or row["invoice"].lower().startswith("c"):
            continue
        s = Sale(t, row["line_id"], row["invoice"], row["customer_id"], row["sku"])
        events.append(s)
        if s.customer is None:
            by_sku_unlinked[s.sku].append(s)
            continue
        by_account[s.customer].append(s)
        if t < FEB:
            pair = (s.customer, s.sku)
            if pair not in anchors or (t, s.line) < (anchors[pair].at, anchors[pair].line):
                anchors[pair] = s
    require(bool(anchors) and lines > 0, "Missing retail cohort")
    facts = {}
    for pair, a in anchors.items():
        own = [x for x in by_account[a.customer] if x.invoice != a.invoice
               and a.at < x.at <= a.at + SPAN]
        any_at = min((x.at for x in own), default=None)
        same_at = min((x.at for x in own if x.sku == a.sku), default=None)
        anon_at = min((x.at for x in by_sku_unlinked[a.sku] if x.invoice != a.invoice
                       and a.at < x.at <= a.at + SPAN), default=None)
        facts[pair] = any_at, same_at, anon_at

    # Independent pass: use a global chronological scan for first purchase and
    # a time-only binary search with a separate invoice exclusion check.
    by_pair = defaultdict(list)
    timeline = defaultdict(list)
    earliest = {}
    for x in sorted(events):
        pair = (x.customer, x.sku)
        by_pair[pair].append((x.at, x.invoice))
        if x.customer is not None:
            timeline[x.customer].append((x.at, x.invoice))
            if x.at.year == 2010 and x.at.month == 1:
                earliest.setdefault(pair, x)
    require(earliest == anchors, "Anchor identity disagreement")
    def first(index, anchor):
        lo = bisect_right(index, anchor.at, key=lambda r: r[0])
        for j in range(lo, len(index)):
            instant, invoice = index[j]
            if (instant - anchor.at).total_seconds() > 30*24*60*60:
                break
            if invoice != anchor.invoice:
                return instant
        return None
    for pair, a in earliest.items():
        witnesses = (first(timeline[a.customer], a), first(by_pair[pair], a),
                     first(by_pair[None, a.sku], a))
        require(witnesses == facts[pair], "Retail witness mismatch")

    count = Counter()
    all_skus = defaultdict(set)
    repeating = set()
    for (c, sku), (any_at, same_at, anon_at) in facts.items():
        all_skus[c].add(sku)
        same = same_at is not None
        any_item = any_at is not None
        anon = anon_at is not None
        if same:
            repeating.add(c)
        require(not same or (any_item and any_at <= same_at), "Inconsistent repeat order")
        count["R01"] += 1
        count["R02"] += not same
        count["R03"] += any_item and not same
        count["R04"] += not same and not anon
        count["R05"] += not same and anon
        count["R06"] += any_item and not same and not anon
        count["R08"] += same and (not anon or same_at < anon_at)
    count["R07"] = sum(len(skus)>=2 and c not in repeating for c, skus in all_skus.items())
    require(count["R04"] + count["R05"] == count["R02"], "Incomplete retail uncertainty partition")
    require(count["R07"] == sum(len(skus)>=2 and
            all(facts[c, item][1] is None for item in skus) for c, skus in all_skus.items()),
            "Distinct account count disagreement")
    return count, {"source_rows": lines, "valid_rows": len(events),
                   "anchors_dual_witness_checked": len(facts)}


def github(db):
    """G01--08. Time is UTC. Count a repeated closure separately except in G08."""
    comments = defaultdict(list)
    for x in db.execute("SELECT * FROM comments"):
        t = datetime.fromisoformat(x["commented_at"])
        require(DAY0 <= t < DAY1, "Comment outside the archived day")
        comments[x["repo_id"], x["issue_id"]].append((t, x["commenter_id"]))
    ordered = {k: sorted(v) for k,v in comments.items()}
    count = Counter({f"G{i:02}":0 for i in range(1,9)})
    valid = defaultdict(list)
    events, missing, valid_other = 0, 0, 0
    issue_identity = {}
    for r in db.execute("SELECT * FROM closures"):
        events += 1
        obj = (r["repo_id"], r["issue_id"])
        who = r["author_id"]
        start = datetime.fromisoformat(r["opened_at"])
        require(issue_identity.setdefault(obj,(start,who)) == (start,who), "Issue identity drift")
        if r["closed_at"] is None:
            missing += 1
            count["G03"] += 1
            continue
        end = datetime.fromisoformat(r["closed_at"])
        require(start <= end and DAY0 <= end < DAY1, "Invalid closure window")
        history = comments.get(obj, ())
        prior = [user for t,user in history if start <= t < end]
        other = {user for user in prior if user != who}
        self_seen = who in prior
        tied = any(user != who and t == end for t,user in history)
        valid[obj].append((end, bool(other)))
        valid_other += bool(other)

        # Independent endpoints, including the equal-second case.
        timeline = ordered.get(obj, ())
        low = bisect_left(timeline, start, key=lambda pair: pair[0])
        high = bisect_left(timeline, end, key=lambda pair: pair[0])
        through = bisect_right(timeline, end, key=lambda pair: pair[0])
        participants = {user for _,user in timeline[low:high]}
        inclusive = {user for _,user in timeline[low:through]} - {who}
        require((len(prior), other, self_seen, bool(other) or tied) ==
                (high-low, participants-{who}, who in participants, bool(inclusive)),
                "Closure witness disagreement")
        count["G01"] += not other
        count["G02"] += not other and start >= DAY0
        count["G03"] += not other and start < DAY0
        count["G04"] += r["snapshot_comments"] == 0 and bool(prior)
        count["G05"] += self_seen and not other
        count["G06"] += not other and tied
        count["G07"] += len(other)>=2
    require(events > 0 and comments, "Missing issue data")
    count["G08"] = sum(len(history)>=2 and max(history)[1] for history in valid.values())
    require(count["G08"] == sum(len(history)>=2 and any(seen for _,seen in history)
            for history in valid.values()), "Latest closure disagreement")
    require(count["G01"] + valid_other + missing == events and
            count["G02"] + count["G03"] + valid_other == events, "Incomplete closure partition")
    return count, {"source_closures":events,"source_comments":sum(map(len,comments.values())),
                   "valid_closures_dual_checked":events-missing,"incomplete_closures":missing}


def reviews(db):
    """V01--08. Three-valued NOT, OR and AND use -x, max and min in {-1,0,1}."""
    raw = list(db.execute("SELECT * FROM reviews"))
    groups = defaultdict(list)
    for row in raw:
        require(row["verified"] in (0,1) and row["rating"] in range(1,6), "Invalid review scope")
        groups[row["parent_asin"]].append(row)
    require(groups, "No review groups")
    number = {"false":-1,"uncertain":0,"true":1}
    def exists(rows, predicate):
        return max((predicate(x) for x in rows), default=-1)
    answers = {f"V{i:02}": set() for i in range(1,9)}
    for group, members in groups.items():
        low = [r for r in members if r["rating"] < 3]
        through3 = [r for r in members if r["rating"] <= 3]
        verified = [r for r in through3 if r["verified"] == 1]
        high = [r for r in members if 4 <= r["rating"] <= 5]
        full08 = exists(members,lambda x:number[x["F08"]])
        checks = (
            exists(low,lambda x:number[x["F06"]]) == -1,
            full08 == 1,
            exists(through3,lambda x:number[x["F08"]]) == -1 and full08 == 1,
            sum(number[x["F21"]]==1 for x in low) >= 5,
            exists(members,lambda x:max(number[x["F03"]],number[x["F06"]])) == 0,
            exists(verified,lambda x:max(number[x["F06"]],number[x["F08"]])) == -1,
            exists(members,lambda x:min(number[x["F03"]],-number[x["F05"]])) == 1,
            bool(low) and exists(low,lambda x:number[x["F21"]]) == -1 and
                exists(high,lambda x:number[x["F21"]]) >= 0,
        )
        for i,condition in enumerate(checks,1):
            if condition:
                answers[f"V{i:02}"].add(group)

    # Cross-check every product membership with sets of witnesses, separately
    # from the three-valued group aggregation. V07 must share one review row.
    def parents(cond):
        return {r["parent_asin"] for r in raw if cond(r)}
    full = parents(lambda r:True)
    yes08 = parents(lambda r:r["F08"]=="true")
    no08_three = full - parents(lambda r:r["rating"]<=3 and r["F08"]!="false")
    low_counts = Counter(r["parent_asin"] for r in raw if r["rating"]<=2 and r["F21"]=="true")
    v5 = parents(lambda r:"uncertain" in (r["F03"],r["F06"])) - parents(
        lambda r:"true" in (r["F03"],r["F06"]))
    v6 = full.copy()
    for q in ("F06","F08"):
        v6 -= parents(lambda r:r["verified"] and r["rating"]<4 and r[q]!="false")
    v8 = parents(lambda r:r["rating"]<=2) - parents(
        lambda r:r["rating"]<=2 and r["F21"]!="false")
    alternate = {
        "V01":full - parents(lambda r:r["rating"]<=2 and r["F06"]!="false"),
        "V02":yes08, "V03":yes08 & no08_three,
        "V04":{g for g,n in low_counts.items() if n>=5}, "V05":v5, "V06":v6,
        "V07":parents(lambda r:r["F03"]=="true" and r["F05"]=="false"),
        "V08":v8 & parents(lambda r:r["rating"]>3 and r["F21"]!="false"),
    }
    require(answers==alternate, "Per-product answers disagree")
    return {k:len(v) for k,v in answers.items()}, {
        "source_reviews":len(raw),"product_membership_dual_checked":len(groups)*len(answers)}


def reference(db):
    answers = {}
    checks = {}
    for fn in (retail,github,reviews):
        values, audit = fn(db)
        answers.update({k:{"value":int(v)} for k,v in values.items()})
        checks[fn.__name__] = audit
    require(answers.keys()=={f"{f}{i:02}" for f in "RGV" for i in range(1,9)}, "Task coverage")
    return answers, checks


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db", type=Path, default=ROOT / "source.db")
    cli.add_argument("--out", type=Path, default=ROOT / "grading")
    cli.add_argument("--predictions", type=Path)
    cli.add_argument("--name", default="scores", help="Filename stem for scores")
    args = cli.parse_args()
    require(re.fullmatch("[A-Za-z0-9_-]{1,128}", args.name) and
            args.name.lower() not in ("gold", "reference"), "Invalid or reserved output name")
    path = args.db.resolve(strict=True)
    fingerprint = sha256(path)
    require(fingerprint == SOURCE_SHA256, "Not the frozen phase-3 source")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only = ON")
        db.execute("BEGIN")
        db.row_factory = sqlite3.Row
        gold, checks = reference(db)
    require(fingerprint == sha256(path), "Source changed during assessment")
    require(score(gold, {})["missing"] == 24 and score(gold, gold)["correct"] == 24,
            "Incorrect all-tasks score denominator")
    args.out.mkdir(exist_ok=True, parents=True)
    stored(args.out / "gold.json", gold)
    stored(args.out / "reference.json", {
        "tasks": len(gold), "source_sha256": fingerprint,
        "assessor_sha256": sha256(Path(__file__)),
        "reference_sha256": sha256(args.out / "gold.json"), "checks": checks,
    })
    if args.predictions:
        raw = args.predictions.read_bytes()
        answers = json.loads(raw, object_pairs_hook=unambiguous)
        report = score(gold, answers)
        report["prediction_sha256"] = hashlib.sha256(raw).hexdigest()
        stored(args.out / (args.name + ".json"), report)
        print(json.dumps({k: report[k] for k in ("total","correct","wrong","missing","invalid")}))
    else:
        print(f"Validated {len(gold)} references and full-denominator scorer.")


if __name__ == "__main__":
    main()
