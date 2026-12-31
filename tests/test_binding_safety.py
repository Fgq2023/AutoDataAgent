"""Producer binding must hold both at planning and at the actual read."""
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from agent.core.types import Step, StepStatus, TaskGraph, Verdict
from agent.planning.llm_planner import LLMPlanner
from agent.planning.replanner import FeedbackReplanner
from agent.planning.validation import validate_graph
from agent.state.manager import StateManager
from agent.tools import REGISTRY
from agent.tools.executor import Executor, ToolExecutionError
from agent.verification.verifier import Verifier


@pytest.fixture
def graph(data_root):
    def sql(sid, query):
        args = {"source": str(data_root / "orders.db"), "query": query}
        return Step(sid, sid, "sql_query", args, output_name=sid)

    return TaskGraph("Sum signed amounts", [
        sql("sales", "SELECT 1 AS id, 100 AS amount UNION ALL SELECT 1, -15"),
        sql("positive", "SELECT 1 AS id, 100 AS amount"),
        sql("dim", "SELECT 1 AS id, 'East' AS region"),
        Step("join", "join", "join", {
            "left": "sales", "right": "dim", "on": "id",
            "how": "left", "cardinality": "many_to_one",
        }, ["sales", "dim"], output_name="joined"),
        Step("report", "report", "report", {"inputs": ["joined", "dim"]},
             ["join", "dim"], output_name="final_report"),
    ])


@pytest.mark.parametrize("name", ["sales", "SALES"])
def test_shadow_rejected_before_dispatch_for_all_planners(graph, orchestrator, name):
    positive = graph.get("positive")
    positive.output_name = ""
    positive.args["name"] = name
    orchestrator.planner = SimpleNamespace(plan=lambda goal, ctx: graph)
    with pytest.raises(ValueError, match="duplicate output"):
        orchestrator.run(graph.goal)
    with pytest.raises(ValueError, match="duplicate output"):
        LLMPlanner._validate(graph)


def test_handwritten_explicit_name_and_reordered_steps(graph, orchestrator):
    graph.get("sales").output_name = ""
    graph.get("sales").args["name"] = "sales"
    graph.steps.reverse()
    orchestrator.planner = SimpleNamespace(plan=lambda goal, ctx: graph)
    run = orchestrator.run(graph.goal)
    assert run.status == "finished" and run.report_path
    joined = next(a for a in run.artifacts if a["name"] == "joined")
    frame = pd.read_csv(Path(run.run_dir) / joined["path"])
    assert frame.groupby("region").amount.sum().to_dict() == {"East": 85}


def test_missing_both_names_does_not_publish_an_implicit_default(graph):
    graph.get("positive").output_name = ""
    with pytest.raises(ValueError, match="missing output_name"):
        validate_graph(graph, REGISTRY)


def test_report_list_requires_direct_producers(graph):
    graph.get("report").depends_on.remove("dim")
    with pytest.raises(ValueError, match="depend on its producer"):
        validate_graph(graph, REGISTRY)


def test_cyclic_dependency_rejected(graph):
    graph.get("dim").depends_on.append("report")
    with pytest.raises(ValueError, match="cycle"):
        validate_graph(graph, REGISTRY)


@pytest.fixture
def executor(graph, outputs_root, config):
    validate_graph(graph, REGISTRY)
    state = StateManager.new_run(outputs_root, graph.goal, graph)
    try:
        worker = Executor(REGISTRY, state, config)
        for step in graph.steps[:3]:
            result = worker.execute(step, 1)
            state.checkpoint(step, result, Verdict(True), StepStatus.SUCCEEDED)
            graph.mark(step.step_id, StepStatus.SUCCEEDED)
        yield worker
    finally:
        state.close()


@pytest.mark.parametrize("tamper", [
    "UPDATE provenance SET step_id='positive' WHERE artifact_id='sales'",
    "UPDATE provenance SET tool='load_data' WHERE artifact_id='sales'",
    "UPDATE steps SET status='pending' WHERE step_id='sales'",
    # Ambiguous valid versions, or a newer invalid attempt masking an old version.
    "INSERT INTO artifacts SELECT 'newer', name, kind, path, meta, 1, created_at "
    "FROM artifacts WHERE name='sales'",
    "INSERT INTO artifacts SELECT 'newer', name, kind, path, meta, 0, created_at "
    "FROM artifacts WHERE name='sales'",
])
def test_wrong_or_stale_producer_cannot_reach_join(executor, graph, tamper):
    state = executor.state
    with state.store.conn as conn:
        conn.execute(tamper)
    with pytest.raises(ToolExecutionError, match="invalid input binding") as err:
        executor.execute(graph.get("join"), 1)
    assert err.value.classification == "checker_error"
    assert not state.store.artifacts_named("joined")


def test_join_provenance_records_the_checked_retry_version(executor, graph):
    state = executor.state
    state.invalidate_step_artifacts("sales")
    sales = graph.get("sales")
    result = executor.execute(sales, 2)
    state.checkpoint(sales, result, Verdict(True), StepStatus.RECOVERED)
    graph.mark("sales", StepStatus.RECOVERED)
    assert result.outputs != ["sales"]
    joined = executor.execute(graph.get("join"), 1)
    record = state.store.provenance(joined.outputs[0])
    assert record.input_artifact_ids == [result.outputs[0], state.lookup("dim").artifact_id]


def test_tool_cannot_read_an_undeclared_input(executor, graph, monkeypatch):
    def bypass(args, ctx):
        assert ctx.lookup("dim") is args["right"]
        ctx.lookup("positive")

    monkeypatch.setattr(REGISTRY["join"], "run", bypass)
    with pytest.raises(ToolExecutionError, match="undeclared input"):
        executor.execute(graph.get("join"), 1)


def test_tool_cannot_publish_another_output(executor, graph, monkeypatch):
    original = REGISTRY["join"].run

    def rename(args, ctx):
        specs = original(args, ctx)
        specs[0].name = "sales"
        return specs

    monkeypatch.setattr(REGISTRY["join"], "run", rename)
    with pytest.raises(ToolExecutionError, match="output_name"):
        executor.execute(graph.get("join"), 1)
    assert not executor.state.store.artifacts_of_step("join")


@pytest.mark.parametrize("tamper", [
    "UPDATE provenance SET step_id='positive' WHERE artifact_id='sales'",
    """UPDATE provenance SET input_ids='["positive", "dim"]' WHERE artifact_id='joined'""",
])
def test_semantic_verifier_rejects_binding_drift(executor, graph, tamper):
    state = executor.state
    step = graph.get("join")
    step.verify = ["schema", "semantic"]
    result = executor.execute(step, 1)
    verifier = Verifier(REGISTRY)
    assert verifier.verify(step, result, state).ok
    with state.store.conn as conn:
        conn.execute(tamper)
    verdict = verifier.verify(step, result, state)
    assert not verdict.ok and verdict.failed_checks()[0].status == "checker_error"


def test_repair_does_not_send_an_unbound_input_to_model(executor, graph):
    state = executor.state
    step = Step("chart", "chart", "chart", {"input": "sales", "x": "id", "y": "missing"},
                ["sales"], output_name="trend")
    with state.store.conn as conn:
        conn.execute("UPDATE provenance SET step_id='positive' WHERE artifact_id='sales'")

    def unexpected_call(*args):
        pytest.fail("a rejected input cannot be included in a repair request")

    replanner = FeedbackReplanner(SimpleNamespace(complete=unexpected_call))
    assert replanner.replan(graph.goal, graph, step, state) is None
    assert state.store.all_trace()[-1]["event"] == "repair_rejected"
