"""Re-score preserved M1 outputs without model calls or changing old results."""
import hashlib
import json
from pathlib import Path
import tempfile

from independent_grader import grade_table

ROOT = Path(__file__).resolve().parents[1]
BATCHES = ('independent_eval_nzn7e2bi', 'independent_eval_k213ocwn',
           'independent_eval_zq4bkbme', 'independent_eval_szr8mgac')


def main():
    output = Path(tempfile.mkdtemp(prefix='independent_regrade_', dir=ROOT / 'outputs'))
    base = ROOT / 'outputs/independent_v1/grader_only'
    rows, fingerprints = [], {}
    for batch in BATCHES:
        path = ROOT / 'outputs' / batch / 'results.json'
        fingerprints[str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
        data = json.loads(path.read_text(encoding='utf8'))
        for old in data['results']:
            task = old['task_id']
            contract = base / (task + '.contract.json')
            reference = base / (task + '.csv')
            for file in (contract, reference):
                fingerprints[str(file.relative_to(ROOT))] = hashlib.sha256(file.read_bytes()).hexdigest()
            spec = json.loads(contract.read_text(encoding='utf8'))[0]
            summary = old.get('summary', {})
            artifact = next((a for a in reversed(summary.get('artifacts', []))
                             if a['name'] == spec['artifact'] and a['valid']), None)
            grade = {'passed': False, 'detail': 'run incomplete or missing final artifact'}
            if artifact and summary.get('status') == 'finished':
                run = Path(summary['run_dir'])
                actual = run / artifact['path']
                if hashlib.sha256(actual.read_bytes()).hexdigest() != artifact['sha256']:
                    raise ValueError(f'Changed historical artifact: {actual}')
                grade = grade_table(actual, reference, spec)
                if not summary.get('report_path') or not Path(summary['report_path']).is_file():
                    grade = {'passed': False, 'detail': 'missing report'}
            rows.append({'batch': batch, 'task_id': task, 'repeat': old['repeat'],
                         'regime': data['regime'], 'old_correct': old['answer_correct'],
                         'new_correct': grade['passed'], 'grade': grade})
    payload = {'grader_sha256': hashlib.sha256((ROOT / 'scripts/independent_grader.py').read_bytes()).hexdigest(),
               'inputs_sha256': fingerprints, 'reference_review': 'automated SQL cross-check exists; human sign-off pending',
               'results': rows}
    (output / 'results.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf8')
    lines = ['# Historical regrading', '', 'No model calls. Old results unchanged. Human reference sign-off pending.', '',
             '| Regime | Attempts | Old correct | New correct |', '|---|---:|---:|---:|']
    for regime in sorted({r['regime'] for r in rows}):
        subset = [r for r in rows if r['regime'] == regime]
        lines.append(f"| {regime} | {len(subset)} | {sum(r['old_correct'] for r in subset)} | {sum(r['new_correct'] for r in subset)} |")
    lines += ['', '## Differences'] + [f"- {r['task_id']} repeat {r['repeat']} ({r['regime']}): {r['grade']['detail']}"
                                      for r in rows if r['old_correct'] != r['new_correct']]
    (output / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    print(output)


if __name__ == '__main__':
    main()
