"""Frozen-answer CSV scoring. Deliberately independent of the agent package."""
import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path


class GradingReferenceError(ValueError):
    """The evaluator's reference is broken; this is not a model error."""


def grade_table(actual, reference, spec):
    """Compare exact text group keys and finite numeric metrics; ignore row order."""
    groups = [entry['output'] for entry in spec['group_by']]
    metrics = [entry['output'] for entry in spec['metrics']]
    columns = groups + metrics
    tolerance = Decimal(str(spec.get('tolerance', '0.000001')))
    if not tolerance.is_finite() or tolerance < 0:
        raise ValueError('invalid scoring tolerance')

    def read(path):
        with Path(path).open(encoding='utf-8-sig', newline='') as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != columns:
                raise ValueError(f'expected columns {columns}, got {reader.fieldnames}')
            rows = {}
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError('malformed CSV row')
                key = tuple(row[column] for column in groups)
                if key in rows:
                    raise ValueError(f'duplicate group {key}')
                values = tuple(Decimal(row[column]) for column in metrics)
                if not all(value.is_finite() for value in values):
                    raise ValueError('nonfinite metric')
                rows[key] = values
            return rows

    # A broken reference is an evaluation error, never a wrong model answer.
    try:
        expected = read(reference)
    except (OSError, ValueError, InvalidOperation) as exc:
        raise GradingReferenceError(str(exc)) from exc
    try:
        observed = read(actual)
        if observed.keys() != expected.keys():
            raise ValueError('group set differs from frozen answer')
        for key in expected:
            limits = [Decimal(0) if metric.get('op') == 'count' else tolerance for metric in spec['metrics']]
            if any(abs(a - b) > limit for a, b, limit in zip(observed[key], expected[key], limits)):
                raise ValueError(f'metric differs for group {key}')
    except (OSError, ValueError, InvalidOperation) as exc:
        return {'passed': False, 'detail': str(exc)}
    return {'passed': True, 'detail': 'frozen-answer comparison passed'}
