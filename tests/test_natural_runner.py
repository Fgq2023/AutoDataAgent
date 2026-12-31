"""The natural-task runner has no access to a grader or answer key."""

import csv
import json
from pathlib import Path
import subprocess
import sys

import pytest

from agent.state.snapshots import digest
from research.natural_runner import run_batch


def test_cli_one_attempt_isolated_typed_table(data_root, tmp_path):
    source = data_root / "orders.db"
    before = digest(source)
    tasks, plans, out = tmp_path / "tasks.json", tmp_path / "plans.json", tmp_path / "out"
    tasks.write_text(json.dumps({"N01": "各客户订单总额"}), encoding="utf-8")
    plans.write_text(json.dumps({"N01": """
        SELECT printf('%03d',customer_id) AS key, SUM(amount) AS value
        FROM orders GROUP BY customer_id ORDER BY customer_id
    """}), encoding="utf-8")
    subprocess.run([sys.executable, "-B", "-m", "research.natural_runner",
                    "--db", str(source), "--tasks", str(tasks), "--plans", str(plans),
                    "--out", str(out)], check=True, timeout=30)
    record = json.loads((out / "results.json").read_text(encoding="utf-8"))["N01"]
    assert record["status"] == "ok" and record["run_status"] == "finished"
    assert record["attempts"] == 1
    assert record["wall_ns"] >= record["attempt_ns"] >= record["verification_ns"] > 0
    assert record["source_sha256"] == before == digest(source)
    assert record["source_version"].startswith("sqlite-backup-v1:")
    assert record["typed_identity"] != record["sha256"] == digest(out / record["file"])
    assert record["valid"] and record["n_rows"] == 2
    with (out / record["file"]).open(encoding="utf-8", newline="") as stream:
        assert list(csv.reader(stream)) == [["key", "value"], ["001", "150.0"], ["002", "575.0"]]
    trace = json.loads((out / record["run_dir"] / "trace.json").read_text(encoding="utf-8"))
    start = next(e["payload"] for e in trace if e["event"] == "run_started")
    assert start["profiles"] == ["database"]
    assert not Path(start["data_root"]).exists()
    assert not any(e["event"] == "model_request" for e in trace)


def test_failed_plans_stay_in_denominator_without_export(data_root, tmp_path):
    source, out = data_root / "orders.db", tmp_path / "out"
    before = digest(source)
    plans = {
        "N01": "DELETE FROM orders",
        "N02": "SELECT 'k' AS key, 2 AS value; DROP TABLE orders",
        "N03": "SELECT missing_column FROM orders",
        "N04": "SELECT 'k' AS label, 1 AS value",
        "N05": "SELECT 'k' AS key, 1 AS value WHERE 0",
        "N06": "SELECT 1 AS key, 1 AS value",
        "N07": "SELECT ' ' AS key, 1 AS value",
        "N08": "SELECT 'k' AS key, amount AS value FROM orders",
        "N09": "SELECT 'k' AS key, '1' AS value",
        "N10": "SELECT 'k' AS key, 1e999 AS value",
        "N11": "SELECT 'k' AS key, NULL AS value",
    }
    tasks = {sid: "Summarize orders" for sid in [*plans, "N12"]}
    results = run_batch(source, tasks, plans, out)
    assert results.keys() == tasks.keys()
    assert [r["status"] for r in results.values()] == [
        "invalid_plan", "invalid_plan", "execution_failed",
        "verification_failed", "verification_failed", *(["output_error"] * 6), "missing_plan",
    ]
    assert all(r["file"] is None and r["attempts"] <= 1 for r in results.values())
    assert results["N03"]["attempt_ns"] > 0
    assert results["N04"]["verification_ns"] > 0 and not results["N04"]["valid"]
    assert results["N06"]["run_status"] == "finished"
    assert not list(out.glob("*.csv"))
    assert digest(source) == before
    with pytest.raises(FileExistsError):
        run_batch(source, tasks, plans, out)


def test_rejects_unfrozen_input_and_unsafe_task_id(data_root, tmp_path):
    source, out = data_root / "orders.db", tmp_path / "out"
    with pytest.raises(ValueError, match="task IDs"):
        run_batch(source, {"../N01": "test"}, {}, out)
    Path(str(source) + "-wal").write_bytes(b"not standalone")
    with pytest.raises(ValueError, match="standalone"):
        run_batch(source, {"N01": "test"}, {}, out)
    assert not out.exists()
