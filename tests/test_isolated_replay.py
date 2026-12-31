"""Offline replay uses immutable parent evidence and independent run storage."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from agent.core.task_spec import TaskSpec
from agent.core.types import Step, TaskGraph
from agent.state import journal, snapshots
from agent.state.manager import StateManager
from agent.state.store import RunStore
from agent.tools.builtins._io import read_df
from research.replay import fork_run


def _node(name, tool, deps=(), **args):
    return Step(name, name, tool, dict(name=name, **args), list(deps),
                ["schema", "semantic"], output_name=name)


@pytest.fixture()
def parent(orchestrator, data_root):
    source = str(data_root / "orders.db")
    steps = [
        _node("pre", "sql_query", source=source,
              query="SELECT customer_id AS k, amount, 1 AS units FROM orders"),
        _node("money", "aggregate", ["pre"], input="pre", group_by="k", value_columns=["amount"]),
        _node("counts", "aggregate", ["pre"], input="pre", group_by="k", value_columns=["units"]),
        _node("both", "join", ["money", "counts"], left="money", right="counts",
              on="k", how="left", cardinality="one_to_one"),
        _node("lookup", "sql_query", source=source, query="SELECT id AS k, city FROM customers"),
        _node("joined", "join", ["both", "lookup"], left="both", right="lookup",
              on="k", how="inner", cardinality="one_to_one"),
        _node("terminal", "aggregate", ["joined"], input="joined", group_by="city",
              value_columns=["amount", "units"]),
        # Pure scheduling edge with no input artifact.
        _node("audit", "sql_query", ["money"], source=source, query="SELECT count(*) AS n FROM orders"),
    ]
    orchestrator.config.max_attempts = 1
    orchestrator.config.max_tool_attempts = len(steps)
    orchestrator.config.inject_failure = "unused"
    orchestrator.planner.plan = lambda goal, ctx: TaskGraph(goal, steps[::-1])
    result = orchestrator.run(TaskSpec("by city", sources=["orders.db"],
                                       output_columns={"terminal": ["city", "amount", "units"]}))
    assert result.status == "finished"
    return Path(result.run_dir)


def _tree(run):
    return {p.relative_to(run): snapshots.digest(p) for p in run.rglob("*") if p.is_file()}


_DOUBLE = {"pre": {"query": "SELECT customer_id AS k, 2 * amount AS amount, 1 AS units FROM orders"}}
_LOOKUP = {"lookup": {"query": "SELECT id AS k, upper(city) AS city FROM customers"}}


def test_reverse_diamond_and_control_edges_resume_with_fresh_budget(parent, tmp_path, orchestrator):
    before = _tree(parent)
    run = fork_run(parent, tmp_path / "branches", _DOUBLE)
    with closing(RunStore(run / "state.db")) as db:
        manifest = journal.load(db)
        assert manifest["config"]["inject_failure"] is None
        assert manifest["elapsed"] == manifest["model_requests"] == 0
        assert manifest["parent_run_id"] == parent.name != run.name
        assert [a.name for a in db.all_artifacts()] == ["lookup"]
        assert db.artifact("lookup").meta["imported_from"] == {
            "parent_run_id": parent.name, "parent_artifact_id": "lookup",
        }
        assert all(r["attempts"] == 0 for r in db.step_rows())
        assert not any(e["event"] == "step_attempt" for e in db.all_trace())
    result = orchestrator.resume(run)
    assert result.status == "finished"
    with closing(RunStore(run / "state.db")) as db:
        attempts = [e["payload"] for e in db.all_trace() if e["event"] == "step_attempt"]
        assert [a["attempt_id"] for a in attempts] == list(range(1, 8))
        assert {a["step_id"] for a in attempts} == {
            "pre", "money", "counts", "both", "joined", "terminal", "audit",
        }
        answer = read_df(run, db.artifact("terminal")).set_index("city")
        assert answer["amount"].to_dict() == {"sz": 300.0, "gz": 1150.0}
    assert _tree(parent) == before


def test_concurrent_forks_do_not_share_bytes_or_lineage(parent, tmp_path, orchestrator):
    before = _tree(parent)
    root = tmp_path / "branches"
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(lambda _: fork_run(parent, root, _LOOKUP), range(2))
    assert a != b
    with closing(RunStore(a / "state.db")) as db:
        path = db.artifact("both").path
        assert db.provenance("both").input_artifact_ids == ["money", "counts"]
        assert {x.name for x in db.all_artifacts()} == {"pre", "money", "counts", "both", "audit"}
    (a / path).write_bytes(b"changed!")
    with pytest.raises(ValueError, match="artifact changed"):
        orchestrator.resume(a)
    assert orchestrator.resume(b).status == "finished"
    with closing(RunStore(b / "state.db")) as db:
        assert set(read_df(b, db.artifact("terminal")).city) == {"SZ", "GZ"}
        assert sum(r["attempts"] for r in db.step_rows()) == 3
    assert _tree(parent) == before


def test_partial_import_is_never_resumable(parent, tmp_path, monkeypatch, orchestrator):
    root = tmp_path / "branches"
    register = StateManager.register_artifacts

    def interrupted(self, step, *args):
        if step.step_id == "both":
            raise RuntimeError("import interrupted")
        return register(self, step, *args)

    monkeypatch.setattr(StateManager, "register_artifacts", interrupted)
    with pytest.raises(RuntimeError, match="interrupted"):
        fork_run(parent, root, _LOOKUP)
    (run,) = root.iterdir()
    with closing(RunStore(run / "state.db")) as db:
        assert journal.load(db)["phase"] == "fork_import"
        assert not db.all_artifacts()
    with pytest.raises(ValueError, match="incomplete"):
        orchestrator.resume(run)


def test_import_remaps_retry_versions_without_copying_attempts(data_root, orchestrator, tmp_path):
    steps = [
        _node("raw", "load_data", source=str(data_root / "sales.csv")),
        _node("regional", "aggregate", ["raw"], input="raw", group_by="region",
              value_columns=["units", "revenue"]),
        _node("result", "aggregate_pivot", ["regional"], input="regional", group_by="region",
              value_columns=["units"]),
    ]
    orchestrator.planner.plan = lambda goal, ctx: TaskGraph(goal, steps)
    run = Path(orchestrator.run(TaskSpec("totals", sources=["sales.csv"])).run_dir)
    with closing(RunStore(run / "state.db")) as db:
        graph = TaskGraph.from_dict(journal.load(db)["plan"])
        StateManager(run, db, run.name, graph.goal, graph).invalidate_step_artifacts("raw")
    assert orchestrator.resume(run).status == "finished"
    child = fork_run(run, tmp_path / "branches", {"result": {"value_columns": ["revenue"]}})
    assert orchestrator.resume(child).status == "finished"
    with closing(RunStore(child / "state.db")) as db:
        assert db.artifact("raw").meta["imported_from"]["parent_artifact_id"] == "raw_v2"
        assert db.provenance("regional").input_artifact_ids == ["raw"]
        assert db.provenance("result").input_artifact_ids == ["regional"]
        assert [r["attempts"] for r in db.step_rows()] == [0, 0, 1]
        assert list(read_df(child, db.artifact("result"))) == ["region", "revenue"]


def test_refuses_changed_bindings_bad_arguments_and_parent_corruption(parent, tmp_path, data_root):
    root = tmp_path / "branches"
    for patch in ({"joined": {"left": "money"}}, {"pre": {"source": "other.db"}},
                  {"pre": {"query": "DELETE FROM orders"}}, {"money": {"value_columns": "value"}},
                  {"absent": {}}, {"both": {"how": "outer"}}):
        with pytest.raises(ValueError):
            fork_run(parent, root, patch)
    with pytest.raises(ValueError, match="outside"):
        fork_run(parent, parent / "new", _DOUBLE)
    # Corruption in a node slated for replacement must still reject this baseline.
    with closing(RunStore(parent / "state.db")) as db:
        (parent / db.artifact("pre").path).write_bytes(b"changed")
    with pytest.raises(ValueError, match="artifact changed"):
        fork_run(parent, root, _DOUBLE)
    (data_root / "orders.db").rename(data_root / "moved.db")
    with pytest.raises(ValueError, match="input changed"):
        fork_run(parent, root, _DOUBLE)
    assert not root.exists()
