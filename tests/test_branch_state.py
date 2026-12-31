"""Regression tests for selective recomputation and trustworthy checkpoints."""

import json
from contextlib import closing
from pathlib import Path

import pytest

from agent.core.task_spec import TaskSpec
from agent.core.types import Step, StepStatus, TaskGraph
from agent.state import journal
from agent.state.manager import StateManager, typed_identity
from agent.state.store import RunStore
from agent.tools import REGISTRY
from agent.tools.builtins._io import read_df


def _step(name, tool, deps=(), **args):
    return Step(name, name, tool, dict(name=name, **args), list(deps),
                ["schema", "semantic"], name)


def _run(agent, steps):
    spec = TaskSpec("Compute orders by city", sources=["orders.db"])
    agent.planner.plan = lambda goal, ctx: TaskGraph(goal, steps)
    result = agent.run(spec)
    assert result.status == "finished"
    return Path(result.run_dir)


@pytest.fixture()
def plan(data_root):
    source = str(data_root / "orders.db")
    # Deliberately place net before its parents and stats after both branches.
    return [
        _step("sales", "sql_query", source=source, query="SELECT customer_id, amount FROM orders"),
        _step("net", "aggregate", ["joined"], input="joined", group_by="city",
              value_columns=["amount"]),
        _step("dim", "sql_query", source=source, query="SELECT id AS customer_id, city FROM customers"),
        _step("joined", "join", ["sales", "dim"], left="sales", right="dim", on="customer_id",
              how="inner", cardinality="many_to_one", require_left_match=True),
        _step("stats", "sql_query", source=source, query="SELECT count(*) AS n FROM orders"),
    ]


@pytest.fixture()
def state(orchestrator, plan):
    path = _run(orchestrator, plan)
    with closing(RunStore(path / "state.db")) as db:
        graph = TaskGraph.from_dict(journal.load(db)["plan"])
        for row in db.step_rows():
            graph.mark(row["step_id"], StepStatus(row["status"]))
        yield StateManager(path, db, path.name, graph.goal, graph)


@pytest.mark.parametrize("invalidate", [False, True])
def test_selective_reset_then_resume_rebuilds_only_dependents(orchestrator, state, invalidate):
    db = state.store
    if invalidate:
        assert state.invalidate_step_artifacts("joined") == ["joined", "net"]
    else:
        assert state.rollback("dim") == ["joined", "net"]
    assert {a.name for a in db.all_artifacts()} == {"sales", "dim", "stats"}
    for row in db.step_rows():
        sid = row["step_id"]
        status = StepStatus.PENDING if sid in ("joined", "net") else StepStatus.SUCCEEDED
        assert state.graph.status_of(sid) == row["status"] == status
        assert row["attempts"] == 1
    result = orchestrator.resume(state.run_dir)
    assert result.status == "finished"
    assert {a.artifact_id for a in db.all_artifacts()} == {
        "sales", "dim", "joined_v2", "net_v2", "stats",
    }
    assert db.provenance("net_v2").input_artifact_ids == ["joined_v2"]
    assert db.provenance("net").input_artifact_ids == ["joined"]
    for row in db.step_rows():
        assert row["attempts"] == (2 if row["step_id"] in ("joined", "net") else 1)
    totals = read_df(state.run_dir, db.artifact("net_v2")).set_index("city")["amount"]
    assert totals.to_dict() == {"sz": 150, "gz": 575}


def test_rollback_includes_actual_consumers_when_declared_edge_missing(state):
    state.graph.get("joined").depends_on.remove("dim")
    assert state.rollback("dim") == ["joined", "net"]


def test_rollback_is_atomic_even_inside_an_outer_transaction(state, monkeypatch):
    db = state.store
    before = db.step_rows(), db.all_artifacts(), db.all_trace()
    with pytest.raises(RuntimeError, match="abort"):
        with db.transaction():
            state.invalidate_step_artifacts("joined")
            assert not db.artifact("net").valid
            assert state.graph.status_of("net") == StepStatus.SUCCEEDED
            raise RuntimeError("abort")

    def fail_trace(*args):
        raise RuntimeError("trace failure")

    monkeypatch.setattr(state, "trace", fail_trace)
    with db.transaction():
        with pytest.raises(RuntimeError, match="trace failure"):
            state.rollback("dim")
    assert (db.step_rows(), db.all_artifacts(), db.all_trace()) == before
    assert state.graph.done()


