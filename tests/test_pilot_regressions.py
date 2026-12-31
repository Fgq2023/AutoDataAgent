"""Synthetic regressions for reproducible offline experiments."""

import json
from pathlib import Path

import pandas as pd
import pytest

from agent.core.task_spec import TaskSpec
from agent.core.types import Step, TaskGraph
from agent.tools.table_codec import read_csv_source, read_table, table_meta


@pytest.fixture
def sales(orchestrator, data_root):
    source = data_root / "input.csv"
    source.write_text("city,v\nA,10\n", encoding="utf-8")

    def plan(goal, ctx):
        return TaskGraph(goal, [
            Step("src", "load", "load_data", {"source": str(source)}, output_name="raw"),
            Step("agg", "sum", "aggregate", {
                "input": "raw", "group_by": "city", "value_columns": ["v"],
            }, ["src"], ["schema", "semantic"], "net"),
        ])

    orchestrator.planner.plan = plan
    return source


def test_restoring_source_cannot_resurrect_a_run_with_detected_drift(
        orchestrator, sales, outputs_root, monkeypatch):
    original = sales.read_bytes()
    attempt = orchestrator._attempt

    def change_during_read(step, *args):
        if step.step_id == "src":
            sales.write_text("city,v\nA,999\n", encoding="utf-8")
        return attempt(step, *args)

    monkeypatch.setattr(orchestrator, "_attempt", change_during_read)
    with pytest.raises(ValueError, match="input changed"):
        orchestrator.run(TaskSpec("sum", sources=[sales.name]))
    monkeypatch.setattr(orchestrator, "_attempt", attempt)
    sales.write_bytes(original)
    with pytest.raises(ValueError, match="input changed"):
        orchestrator.resume(next(outputs_root.iterdir()))


def test_contract_reference_is_checked_even_when_excluded_from_plan(orchestrator, sales):
    reference = sales.with_name("reference.csv")
    reference.write_bytes(sales.read_bytes())
    orchestrator.config.task_contracts = [{
        "kind": "tabular_aggregate", "source_type": "csv", "source": str(reference),
        "artifact": "net", "group_by": [{"column": "city", "output": "city"}],
        "metrics": [{"column": "v", "output": "v", "op": "sum"}],
    }]
    result = orchestrator.run(TaskSpec("sum", sources=[sales.name]))
    assert result.status == "finished"
    reference.write_text("city,v\nA,999\n", encoding="utf-8")
    with pytest.raises(ValueError, match="input changed"):
        orchestrator.resume(result.run_dir)


def test_pause_after_replan_preserves_attempts_and_injection(orchestrator, sales):
    spec = TaskSpec("sum", sources=[sales.name])
    orchestrator.config.inject_failure = "agg:permanent"
    expected = orchestrator.run(spec)
    replan = orchestrator.replanner.replan
    paused = False

    def replan_then_pause(*args, **kwargs):
        nonlocal paused
        graph = replan(*args, **kwargs)
        paused = True
        return graph

    orchestrator.replanner.replan = replan_then_pause
    before = orchestrator.run(spec, cancelled=lambda: paused)
    assert before.status == "finished_with_failures"
    actual = orchestrator.resume(before.run_dir)

    def attempts(result):
        events = json.loads(Path(result.trace_path).read_text(encoding="utf-8"))
        return [e["payload"] for e in events if e["event"] == "step_attempt"]

    assert expected.status == actual.status == "finished"
    assert attempts(actual) == attempts(expected)
    assert attempts(actual)[-1]["local_attempt"] == 1
    assert attempts(actual)[-1]["attempt"] == 3


@pytest.mark.parametrize("suffix", [".csv", ".json"])
def test_large_nullable_identifiers_stay_distinct(orchestrator, sales, suffix):
    source = sales.with_suffix(suffix)
    keys = [2**53, 2**53 + 1, None]
    rows = [{"city": key, "v": amount} for key, amount in zip(keys, [10, 20, 1])]
    if suffix == ".csv":
        source.write_text(f"city,v\n{keys[0]},10\n{keys[1]},20\n,1\n", encoding="utf-8")
    else:
        source.write_text(json.dumps(rows), encoding="utf-8")
    plan = orchestrator.planner.plan

    def select_source(goal, ctx):
        graph = plan(goal, ctx)
        graph.get("src").args["source"] = str(source)
        return graph

    orchestrator.planner.plan = select_source
    result = orchestrator.run(TaskSpec("sum", sources=[source.name]))
    assert result.status == "finished"
    net = next(a for a in result.artifacts if a["name"] == "net" and a["valid"])
    assert (Path(result.run_dir) / net["path"]).read_text().splitlines() == [
        "city,v", f"{keys[0]},10", f"{keys[1]},20"]


def test_extra_csv_fields_cannot_silently_shift_columns(sales):
    sales.write_text("city,v\nA,10,30\nB,11,33\n", encoding="utf-8")
    with pytest.raises(ValueError, match="fields"):
        read_csv_source(sales)


def test_categorical_text_does_not_collapse_on_read(tmp_path):
    path = tmp_path / "labels.csv"
    frame = pd.DataFrame({"key": pd.Categorical(["001", "1", None, ""])})
    frame.to_csv(path, index=False)
    values = read_table(path, table_meta(frame))["key"]
    assert values.iloc[:2].tolist() == ["001", "1"]
    assert pd.isna(values.iloc[2]) and values.iloc[3] == ""
