"""Regression tests for repeated experiments and read consistency."""
import json
from pathlib import Path
import sqlite3
from contextlib import closing

import pytest

from agent.core.types import TaskGraph, Step
from agent.state.snapshots import freeze_sources, source_digest
from tests.conftest import TREND_GOAL


def test_concurrent_runs_get_distinct_roots(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from agent.state.manager import StateManager

    def allocate(i):
        state = StateManager.new_run(tmp_path, str(i), TaskGraph(str(i), []))
        try:
            rows = state.store.conn.execute("SELECT goal FROM runs").fetchall()
            assert [r["goal"] for r in rows] == [str(i)]
            return state.run_dir
        finally:
            state.close()

    with ThreadPoolExecutor(max_workers=4) as workers:
        assert len(set(workers.map(allocate, range(8)))) == 8


def trace(result, kind):
    return [row["payload"] for row in json.loads(Path(result.trace_path).read_text(encoding="utf8"))
            if row["event"] == kind]


def test_same_template_twice_not_an_empty_success(orchestrator, monkeypatch, data_root):
    spec = TaskGraph("test", [Step("a", "raw", "load_data",
        {"source": str(data_root / "sales.csv")}, output_name="raw")])
    monkeypatch.setattr(orchestrator.planner, "plan", lambda *_: spec)
    first = orchestrator.run("test")
    second = orchestrator.run("test")
    assert first.run_dir != second.run_dir
    for result in [first, second]:
        assert result.n_succeeded == len(result.artifacts) == len(trace(result, "step_attempt")) == 1
    assert "name" not in spec.steps[0].args
    assert not spec.done()


def test_attempt_identity_and_cost_after_replan(orchestrator):
    orchestrator.config.inject_failure = "s3:permanent"
    result = orchestrator.run(TREND_GOAL)
    attempts = trace(result, "step_attempt")
    assert [item["attempt_id"] for item in attempts] == list(range(1, len(attempts)+1))
    assert [item["attempt"] for item in attempts if item["step_id"] == "s3"] == [1, 2, 3]
    costs = trace(result, "attempt_cost")
    assert len(costs) == len(attempts)
    assert all(c["elapsed_ns"] > 0 for c in costs)
    done = trace(result, "verification") + trace(result, "step_attempt_failed")
    assert {e["attempt_id"] for e in done} == {e["attempt_id"] for e in attempts}
    assert all(e["verification_ns"] >= 0 for e in trace(result, "verification"))


def test_wal_snapshot_and_resume(orchestrator, data_root, tmp_path):
    db = data_root / "orders.db"
    with closing(sqlite3.connect(db)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        writer.execute("UPDATE orders SET amount=101 WHERE id=1")
        writer.commit()
        saved = tmp_path / "static"
        assert set(freeze_sources(data_root, ["sales.csv", db.name], saved)) == {"sales.csv", "orders.db"}
        main = db.read_bytes()
        first = orchestrator.run(TREND_GOAL, cancelled=lambda: True)
        before = source_digest(db)
        writer.execute("UPDATE orders SET amount=900 WHERE id=1")
        writer.commit()
        assert main == db.read_bytes()
        assert before != source_digest(db)
        with pytest.raises(ValueError, match="input changed"):
            orchestrator.resume(first.run_dir)
        with closing(sqlite3.connect(saved / db.name)) as reader:
            assert reader.execute("SELECT amount FROM orders WHERE id=1").fetchone()[0] == 101
    with pytest.raises(FileExistsError):
        freeze_sources(data_root, [db.name], saved)
    with pytest.raises(ValueError):
        freeze_sources(data_root, ["../outside.db"], tmp_path / "another")
