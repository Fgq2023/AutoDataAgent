import pytest


def test_not_covered_is_not_passed():
    from agent.core.types import Artifact, CheckResult
    from agent.verification.semantic import no_row_growth
    check = no_row_growth(Artifact('a', 'a', 'table', 'a.csv'), [], {}, '.')
    assert check.status == 'not_covered'
    assert check.passed is False
    legacy = CheckResult.from_dict({'name': 'old', 'passed': True, 'detail': 'old'})
    assert legacy.status == 'legacy'


def test_date_pair_is_rejected_before_execution():
    from agent.tools import REGISTRY
    with pytest.raises(ValueError, match='together'):
        REGISTRY['clean_data'].validate_args({'input': 'raw', 'date_column': 'date'})


def test_checker_exception_is_distinct_and_stops_recovery(monkeypatch):
    from agent.verification.verifier import Verifier
    from agent.core.types import Step, StepResult, StepStatus, RecoveryAction
    from agent.state.recovery import decide_recovery
    verifier = Verifier({})
    def broken(*args):
        raise RuntimeError('checker crashed')
    monkeypatch.setattr(verifier, '_verify', broken)
    verdict = verifier.verify(Step('s', 'test', 'test'), StepResult('s', StepStatus.SUCCEEDED, []), None)
    assert not verdict.ok and verdict.checks[0].status == 'checker_error'
    assert decide_recovery('checker_error', 1) == RecoveryAction.FAIL


def test_task_spec_empty_result_survives_roundtrip():
    from agent.core.task_spec import TaskSpec
    spec = TaskSpec('no matching orders', allow_empty=['answer'])
    assert TaskSpec(**spec.to_dict()).allow_empty == ['answer']
    with pytest.raises(ValueError):
        TaskSpec('bad', allow_empty='answer')


def test_explicit_empty_sql_result_is_success(orchestrator, data_root):
    from agent.core.task_spec import TaskSpec
    from agent.core.types import Step, TaskGraph

    class Planner:
        def plan(self, goal, ctx):
            return TaskGraph(goal, [
                Step('sql', 'No orders match', 'sql_query',
                     {'source': str(data_root / 'orders.db'), 'query': 'SELECT id FROM orders WHERE 0', 'name': 'answer'},
                     verify=['schema', 'semantic'], output_name='answer'),
                Step('report', 'Report', 'report', {'inputs': ['answer']}, ['sql'], output_name='final_report'),
            ])

    orchestrator.planner = Planner()
    spec = TaskSpec('No orders match', sources=['orders.db'], allow_empty=['answer'])
    result = orchestrator.run(spec)
    assert result.status == 'finished'
    spec.allow_empty = []
    assert orchestrator.run(spec).status == 'finished_with_failures'
