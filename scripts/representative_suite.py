"""Eight frozen synthetic workflows for P3. Answers never enter planner inputs."""
import csv
import hashlib
import json
from pathlib import Path
import sqlite3

from scripts.independent_grader import grade_table


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prepare(base):
    import pandas as pd
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    if (base / 'manifest.json').exists():
        raise ValueError('suite already frozen; use a fresh directory')
    grader = base / 'grader_only'
    grader.mkdir()
    cases = []

    def add(case_id, category, goal, files, columns, rows, groups, *, chart=False, policy=False):
        root = base / 'inputs' / case_id
        root.mkdir(parents=True)
        for name, content in files.items():
            (root / name).write_text(content, encoding='utf8')
        artifact = 'answer_' + case_id
        spec = {'goal': goal + f' Output the final answer table as {artifact}, with columns '
                + ','.join(columns) + ' in that order. Generate final_report containing this table.'
                + (' Generate a PNG chart of these totals and include it in final_report.' if chart else ''),
                'sources': list(files), 'output_columns': {artifact: columns}}
        if policy:
            spec.update(questions={'refunds': 'How should signed refunds be handled?'},
                        answers={'refunds': 'Include signed refunds, as stated in policy.md line 2.'},
                        rule_sources={'refunds': {'source': 'policy.md', 'line': 2}})
        scoring = {'group_by': [{'output': key} for key in groups],
                   'metrics': [{'output': key, 'op': 'count' if key in ('n', 'n_orders') else 'sum'}
                               for key in columns if key not in groups], 'tolerance': '0.000001'}
        with (grader / (case_id + '.csv')).open('w', encoding='utf8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(columns)
            writer.writerows(rows)
        cases.append({'case_id': case_id, 'category': category, 'artifact': artifact, 'spec': spec,
                      'scoring': scoring, 'requires_chart': chart, 'requires_policy': policy})
        return root

    add('C1', 'cleaning', 'Clean records.csv: remove exact duplicate rows, rows with missing values, '
        'and rows whose amount is negative. Retain all other records and report removal counts.',
        {'records.csv': 'id,amount\n1,10\n2,20\n2,20\n3,\n4,-5\n'},
        ['id', 'amount'], [[1, 10], [2, 20]], ['id'])
    add('C2', 'cleaning', 'Clean refunds.csv: remove exact duplicates, missing values and invalid dates. '
        'Dates use %Y-%m-%d. Preserve legitimate negative refunds and retain original date strings.',
        {'refunds.csv': 'date,amount\n2024-01-01,-5\nbad,20\n2024-01-01,-5\n2024-01-02,\n'},
        ['date', 'amount'], [['2024-01-01', -5]], ['date'])
    add('Q1', 'table_qa', "In records.json, select state='ok'. Compute record count n and sum amount as total. "
        'Do not clean away any input rows before filtering.',
        {'records.json': '[{"state":"ok","amount":4},{"state":"bad","amount":2},{"state":"ok","amount":6}]'},
        ['n', 'total'], [[2, 10]], [])
    cross = add('Q2', 'table_qa', 'Join sales.csv to customers in customers.db on customer_id, many-to-one. '
        'Require every sale to match. Sum signed amount by region, retaining refunds. Follow policy.md.',
        {'sales.csv': 'customer_id,amount\n1,100\n1,-15\n2,70\n',
         'policy.md': '# Refund policy\nInclude signed refunds in regional net sales.\n'},
        ['region', 'amount'], [['East', 85], ['West', 70]], ['region'], chart=True, policy=True)
    with sqlite3.connect(cross / 'customers.db') as db:
        db.executescript("CREATE TABLE customers(customer_id INTEGER PRIMARY KEY,region TEXT);"
                         "INSERT INTO customers VALUES(1,'East'),(2,'West');")
    cases[-1]['spec']['sources'].append('customers.db')
    for case_id, goal, columns, rows, group in (
        ('S1', 'Using read-only SQL over orders.db, compute the 2024 order count n_orders and SUM(amount) '
         'total_spent per customer name (output column customer). Join customers.id=orders.customer_id. '
         "Use order_date >= '2024-01-01' and < '2025-01-01'.",
         ['customer', 'n_orders', 'total_spent'], [['alice', 2, 150], ['bob', 1, 75]], ['customer']),
        ('S2', 'Using read-only SQL over orders.db, SUM(amount) as total by city for 2025 only. '
         "Join customers.id=orders.customer_id; use >= '2025-01-01' and < '2026-01-01'.",
         ['city', 'total'], [['gz', 500]], ['city']),
    ):
        root = add(case_id, 'sql', goal, {}, columns, rows, group)
        with sqlite3.connect(root / 'orders.db') as db:
            db.executescript("CREATE TABLE customers(id INTEGER PRIMARY KEY,name TEXT,city TEXT);"
                "CREATE TABLE orders(id INTEGER PRIMARY KEY,customer_id INTEGER,order_date TEXT,amount REAL);"
                "INSERT INTO customers VALUES(1,'alice','sz'),(2,'bob','gz');"
                "INSERT INTO orders VALUES(1,1,'2024-01-01',100),(2,1,'2024-12-31',50),"
                "(3,2,'2024-06-01',75),(4,2,'2025-01-01',500),(5,1,'2026-01-01',999);")
        cases[-1]['spec']['sources'] = ['orders.db']
    add('R1', 'report', 'Using sales.csv, aggregate signed amount by calendar month derived from date. '
        'Use YYYY-MM strings in month. Do not deduplicate, drop refunds or otherwise clean the records.',
        {'sales.csv': 'date,amount\n2024-01-01,10\n2024-01-20,20\n2024-02-02,-5\n2024-02-05,15\n'},
        ['month', 'amount'], [['2024-01', 30], ['2024-02', 10]], ['month'], chart=True)
    root = add('R2', 'report', 'Join sales.json to the first sheet of catalog.xlsx on the exact TEXT customer_id. '
        '001 and 1 are different identifiers. Require every sale to match exactly one catalog record. '
        'Sum signed amount by region, preserving refunds, and cite policy.md. Use python_exec for the final '
        'regional aggregation, executed in Docker.',
        {'sales.json': '[{"customer_id":"001","amount":12},{"customer_id":"1","amount":10},{"customer_id":"1","amount":-2}]',
         'policy.md': '# Refund policy\nInclude signed refunds in regional net sales.\n'},
        ['region', 'amount'], [['East', 12], ['West', 8]], ['region'], chart=True, policy=True)
    pd.DataFrame({'customer_id': ['001', '1'], 'region': ['East', 'West']}).to_excel(root / 'catalog.xlsx', index=False)
    cases[-1]['spec']['sources'].append('catalog.xlsx')
    manifest = {'version': 1, 'origin': 'synthetic functional evaluation', 'regime': 'user_confirmed_spec',
                'planned_attempts': 16, 'cases': cases,
                'files_sha256': {p.relative_to(base).as_posix(): digest(p) for p in base.rglob('*') if p.is_file()}}
    (base / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf8')
    return cases


def grade_outputs(case, summary, base):
    run = Path(summary['run_dir']).resolve()
    artifacts = [art for art in summary.get('artifacts', []) if art.get('valid')]
    answer = next((art for art in artifacts if art['name'] == case['artifact']), None)
    if summary['status'] != 'finished' or not answer:
        return {'passed': False, 'detail': 'unfinished run or missing answer artifact'}
    actual = (run / answer['path']).resolve()
    actual.relative_to(run)
    if answer.get('sha256') and digest(actual) != answer['sha256']:
        return {'passed': False, 'detail': 'answer hash changed'}
    grade = grade_table(actual, Path(base) / 'grader_only' / (case['case_id'] + '.csv'), case['scoring'])
    if not grade['passed']:
        return grade
    report = Path(summary.get('report_path') or '')
    if not report.is_file():
        return {'passed': False, 'detail': 'missing report'}
    report.resolve().relative_to(run)
    text = report.read_text(encoding='utf8')
    if f"### {case['artifact']}" not in text.splitlines() or f"`{answer['path']}`" not in text:
        return {'passed': False, 'detail': 'answer table not referenced in report'}
    if case['requires_chart']:
        figures = [art for art in artifacts if art['kind'] == 'figure']
        if not figures or not any(f"![{art['name']}]({art['path']})" in text
                                  and (run / art['path']).read_bytes().startswith(b'\x89PNG') for art in figures):
            return {'passed': False, 'detail': 'missing linked PNG figure'}
    if case['requires_policy'] and 'policy.md:2' not in text:
        return {'passed': False, 'detail': 'missing policy source citation'}
    return {'passed': True, 'detail': 'independent table, report and required links passed; prose/visual meaning not graded'}
