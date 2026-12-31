"""Handwritten full contracts for LongDS language and ARWU tasks.

Each source CSV is read once. All turns reuse exact aggregates. No task JSON,
model outputs, labels, or grader are read at runtime. Run from data-agent with
python -B -m research.long4_rules_gr.
"""
import csv
import json
import statistics
import time
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

from .long4_contract import ROOT, cases, columns


LANG = ROOT / "download/lang/data/github-programming-languages-data"
ARWU = ROOT / "download/rank3/data/world-university-rankings"


def records(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def ranked(values, n=10, *, lowest=False):
    """Return keys in metric order with alphabetical tie breaks."""
    return sorted(values, key=lambda k: (values[k] if lowest else -values[k], k))[:n]


def extremes(values):
    gains = {k: v for k, v in values.items() if v > 0}
    losses = {k: v for k, v in values.items() if v < 0}
    return ranked(gains, 3) + ranked(losses, 3, lowest=True)


class Activity:
    def __init__(self, source):
        self.year = Counter()
        self.total = Counter()
        self.annual = defaultdict(Counter)
        for row in records(source):
            year, name, n = int(row["year"]), row["name"], int(row["count"])
            if year == 2022:
                continue
            self.year[year] += n
            self.total[name] += n
            self.annual[year][name] += n
        self.leaders = ranked(self.total)
        self.share = {
            name: [Fraction(self.annual[y][name], self.year[y]) for y in (2011, 2021)]
            for name in self.leaders
        }
        self.change = {k: end - start for k, (start, end) in self.share.items()}

    def top_rows(self):
        return [[k, self.total[k]] for k in self.leaders]

    def movers(self):
        return [[k, *self.share[k], self.change[k]] for k in extremes(self.change)]


def growth(yearly):
    before = Fraction(sum(yearly[y] for y in range(2011, 2016)), 5)
    after = Fraction(sum(yearly[y] for y in range(2016, 2022)), 6)
    return before, after, after / before - 1


def regression(issues, prs):
    # Centered OLS with integer sums keeps ranking and prediction unrounded.
    common = issues.keys() & prs.keys()
    n = len(common)
    sx = sum(issues[k] for k in common)
    sy = sum(prs[k] for k in common)
    xx = n * sum(issues[k] ** 2 for k in common) - sx * sx
    yy = n * sum(prs[k] ** 2 for k in common) - sy * sy
    xy = n * sum(issues[k] * prs[k] for k in common) - sx * sy
    slope = Fraction(xy, xx)
    intercept = (sy - slope * sx) / n
    r_squared = Fraction(xy ** 2, xx * yy)
    fitted = {k: intercept + slope * issues[k] for k in common}
    residual = {k: prs[k] - fitted[k] for k in common}
    return [[k, prs[k], fitted[k], residual[k], slope, intercept, r_squared]
            for k in extremes(residual)]


def languages():
    issues = Activity(LANG / "issues.csv")
    prs = Activity(LANG / "prs.csv")
    repos = {r["language"]: int(r["num_repos"]) for r in records(LANG / "repos.csv")}
    out = {"G01": issues.top_rows(), "G04": issues.movers(),
           "G06": prs.top_rows(), "G09": prs.movers()}

    years = list(range(2011, 2022))
    peak = max(years, key=issues.year.get)
    out["G02"] = [[y, issues.year[y], int(y == peak)] for y in years]
    recent = {k: issues.annual[2021][k] for k in issues.leaders}
    out["G03"] = [[k, recent[k]] for k in ranked(recent, 5)]
    overall = growth(issues.year)[2]
    out["G05"] = [[k, *growth({y: issues.annual[y][k] for y in years}), overall]
                  for k in issues.leaders[:5]]

    pr_years = sorted(prs.year)
    increase = {y: prs.year[y] - prs.year[y - 1] for y in pr_years[1:]}
    peak = max(increase, key=increase.get)
    out["G07"] = [[y, prs.year[y], increase.get(y), int(y == peak)] for y in pr_years]
    issue_pos = {k: i for i, k in enumerate(issues.leaders, 1)}
    pr_pos = {k: i for i, k in enumerate(prs.leaders, 1)}
    composite = {k: Fraction(issue_pos[k] + pr_pos[k], 2)
                 for k in issue_pos.keys() & pr_pos.keys()}
    out["G08"] = [[k, issue_pos[k], pr_pos[k], composite[k]]
                  for k in ranked(composite, 5, lowest=True)]
    out["G10"] = [[k, issues.change[k], prs.total[k]]
                  for k in ranked(issues.change) if issues.change[k] > 0]

    counts = list(prs.annual[2021].values())
    q25, median, q75 = statistics.quantiles(counts, n=4, method="inclusive")
    out["G11"] = [[statistics.mean(counts), median, statistics.pstdev(counts),
                   min(counts), max(counts), q25, q75, q75 - q25]]

    leaders = ranked(repos)
    out["G12"] = [[k, repos[k]] for k in leaders]
    density = {k: Fraction(issues.total[k] + prs.total[k], repos[k]) for k in leaders}
    avg = statistics.mean(density.values())
    winner = ranked(density, 1)[0]
    out["G13"] = [[k, issues.total[k], prs.total[k], repos[k], density[k],
                   avg, int(k == winner), density[k] - avg if k == winner else None]
                  for k in ranked(density)]
    out["G14"] = regression(issues.total, prs.total)

    groups = defaultdict(list)
    for k in sorted(composite):
        a, b = issues.change[k], prs.change[k]
        label = "dual-rising" if min(a, b) > 0 else "dual-declining" if max(a, b) < 0 else "mixed"
        groups[label].append(k)
    out["G15"] = []
    for label, members in groups.items():
        avg_repos = Fraction(sum(repos[k] for k in members), len(members))
        out["G15"].extend([k, issues.change[k], prs.change[k], repos[k], label, avg_repos]
                          for k in members)
    return out


def universities():
    country = {r["school_name"]: r["country"]
               for r in records(ARWU / "school_and_country_table.csv")}
    for row in records(ARWU / "arwu_country_aliases.csv"):
        country.setdefault(row["university_name"], row["country"])
    names = {"United States of America": "United States", "South Korea": "Korea, South",
             "Republic of Ireland": "Ireland", "Russian Federation": "Russia"}
    weights = {"alumni": 1, "award": 2, "hici": 2, "ns": 2, "pub": 2, "pcp": 1}
    focus, old, new = [], [], []
    scores = defaultdict(list)
    counts = Counter()
    for row in records(ARWU / "shanghaiData.csv"):
        year = int(row["year"])
        school = row["university_name"]
        # Missing indicators give an unknown score. Keep such schools in counts.
        value = None
        if all(row[k] for k in weights):
            value = sum(Fraction(row[k]) * w for k, w in weights.items()) / 10
        if school == "Moscow State University" and 2005 <= year <= 2015:
            focus.append([year, int(row["world_rank"]), value])
        if row["total_score"] and value is not None:
            old.append(float(row["total_score"]))
            new.append(float(value))
        if year == 2015:
            c = country[school]
            c = names.get(c, c)
            counts[c] += 1
            if value is not None:
                scores[c].append(value)

    out = {"R01": sorted(focus), "R02": [[statistics.correlation(old, new)]]}
    means = {c: statistics.mean(values) for c, values in scores.items()}
    maxima = {c: max(values) for c, values in scores.items()}
    minima = {c: min(values) for c, values in scores.items()}
    for key, metric in (("R03", means), ("R04", counts), ("R05", maxima)):
        out[key] = [[c, metric[c]] for c in ranked(metric)]
    out["R06"] = [[band, c, minima[c]] for band in ("top", "bottom")
                  for c in ranked(minima, 5, lowest=band == "bottom")]
    return out


def run():
    rows = {**languages(), **universities()}
    result = {}
    for key in cases("G") + cases("R"):
        digits = 3 if key.startswith("G") else 2
        if not rows[key] or any(len(row) != len(columns(key)) for row in rows[key]):
            raise ValueError(f"Unexpected response shape for {key}")
        result[key] = [[float(round(v, digits)) if isinstance(v, (float, Fraction)) else v
                        for v in row] for row in rows[key]]
    return result


if __name__ == "__main__":
    started = time.perf_counter()
    predictions = run()
    elapsed = time.perf_counter() - started
    cost = {
        "method": "Handwritten full contracts with shared aggregates",
        "elapsed_seconds": elapsed,
        "timed_scope": "One run including six CSV reads, computations and response formatting",
        "excluded": "Manual contract writing, Python startup, imports and JSON writes",
        "model_calls": 0,
        "task_count": len(predictions),
        "csv_reads": 6,
        "source_lines": len(Path(__file__).read_text(encoding="utf-8").splitlines()),
        "assumptions": [
            "G09 follows the top ten by total pull requests.",
            "Incomplete component scores propagate to missing totals. R04 counts all ranked rows.",
        ],
    }
    dest = ROOT / "rules"
    dest.mkdir(exist_ok=True)
    for name, data in (("gr", predictions), ("gr_cost", cost)):
        (dest / f"{name}.json").write_text(
            json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
            encoding="utf-8",
        )
