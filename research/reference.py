"""Independent numerical answers for N01–N24 from the four raw source tables.

Each table is read unfiltered. All joins, groupings and comparisons happen in
Python. Fractions keep comparisons exact until the final JSON-compatible output.
"""

from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path
import sqlite3


DAY = timedelta(days=1)
HOUR = timedelta(hours=1)


def _mean(values):
    return Fraction(sum(values), len(values))


def _median(values):
    ordered = sorted(values)
    n = len(ordered)
    return Fraction(ordered[(n - 1) // 2] + ordered[n // 2], 2)


def _peak_hour(observations):
    # Highest exact mean wins, then the lowest hour.
    return max(observations, key=lambda h: (_mean(observations[h]), -h))


def _longest(times, step):
    """Input contains qualifying times only. An omitted time breaks the run."""
    best = current = 0
    previous = None
    for t in sorted(times):
        current = current + 1 if previous is not None and t - previous == step else 1
        best = max(best, current)
        previous = t
    return best


def _rides(out, calendar, bike):
    hours = defaultdict(dict)
    for d, h, registered, casual, count in bike:
        hours[date.fromisoformat(d)][h] = (registered, casual, count)

    totals = {}
    working = defaultdict(dict)
    morning = defaultdict(list)
    nonworking = defaultdict(lambda: defaultdict(list))
    full_day_casual = {}
    peak_registered = defaultdict(int)
    peak_all = defaultdict(int)
    for d, is_working, _, weekday, total in calendar:
        day = date.fromisoformat(d)
        month = d[:7]
        totals[day] = total
        records = hours[day]
        for task in ("N02", "N04", "N08"):
            out[task].setdefault(month, 0)
        if records and max(records) - min(records) + 1 > len(records):
            out["N04"][month] += 1
        if is_working:
            working[month][day] = total
            all_rides = sum(row[2] for row in records.values())
            if all_rides:
                am = sum(row[2] for h, row in records.items() if 7 <= h <= 9)
                morning[month].append(Fraction(am, all_rides))
        else:
            for h, (registered, _, _) in records.items():
                nonworking[month][h].append(registered)
        if len(records) == 24:
            full_day_casual[day] = sum(row[1] for row in records.values())
            for h in range(16, 20):
                registered, _, count = records[h]
                peak_registered[str(weekday)] += registered
                peak_all[str(weekday)] += count

    out["N01"] = {m: _mean(v) for m, v in morning.items()}
    for day, casual in full_day_casual.items():
        previous = day - DAY
        if previous in full_day_casual and casual > full_day_casual[previous]:
            out["N02"][day.isoformat()[:7]] += 1
    out["N03"] = {m: _peak_hour(v) for m, v in nonworking.items()}
    for month, days in working.items():
        typical = _median(days.values())
        above = [d for d, v in days.items() if v > typical]
        out["N08"][month] = _longest(above, DAY)
        prior = "2011" + month[4:]
        if month.startswith("2012-") and prior in working:
            base = _mean(working[prior].values())
            if base:
                out["N05"][month] = (_mean(days.values()) - base) / base
    for day in totals:
        window = [day - i * DAY for i in range(7)]
        if all(d in totals for d in window):
            month = day.isoformat()[:7]
            rides = sum(totals[d] for d in window)
            out["N06"][month] = max(rides, out["N06"].get(month, rides))
    out["N07"] = {
        w: Fraction(peak_registered[w], total) for w, total in peak_all.items() if total
    }


def _sales(out, sales):
    unique_lines = set()
    seen_items = set()
    purchase_dates = defaultdict(set)
    customers = defaultdict(lambda: defaultdict(int))
    positive = defaultdict(set)
    negative = defaultdict(set)
    invoice_totals = defaultdict(lambda: defaultdict(int))
    bills = defaultdict(lambda: defaultdict(int))
    first_positive = {}
    cancellations = defaultdict(set)

    # Sorting by the first field (line number) determines which item N16 keeps.
    for line in sorted(sales):
        _, invoice, sku, qty, d, pence, customer, country = line
        amount = qty * pence
        invoice_totals[country][invoice] += amount
        item = (invoice, sku)
        out["N16"].setdefault(d, 0)
        if item in seen_items:
            out["N16"][d] += amount
        seen_items.add(item)

        cancelled = invoice.startswith("C")
        if cancelled:
            cancellations[country].add((invoice, customer, sku, d))
        if customer is None:
            continue
        if line[1:] not in unique_lines:
            out["N09"][country] = out["N09"].get(country, 0) + amount
            unique_lines.add(line[1:])
        customers[country][customer] += amount
        buyer = (country, customer)
        if qty > 0:
            positive[buyer].add(sku)
        if qty < 0:
            negative[buyer].add(sku)
        if not cancelled:
            # Each invoice has a single date and owner in the source extract.
            bills[customer][d, invoice] += amount
            if qty > 0:
                purchase_dates[customer].add(d)
                key = (country, customer, sku)
                first_positive[key] = min(first_positive.get(key, d), d)

    for dates in purchase_dates.values():
        first = min(dates)
        out["N10"][first] = out["N10"].get(first, 0) + int(len(dates) > 1)
    for country, revenue in customers.items():
        matches = sum(
            bool(positive[country, c] & negative[country, c]) for c in revenue
        )
        out["N11"][country] = Fraction(matches, len(revenue))
        levels = sorted(set(revenue.values()), reverse=True)[:2]
        out["N14"][country] = sum(v for v in revenue.values() if v in levels)
    out["N12"] = {c: _median(v.values()) for c, v in invoice_totals.items()}
    for invoices in bills.values():
        if len(invoices) >= 2:
            second = sorted(invoices)[1]
            d = second[0]
            out["N13"][d] = out["N13"].get(d, 0) + invoices[second]
    for country, lines in cancellations.items():
        matching = set()
        for invoice, customer, sku, d in lines:
            previous = first_positive.get((country, customer, sku))
            if previous is not None and previous < d:
                matching.add(invoice)
        out["N15"][country] = len(matching)


def _air(out, rows):
    a, b = "Aotizhongxin", "Changping"
    observations = {a: {}, b: {}}
    daily = {a: defaultdict(list), b: defaultdict(list)}
    months = set()
    for station, d, h, pm, temp in rows:
        months.add(d[:7])
        if pm is not None:
            t = datetime.fromisoformat(d) + h * HOUR
            observations[station][t] = (pm, temp)
            daily[station][t.date()].append(pm)

    paired_days = defaultdict(list)
    hourly = defaultdict(lambda: defaultdict(list))
    exceedances = defaultdict(list)
    freezing = defaultdict(list)
    either = defaultdict(int)
    both = defaultdict(int)
    for t in observations[a].keys() & observations[b].keys():
        month = t.strftime("%Y-%m")
        pa, ta = observations[a][t]
        pb, tb = observations[b][t]
        paired_days[t.date()].append(pa - pb)
        hourly[month][t.hour].append(abs(pa - pb))
        if pa > 750 >= pb:
            exceedances[month].append(t)
        if ta is not None and tb is not None and ta < 0 and tb < 0:
            freezing[month].append(pa - pb)
        if max(pa, pb) > 750:
            either[month] += 1
            both[month] += int(min(pa, pb) > 750)

    differences = defaultdict(list)
    for day, values in paired_days.items():
        if len(values) >= 18:
            differences[day.isoformat()[:7]].append(_mean(values))
    out["N17"] = {m: _mean(v) for m, v in differences.items()}
    out["N18"] = dict.fromkeys(months, 0)
    for month, by_hour in hourly.items():
        enough = {h: v for h, v in by_hour.items() if len(v) >= 20}
        if enough:
            out["N19"][month] = _peak_hour(enough)
    out["N20"] = {m: _longest(exceedances[m], HOUR) for m in months}

    # N18 and N21 use independent station means without restricting to pairs.
    means = {}
    for station, other in ((a, b), (b, a)):
        valid = {d: _mean(v) for d, v in daily[station].items() if len(v) >= 18}
        means[station] = valid
        out["N21"][station] = 0
        for day, current in valid.items():
            prior = [day - i * DAY for i in range(1, 8)]
            if all(d in valid for d in prior) and current > 2 * _mean([valid[d] for d in prior]):
                out["N21"][station] += 1
        higher = matched = 0
        for t, (pm, _) in observations[station].items():
            earlier = observations[other].get(t - HOUR)
            if earlier is not None:
                matched += 1
                higher += int(pm > earlier[0])
        if matched:
            out["N22"][station] = Fraction(higher, matched)
    for day in means[a].keys() & means[b].keys():
        if means[a][day] > 750 and means[b][day] > 750:
            out["N18"][day.isoformat()[:7]] += 1
    out["N23"] = {m: _median(v) for m, v in freezing.items()}
    out["N24"] = {m: Fraction(both[m], n) for m, n in either.items()}


def answers(path):
    """Return each task's mapping of text keys to integer or real values."""
    out = {f"N{i:02d}": {} for i in range(1, 25)}
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        _rides(out, db.execute("SELECT * FROM calendar"), db.execute("SELECT * FROM bike"))
        _sales(out, db.execute("SELECT * FROM sale"))
        _air(out, db.execute("SELECT * FROM air"))
    return {
        task: {k: float(v) if isinstance(v, Fraction) else v for k, v in sorted(group.items())}
        for task, group in out.items()
    }
