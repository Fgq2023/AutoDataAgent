"""Controlled E1 development inputs, in deterministic source order.

Each row is (k, g, x, z, y, c). The intermediate key k determines the final
group g. Aggregate x and y additively, first over k and then over g. Replacing
x with z injects the main error. Replacing x with c gives a separate challenge
that can change the rows while preserving some or all final answers.
Contributions are integers throughout, including prices in pence and PM in
tenths. The alternatives are constructed interventions, not observed errors.
"""

import sqlite3
from collections import defaultdict
from collections.abc import Iterator
from contextlib import closing
from itertools import groupby
from pathlib import Path

Row = tuple[str, str, int, int, int, int]
Family = tuple[str, list[Row]]


def _synthetic() -> Iterator[Family]:
    """D01-D04 use one as y for each input record, including partial refunds."""
    # D01 mirrors examples/demo_cross_source.py. z ignores the signed refund.
    # c transfers 15 from East to West, leaving the grand total unchanged.
    yield "D01", [
        ("customer:1", "East", 100, 100, 1, 85),
        ("customer:1", "East", -15, 0, 1, -15),
        ("customer:2", "West", 70, 70, 1, 85),
    ]

    # D02 models orders joined to partial refunds. Count gross once in x but
    # once per joined row in z. c posts the second refund to the next East order.
    yield "D02", [
        ("O1", "East|O1", 100 - 10, 100 - 10, 1, 100 - 10),
        ("O1", "East|O1", -15, 100 - 15, 1, 0),
        ("O2", "East|O2", 60, 60, 1, 60 - 15),
        ("O3", "West|O3", 80 - 5, 80 - 5, 1, 80 - 5),
        ("O3", "West|O3", -20, 80 - 20, 1, -20),
        ("O4", "West|O4", 50, 50, 1, 50),
    ]

    # D03 mixes padded text and unpadded ID representations. z credits the
    # spend of "001" to "1". c treats literal "NA" as missing. Keep the full
    # customer roster so zero spend and a missing output row remain distinct.
    yield "D03", [
        ("csv:001", "001", 35, 0, 1, 35),
        ("csv:001", "001", 10, 0, 1, 10),
        ("sql:1", "1", 25, 25 + 35 + 10, 1, 25),
        ("csv:NA", "NA", 30, 30, 1, 0),
        ("sql:2", "2", 60, 60, 1, 60),
    ]

    # D04 applies one spurious fee per region. z adds 5, taking West across
    # the inclusive 80 cutoff. c adds 1, changing totals but no decisions.
    batches = {"East": (40, 40), "West": (36, 40), "North": (30, 35), "South": (53, 42)}
    yield "D04", [
        (f"{region}-{i}", region, value, value + 5 * (i == 0), 1, value + (i == 0))
        for region, values in batches.items()
        for i, value in enumerate(values)
    ]


def _bike(db: sqlite3.Connection) -> Iterator[Family]:
    """D05-D07 use daily keys and month groups. D08 retains daily output.

    D05 counts working-day evening rides (16-19) against morning rides (7-9).
    D06 counts both peaks against the working-day total. Both z omit hour 19.
    The D05 challenge drops just the first recorded working-day 19:00 count.
    D06 adds one ride to the first working-day morning peak of each month.
    D07 compares working-day rides with all rides. z uses Monday-Friday and
    c counts the first weekday holiday as a working day.
    """
    evening, peaks, workdays, hours = [], [], [], []
    dropped = False
    adjusted_month = None
    first_holiday = None
    for day, hr, cnt, working, weekday in db.execute("""
        SELECT d, hr, cnt, working, weekday FROM bike JOIN calendar USING(d)
        ORDER BY d, hr
    """):
        month = day[:7]
        hours.append((day, hr, cnt))
        weekday_rides = cnt if 1 <= weekday <= 5 else 0
        work_rides = cnt if working else 0
        if first_holiday is None and not working and 1 <= weekday <= 5:
            first_holiday = day
        workdays.append((day, month, work_rides, weekday_rides, cnt,
                         cnt if day == first_holiday else work_rides))
        if not working:
            continue
        am = cnt if 7 <= hr <= 9 else 0
        pm = cnt if 16 <= hr <= 19 else 0
        short_pm = pm if hr < 19 else 0
        drop = hr == 19 and not dropped
        dropped |= drop
        evening.append((day, month, pm, short_pm, am, 0 if drop else pm))
        bump = am > 0 and adjusted_month != month
        if bump:
            adjusted_month = month
        peaks.append((day, month, am + pm, am + short_pm, cnt, am + pm + int(bump)))

    yield "D05", evening
    yield "D06", peaks
    yield "D07", workdays
    yield "D08", _daily(hours)


