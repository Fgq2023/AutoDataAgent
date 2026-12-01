"""Audit frozen answers using SQLite only, independently of runtime verification."""
import csv
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile

from independent_grader import grade_table

ROOT = Path(__file__).resolve().parents[1]


def reference_rows(contract):
    quote = lambda value: '"' + value.replace('"', '""') + '"'
    source = Path(contract['source'])
    database = source if contract['source_type'] == 'sqlite' else source.parent / 'data.db'
    table = contract.get('table', source.stem)
    groups = []
    for group in contract['group_by']:
        expr = quote(group['column'])
        transform = group.get('transform', 'identity')
        if transform in ('month', 'year'):
            expr = f"substr({expr},1,{7 if transform == 'month' else 4})"
        elif transform != 'identity':
            raise ValueError(f'unsupported reference transform {transform}')
        groups.append(expr)
    metrics = []
    for metric in contract['metrics']:
        op = {'sum': 'SUM', 'mean': 'AVG', 'count': 'COUNT'}[metric['op']]
        metrics.append('COUNT(*)' if op == 'COUNT' else f"{op}({quote(metric['column'])})")
    operators = {'eq': '=', 'ne': '!=', 'gte': '>=', 'gt': '>', 'lte': '<=', 'lt': '<'}
    filters = contract.get('filters', [])
    query = 'SELECT ' + ','.join(groups + metrics) + ' FROM ' + quote(table)
    if filters:
        query += ' WHERE ' + ' AND '.join(quote(f['column']) + operators[f['op']] + '?' for f in filters)
    if groups:
        query += ' GROUP BY ' + ','.join(groups)
    with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as db:
        rows = db.execute(query, [f['value'] for f in filters]).fetchall()

    def canonical(value):
        try:
            return format(Decimal(str(value)).normalize(), 'f')
        except InvalidOperation:
            return str(value)
    return [[canonical(value) for value in row] for row in rows], database


def main():
    base = ROOT / 'outputs/independent_v1'
    provenance = json.loads((base / 'provenance.json').read_text(encoding='utf8'))
    output = Path(tempfile.mkdtemp(prefix='reference_audit_', dir=ROOT / 'outputs'))
    results = []
    for file in sorted((base / 'grader_only').glob('*.contract.json')):
        contract = json.loads(file.read_text(encoding='utf8'))[0]
        task_id = file.name.split('.')[0]
        rows, database = reference_rows(contract)
        expected_hash = provenance['sqlite_sha256'][database.parent.name]
        if hashlib.sha256(database.read_bytes()).hexdigest() != expected_hash:
            raise ValueError(f'source hash mismatch: {database}')
        columns = [g['output'] for g in contract['group_by']] + [m['output'] for m in contract['metrics']]
        calculated = output / (task_id + '.csv')
        with calculated.open('w', encoding='utf8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(columns)
            writer.writerows(rows)
        reference = file.with_name(task_id + '.csv')
        grade = grade_table(calculated, reference, contract)
        results.append({'task_id': task_id, **grade,
                        'reference_sha256': hashlib.sha256(reference.read_bytes()).hexdigest(),
                        'database_sha256': expected_hash})
    payload = {'method': 'independent read-only SQLite recomputation',
               'human_review': 'pending', 'results': results}
    (output / 'results.json').write_text(json.dumps(payload, indent=2), encoding='utf8')
    print(output, f"{sum(r['passed'] for r in results)}/{len(results)}")
    return 0 if results and all(r['passed'] for r in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
