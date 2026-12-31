"""Isolated, offline branches of completed tabular runs with fixed dependencies."""

from contextlib import closing
from graphlib import TopologicalSorter
from pathlib import Path
import shutil
import sqlite3
import tempfile
from time import perf_counter_ns

from agent.core.config import AgentConfig
from agent.core.task_spec import TaskSpec
from agent.core.types import StepResult, StepStatus, TaskGraph
from agent.planning.validation import validate_graph
from agent.state import journal, snapshots
from agent.state.manager import StateManager
from agent.state.store import RunStore
from agent.tools import REGISTRY
from agent.tools.base import ArtifactSpec
from agent.tools.builtins._io import output_path
from agent.tools.builtins.sql_query import assert_read_only
from agent.verification.task import validate_plan_contracts
from agent.verification.verifier import Verifier


_TOOLS = {k: REGISTRY[k] for k in ("load_data", "sql_query", "join", "aggregate", "aggregate_pivot")}


def _validate_plan(graph, manifest):
    validate_graph(graph, _TOOLS)
    config, spec = AgentConfig(**manifest["config"]), TaskSpec(**manifest["spec"])
    validate_plan_contracts(graph, config.task_contracts)
    tracked = set(manifest["inputs"])
    allowed = ({str((Path(config.data_root) / name).resolve()) for name in spec.sources}
               if spec.sources else tracked)
    contracts = {str(Path(c["source"]).resolve()) for c in config.task_contracts}
    if not tracked or not (allowed | contracts) <= tracked:
        raise ValueError("untracked source in parent run")
    columns = {s.output_name: s.output_columns for s in graph.steps}
    if any(columns.get(k) != v for k, v in spec.output_columns.items()):
        raise ValueError("plan conflicts with TaskSpec columns")
    for step in graph.steps:
        args = step.args
        if "source" in args and str(Path(args["source"]).resolve()) not in allowed:
            raise ValueError("source outside TaskSpec")
        if step.tool == "sql_query":
            assert_read_only(args["query"])
        if step.tool == "join" and (args["how"] not in ("left", "inner")
                                    or args["cardinality"] not in ("one_to_one", "one_to_many", "many_to_one")):
            raise ValueError("unsupported join arguments")


def _revised_plan(parent, manifest, changes):
    graph = TaskGraph.from_dict(parent.graph.to_dict())
    if not isinstance(changes, dict) or changes.keys() - set(graph.ids()):
        raise ValueError("expected changes keyed by known step IDs")
    invalidated = set(changes)
    for sid, patch in changes.items():
        step = graph.get(sid)
        tool = _TOOLS[step.tool]
        editable = set(tool.input_contract) - {"name", "source", *tool.artifact_args}
        if not isinstance(patch, dict) or patch.keys() - editable:
            raise ValueError(f"unsupported argument or binding change for {sid!r}")
        step.args.update(patch)
        # Includes control dependencies and the actual artifact version edges.
        invalidated.update(parent._descendants(sid))
    _validate_plan(graph, manifest)
    return graph, invalidated


def _import(parent, child, invalidated, verifier):
    # Rebind old version IDs to new local IDs, including when a parent retried.
    versions = {}
    deps = {s.step_id: s.depends_on for s in child.graph.steps}
    for sid in TopologicalSorter(deps).static_order():
        if sid in invalidated:
            continue
        step = child.graph.get(sid)
        old = parent.lookup(step.output_name)
        inputs = parent.store.provenance(old.artifact_id).input_artifact_ids
        link = {"parent_run_id": parent.run_id, "parent_artifact_id": old.artifact_id}
        target = output_path(child.run_dir, old.name, ".csv")
        shutil.copyfile(parent.run_dir / old.path, target)
        spec = ArtifactSpec(old.name, old.kind, target.relative_to(child.run_dir).as_posix(),
                            {**old.meta, "imported_from": link})
        (art,) = child.register_artifacts(step, [spec], [versions[i] for i in inputs])
        if art.meta["typed_identity"] != old.meta["typed_identity"]:
            raise ValueError(f"artifact changed during import: {old.name}")
        result = StepResult(sid, outputs=[art.artifact_id], attempts=0)
        start = perf_counter_ns()
        verdict = verifier.verify(step, result, child)
        elapsed = perf_counter_ns() - start
        if not verdict.ok:
            raise ValueError(f"import verification failed for {sid!r}: {verdict.failed_checks()}")
        child.trace("checkpoint_imported", {
            **link, "step_id": sid, "artifact_id": art.artifact_id,
            "typed_identity": art.meta["typed_identity"], "verification_ns": elapsed,
        })
        child.checkpoint(step, result, verdict, StepStatus.SUCCEEDED)
        versions[old.artifact_id] = art.artifact_id


def fork_run(parent: Path, outputs_root: Path, changes: dict[str, dict]) -> Path:
    """Create a fresh branch; call Orchestrator.resume on the returned path.

    Only tool parameters may change. The graph, sources, output bindings and
    task contracts stay fixed. Imported checkpoints consume no tool attempts.
    """
    parent, outputs_root = Path(parent).resolve(), Path(outputs_root).resolve()
    if outputs_root.is_relative_to(parent):
        raise ValueError("branch must be outside its parent run")
    with closing(RunStore(":memory:")) as original:
        # Do not initialize tables, take a writable lock or export into the parent.
        uri = (parent / "state.db").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as reader:
            reader.backup(original.conn)
        manifest = journal.load(original)
        events = original.all_trace()
        if (manifest.get("version") != 1 or manifest.get("phase") != "execution"
                or manifest["active_since"] is not None or not events
                or events[-1]["event"] != "run_finished" or events[-1]["payload"]["status"] != "finished"
                or any(r["status"] not in ("succeeded", "recovered") for r in original.step_rows())):
            raise ValueError("requires a completed parent run")
        graph = TaskGraph.from_dict(manifest["plan"])
        _validate_plan(graph, manifest)
        snapshots.check_inputs(manifest["inputs"])
        (row,) = original.conn.execute("SELECT run_id,goal FROM runs")
        previous = StateManager(parent, original, row["run_id"], row["goal"], graph)
        previous.validate_checkpoints(_TOOLS)
        revised, invalidated = _revised_plan(previous, manifest, changes)

        outputs_root.mkdir(parents=True, exist_ok=True)
        run = Path(tempfile.mkdtemp(prefix="fork_", dir=outputs_root))
        (run / "artifacts").mkdir()
        with closing(RunStore(run / "state.db")) as store:
            child = StateManager(run, store, run.name, previous.goal, revised)
            store.insert_run(child.run_id, child.goal)
            store.insert_steps(revised.steps)
            config = manifest["config"]
            config.update(outputs_root=str(outputs_root), inject_failure=None, mode="mock")
            manifest.update(phase="fork_import", plan=revised.to_dict(), elapsed=0.0,
                            model_requests=0, model_identity={}, parent_run_id=previous.run_id)
            journal.initialize(child, manifest)
            child.trace("run_forked", {"parent_run_id": previous.run_id,
                                      "changes": changes, "invalidated": sorted(invalidated)})
            verifier = Verifier(_TOOLS, config["task_contracts"], manifest["spec"]["allow_empty"])
            with store.transaction():
                _import(previous, child, invalidated, verifier)
                child.validate_checkpoints(_TOOLS)
                snapshots.check_inputs(manifest["inputs"])
            child.export_trace()
            # Publish last. A partial import cannot be mistaken for a resumable plan.
            manifest["phase"] = "execution"
            journal.save(child, manifest)
        return run
