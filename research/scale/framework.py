"""Supplementary AutoDataAgent benchmark with a fixed, offline, nine-step DAG.

Only the planner holds the question schedule. The trusted in-process tool is
stateful for one run. Retries, resume, and external model calls are disabled.
Framework checks cover structure, provenance and nonempty output. Independent
value grading takes place after all timed runs on the versioned CSV artifacts.
"""

import argparse
import csv
import json
from pathlib import Path
import random
from time import perf_counter_ns

HERE = Path(__file__).resolve().parent

import duckdb
import pandas as pd
from agent.core.config import AgentConfig
from agent.core.orchestrator import Orchestrator
from agent.core.task_spec import TaskSpec
from agent.core.types import Step, TaskGraph
from agent.planning.mock_planner import MockPlanner
from agent.planning.replanner import Replanner
from agent.state import snapshots
from agent.state.manager import StateManager
from agent.tools.base import Tool
from agent.tools.builtins._io import write_df_artifact
from inputs import RAW, files, plan
from session import Online, fingerprint, turns


FAMILIES = ("T1", "T2", "F1", "F2")
ARMS = ("cube", "slice", "late", "prove_cube", "adaptive", "proof_slice", "av_slice")
COLUMNS = ["group", "value_json"]


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"), sort_keys=True)


class FixedPlan(MockPlanner):
    label = "mock-fixed"

    def __init__(self, edges):
        self.edges = edges

    def plan(self, goal, ctx):
        source, = ctx.profiles
        steps = []
        for i, request in enumerate([None, *turns(self.edges)]):
            args = {"source": source.path, "name": f"q{i}"}
            if request is None:
                args["edges"] = self.edges
            else:
                args.update(parent=f"q{i-1}", cut=request[0], pct=request[1])
            steps.append(Step(
                step_id=f"s{i}", description=f"Answer Q{i}", tool=TailTool.name,
                args=args, depends_on=[f"s{i-1}"] if i else [],
                output_name=f"q{i}", output_columns=COLUMNS.copy(),
                verify=["schema", "semantic"],
            ))
        if len(steps) != 9:
            raise ValueError("Unexpected question schedule")
        return TaskGraph(goal, steps)


class CachedProof(Online):
    """Exploratory ablation: pay for the same cached narrow join as slice."""
    def report(self, edges, lookahead=()):
        self._sql('CREATE TEMPORARY TABLE joined_cache AS SELECT * FROM '+self.source,
                  'build_slice')
        self.source='joined_cache'
        self.method='prove_scan' if self.method=='proof_slice' else 'adaptive'
        return super().report(edges,lookahead)


class TailTool(Tool):
    name = "offline_tail"
    input_contract = {"source": "Pinned raw-file manifest", "name": "Answer name",
                      "parent": "Prior checkpoint", "edges": "Initial cutpoints",
                      "cut": "Current cutoff", "pct": "Percentage or null for an exact count"}
    required_args = {"source": str, "name": str}
    optional_args = {"parent": str, "cut": int}
    artifact_args = ["parent"]
    output_contract = {"kind": "dataframe"}
    semantic_rules = [{"name": "row_count_positive"}]

    def __init__(self, db, family, arm, minimum, manifest, pinned, stamps):
        self.manifest = manifest
        self.pinned = pinned
        self.paths = [Path(p) for p in pinned]
        self.stamps = stamps
        keys, relation = plan(self.paths, family)
        cls=CachedProof if arm in ('proof_slice','av_slice') else Online
        self._online = cls(db, keys, relation, minimum, arm)
        self.routes = []
        self.previous_hash = None

    def check_sources(self):
        if fingerprint(self.paths) != self.stamps:
            raise ValueError("Physical input changed during session")

    def run(self, args, ctx):
        self.check_sources()
        i = len(self.routes)
        if Path(args["source"]) != self.manifest or args["name"] != f"q{i}":
            raise ValueError("Unexpected manifest or turn")
        if json.loads(self.manifest.read_text(encoding="utf-8")) != self.pinned:
            raise ValueError("Manifest does not match the physical inputs")
        if not i:
            answer = self._online.report(args["edges"])
            route = {"route": "initial"}
        else:
            # Executor resolves this reference through StateManager.validate_input.
            parent = args["parent"]
            if (not parent.valid or parent.name != f"q{i-1}"
                    or parent.meta["sha256"] != self.previous_hash):
                raise ValueError("Online history does not match the verified parent")
            answer, route = self._online.answer(args["cut"], args["pct"])
        table = pd.DataFrame([(k, encode(answer[k])) for k in sorted(answer)], columns=COLUMNS)
        artifact = write_df_artifact(ctx.run_dir, args["name"], table)
        self.previous_hash = snapshots.digest(Path(ctx.run_dir) / artifact.path)
        self.check_sources()
        self.routes.append(route)
        return [artifact]


