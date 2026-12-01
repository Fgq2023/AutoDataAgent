import csv
from pathlib import Path

import pytest


def test_frozen_grader_detects_corruption_and_preserves_text_ids(tmp_path):
    from scripts.independent_grader import grade_table
    expected = tmp_path / 'reference.csv'
    actual = tmp_path / 'answer.csv'
    expected.write_text('id,total\n001,2.5\n1,7\n', encoding='utf8')
    actual.write_text('id,total\n1,7\n001,2.5000001\n', encoding='utf8')
    spec = {'group_by': [{'output': 'id'}], 'metrics': [{'output': 'total'}], 'tolerance': '0.000001'}
    assert grade_table(actual, expected, spec)['passed']
    for text in ['id,total\n1,2.5\n1,7\n', 'id,total\n001,3\n1,7\n',
                 'id,wrong\n001,2.5\n1,7\n', 'id,total\n001,NaN\n1,7\n']:
        actual.write_text(text, encoding='utf8')
        assert not grade_table(actual, expected, spec)['passed']


def test_grader_is_independent_of_runtime():
    import ast
    code = Path('scripts/independent_grader.py').read_text(encoding='utf8')
    tree = ast.parse(code)
    assert not any(isinstance(node, ast.ImportFrom) and (node.module or '').startswith('agent')
                   for node in ast.walk(tree))


def test_bad_reference_is_checker_error_not_wrong_answer(tmp_path):
    from scripts.independent_grader import grade_table, GradingReferenceError
    reference = tmp_path / 'bad.csv'
    reference.write_text('wrong\n1\n', encoding='utf8')
    with pytest.raises(GradingReferenceError, match='columns'):
        grade_table(tmp_path / 'answer.csv', reference,
                    {'group_by': [], 'metrics': [{'output': 'total'}]})


def test_plan_parse_and_validation_failures_are_distinct():
    from scripts.run_independent_suite import StrictPlanner
    from agent.core.types import TaskGraph
    planner = StrictPlanner()
    def malformed(*args):
        raise ValueError('invalid response structure')
    planner._ask = malformed
    with pytest.raises(ValueError) as caught:
        planner.plan('goal', None)
    assert caught.value.evaluation_stage == 'plan_parse'
    planner._ask = lambda *args: TaskGraph('goal', [])
    with pytest.raises(ValueError) as caught:
        planner.plan('goal', None)
    assert caught.value.evaluation_stage == 'plan_validation'


def test_counts_are_exact_even_with_numeric_tolerance(tmp_path):
    from scripts.independent_grader import grade_table
    reference, actual = tmp_path / 'ref.csv', tmp_path / 'actual.csv'
    reference.write_text('n\n2\n', encoding='utf8')
    actual.write_text('n\n2.0000005\n', encoding='utf8')
    assert not grade_table(actual, reference, {'group_by': [],
        'metrics': [{'output': 'n', 'op': 'count'}], 'tolerance': '0.000001'})['passed']


def test_evaluation_error_stops_batch_without_false_accept(tmp_path, monkeypatch):
    import hashlib
    import json
    from types import SimpleNamespace
    from scripts import run_independent_suite as runner
    base = tmp_path / 'outputs/independent_v1'
    sources, grader = base / 'inputs/bike', base / 'grader_only'
    sources.mkdir(parents=True)
    grader.mkdir()
    source = sources / 'events.csv'
    source.write_text('id\n1\n', encoding='utf8')
    task = {'task_id': 'X1', 'split': 'dev', 'data_root': 'inputs/bike', 'table': 'events',
            'source_type': 'csv', 'domain': 'bike', 'question': 'Count', 'artifact': 'answer'}
    (base / 'tasks.jsonl').write_text(json.dumps(task), encoding='utf8')
    (base / 'provenance.json').write_text(json.dumps({'prepared': {'events': {
        'csv_sha256': hashlib.sha256(source.read_bytes()).hexdigest()}}}), encoding='utf8')
    contract = {'kind': 'tabular_aggregate', 'artifact': 'answer', 'source': str(source), 'source_type': 'csv',
                'group_by': [], 'metrics': [{'op': 'count', 'output': 'n'}], 'filters': [], 'tolerance': '0.000001'}
    (grader / 'X1.contract.json').write_text(json.dumps([contract]), encoding='utf8')
    (grader / 'X1.csv').write_text('broken_header\n1\n', encoding='utf8')
    (tmp_path / 'answer.csv').write_text('n\n1\n', encoding='utf8')
    (tmp_path / 'report.md').write_text('report', encoding='utf8')
    client = SimpleNamespace(is_live=True, total=0, batch_limit=24, calls=[], model='offline-test',
                             provider_stop=None, api_key='test-only')
    summary = SimpleNamespace(status='finished', artifacts=[{'name': 'answer', 'valid': True, 'path': 'answer.csv'}],
                              run_dir=str(tmp_path), report_path=str(tmp_path / 'report.md'),
                              to_dict=lambda: {'status': 'finished'})
    monkeypatch.setattr(runner, 'ROOT', tmp_path)
    monkeypatch.setattr(runner, 'CountedClient', lambda *args: client)
    monkeypatch.setattr(runner, 'Orchestrator', lambda *args: SimpleNamespace(run=lambda *args: summary))
    monkeypatch.setattr('sys.argv', ['runner', '--sandbox-backend', 'subprocess', '--repeats', '2'])
    # Supply the hashed scorer file used for provenance, without importing it from this temp root.
    (tmp_path / 'scripts').mkdir()
    (tmp_path / 'scripts/independent_grader.py').write_text('provenance fixture', encoding='utf8')
    runner.main()
    result = json.loads(next((tmp_path / 'outputs').glob('independent_eval_*/results.json')).read_text())
    assert result['stop_reason'] == 'evaluation_error'
    assert len(result['results']) == 1
    assert result['metrics']['evaluation_errors'] == 1
    assert result['metrics']['wrong_accepts'] == 0
