"""External LongDS answer-table scorer. Run python -m research.long4_grade.

Only read published answers and the public table layout. Never execute the
downloaded code or feed reference rows back into a planner or reviewer.

Interpretation limits of this fixed reference:
* G07 maximizes signed year-to-year increases. G09 uses the PR top ten.
* R03 averages omit missing weighted scores, R04 counts the universities.
* R04 alphabetizes tied counts. V03 breaks equal rank changes by worse
  comparison rank first, as stipulated by the inherited context.
* R02 rounds to 1.00 and V02 has unchanged membership. Correct outputs on
  these turns alone cannot establish how a previous result was used.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP
from hashlib import sha256
import json

from research.long4_contract import ROOT, KEYS, LAYOUT, NOTES, columns


def _records(k, a):
    """Project nested published answers onto the public tabular contract."""
    if k in {"G01", "G03", "G04", "G06", "G08", "G09", "G10", "G12"}:
        return a
    if k == "G02":
        peak = a["highest_total_issues_year"]["year"]
        return [dict(r, is_peak=int(r["year"] == peak)) for r in a["yearly_data"]]
    if k == "G05":
        return [dict(r, overall_growth_rate=a["overall_growth_rate"]) for r in a["languages"]]
    if k == "G07":
        return [dict(r, is_peak_increase=int(r["year"] == a["max_increase_year"]))
                for r in a["yearly_data"]]
    if k == "G11":
        return [a["stats"]]
    if k == "G13":
        top = a["highest_activity_density_language"]
        return [dict(r, avg_density=a["avg_density"],
                     is_highest=int(r["language"] == top["language"]),
                     gap_vs_average=top["gap_vs_average"] if r["language"] == top["language"] else None)
                for r in a["languages"]]
    if k == "G14":
        model = {field: a[field] for field in ("slope", "intercept", "r_squared")}
        return [dict(r, **model) for r in a["top3_positive_residual"] + a["top3_negative_residual"]]
    if k == "G15":
        return [dict(r, avg_repos_by_category=a["avg_repos_by_category"][r["category"]])
                for r in a["classification"]]
    if k == "R01":
        return a["records"]
    if k == "R02":
        return [a]
    if k in {"R03", "R04", "R05"}:
        metric = columns(k)[1]
        return [{"country": r["name"], metric: r["count" if k == "R04" else metric]}
                for r in a["top10"]]
    if k == "R06":
        return [dict(r, band=band, country=r["name"])
                for band in ("top", "bottom") for r in a[band + "5"]]
    if k == "V01":
        return a["leaders"]
    if k == "V02":
        old = set(a["overlap_with_opening_leaders"])
        entered = [] if a["new_entries"] == "none" else a["new_entries"]
        dropped = [] if a["dropped_entries"] == "none" else a["dropped_entries"]
        leaders = a["shared_credit_leaders"]
        if old | set(entered) != {r["market"] for r in leaders} or old.intersection(entered):
            raise ValueError("Inconsistent published membership")
        return ([dict(r, membership="retained" if r["market"] in old else "entered")
                 for r in leaders] +
                [dict(market=m, score=None, membership="dropped") for m in dropped])
    if k == "V03":
        groups = (("gain", a["largest_rank_gains"]), ("loss", a["largest_rank_losses"]))
        return [dict(r, direction=direction) for direction, group in groups for r in group]
    raise KeyError(k)


def gold():
    """Return all 24 reference tables in LAYOUT order."""
    sources = {}
    for family, subdir in KEYS.items():
        path = ROOT / "download" / subdir / "task.json"
        data = path.read_bytes()
        origin = json.loads(path.with_suffix(".json.origin").read_bytes())
        if sha256(data).hexdigest() != origin["sha256"]:
            raise ValueError(f"{family} task file digest changed")
        sources[family] = json.loads(data)
    tables = {}
    for k in LAYOUT:
        number = int(k[1:])
        turn = sources[k[0]][number - 1]
        if turn["turn_id"] != number:
            raise ValueError(f"{k} turn index changed")
        tables[k] = [[r[field] for field in columns(k)] for r in _records(k, turn["answer"])]
    return tables


# Type is determined by the requested quantity, not the published JSON type.
# E.g. world_rank is a numeric string in R01 and rank_gain is a float in V03.
_INTEGERS = {
    "year", "total_issues", "issues_2021", "total_prs", "yoy_increase", "is_peak",
    "is_peak_increase", "issues_rank", "prs_rank", "min", "max", "num_repos",
    "is_highest", "world_rank", "university_count", "rank_gain",
}
_LABELS = {"language", "country", "market", "category", "membership", "direction", "band"}
_QUANTUM = {"G": Decimal(".001"), "R": Decimal(".01"), "V": Decimal(".0001")}
_UNORDERED = {"G02", "G05", "G07", "G10", "G13", "G15", "R01"}


def _number(x):
    if isinstance(x, bool) or not isinstance(x, (str, int, float, Decimal)):
        return None
    try:
        value = Decimal(str(x))
        return value if value.is_finite() else None
    except InvalidOperation:
        return None


def _matches(k, field, got, ref):
    if ref is None:
        return got is None
    if field in _LABELS:
        return got == ref
    x, y = _number(got), _number(ref)
    if x is None or y is None:
        return False
    if field in _INTEGERS:
        return x == y and y == y.to_integral_value()
    # Exact numeric text avoids binary-float rounding at a half-unit. Only
    # V explicitly specifies a tie convention. For G/R both common ones count.
    unit = _QUANTUM[k[0]]
    if x.copy_abs() > y.copy_abs() + 1:
        return False
    if abs(x - y) <= Decimal("1e-8"):
        return True
    if x.quantize(unit, rounding=ROUND_HALF_EVEN) == y:
        return True
    return k[0] != "V" and x.quantize(unit, rounding=ROUND_HALF_UP) == y


def _aligned(k, rows):
    # Sorting whole rows keeps duplicate and missing objects visible. Stable
    # sorting by band/direction retains the requested order within each group.
    if k in _UNORDERED:
        if columns(k)[0] == "year":
            return sorted(rows, key=lambda r: _number(r[0]) or Decimal(0))
        return sorted(rows, key=lambda r: str(r[0]))
    if k in {"R06", "V03"}:
        return sorted(rows, key=lambda r: str(r[0]))
    if k == "V02":
        return sorted(rows, key=lambda r: (1, str(r[0])) if r[2] == "dropped" else (0, ""))
    return rows


def compare(k, rows, expected_rows):
    """Check every requested field. Never infer correctness from row count."""
    fields = columns(k)
    if rows is None:
        return dict(positive=False, reason="missing answer")
    if not isinstance(rows, (list, tuple)):
        return dict(positive=False, reason="expected a list of rows")
    if len(rows) != len(expected_rows):
        return dict(positive=False, reason=f"row count {len(rows)}, expected {len(expected_rows)}")
    for i, row in enumerate(rows, 1):
        if not isinstance(row, (list, tuple)) or len(row) != len(fields):
            return dict(positive=False, reason=f"row {i} requires {len(fields)} columns")
    pairs = zip(_aligned(k, rows), _aligned(k, expected_rows))
    for i, (row, ref) in enumerate(pairs, 1):
        for j, field in enumerate(fields):
            if k == "G13" and field == "gap_vs_average" and ref[fields.index("is_highest")] == 0:
                continue
            if not _matches(k, field, row[j], ref[j]):
                return dict(positive=False, reason=f"{field} differs at aligned row {i}",
                            field=field, aligned_row=i)
    return dict(positive=True, reason="all requested rows and fields match")


def main():
    tables = gold()
    if len(tables) != 24 or not NOTES.keys() <= tables.keys():
        raise ValueError("Unexpected task layout")
    for k, rows in tables.items():
        if not rows or not compare(k, rows, rows)["positive"] or compare(k, None, rows)["positive"]:
            raise ValueError(f"Reference validation failed for {k}")
    path = ROOT / "grading" / "gold.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(tables, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                    encoding="utf-8")
    print(f"{len(tables)} references, {sum(map(len, tables.values()))} rows. {path}")


if __name__ == "__main__":
    main()
