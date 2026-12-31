"""Task-specific, full-recomputation baseline for the first three Netflix requests.

Inputs are only the raw catalogue and the rules stated in the three questions.
Exact fractions avoid accidental changes to ranks and rounding at half steps.
"""

import csv
import json
import time
from collections import Counter, defaultdict
from datetime import datetime
from fractions import Fraction
from statistics import median

if __package__:
    from .long4_contract import ROOT
else:
    from long4_contract import ROOT


COUNTRIES = {"United States": "USA", "United Kingdom": "UK", "South Korea": "S. Korea"}
WEIGHTS = (40, 25, 35)


def _catalogue():
    path = ROOT / "download" / "video4" / "data" / "netflix_titles.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        raw = list(csv.DictReader(stream))
    mode = Counter(r["country"] for r in raw if r["country"]).most_common(1)[0][0]
    seen = set()
    for row in raw:
        row["country"] = row["country"] or mode
        for field in ("cast", "director"):
            row[field] = row[field] or "No Data"
        key = tuple(row.values())
        if not all(key) or key in seen:
            continue
        seen.add(key)
        try:
            year = datetime.strptime(row["date_added"].strip(), "%B %d, %Y").year
        except ValueError:
            continue
        parts = (s.strip() for s in row["country"].split(","))
        countries = [COUNTRIES.get(s, s) for s in parts if s]
        if countries:
            yield row["show_id"], countries, row["type"], year


def _percentiles(values):
    observed = [v for v in values.values() if v is not None]
    fallback = median(observed) if observed else Fraction(0)
    tied = {k: round(v if v is not None else fallback, 12) for k, v in values.items()}
    counts = Counter(tied.values())
    position = 0
    pct = {}
    for value, count in sorted(counts.items()):
        pct[value] = Fraction(2 * position + count + 1, 2 * len(values))
        position += count
    return {market: pct[value] for market, value in tied.items()}


def _score(titles, shared):
    # Calculate both universes independently. Eligibility and percentile pools can change.
    credits = defaultdict(Counter)
    for _, countries, kind, year in titles:
        markets = countries if shared else countries[:1]
        weight = Fraction(1, len(markets))
        for market in markets:
            credits[market]["total"] += weight
            credits[market][kind] += weight
            if year >= 2016:
                credits[market]["expansion"] += weight
    ingredients = {}
    for market, c in credits.items():
        total = c["total"]
        if total >= 80:
            balance = 1 - abs(c["Movie"] - c["TV Show"]) / total
            ingredients[market] = (total, balance, c["expansion"] / total)
    ranks = [_percentiles({m: row[i] for m, row in ingredients.items()}) for i in range(3)]
    components = {m: tuple(r[m] for r in ranks) for m in ingredients}
    scores = {m: sum(x * w for x, w in zip(row, WEIGHTS)) / 100
              for m, row in components.items()}
    order = sorted(scores, key=lambda m: (-round(scores[m], 12), -round(ingredients[m][0], 12), m))
    # Competition ranks share the first position in a tied block. The display uses credit order.
    positions = {}
    first = {}
    for index, market in enumerate(order, 1):
        positions[market] = first.setdefault(round(scores[market], 12), index)
    return order, scores, components, positions


def _show(number):
    return float(round(number, 4))


def run():
    titles = list(_catalogue())
    old, before, base, old_rank = _score(titles, shared=False)
    new, after, current, new_rank = _score(titles, shared=True)
    first = [[m, _show(before[m]), *map(_show, base[m])] for m in old[:5]]
    second = [[m, _show(after[m]), "retained" if m in old[:5] else "entered"] for m in new[:5]]
    second.extend([m, None, "dropped"] for m in old[:5] if m not in new[:5])
    # A rank difference requires the market to be ranked in both views.
    gain = {m: old_rank[m] - new_rank[m] for m in old_rank.keys() & new_rank.keys()}
    ordered = sorted(gain, key=lambda m: (-abs(gain[m]), -new_rank[m], m))
    third = []
    for label, sign in (("gain", 1), ("loss", -1)):
        for m in [m for m in ordered if gain[m] * sign > 0][:3]:
            changes = [_show(y - x) for x, y in zip(base[m], current[m])]
            third.append([label, m, gain[m], *changes])
    return {"V01": first, "V02": second, "V03": third}


if __name__ == "__main__":
    start = time.perf_counter()
    answers = run()
    cost = {"elapsed": time.perf_counter() - start, "unit": "seconds",
            "scope": "CSV read, cleaning, scoring and response assembly for V01-V03"}
    out = ROOT / "rules"
    out.mkdir(exist_ok=True)
    for name, payload in (("v", answers), ("v_cost", cost)):
        content = json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2)
        (out / f"{name}.json").write_text(content + "\n", encoding="utf-8")
    print(answers, cost)
