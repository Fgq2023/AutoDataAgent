"""Follow-up after E1. Charge the real framework for repairing each upstream run."""
import csv
import json
import random
import statistics
from contextlib import closing
from pathlib import Path
from time import perf_counter_ns

from agent.core.config import AgentConfig
from agent.core.orchestrator import Orchestrator
from agent.core.task_spec import TaskSpec
from agent.core.types import Step, TaskGraph
from agent.planning.replanner import Replanner
from agent.state.manager import StateManager
from agent.state.store import RunStore
from agent.tools import REGISTRY
from agent.tools.builtins._io import read_df
from research.actions import requests, render
from research.controlled import FixedPlan, canonical
from research.prepare import sha
from research.replay import fork_run


class Direct:
    label = "single-sql"
    def __init__(self, path):
        self.path = str(path)

    def plan(self, goal, ctx):
        return TaskGraph(goal, [Step("terminal", "fused", "sql_query",
            dict(name="terminal", source=self.path,
                 query="SELECT g,SUM(x) AS x,SUM(y) AS y FROM facts GROUP BY g"),
            verify=["schema","semantic"], output_name="terminal")])


def one(source, parent, outputs, arm):
    start = perf_counter_ns()
    planner = Direct(source) if arm == "direct" else FixedPlan(source, ("x", "x"))
    worker = Orchestrator(planner, Replanner(), REGISTRY, StateManager.new_run,
                 AgentConfig(data_root=str(source.parent), outputs_root=str(outputs),
                             mode="mock", max_attempts=1, max_tool_attempts=4, max_replans=0))
    if arm == "fork":
        query = planner.plan("repair", None).get("pre").args["query"]
        branch = fork_run(parent, outputs, {"pre": {"query": query}})
        result = worker.resume(branch)
    else:
        result = worker.run(TaskSpec("Group the measures by g", sources=[source.name],
                          output_columns={"terminal":["g","x","y"]}))
    elapsed = perf_counter_ns()-start
    if result.status != "finished":
        raise ValueError(f"{result.run_dir}: {result.status}")
    run = Path(result.run_dir)
    with closing(RunStore(run / "state.db")) as store:
        art, = store.artifacts_named("terminal", valid_only=True)
        events = store.all_trace()
    executed = [e["payload"]["step_id"] for e in events if e["event"] == "step_attempt"]
    imported = [e["payload"]["step_id"] for e in events if e["event"] == "checkpoint_imported"]
    if set(executed) != {"direct":{"terminal"}, "fork":{"pre","joined","terminal"},
                         "full":{"pre","lookup","joined","terminal"}}[arm]:
        raise ValueError(f"unexpected actual executions: {executed}")
    if imported != (["lookup"] if arm == "fork" else []):
        raise ValueError(f"unexpected imports: {imported}")
    return run, elapsed, executed, read_df(run, art), art.meta["sha256"]


def measure(folder, out, repeats=5):
    manifest = json.loads((folder/"manifest.json").read_bytes())
    rng = random.Random(1337)
    out.mkdir(parents=True, exist_ok=False)
    timings = {}
    with (out/"replay.csv").open("w", encoding="utf-8", newline="") as f:
        log = csv.writer(f)
        log.writerow("family rep order arm elapsed_ns attempts correct sha256 run".split())
        for fid, item in manifest["families"].items():
            meta = manifest["checkpoints"][fid+"/up"]
            parent = folder / fid / meta["run"]
            before = sha(parent / "state.db")
            source = folder / fid / "data/source.db"
            if sha(source) != meta["source_digest"]:
                raise ValueError("source changed")
            records = {"direct": [], "full": [], "fork": []}
            for rep in range(repeats+1):
                order = list(records)
                rng.shuffle(order)
                for pos, arm in enumerate(order):
                    run, ns, steps, df, digest = one(source, parent, out / fid, arm)
                    actual = [render(q, list(df[["g", *q.columns]].itertuples(index=False, name=None)))
                              for q in requests(fid)]
                    correct = canonical(actual) == canonical(item["reference"])
                    log.writerow([fid, rep, pos, arm, ns, "/".join(steps), int(correct),
                                  digest, run.relative_to(out).as_posix()])
                    f.flush()
                    if not correct:
                        raise ValueError(f"incorrect delivery for {fid} {arm}")
                    if rep:
                        records[arm].append(ns)
            if before != sha(parent / "state.db"):
                raise ValueError("parent state changed")
            timings[fid] = {arm: statistics.median(samples) for arm, samples in records.items()}
            print(fid, timings[fid], flush=True)
    result = dict(families=timings, repetitions=repeats,
                  aggregate_ns={arm:sum(x[arm] for x in timings.values()) for arm in records})
    (out/"summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    import sys
    measure(*[Path(p).resolve() for p in sys.argv[1:]])