def _daily(hours: list[tuple[str, int, int]]) -> list[Row]:
    """D08 counts rides by date, with y counting observed hours.

    Within each month, z moves one ride from the busiest day to the quietest.
    c moves one from the second-quietest to the quietest. Both preserve monthly
    totals. Only z affects the maximum on the development data. Within-day
    source and destination hours are chosen by count, earliest hour on ties.
    """
    rows = []
    for _, chunk in groupby(hours, key=lambda row: row[0][:7]):
        month = list(chunk)
        totals = defaultdict(int)
        busiest_hour = {}
        for day, hr, cnt in month:
            totals[day] += cnt
            if day not in busiest_hour or cnt > busiest_hour[day][1]:
                busiest_hour[day] = (hr, cnt)
        days = sorted(totals, key=totals.get)
        low, second, high = days[0], days[1], days[-1]
        for day, hr, cnt in month:
            chosen = hr == busiest_hour[day][0]
            delta_z = (day == low) - (day == high) if chosen else 0
            delta_c = (day == low) - (day == second) if chosen else 0
            rows.append((f"{day}T{hr:02}", day, cnt, cnt + delta_z, 1, cnt + delta_c))
    return rows


def _retail(db: sqlite3.Connection) -> Iterator[Family]:
    """D09-D10 use signed line revenue, retaining cancellations.

    D09 groups by country. y counts distinct non-cancellation invoices, even
    when the resulting count is zero. z omits all cancellations, c omits just
    the first nonzero cancellation line. D10 groups identified customers.
    y counts their lines, z keeps only the first line of each exact duplicate
    set, and c subtracts one penny from the first identified sale. Prefixes
    preserve identifiers as strings when the rows pass through CSV.
    """
    countries, customers = [], []
    invoices, seen = set(), set()
    omitted = False
    for record in db.execute("""
        SELECT invoice, sku, qty, d, pence, customer, country FROM sale ORDER BY line
    """):
        invoice, _, qty, _, pence, customer, country = record
        revenue = qty * pence
        cancel = invoice.startswith("C")
        invoice_key = (country, invoice)
        first = int(not cancel and invoice_key not in invoices)
        invoices.add(invoice_key)
        omit = cancel and revenue != 0 and not omitted
        omitted |= omit
        countries.append((f"{country}|{invoice}", country, revenue,
                          0 if cancel else revenue, first, 0 if omit else revenue))
        if customer is not None:
            customers.append((f"{customer}|{invoice}", f"customer:{customer}", revenue,
                              0 if record in seen else revenue, 1, revenue - int(not customers)))
            seen.add(record)
    yield "D09", countries
    yield "D10", customers


def _air(db: sqlite3.Connection) -> Iterator[Family]:
    """D11-D12 retain only simultaneous observations with both PM values known.

    D11 uses Aotizhongxin PM, z substitutes Changping and y counts pairs.
    c swaps the first and last paired PM readings of each day, keeping daily
    and monthly totals. D12 counts Changping readings above 750 against the
    Aotizhongxin count at that cutoff. z uses unscaled 75. c includes equality.
    """
    pairs = db.execute("""
        SELECT a.d, a.pm, b.pm FROM air AS a JOIN air AS b USING(d, hr)
        WHERE a.station = 'Aotizhongxin' AND b.station = 'Changping'
          AND a.pm IS NOT NULL AND b.pm IS NOT NULL ORDER BY a.d, a.hr
    """)
    levels, counts = [], []
    for day, chunk in groupby(pairs, key=lambda row: row[0]):
        observations = list(chunk)
        swapped = [a for _, a, _ in observations]
        swapped[0], swapped[-1] = swapped[-1], swapped[0]
        for (_, a, b), c in zip(observations, swapped, strict=True):
            levels.append((day, day[:7], a, b, 1, c))
            counts.append((day, day[:7], int(b > 750), int(b > 75), int(a > 750), int(b >= 750)))
    yield "D11", levels
    yield "D12", counts


def families(db_path: str | Path) -> Iterator[Family]:
    """Yield D01-D12. D05-D12 require the read-only image built by prepare.py."""
    yield from _synthetic()
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        yield from _bike(db)
        yield from _retail(db)
        yield from _air(db)
