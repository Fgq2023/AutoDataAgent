from collections import Counter
from pathlib import Path
import json


def test_eight_distinct_cases_have_frozen_separate_answers(tmp_path):
    from scripts.representative_suite import prepare
    cases = prepare(tmp_path)
    assert len(cases) == 8 and len({c['case_id'] for c in cases}) == 8
    assert Counter(c['category'] for c in cases) == {'cleaning': 2, 'table_qa': 2, 'sql': 2, 'report': 2}
    for case in cases:
        root = tmp_path / 'inputs' / case['case_id']
        assert root.is_dir()
        assert all((root / source).is_file() for source in case['spec']['sources'])
        assert not list(root.glob('*answer*'))
        assert (tmp_path / 'grader_only' / (case['case_id'] + '.csv')).is_file()
        assert 'task_contracts' not in case['spec']
    stored = json.loads((tmp_path / 'manifest.json').read_text(encoding='utf8'))
    assert stored['origin'] == 'synthetic functional evaluation'
    assert stored['planned_attempts'] == 16


def test_answer_grading_checks_required_report_and_chart(tmp_path):
    from scripts.representative_suite import prepare, grade_outputs
    cases = prepare(tmp_path)
    case = cases[-1]
    root = tmp_path / 'run'
    root.mkdir()
    reference = tmp_path / 'grader_only' / (case['case_id'] + '.csv')
    (root / 'answer.csv').write_bytes(reference.read_bytes())
    summary = {'status': 'finished', 'run_dir': str(root), 'report_path': None,
               'artifacts': [{'name': case['artifact'], 'path': 'answer.csv', 'valid': True, 'kind': 'dataframe'}]}
    assert not grade_outputs(case, summary, tmp_path)['passed']
    (root / 'report.md').write_text('report', encoding='utf8')
    summary['report_path'] = str(root / 'report.md')
    assert not grade_outputs(case, summary, tmp_path)['passed']
    (root / 'report.md').write_text('### ' + case['artifact'] + '\n`answer.csv`\npolicy.md:2', encoding='utf8')
    assert 'PNG' in grade_outputs(case, summary, tmp_path)['detail']
    summary['artifacts'].append({'name': 'chart', 'path': 'chart.png', 'kind': 'figure', 'valid': True})
    (root / 'chart.png').write_bytes(b'\x89PNG' + b'fixture')
    (root / 'report.md').write_text('### ' + case['artifact'] + '\n`answer.csv`\npolicy.md:2\n![chart](chart.png)', encoding='utf8')
    assert grade_outputs(case, summary, tmp_path)['passed']
    (root / 'report.md').write_text('### ' + case['artifact'] + '\n`answer.csv`\n![chart](chart.png)', encoding='utf8')
    assert 'policy' in grade_outputs(case, summary, tmp_path)['detail']


def test_frozen_sources_reject_tampering(tmp_path):
    from scripts.representative_suite import prepare
    from scripts.run_representative_suite import validate_frozen
    import pytest
    prepare(tmp_path)
    manifest = json.loads((tmp_path / 'manifest.json').read_text(encoding='utf8'))
    validate_frozen(tmp_path, manifest)
    (tmp_path / 'inputs/C1/records.csv').write_text('changed', encoding='utf8')
    with pytest.raises(ValueError, match='changed'):
        validate_frozen(tmp_path, manifest)


def test_goal_mention_does_not_count_as_report_table(tmp_path):
    from scripts.representative_suite import prepare, grade_outputs
    case = prepare(tmp_path)[-1]
    run = tmp_path / 'run'
    run.mkdir()
    (run / 'answer.csv').write_bytes((tmp_path / 'grader_only/R2.csv').read_bytes())
    (run / 'chart.png').write_bytes(b'\x89PNGfixture')
    (run / 'report.md').write_text(case['spec']['goal'] + '\npolicy.md:2\n![chart](chart.png)', encoding='utf8')
    summary = {'status': 'finished', 'run_dir': str(run), 'report_path': str(run / 'report.md'),
               'artifacts': [{'name': case['artifact'], 'path': 'answer.csv', 'valid': True, 'kind': 'dataframe'},
                             {'name': 'chart', 'path': 'chart.png', 'valid': True, 'kind': 'figure'}]}
    assert not grade_outputs(case, summary, tmp_path)['passed']


def test_integrity_failure_has_evaluation_error_type(tmp_path):
    import pytest
    from scripts.representative_suite import prepare
    from scripts.run_representative_suite import validate_frozen, EvaluationIntegrityError
    prepare(tmp_path)
    manifest = json.loads((tmp_path / 'manifest.json').read_text(encoding='utf8'))
    (tmp_path / 'inputs/C1/records.csv').write_text('tampered', encoding='utf8')
    with pytest.raises(EvaluationIntegrityError):
        validate_frozen(tmp_path, manifest)


def test_continuation_rejects_changed_manifest(tmp_path):
    import pytest
    from scripts.run_representative_suite import validate_history
    batch = tmp_path / 'batch_old'
    batch.mkdir()
    (batch / 'results.json').write_text(json.dumps({'suite_manifest_sha256': 'old', 'results': []}), encoding='utf8')
    with pytest.raises(ValueError, match='manifest'):
        validate_history(tmp_path, 'changed')
