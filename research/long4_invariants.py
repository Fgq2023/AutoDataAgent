"""Low-cost consistency checks on visible responses only.

Warnings describe contradictions to investigate, not a verdict or an attribution
of blame. Missing earlier responses do not count as evidence. No I/O.
"""
from collections import defaultdict
from math import isfinite

from .long4_contract import columns


_TEXT = {"language", "country", "category", "band", "market", "membership", "direction"}
_OPTIONAL = {("G07", "yoy_increase"), ("G13", "gap_vs_average"), ("V02", "score")}
_LIMIT = {"G01": 10, "G03": 5, "G04": 6, "G05": 5, "G06": 10,
          "G08": 5, "G09": 6, "G11": 1, "G12": 10, "G13": 10, "G14": 6,
          "R02": 1, "R03": 10, "R04": 10, "R05": 10, "V01": 5, "V03": 6}


def _valid(k, rows):
    labels = columns(k)
    if not isinstance(rows, (list, tuple)):
        return False
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != len(labels):
            return False
        for name, x in zip(labels, row):
            if name in _TEXT:
                if not isinstance(x, str) or not x.strip():
                    return False
            elif x is None and (k, name) in _OPTIONAL:
                continue
            elif name == "world_rank" and isinstance(x, str) and x.strip():
                continue  # Original ranks may include bands.
            elif not isinstance(x, (float, int)) or not isfinite(x):
                return False
    return True


def _ordered(values, ascending=False):
    return all((a <= b if ascending else a >= b) for a, b in zip(values, values[1:]))


