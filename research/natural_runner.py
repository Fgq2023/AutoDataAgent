"""Run reviewed SQL plans once each, without loading labels or scoring answers.

Use a standalone frozen SQLite image. Each invocation needs an empty output
directory. Native traces are retained, but the per-task input copies are
temporary, so the run directories are audit records, not resume targets.
"""

import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from time import perf_counter_ns

import pandas as pd

from agent.core.config import AgentConfig
from agent.core.orchestrator import Orchestrator
from agent.core.task_spec import TaskSpec
from agent.core.types import Step, TaskGraph
from agent.planning.replanner import Replanner
from agent.state import journal, snapshots
from agent.state.manager import StateManager
from agent.state.store import RunStore
from agent.tools import REGISTRY
from agent.tools.builtins._io import read_df
from agent.tools.builtins.sql_query import assert_read_only


class _FixedSQL:
    label = "reviewed-sql"

    def __init__(self, source: Path, query: str):
        self.args = {"source": str(source), "query": query, "name": "answer"}

    def plan(self, goal, ctx):
        return TaskGraph(goal, [Step(
            "answer", goal, "sql_query", dict(self.args),
            verify=["schema", "semantic"], output_name="answer",
        )])


def _check_output(frame):
    if list(frame.columns) != ["key", "value"] or frame.empty:
        raise ValueError("expected nonempty key,value table")
    keys, values = frame["key"], frame["value"]
    if not keys.is_unique or not all(isinstance(k, str) and k.strip() for k in keys):
        raise ValueError("key must contain unique nonblank text")
    if (not pd.api.types.is_numeric_dtype(values) or pd.api.types.is_bool_dtype(values)
            or values.isna().any() or not all(math.isfinite(v) for v in values)):
        raise ValueError("value must contain finite numbers")


def _collect(run: Path, out: Path, record: dict):
    """Retain failed attempts too. Attempt duration includes verification."""
    record["run_dir"] = run.relative_to(out).as_posix()
    with closing(RunStore(run / "state.db")) as store:
        (record["source_version"],) = journal.load(store)["inputs"].values()
        events = store.all_trace()
        artifacts = store.all_artifacts(valid_only=False)
    for event in events:
        kind, payload = event["event"], event["payload"]
        if kind == "step_attempt":
            record["attempts"] += 1
        elif kind == "attempt_cost":
            record["attempt_ns"] += payload["elapsed_ns"]
        elif kind == "verification":
            record["verification_ns"] += payload["verification_ns"]
            record["checks"] = payload["checks"]
        elif kind == "step_attempt_failed":
            record["classification"] = payload["classification"]
            record["detail"] = payload["error"]
    if len(artifacts) == 1:
        art = artifacts[0]
        record.update(artifact_id=art.artifact_id, sha256=art.meta["sha256"],
                      typed_identity=art.meta["typed_identity"], valid=art.valid,
                      n_rows=art.meta["n_rows"])
        return art
    return None


def _run_one(sid, goal, query, db: Path, out: Path, record):
    record["status"] = "invalid_task"
    spec = TaskSpec(goal, sources=["database.db"], output_columns={"answer": ["key", "value"]})
    record["task_sha256"] = hashlib.sha256(goal.encode()).hexdigest()
    if query is None:
        record["status"] = "missing_plan"
        return
    record["status"] = "invalid_plan"
    if not isinstance(query, str):
        raise ValueError("expected a reviewed SELECT statement")
    record["query_sha256"] = hashlib.sha256(query.encode()).hexdigest()
    assert_read_only(query)

    # Only this one file enters the profiler's data root. The original is
    # never opened through SQLite, even for profiling or integrity checks.
    record["status"] = "snapshot_error"
    with TemporaryDirectory(dir=out, prefix="input-") as tmp:
        source = Path(tmp) / "database.db"
        shutil.copyfile(db, source)
        if snapshots.digest(source) != record["source_sha256"]:
            raise ValueError("frozen source changed while copying")
        runs = out / "runs" / sid
        config = AgentConfig(
            data_root=tmp, outputs_root=str(runs), mode="mock",
            max_attempts=1, max_tool_attempts=1, max_replans=0,
        )
        agent = Orchestrator(_FixedSQL(source, query), Replanner(),
                             {"sql_query": REGISTRY["sql_query"]}, StateManager.new_run, config)
        record["status"] = "run_error"
        try:
            result = agent.run(spec)
        except Exception:
            # A failure after planning may still have consumed the attempt.
            for state_db in runs.glob("*/state.db"):
                _collect(state_db.parent, out, record)
            raise
        run = Path(result.run_dir)
        record["run_status"] = result.status
        art = _collect(run, out, record)
        if result.status != "finished":
            record["status"] = ("verification_failed" if record.get("checks")
                                else "execution_failed")
            return
        if record["attempts"] != 1 or art is None or not art.valid:
            raise ValueError("expected exactly one attempt and one valid output")
        record["status"] = "verification_failed"
        checks = record.get("checks", [])
        if not checks or any(c["status"] != "passed" for c in checks):
            raise ValueError("missing or incomplete checks")
        record["status"] = "output_error"
        _check_output(read_df(run, art))
        record["status"] = "export_error"
        content = (run / art.path).read_bytes()
        if hashlib.sha256(content).hexdigest() != record["sha256"]:
            raise ValueError("artifact changed before export")
        filename = f"{sid}.csv"
        (out / filename).write_bytes(content)
        record.update(status="ok", file=filename)


def run_batch(db: Path, tasks: dict, plans: dict, out: Path) -> dict:
    """The tasks mapping defines the denominator, including missing plans."""
    db, out = Path(db).resolve(), Path(out).resolve()
    if not isinstance(tasks, dict) or not tasks or not isinstance(plans, dict):
        raise ValueError("expected task and plan mappings")
    if any(not re.fullmatch(r"N[0-9]+", sid) for sid in tasks):
        raise ValueError("task IDs must have the form N01")
    if any(p.exists() and p.stat().st_size for p in (Path(str(db) + "-wal"), Path(str(db) + "-journal"))):
        raise ValueError("expected a standalone frozen SQLite image without a WAL or journal")
    source_sha = snapshots.digest(db)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise FileExistsError("output directory must be empty")
    results = {}
    for sid, goal in tasks.items():
        start = perf_counter_ns()
        record = {"file": None, "run_status": None, "source_sha256": source_sha,
                  "attempts": 0, "attempt_ns": 0, "verification_ns": 0}
        try:
            _run_one(sid, goal, plans.get(sid), db, out, record)
        except Exception as exc:
            record["detail"] = f"{type(exc).__name__}: {exc}"
        record["wall_ns"] = perf_counter_ns() - start
        results[sid] = record
        pending = out / "results.tmp"
        pending.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        pending.replace(out / "results.json")
    return results


def _load(path: Path):
    def unique(pairs):
        items = dict(pairs)
        if len(items) != len(pairs):
            raise ValueError(f"duplicate keys in {path.name}")
        return items

    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("db", "tasks", "plans", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    results = run_batch(args.db, _load(args.tasks), _load(args.plans), args.out)
    print(json.dumps(dict(Counter(r["status"] for r in results.values()))))


if __name__ == "__main__":
    main()
