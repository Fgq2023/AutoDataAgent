"""Controlled fixtures that need no external archives or development image."""

from collections import Counter
from itertools import islice

from research.families import families


def _totals(rows, index):
    result = Counter()
    for row in rows:
        result[row[1]] += row[index]
    return dict(result)


def test_synthetic_aggregations():
    demo, orders, ids, batches = dict(islice(families("unused.db"), 4)).values()
    assert _totals(demo, 2) == {"East": 85, "West": 70}
    assert _totals(demo, 3) == {"East": 100, "West": 70}
    assert _totals(demo, 5) == {"East": 70, "West": 85}

    assert _totals(orders, 2) == {"East|O1": 75, "East|O2": 60, "West|O3": 55, "West|O4": 50}
    assert sum(_totals(orders, 3).values()) == 240 + 100 + 80
    assert _totals(orders, 5) == {"East|O1": 90, "East|O2": 45, "West|O3": 55, "West|O4": 50}

    assert _totals(ids, 2) == {"001": 45, "1": 25, "NA": 30, "2": 60}
    assert _totals(ids, 3) == {"001": 0, "1": 70, "NA": 30, "2": 60}
    assert _totals(ids, 5) == {"001": 45, "1": 25, "NA": 0, "2": 60}

    def flagged(index):
        return {key for key, total in _totals(batches, index).items() if total >= 80}

    assert flagged(2) == flagged(5) == {"East", "South"}
    assert flagged(3) == {"East", "South", "West"}