@pytest.mark.parametrize(("update", "message"), [
    ("UPDATE artifacts SET valid=0 WHERE artifact_id='net'", "valid output"),
    ("DELETE FROM provenance WHERE artifact_id='stats'", "missing producer"),
    ("UPDATE provenance SET tool='other' WHERE artifact_id='sales'", "invalid producer"),
    ("UPDATE steps SET tool='other' WHERE step_id='net'", "invalid producer"),
    ("UPDATE steps SET status='failed' WHERE step_id='joined'", "incomplete dependency"),
    ("UPDATE artifacts SET (path,meta)=(SELECT path,meta FROM artifacts WHERE artifact_id='dim') "
     "WHERE artifact_id='sales'", "checkpoint evidence mismatch"),
    ("DELETE FROM trace WHERE event='step_succeeded'", "checkpoint evidence mismatch"),
    ("""UPDATE provenance SET input_ids='["dim","sales"]' WHERE artifact_id='joined'""",
     "input versions"),
])
def test_resume_rejects_inconsistent_successful_subgraph(state, orchestrator, update, message):
    with state.store.conn as db:
        db.execute(update)
    with pytest.raises(ValueError, match=message):
        orchestrator.resume(state.run_dir)


def test_resume_rejects_an_older_input_even_if_bytes_are_identical(state, orchestrator):
    state.invalidate_step_artifacts("joined")
    orchestrator.resume(state.run_dir)
    assert state.artifact("joined").path == state.artifact("joined_v2").path
    with state.store.conn as db:
        db.execute("""UPDATE provenance SET input_ids='["joined"]' WHERE artifact_id='net_v2'""")
    with pytest.raises(ValueError, match="input versions"):
        orchestrator.resume(state.run_dir)


def test_replan_attribution_and_cleared_errors(orchestrator, plan):
    orchestrator.config.inject_failure = "net:permanent"
    path = _run(orchestrator, plan)
    with closing(RunStore(path / "state.db")) as db:
        row = next(r for r in db.step_rows() if r["step_id"] == "net")
        assert row["tool"] == db.provenance("net").tool == "aggregate_pivot"
        assert row["status"] == "recovered" and row["attempts"] == 3
        assert row["error"] is None
        events = db.all_trace()
        last = [e["payload"] for e in events
                if e["event"] == "step_attempt" and e["payload"]["step_id"] == "net"][-1]
        published = next(e["payload"] for e in events
                         if e["event"] == "artifacts_registered" and e["payload"]["step_id"] == "net")
        assert last["attempt_id"] == published["attempt_id"]
        db.update_step("net", StepStatus.SKIPPED, error="cancelled")
        db.update_step("net", StepStatus.SUCCEEDED)
        assert all(r["error"] is None for r in db.step_rows())


def test_identity_distinguishes_sql_types_and_null_masks_without_lineage(orchestrator, data_root):
    queries = {
        "textval": "SELECT '1' AS k",
        "intval": "SELECT 1 AS k",
        "nulls": "SELECT 1 AS k, NULL AS label UNION ALL SELECT 2, 'retail'",
        "empty": "SELECT 1 AS k, '' AS label UNION ALL SELECT 2, 'retail'",
    }
    path = _run(orchestrator, [
        _step(name, "sql_query", source=str(data_root / "orders.db"), query=query)
        for name, query in queries.items()
    ])
    with closing(RunStore(path / "state.db")) as db:
        for x, y in [("textval", "intval"), ("nulls", "empty")]:
            a, b = db.artifact(x), db.artifact(y)
            assert a.path == b.path and a.meta["sha256"] == b.meta["sha256"]
            assert a.meta["typed_identity"] != b.meta["typed_identity"]
            assert a.meta["typed_identity"] == typed_identity(a.kind, {**a.meta, "source": "other"})
            assert not read_df(path, a).equals(read_df(path, b))


@pytest.mark.parametrize("legacy", [True, False])
def test_resume_rejects_unverifiable_decoding_metadata(state, orchestrator, legacy):
    meta = state.artifact("dim").meta
    if legacy:
        del meta["typed_identity"]
    else:
        meta["null_cells"] = {"city": [0]}
    with state.store.conn as db:
        db.execute("UPDATE artifacts SET meta=? WHERE artifact_id='dim'", (json.dumps(meta),))
    assert state.lookup("dim").meta == meta  # still available for inspection
    with pytest.raises(ValueError, match="legacy" if legacy else "interpretation changed"):
        orchestrator.resume(state.run_dir)


def test_literal_version_suffix_is_never_overwritten(orchestrator, plan):
    source = plan[0].args["source"]
    plan.append(_step("net_v2", "sql_query", source=source, query="SELECT 1 AS n"))
    path = _run(orchestrator, plan)
    with closing(RunStore(path / "state.db")) as db:
        graph = TaskGraph.from_dict(journal.load(db)["plan"])
        state = StateManager(path, db, path.name, graph.goal, graph)
        state.invalidate_step_artifacts("net")
        assert orchestrator.resume(path).status == "finished"
        assert state.lookup("net_v2").artifact_id == "net_v2"
        assert state.lookup("net").artifact_id == "net_v3"
        state.validate_checkpoints(REGISTRY)
