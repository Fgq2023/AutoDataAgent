"""Independent whole-output scoring for reviewed first-attempt SQL plans."""
import csv
import json
import math
from hashlib import sha256
from collections import Counter
from pathlib import Path

from research.prepare import sha
from research.reference import answers


def compare(actual, expected, rule):
    absent = sorted(expected.keys() - actual.keys())
    extra = sorted(actual.keys() - expected.keys())
    errors = {k: [float(expected[k]), actual[k]] for k in sorted(actual.keys() & expected.keys())
              if not math.isclose(expected[k], actual[k], rel_tol=rule["relative_tolerance"],
                                  abs_tol=rule["absolute_tolerance"])}
    status = "group_error" if absent or extra else "numeric_error" if errors else "correct"
    return dict(status=status, absent=absent, extra=extra, errors=errors, groups=len(expected))


def grade(db, batch):
    base = Path(__file__).parent
    spec = json.loads((base / "pilot_protocol.json").read_text(encoding="utf-8"))
    rule = spec["natural"]
    if sha(db) != spec["source"]:
        raise ValueError("wrong development database")
    def load(name):
        content = (base / name).read_bytes().replace(b"\r\n", b"\n")
        if sha256(content).hexdigest() != rule[Path(name).stem]:
            raise ValueError(f"protocol mismatch: {name}")
        return content.decode("utf-8")
    load("schema.txt")
    tasks = json.loads(load("questions.json"))
    plans = json.loads(load("first_sql.json"))
    golden = answers(db)
    records = json.loads((batch / "results.json").read_text(encoding="utf-8"))
    if set(tasks) != set(records) or set(tasks) != set(golden) or len(tasks) != rule["first_attempts"]:
        raise ValueError("task denominator or reference mismatch")
    result = {}
    for sid, rec in records.items():
        if (rec["source_sha256"] != spec["source"]
                or rec["task_sha256"] != sha256(tasks[sid].encode()).hexdigest()
                or (sid in plans and rec["query_sha256"] != sha256(plans[sid].encode()).hexdigest())):
            raise ValueError(f"wrong source, question or plan for {sid}")
        if rec["status"] != "ok":
            result[sid] = dict(status=rec["status"])
            continue
        path = batch / rec["file"]
        if sha(path) != rec["sha256"] or rec["attempts"] != 1:
            raise ValueError("invalid answer identity")
        with path.open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        actual = {r["key"]: float(r["value"]) for r in rows}
        if reader.fieldnames != ["key", "value"] or len(actual) != len(rows) or not rows:
            raise ValueError("malformed answer marked ok")
        result[sid] = compare(actual, golden[sid], rule)
    counts = Counter(r["status"] for r in result.values())
    return dict(counts=counts, groups=sum(len(r) for r in golden.values()),
                proceed=counts["numeric_error"] >= rule["min_numeric_errors"],
                costs={k: sum(r[k] for r in records.values()) for k in
                       ("wall_ns", "attempts", "attempt_ns", "verification_ns")},
                generation=dict(batches=3, model_requests=None, tokens=None, wall_ns=None),
                by_task=result)


if __name__ == "__main__":
    import sys
    db, batch = map(Path, sys.argv[1:])
    summary = grade(db, batch)
    (batch / "grades.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print({k: v for k, v in summary.items() if k != "by_task"})