def execute(raw, out, cfg, family, arm, repeat, pins):
    record = dict(family=family, arm=arm, repeat=repeat, errors=[], correct=False,
                  attempts=[], verification=[], artifacts=[], routes=[], outputs=[])
    db = None
    pinned = None
    start = perf_counter_ns()
    try:
        paths = files(raw, family)
        pinned = {str(p): pins[p.name] for p in paths}
        stamps = fingerprint(paths)
        snapshots.check_inputs(pinned)
        folder = out / f"r{repeat}_{family}_{arm}"
        manifest = folder / "source" / "manifest.json"
        manifest.parent.mkdir(parents=True, exist_ok=False)
        manifest.write_text(json.dumps(pinned, ensure_ascii=False), encoding="utf-8")
        db = duckdb.connect(":memory:", config={
            "threads": cfg["threads"], "memory_limit": cfg["memory"],
            "preserve_insertion_order": False,
        })
        tool = TailTool(db, family, arm, cfg["min_group"][family[0]], manifest, pinned, stamps)
        record["routes"] = tool.routes
        config = AgentConfig(data_root=str(manifest.parent), outputs_root=str(folder),
                             mode="mock", max_attempts=1, max_replans=0)
        engine = Orchestrator(planner=FixedPlan(cfg["edges"][family]), replanner=Replanner(),
                              registry={tool.name: tool}, state_factory=StateManager.new_run,
                              config=config)
        spec = TaskSpec(f"{family} grouped tail queries", sources=[manifest.name],
                        output_columns={f"q{i}": COLUMNS.copy() for i in range(9)})
        summary = engine.run(spec)
        record.update(run_dir=summary.run_dir, status=summary.status, artifacts=summary.artifacts)
        if summary.status != "finished" or summary.n_succeeded != 9:
            record["errors"].append(f"{summary.status}: {summary.n_succeeded}/9 succeeded")
    except Exception as exc:
        record["errors"].append(f"{type(exc).__name__}: {exc}")
    finally:
        if db is not None:
            try:
                db.close()
            except Exception as exc:
                record["errors"].append(f"teardown: {exc}")
        if pinned is not None:
            try:
                snapshots.check_inputs(pinned)
                if fingerprint(paths) != stamps:
                    raise ValueError("Final source stat changed")
            except Exception as exc:
                record["errors"].append(f"final source check: {exc}")
        record["elapsed_ns"] = perf_counter_ns() - start
    return record


def decode_snapshot(folder, art):
    path = folder / art["path"]
    if not art["valid"] or snapshots.digest(path) != art["sha256"]:
        raise ValueError("Invalid or changed answer artifact")
    values = {}
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream)
        if next(rows) != COLUMNS:
            raise ValueError("Invalid answer header")
        for group, encoded in rows:
            if not group or group in values:
                raise ValueError("Empty or duplicate group")
            values[group] = json.loads(encoded)
    return values


def grade(record, expected):
    if "run_dir" not in record:
        return
    folder = Path(record["run_dir"])
    errors = record["errors"]
    trace = json.loads((folder / "trace.json").read_text(encoding="utf-8"))
    for event in trace:
        payload = event["payload"]
        if event["event"] == "attempt_cost":
            record["attempts"].append(payload)
        elif event["event"] == "verification":
            record["verification"].append(payload)
            if not payload["ok"] or any(c["status"] != "passed" for c in payload["checks"]):
                errors.append(f"Coverage failure: {payload['step_id']}")
        elif event["event"] == "step_attempt_failed":
            errors.append(payload["error"])
    for key in ("attempts", "verification", "routes", "artifacts"):
        if len(record[key]) != 9:
            errors.append(f"{len(record[key])} {key}, expected 9")
    artifacts = {a["name"]: a for a in record["artifacts"]}
    for i in range(9):
        answer = None
        try:
            answer = decode_snapshot(folder, artifacts[f"q{i}"])
            # Canonical JSON distinguishes boolean true from integer 1.
            if encode(answer) != encode(expected[i]):
                errors.append(f"Q{i} differs from the independent reference")
        except Exception as exc:
            errors.append(f"Q{i}: {type(exc).__name__}: {exc}")
        record["outputs"].append(answer)
    record["correct"] = not errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("gold", type=Path)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--families", nargs="+", default=FAMILIES)
    parser.add_argument("--arms", nargs="+", default=ARMS)
    args = parser.parse_args()

    def choices(values, allowed):
        selected = [item for v in values for item in v.split(",")]
        if len(set(selected)) != len(selected) or set(selected) - set(allowed):
            parser.error(f"Select distinct values from {allowed}")
        return selected

    families = choices(args.families, FAMILIES)
    arms = choices(args.arms, ARMS)
    raw, out = args.raw.resolve(), args.out.resolve()
    if args.repeats < 1 or out.is_relative_to(raw):
        parser.error("Use positive repeats and an output directory outside raw data")
    out.mkdir(parents=True, exist_ok=True)
    if (out / "results.json").exists():
        parser.error("Use a fresh output directory")
    cfg = json.loads((HERE / "protocol.json").read_text(encoding="utf-8"))
    pins = dict(RAW)
    if any(f.startswith("F") for f in families):
        pins.update(json.loads((raw / "air" / "setup.json").read_text(encoding="utf-8"))["sha"])
    rng = random.Random(cfg["seeds"][0])
    results = []
    for repeat in range(1, args.repeats + 1):
        rng.shuffle(families)
        for family in families:
            rng.shuffle(arms)
            for arm in arms:
                results.append(execute(raw, out, cfg, family, arm, repeat, pins))
    gold = json.loads(args.gold.read_text(encoding="utf-8"))
    for record in results:
        try:
            grade(record, gold[record["family"]])
        except Exception as exc:
            record["errors"].append(f"grading: {type(exc).__name__}: {exc}")
    (out / "results.json").write_text(encode(results), encoding="utf-8")
    correct = sum(r["correct"] for r in results)
    print(f"{correct}/{len(results)} correct sessions")
    return int(correct != len(results))


if __name__ == "__main__":
    raise SystemExit(main())
