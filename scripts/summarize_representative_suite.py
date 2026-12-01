"""Regrade preserved P3 outputs and derive request costs without new model calls."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.representative_suite import grade_outputs, digest
from scripts.run_representative_suite import validate_frozen, validate_history


def summarize(base):
    manifest_path = base / 'manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf8'))
    validate_frozen(base, manifest, digest(manifest_path))
    records = validate_history(base, digest(manifest_path))
    indices = [r['attempt_index'] for r in records]
    if len(indices) != len(set(indices)):
        raise ValueError('duplicate attempt slots in evidence')
    cases = {c['case_id']: c for c in manifest['cases']}
    rows, requests, tokens, returned_models = [], 0, 0, set()
    for record in sorted(records, key=lambda r: r['attempt_index']):
        row = {key: record.get(key) for key in ('case_id', 'repeat', 'attempt_index', 'category', 'failure_stage')}
        row['old_correct'] = record['answer_correct']
        row['correct'] = False
        if record.get('summary'):
            summary = record['summary']
            for art in summary.get('artifacts', []):
                path = Path(summary['run_dir']) / art['path']
                if art.get('sha256') and digest(path) != art['sha256']:
                    raise ValueError(f'artifact changed: {path}')
            grade = grade_outputs(cases[row['case_id']], summary, base)
            row.update(correct=grade['passed'], regrade=grade)
        run_dir = record.get('summary', {}).get('run_dir') or record.get('failed_run_dir')
        row['requests'] = record['model_requests']
        row['tokens'] = 0
        row['finish_reasons'] = []
        if run_dir:
            events = json.loads((Path(run_dir) / 'trace.json').read_text(encoding='utf8'))
            observed = sum(e['event'] == 'model_request_started' for e in events)
            if observed != row['requests']:
                raise ValueError('request count disagrees with execution trace')
            for event in events:
                if event['event'] == 'model_request_succeeded':
                    row['tokens'] += (event['payload'].get('usage') or {}).get('total_tokens', 0)
            for call in Path(run_dir).parent.glob('model_call_*.json'):
                data = json.loads(call.read_text(encoding='utf8'))
                metadata = data.get('metadata') or {}
                if metadata.get('model'):
                    returned_models.add(metadata['model'])
                row['finish_reasons'].append(metadata.get('finish_reason'))
        requests += row['requests']
        tokens += row['tokens']
        rows.append(row)
    payload = {'suite_manifest_sha256': digest(manifest_path),
               'grader_sha256': digest(ROOT / 'scripts/independent_grader.py'),
               'report_checks_sha256': digest(ROOT / 'scripts/representative_suite.py'),
               'complete_16_attempts': set(indices) == set(range(16)),
               'attempts': len(rows), 'correct': sum(r['correct'] for r in rows),
               'model_requests': requests, 'successful_response_tokens': tokens,
               'returned_model_ids': sorted(returned_models),
               'changes_after_regrading': sum(r['correct'] != r['old_correct'] for r in rows),
               'results': rows}
    output = Path(tempfile.mkdtemp(prefix='analysis_', dir=base))
    (output / 'results.json').write_text(json.dumps(payload, indent=2), encoding='utf8')
    lines = ['# P3 preserved-output analysis', '',
             'Synthetic functional tasks; user-confirmed specifications. No new model calls during analysis.', '',
             f"Attempts: {len(rows)}/16; correct: {payload['correct']}; requests: {requests}; returned successful-response tokens: {tokens}.",
             f"Changed outcomes after report-grading correction: {payload['changes_after_regrading']}.", '',
             '| Case | Repeat | Correct | Original correct | Requests | Tokens | Failure stage | Finish reasons |',
             '|---|---:|---|---|---:|---:|---|---|']
    lines += [f"| {r['case_id']} | {r['repeat']} | {r['correct']} | {r['old_correct']} | {r['requests']} | {r['tokens']} | {r['failure_stage'] or '-'} | {','.join(str(v) for v in r['finish_reasons'])} |" for r in rows]
    lines += ['', 'No heldout-generalization claim. Prose, plot meaning and narrative cleaning counts are not graded.',
              'Initial scores remain unchanged in batch results; corrected scoring is recorded separately here.']
    (output / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    print(output, json.dumps({k: v for k, v in payload.items() if k != 'results'}))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('suite', type=Path)
    summarize(parser.parse_args().suite.resolve())
