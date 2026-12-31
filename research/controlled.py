"""Create real four-node checkpoints, then benchmark equivalent SQLite actions."""
import argparse
import csv
import hashlib
import json
import platform
import random
import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path
from time import perf_counter_ns

import pandas as pd

from agent.core.config import AgentConfig
from agent.core.orchestrator import Orchestrator
from agent.core.task_spec import TaskSpec
from agent.core.types import Step, TaskGraph
from agent.planning.replanner import Replanner
from agent.state.manager import StateManager
from agent.state.store import RunStore
from agent.tools import REGISTRY
from agent.tools.builtins._io import read_df
from research.actions import requests, run_action
from research.families import families
from research.prepare import sha

PROTOCOL = Path(__file__).with_name("pilot_protocol.json")
EXPRESSIONS = {"clean": ("x", "x"), "up": ("z", "x"), "down": ("x", "z"),
               "challenge": ("c", "x")}


def truth(fid, rows):
    """Independent reference on canonical contributions, never a candidate table."""
    x, y = defaultdict(int), defaultdict(int)
    for _, g, a, _, b, _ in rows:
        x[g] += a
        y[g] += b
    x, y = dict(x), dict(y)
    if fid == "D01":
        return x, sum(x.values())
    if fid == "D02":
        region = defaultdict(int)
        for order, n in x.items():
            region[order.partition("|")[0]] += n
        return x, dict(region)
    if fid == "D03":
        return x, len([a for a in x.values() if a > 0])
    if fid == "D04":
        return x, {g: v >= 80 for g, v in x.items()}
    if fid in ("D05", "D12"):
        return y, {g: [x[g], y[g]] for g in x}
    if fid == "D06":
        return tuple({g: Fraction(x[g], y[g]) >= Fraction(p, 100) for g in x}
                     for p in (45, 50))
    if fid in ("D07", "D11"):
        ratios = {g: Fraction(x[g], y[g]) for g in x}
        cutoff = Fraction(7, 10) if fid == "D07" else 750
        return {g: str(q) for g, q in ratios.items()}, {g: q >= cutoff for g, q in ratios.items()}
    if fid == "D08":
        grouped = defaultdict(list)
        for d, v in x.items():
            grouped[d.rsplit("-", 1)[0]].append(v)
        return ({m: sum(v) for m, v in grouped.items()}, {m: max(v) for m, v in grouped.items()})
    if fid == "D09":
        return x, y
    if fid == "D10":
        # Row-number top three, with all ties at the third position.
        return sum(x.values()), sorted(g for g, amount in x.items()
                                       if sum(v > amount for v in x.values()) < 3)
    raise ValueError(fid)


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def build(path, rows):
    dim = {}
    for k, g, *nums in rows:
        if not k or not g or dim.setdefault(k, g) != g or any(type(n) is not int for n in nums):
            raise ValueError("violated contribution contract")
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE facts(k TEXT,g TEXT,x INTEGER,z INTEGER,y INTEGER,c INTEGER);
            CREATE TABLE dim(k TEXT PRIMARY KEY,g TEXT);
        """)
        db.executemany("INSERT INTO facts VALUES (?,?,?,?,?,?)", rows)
        db.executemany("INSERT INTO dim VALUES (?,?)", sorted(dim.items()))
        db.execute("CREATE INDEX by_group ON facts(g)")


class FixedPlan:
    label = "controlled"
    def __init__(self, db, expressions):
        self.db = str(db)
        self.source, self.measure = expressions

    def plan(self, goal, ctx):
        def node(name, tool, args, deps=()):
            return Step(name, name, tool, dict(name=name, **args), list(deps),
                        ["schema", "semantic"], output_name=name)
        return TaskGraph(goal, [
            node("pre", "sql_query", dict(source=self.db, query=(
                f"SELECT k,SUM({self.source}) AS x,SUM(z) AS z,SUM(y) AS y FROM facts GROUP BY k"))),
            node("lookup", "sql_query", dict(source=self.db, query="SELECT k,g FROM dim")),
            node("joined", "join", dict(left="pre", right="lookup", on="k", how="inner",
                 cardinality="one_to_one", require_left_match=True), ["pre", "lookup"]),
            node("terminal", "aggregate", dict(input="joined", group_by="g",
                 value_columns=[self.measure, "y"]), ["joined"]),
        ])


def execute(source, runs, expressions):
    config = AgentConfig(data_root=str(source.parent), outputs_root=str(runs), mode="mock",
                         max_attempts=1, max_tool_attempts=4, max_replans=0)
    planner = FixedPlan(source, expressions)
    worker = Orchestrator(planner, Replanner(), REGISTRY, StateManager.new_run, config)
    start = perf_counter_ns()
    result = worker.run(TaskSpec("Group the measures by g", sources=[source.name],
                      output_columns={"terminal": ["g", expressions[1], "y"]}))
    wall = perf_counter_ns()-start
    run = Path(result.run_dir)
    if result.status != "finished":
        raise RuntimeError(f"failed checkpoint: {run}")
    with closing(RunStore(run / "state.db")) as store:
        artifacts = {a.name: a for a in store.all_artifacts(valid_only=False)}
        events = store.all_trace()
    checks = [e["payload"] for e in events if e["event"] == "verification"]
    costs = [e["payload"] for e in events if e["event"] == "attempt_cost"]
    if not (len(artifacts) == len(costs) == len(checks) == 4
            and all(c["checks"] and all(t["status"] == "passed" for t in c["checks"]) for c in checks)
            and all(a.valid for a in artifacts.values())
            and {a["attempt_id"] for a in costs} == {1, 2, 3, 4}):
        raise ValueError(f"incomplete evidence at {run}")
    frames = {name: read_df(run, a) for name, a in artifacts.items()}
    info = dict(run=str(run.relative_to(runs.parent)), wall_ns=wall, attempts=costs,
                verification_ns=sum(c["verification_ns"] for c in checks),
                artifact_bytes=sum((run/a.path).stat().st_size for a in artifacts.values()),
                identities={name: a.meta["typed_identity"] for name, a in artifacts.items()},
                source_digest=sha(source), expressions=expressions)
    return frames, info


def stage(source, frames, measure):
    """Read-only source, private in-memory database. Same access for every action."""
    db = sqlite3.connect(":memory:")
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True)) as ref:
        ref.backup(db)
    db.executescript("""
        CREATE TABLE cached_dim(k TEXT PRIMARY KEY,g TEXT);
        CREATE TABLE joined(k TEXT,g TEXT,x INTEGER,y INTEGER);
        CREATE TABLE terminal(g TEXT PRIMARY KEY,x INTEGER,y INTEGER);
    """)
    for table, name, cols in (("cached_dim", "lookup", ["k", "g"]),
                              ("joined", "joined", ["k", "g", "x", "y"]),
                              ("terminal", "terminal", ["g", measure, "y"])):
        values = frames[name][cols].itertuples(index=False, name=None)
        db.executemany(f"INSERT INTO {table} VALUES ({','.join('?' for _ in cols)})", values)
    db.commit()
    db.execute("PRAGMA query_only=ON")
    return db


def benchmark(db, fid, state, gold, settings, rng, writer, outputs):
    expressions = EXPRESSIONS[state]
    goals = requests(fid)
    if (goals[0].columns == goals[1].columns) != (fid in settings["same_columns"]):
        raise ValueError("column classification changed")
    for rep in range(settings["warm"]+1):
        order = [(side, arm) for side in (0, 1) for arm in settings["actions"]]
        rng.shuffle(order)
        for i, (side, arm) in enumerate(order):
            answer, route, error = "", [], ""
            start = perf_counter_ns()
            try:
                answer, route = run_action(arm, db, expressions, goals[side])
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            elapsed = perf_counter_ns()-start
            encoded = answer.encode("utf-8")
            digest = hashlib.sha256(encoded).hexdigest()
            if answer:
                outputs.setdefault(digest, json.loads(answer))
            writer.writerow((fid, state, side, rep, i, arm, elapsed, int(answer == gold[side]),
                             len(encoded), digest, "/".join(route), error))


def pilot(source, out):
    source, out = source.resolve(), out.resolve()
    spec = json.loads(PROTOCOL.read_text(encoding="utf-8"))
    if sha(source) != spec["source"]:
        raise ValueError("expected the frozen UCI development database")
    settings = spec["controlled"]
    rng = random.Random(spec["seed"])
    out.mkdir(parents=True, exist_ok=False)
    initial = perf_counter_ns()
    prepared = list(families(source))
    protocol_hash = hashlib.sha256(PROTOCOL.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    meta = dict(adapt_ns=perf_counter_ns()-initial, source=sha(source), protocol=protocol_hash,
                python=platform.python_version(), pandas=pd.__version__, sqlite=sqlite3.sqlite_version,
                platform=platform.platform(), checkpoints={}, families={})
    if [f for f, _ in prepared] != [f"D{i:02}" for i in range(1,13)]:
        raise ValueError("missing families")
    outputs = {}
    with (out / "trials.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow("family state side rep order arm wall_ns correct output_bytes digest route error".split())
        for fid, rows in prepared:
            gold = tuple(map(canonical, truth(fid, rows)))
            frozen = out / fid / "data" / "source.db"
            frozen.parent.mkdir(parents=True)
            t = perf_counter_ns()
            build(frozen, rows)
            meta["families"][fid] = dict(build_ns=perf_counter_ns()-t, n=len(rows),
                bytes=frozen.stat().st_size, goals=[asdict(q) for q in requests(fid)],
                reference=[json.loads(a) for a in gold])
            for state in settings["states"]:
                pair = fid+"/"+state
                frames, info = execute(frozen, out / fid / "runs", EXPRESSIONS[state])
                start = perf_counter_ns()
                with closing(stage(frozen, frames, EXPRESSIONS[state][1])) as db:
                    info["stage_ns"] = perf_counter_ns()-start
                    benchmark(db, fid, state, gold, settings, rng, writer, outputs)
                meta["checkpoints"][pair] = info
                file.flush()
                (out / "manifest.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            print(fid, len(rows), flush=True)
    (out / "deliveries.json").write_text(json.dumps(outputs, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    pilot(**vars(parser.parse_args()))