def check(k, rows, history):
    """Check one turn. Use only prescribed orderings and prior-turn implications."""
    if not _valid(k, rows):
        return ["Check response layout, required fields and finite numeric values."]
    flags = []

    def warn(condition, message):
        if condition and message not in flags:
            flags.append(message)

    def previous(key):
        old = (history or {}).get(key)
        if not old or not _valid(key, old):
            return {}
        mapping = {r[0]: r for r in old}
        return mapping if len(mapping) == len(old) else {}

    # Half a final decimal unit per independently rounded quantity.
    half = {"G": 0.0005, "R": 0.005, "V": 0.00005}[k[0]]

    def differs(a, b, units=1):
        return abs(a - b) > units * half + 1e-9

    if k in _LIMIT:
        # Top-k cohorts may be smaller than k, especially after intersections.
        warn(len(rows) > _LIMIT[k], "More results than the requested limit.")
    if not rows:
        if k in ("G08", "G15"):
            common = set(previous("G01")) & set(previous("G06"))
            return ["Earlier top lists overlap but the intersection output is empty."] if common else []
        if k == "G10":
            return ["Earlier issue shares show growth but this result is empty."] if any(
                r[3] > 0 for r in previous("G04").values()) else []
        if k in ("G02", "G11", "R02") or (k == "G13" and previous("G12")):
            return ["A required summary or previously observed cohort is missing."]
        return []

    keys = [tuple(r[:2]) if k == "R06" else r[1] if k == "V03" else r[0] for r in rows]
    warn(len(keys) != len(set(keys)), "Repeated entity at the requested reporting grain.")
    entities = set(keys)
    if k in ("G01", "G06", "R03", "R04", "R05"):
        warn(not _ordered([r[1] for r in rows]), "Top results are not in descending metric order.")
    if k in ("G01", "G03", "G06", "G12", "R04"):
        warn(any(a[1] == b[1] and a[0] > b[0] for a, b in zip(rows, rows[1:])),
             "Equal counts violate the alphabetical tie break.")
    if k in ("G02", "G07"):
        annual = sorted(rows, key=lambda r: r[0])
        if k == "G02":
            warn(entities != set(range(2011, 2022)), "Check the full 2011–2021 year coverage.")
        else:
            warn(annual[0][2] is not None, "The first annual increase must be null.")
            for a, b in zip(annual, annual[1:]):
                if b[0] == a[0] + 1:
                    warn(b[2] != b[1] - a[1], "A year-on-year increase disagrees with consecutive totals.")
        candidates = [r for r in annual if r[-2] is not None]
        if candidates:
            peak = max(candidates, key=lambda r: r[-2])[0]
            warn(any(r[-1] != int(r[0] == peak) for r in annual),
                 "Check the peak indicator against the requested metric and earliest-year tie break.")

    if k in ("G03", "G04", "G05", "G09", "G10"):
        prior = previous("G06" if k == "G09" else "G01")
        if len(prior) == 10:
            warn(not entities.issubset(prior), "A language is outside the earlier relevant top-ten cohort.")
            if k == "G05":
                best = sorted(prior, key=lambda x: (-prior[x][1], x))[:5]
                warn(entities != set(best), "Cohort disagrees with the earlier top five by total issues.")
        if k == "G03":
            warn(any(n in prior and v > prior[n][1] for n, v in rows),
                 "A yearly count exceeds its earlier all-year total.")

    if k in ("G04", "G09", "G14"):
        vals = [r[3] for r in rows]
        splits = range(max(0, len(vals) - 3), min(3, len(vals)) + 1)
        valid = any(all(v >= 0 for v in vals[:i]) and all(v <= 0 for v in vals[i:])
                    and _ordered(vals[:i]) and _ordered(vals[i:], ascending=True) for i in splits)
        warn(not valid, "Check positive and negative extremes and their prescribed order.")
        if k != "G14":
            for _, start, end, change in rows:
                warn(not (0 <= start <= 1 and 0 <= end <= 1), "Shares must be fractions in [0, 1].")
                warn(differs(end - start, change, 3), "Share change conflicts with the two reported shares.")

    if k == "G05":
        yearly = previous("G02")
        warn(len({r[4] for r in rows}) != 1, "Overall growth must be shared across languages.")
        if set(yearly) == set(range(2011, 2022)):
            first = sum(yearly[y][1] for y in range(2011, 2016)) / 5
            last = sum(yearly[y][1] for y in range(2016, 2022)) / 6
            if first:
                warn(differs(rows[0][4], last / first - 1), "Overall growth conflicts with the earlier annual totals.")
        for name, a, b, rate, _ in rows:
            if a > half:
                warn(rate + half < (b - half) / (a + half) - 1 - 1e-9
                     or rate - half > (b + half) / (a - half) - 1 + 1e-9,
                     "Growth is inconsistent with reported period averages.")
            if name in prior:
                warn(differs(5 * a + 6 * b, prior[name][1], 11),
                     "Period averages do not recover the earlier issue total.")

    if k in ("G08", "G15"):
        left, right = previous("G01"), previous("G06")
        if len(left) == len(right) == 10:
            def ranks(data):
                return {x: i for i, x in enumerate(sorted(data, key=lambda n: (-data[n][1], n)), 1)}
            ir, pr = ranks(left), ranks(right)
            common = sorted(left.keys() & right.keys(), key=lambda x: (ir[x] + pr[x], x))
            expected = common[:5] if k == "G08" else common
            warn(entities != set(expected), "Membership conflicts with the earlier two top lists.")
            if k == "G08":
                warn(any(ir.get(n) != a or pr.get(n) != b for n, a, b, _ in rows),
                     "Positions differ from earlier top-list rankings.")
        if k == "G08":
            warn(any((a + b) / 2 != c for _, a, b, c in rows), "Composite must average both rank positions.")
            warn(not _ordered([r[3] for r in rows], ascending=True), "Strongest composite has the smallest score.")

    if k in ("G10", "G15"):
        issue_changes, pr_changes = previous("G04"), previous("G09")
        for n, change, *rest in rows:
            warn(n in issue_changes and differs(issue_changes[n][3], change, 2),
                 "Issue share growth conflicts with an earlier reported change.")
            if k == "G15":
                warn(n in pr_changes and differs(pr_changes[n][3], rest[0], 2),
                     "PR share growth conflicts with an earlier reported change.")
        if k == "G10":
            warn(any(r[1] < 0 for r in rows), "A reported issue share change is negative.")
            warn(any(n not in entities and r[3] > 0 for n, r in issue_changes.items()),
                 "A previously reported positive issue mover is absent.")

    if k == "G11":
        mean, median, std, low, high, q1, q3, iqr = rows[0]
        warn(not low <= mean <= high or not low <= q1 <= median <= q3 <= high or std < 0,
             "Distribution ordering, mean interval or standard deviation is inconsistent.")
        warn(differs(q3 - q1, iqr, 3), "IQR conflicts with the quartiles.")
    if k in ("G10", "G13", "G14", "G15"):
        for ref, index in {"G10": [("G06", 2)], "G13": [("G01", 1), ("G06", 2), ("G12", 3)],
                           "G14": [("G06", 1)], "G15": [("G12", 3)]}[k]:
            earlier = previous(ref)
            warn(any(r[0] in earlier and r[index] != earlier[r[0]][1] for r in rows),
                 f"Shared counts disagree with {ref}.")
    if k == "G13":
        repos = previous("G12")
        if len(repos) == 10:
            warn(entities != set(repos), "Density cohort conflicts with earlier repository leaders.")
        warn(sum(r[6] == 1 for r in rows) != 1, "Expected one density winner.")
        if all(r[3] > 0 for r in rows):
            values = [(r[1] + r[2]) / r[3] for r in rows]
            mean = sum(values) / len(values)
            for r, v in zip(rows, values):
                warn(differs(v, r[4]) or differs(mean, r[5]), "Check density or its arithmetic mean.")
                if r[6] == 1:
                    warn(v < max(values) or r[7] is None or differs(v - mean, r[7]),
                         "Density winner or winner gap conflicts with the reported counts.")
    if k == "G14":
        warn(len({tuple(r[4:]) for r in rows}) != 1, "All outliers must share one fitted model.")
        for _, actual, predicted, residual, _, _, r2 in rows:
            warn(differs(actual - predicted, residual, 2), "Residual conflicts with actual minus predicted.")
            warn(not 0 <= r2 <= 1, "R squared outside [0, 1] for in-sample OLS with intercept.")
    if k == "G15":
        groups = defaultdict(list)
        for _, a, b, n, label, avg in rows:
            allowed = {"dual-rising": min(a, b) >= 0, "dual-declining": max(a, b) <= 0,
                       "mixed": a * b <= 0}
            warn(not allowed.get(label, False), "Trend category conflicts with visible change signs.")
            groups[label].append((n, avg))
        for group in groups.values():
            mean = sum(n for n, _ in group) / len(group)
            warn(any(differs(mean, avg) for _, avg in group), "Category mean conflicts with member counts.")

    if k == "R01":
        warn(any(y not in range(2005, 2016) for y in entities), "Year outside the requested ARWU window.")
    if k == "R02":
        warn(abs(rows[0][0]) > 1, "Pearson correlation must be in [-1, 1].")
    if k in ("R05", "R06"):
        means = previous("R03")
        if k == "R05":
            warn(any(c in means and v < means[c][1] for c, v in rows),
                 "A maximum is below the earlier country mean.")
        else:
            maxima = previous("R05")
            for band in ("top", "bottom"):
                vals = [v for b, _, v in rows if b == band]
                warn(len(vals) > 5 or (len(means) >= 5 and len(vals) != 5)
                     or not _ordered(vals, ascending=band == "bottom"),
                     "Check five minima per band and the required within-band order.")
            for band, c, v in rows:
                warn(band not in ("top", "bottom"), "Unknown country band.")
                warn(any(c in ref and v > ref[c][1] for ref in (means, maxima)),
                     "A minimum exceeds the earlier mean or maximum for that country.")

    if k in ("V01", "V02", "V03"):
        warn(any(r[1 if k == "V03" else 0] in ("United States", "United Kingdom", "South Korea")
                 for r in rows), "Use the specified market abbreviations.")
    if k == "V01":
        for _, score, scale, balance, momentum in rows:
            warn(any(not 0 <= v <= 1 for v in (score, scale, balance, momentum)),
                 "Percentile components and scores must be fractions.")
            warn(differs(score, .4 * scale + .25 * balance + .35 * momentum, 2),
                 "Score disagrees with weighted component percentiles.")
    if k == "V02":
        prior = previous("V01")
        active = []
        for n, score, label in rows:
            warn(label not in ("retained", "entered", "dropped"), "Unknown membership label.")
            warn((score is None) != (label == "dropped"), "Only dropped markets require null scores.")
            if score is not None:
                active.append(score)
                warn(not 0 <= score <= 1, "Score must be a fraction.")
        warn(len(active) > 5 or not _ordered(active), "Check the five current leaders and their score order.")
        if len(prior) == 5:
            warn({n for n, _, label in rows if label in ("retained", "dropped")} != set(prior),
                 "Retained and dropped markets must recover the earlier leader set.")
    if k == "V03":
        for direction in ("gain", "loss"):
            moves = [abs(r[2]) for r in rows if r[0] == direction]
            warn(len(moves) > 3 or not _ordered(moves), "Check the three largest movements per direction.")
        for direction, _, gain, *shifts in rows:
            warn(direction not in ("gain", "loss") or gain == 0 or (gain > 0) != (direction == "gain")
                 or int(gain) != gain, "Rank movement has inconsistent sign, direction or granularity.")
            warn(any(abs(v) > 1 for v in shifts), "Percentile shifts cannot exceed one in magnitude.")
    return flags
