"""Independent, hand-written direct solutions to the public C5 prompts.

Reads only the three input CSVs and the layout contract. This is a costly
task-specific comparator, not an autonomous verifier or an answer key.
Choices left open by the prompts are documented alongside each calculation.
"""
from __future__ import annotations

import csv
import math
from collections import Counter, defaultdict, deque
from datetime import datetime
from statistics import fmean, median, pstdev

if __package__:
    from .counter5_contract import LAYOUT, ROOT, columns
else:
    from counter5_contract import LAYOUT, ROOT, columns


def _rows(letter):
    path, = (ROOT / "download" / letter / "data").glob("*.csv")
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.reader(stream)
        next(reader)
        return list(reader)


def _group(items, key):
    groups = defaultdict(list)
    for item in items:
        groups[key(item)].append(item)
    return groups


def _percentile(values, p):
    values = sorted(values)
    i, fraction = divmod(p * (len(values) - 1), 1)
    i = int(i)
    return values[i] if not fraction else values[i] + fraction * (values[i + 1] - values[i])


def _names(values):
    return ", ".join(values)


def _number(s):
    try:
        return float(s.replace(",", "").strip())
    except ValueError:
        return None


def _energy():
    fields = ("access cooking capacity funding renewable fossil nuclear renewables_twh "
              "low_carbon primary intensity emissions primary_renewable growth income").split()
    panel, proxy = {}, {}
    for name, year, *raw in _rows("E"):
        values = list(map(_number, raw))
        record = dict(zip(fields, values[:15], strict=True))
        density, area = values[15:17]
        scale = None if density is None or area is None else density * area
        record["scale"] = scale
        panel[name, int(year)] = record
        if scale is not None:
            proxy[name] = scale
    names = sorted(set(c for c, y in panel))
    years = sorted(set(y for c, y in panel))
    # Equal-frequency bands on observed country-level proxies. Keep the
    # missing proxy visible as an unclassified group in the excluded sample.
    cut1, cut2 = (_percentile(proxy.values(), p) for p in (1/3, 2/3))
    bands = {c: ("unknown" if c not in proxy else "small" if proxy[c] <= cut1
                 else "medium" if proxy[c] <= cut2 else "large") for c in names}
    for (c, y), row in panel.items():
        row["size_band"] = bands[c]

    def has(c, y, *cols):
        return (c, y) in panel and all(panel[c, y][f] is not None for f in cols)

    def latest(*cols):
        return max(y for y in years if sum(has(c, y, *cols) for c in names) > 100)

    first, last, transition = years[0], latest("access"), latest("renewable", "emissions")
    excluded = [c for c in names if not all(has(c, y, "renewable", "emissions")
                                           for y in (first, transition))]
    # No sample length is stated. Use five names in alphabetical order.
    out = {"E01": [[len(panel), 2 + len(next(iter(panel.values()))), len(names),
                    first, last, transition, len(excluded), _names(excluded[:5])]]}
    access_group = {c for c in names if has(c, first, "access") and has(c, last, "access")}
    required = "cooking renewable low_carbon income emissions intensity".split()
    comp = sorted(c for c in access_group if all(has(c, y, *required) for y in (first, transition)))
    remainder = set(names) - set(comp)
    sample = [["sample", label, None, None, count, None, None] for label, count in [
        ("comparable", len(comp)), ("excluded", len(remainder)),
        ("access_endpoint", len(access_group)), ("overlap", len(access_group.intersection(comp)))]]
    for label, group in (("comparable", comp), ("excluded", remainder)):
        counts = Counter(bands[c] for c in group)
        for band in ("small", "medium", "large", "unknown"):
            if counts[band]:
                sample.append(["band", label, band, None, counts[band], 100 * counts[band] / len(group), None])

    def change(c, field):
        y = last if field == "access" else transition
        return panel[c, y][field] - panel[c, first][field]

    gains = {c: [change(c, f) for f in ("access", "cooking", "renewable", "low_carbon")]
             + [-change(c, "intensity")] for c in comp}
    for c in sorted(comp, key=lambda c: (-gains[c][0], c))[:5]:
        sample.append(["gain", "comparable", None, c, None, None, gains[c][0]])
    out["E02"] = sample
    threshold = median(g[0] for g in gains.values())
    candidates = [c for c, g in gains.items()
                  if g[0] >= threshold and g[1] > 0 and sum(x > 0 for x in g[2:]) >= 2]
    ranks = defaultdict(list)
    for i in range(5):
        for rank, c in enumerate(sorted(candidates, key=lambda c: (-gains[c][i], c)), 1):
            ranks[c].append(rank)
    score = {c: fmean(ranks[c]) for c in candidates}
    observation = sorted(candidates, key=lambda c: (score[c], c))[:12]
    out["E03"] = [[c, *gains[c], score[c]] for c in observation[:5]]

    def inclusion(w):
        stats = {}
        for c in comp:
            a = w * panel[c, first]["access"] + (1 - w) * panel[c, first]["cooking"]
            b = w * panel[c, last]["access"] + (1 - w) * panel[c, transition]["cooking"]
            stats[c] = a, b, b - a
        low = median(a for a, b, gain in stats.values())
        strong = _percentile((gain for a, b, gain in stats.values()), .75)
        return {c: stats[c] for c in observation if stats[c][0] < low and stats[c][2] > strong}

    equal = inclusion(.5)
    weighted = inclusion(.65)
    out["E04"] = [[c, *equal[c]] for c in sorted(equal, key=lambda c: (-equal[c][2], c))[:5]]

    def fit(year):
        # Functional form unspecified. OLS with intercept on log GDP/capita,
        # reflecting diminishing marginal access gains. Do not cap fitted values.
        xy = {c: (math.log(panel[c, transition]["income"]), panel[c, year]["access"])
              for c in names if has(c, transition, "income") and has(c, year, "access")
              and panel[c, transition]["income"] > 0 and panel[c, year]["access"] > 0}
        mx, my = map(fmean, zip(*xy.values()))
        slope = math.fsum((x - mx) * (y - my) for x, y in xy.values()) / math.fsum(
            (x - mx)**2 for x, y in xy.values())
        return {c: (y, my + slope * (x - mx), y - (my + slope * (x - mx)))
                for c, (x, y) in xy.items()}

    regular, temporary = fit(last), fit(transition)

    def positives(pool, model):
        return sorted((c for c in pool if c in model and model[c][2] > 0),
                      key=lambda c: (-pool[c][2], -model[c][2], c))

    base, working = positives(equal, regular), positives(weighted, regular)
    out["E05"] = [[c, *regular[c]] for c in sorted(base, key=lambda c: (-regular[c][2], c))[:5]]
    out["E06"] = [[c, "retained" if c in base else "entered", weighted[c][2], regular[c][2]]
                  for c in working[:5]]
    out["E06"] += [[c, "exited", None, None] for c in sorted(set(base) - set(working))]
    out["E07"] = [[c, equal[c][2], regular[c][2], int(c in working)] for c in base[:5]]
    # The temporary endpoint changes the residual model only. Keep the
    # observation group and inclusion screen fixed. Show highest residuals.
    temp = sorted(positives(weighted, temporary), key=lambda c: (-temporary[c][2], c))
    out["E08"] = [[c, "retained" if c in working else "entered", temporary[c][2], int(i < 5)]
                  for i, c in enumerate(temp)]
    out["E08"] += [[c, "exited", None, 0] for c in sorted(set(working) - set(temp))]
    return out


def _dbscan(points, eps=.2, minimum=5):
    """Population-standardized coordinates, closed eps ball includes the point."""
    x, y = zip(*points)
    mx, my, sx, sy = fmean(x), fmean(y), pstdev(x) or 1, pstdev(y) or 1
    z = [((a - mx) / sx, (b - my) / sy) for a, b in points]
    adj = [[i for i, other in enumerate(z) if math.dist(p, other) <= eps] for p in z]
    labels = [-1] * len(z)
    cluster = 0
    for seed, neighborhood in enumerate(adj):
        if labels[seed] != -1 or len(neighborhood) < minimum:
            continue
        queue = deque([seed])
        labels[seed] = cluster
        while queue:
            i = queue.popleft()
            if len(adj[i]) >= minimum:
                for j in adj[i]:
                    if labels[j] == -1:
                        labels[j] = cluster
                        queue.append(j)
        cluster += 1
    return labels


def _quakes():
    def family(s):
        s = s.upper()
        if "MARMARA DENIZI" in s:
            if "GURPINAR" in s:
                return "Gurpinar offshore"
            if "SILIVRI" in s:
                return "Silivri offshore"
            return "Marmara Sea"
        if "EGE DENIZI" in s or "MIDILLI" in s:
            return "Aegean Sea"
        return "Kutahya inland" if "KUTAHYA" in s else "Other inland"

    raw, valid = _rows("Q"), []
    for t, lat, lon, dep, mag, place in raw:
        try:
            stamp = datetime.strptime(t, "%Y.%m.%d %H:%M:%S")
        except ValueError:
            continue
        valid.append((stamp, t, place, lat, lon, dep, mag))
    valid.sort(key=lambda r: r[:3])
    lookup, report = {}, {}
    lat0, lon0 = map(math.radians, (41.0082, 28.9784))
    for i, (stamp, t, place, lat, lon, dep, mag) in enumerate(valid, 1):
        eid = f"E{i:03d}"
        lookup[eid] = t, place, lat, lon
        phi, lam = map(math.radians, (float(lat), float(lon)))
        dy, dx = phi - lat0, lam - lon0
        hav = math.sin(dy/2)**2 + math.cos(lat0) * math.cos(phi) * math.sin(dx/2)**2
        distance = 2 * 6371 * math.asin(math.sqrt(hav))
        x, y = 6371 * dx * math.cos(lat0), 6371 * dy
        # Local planar compass bearing, clockwise from north.
        angle = math.degrees(math.atan2(x, y)) % 360
        sector = "N NE E SE S SW W NW".split()[int((angle + 22.5) // 45) % 8]
        label = family(place)
        d, m = float(dep), float(mag)
        report[eid] = dict(stamp=stamp, date=stamp.date(), hour=stamp.replace(minute=0, second=0),
                           minute=stamp.replace(second=0), distance=distance, family=label,
                           belt=label in ("Gurpinar offshore", "Silivri offshore", "Marmara Sea"),
                           x=x, y=y, bearing=angle, near=distance <= 50, sector=sector,
                           depth=d, mag=m, pressure=d * m**2)
    ids = list(report)

    def r(k):
        return report[k]

    hours = Counter(r(e)["hour"] for e in ids)
    dense = min(hours, key=lambda h: (-hours[h], h))
    out = {"Q01": [[len(ids), len(raw)-len(ids), str(valid[0][0]), str(valid[-1][0]),
                   str(dense), hours[dense], "timestamp, date, hour_bucket, minute_bucket"]]}
    q1, q3 = (_percentile((r(e)["distance"] for e in ids), p) for p in (.25, .75))
    cutoff = q3 + 1.5 * (q3 - q1)
    belt_pct = 100 * sum(r(e)["belt"] for e in ids) / len(ids)
    spatial = ("place_family, main_belt, distance_km, x_km, y_km, near_city, "
               "bearing_deg, bearing_sector, far")
    out["Q02"] = []
    for field in ("family", "sector"):
        counts = Counter(r(e)[field] for e in ids)
        for label, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])):
            out["Q02"].append([field, label, count, belt_pct, cutoff, spatial])
    local = [e for e in ids if r(e)["distance"] <= cutoff]

    def grid(width):
        groups = _group(local, lambda e: (r(e)["minute"], round(r(e)["x"]/width), round(r(e)["y"]/width)))
        changes, drops = [], set()
        for (minute, x, y), members in sorted(groups.items()):
            if len(members) < 2:
                continue
            keep = min(members, key=lambda e: (-r(e)["mag"], r(e)["stamp"], e))
            rest = sorted(set(members) - {keep})
            changes.append([str(minute), x, y, keep, _names(rest)])
            drops.update(rest)
        return changes, drops

    changes, drops = grid(8)
    clean = [e for e in local if e not in drops]
    out["Q03"] = [[len(clean), len(ids)-len(local), len(drops), *group]
                  for group in (changes or [[None]*5])]

    def by_belt(items):
        return _group((e for e in items if r(e)["belt"]), lambda e: r(e)["hour"])

    original, retained = by_belt(ids), by_belt(clean)

    def gap(h):
        return len(original[h]) - len(retained[h])

    affected = min(original, key=lambda h: (-gap(h), -len(original[h]), h))

    def strength(e):
        return -r(e)["mag"], -r(e)["depth"], e

    out["Q04"] = []
    for role, hour in (("densest", dense), ("affected", affected)):
        for e in sorted(retained[hour], key=strength)[:3]:
            out["Q04"].append([role, str(hour), len(original[hour]), len(retained[hour]),
                               gap(hour), e, r(e)["mag"], r(e)["depth"]])

    def pressure(e):
        return r(e)["pressure"]

    def pkey(e):
        return -pressure(e), -r(e)["mag"], e

    high = _percentile(map(pressure, clean), .9)
    high_ids = {e for e in clean if pressure(e) >= high}
    candidates = sorted(retained[dense], key=strength)[:5]
    removed = set(original[affected]) - set(retained[affected])
    removed_share = 100 * math.fsum(map(pressure, removed)) / math.fsum(map(pressure, original[affected]))
    out["Q05"] = []
    # Candidate ranks compare the five selected candidates; affected-hour
    # ranks compare against the entire relevant main-belt hour.
    for role, show, universe in (
        ("candidate", candidates, candidates),
        ("removed", removed, original[affected]),
        ("retained", sorted(retained[affected], key=strength)[:3], retained[affected]),
    ):
        rank = {e: i for i, e in enumerate(sorted(universe, key=pkey), 1)}
        for e in sorted(show, key=pkey):
            d, m = r(e)["depth"], r(e)["mag"]
            out["Q05"].append([role, e, pressure(e),
                               "shallow" if d <= 10 else "middle" if d <= 20 else "deep",
                               "micro" if m <= 2 else "minor" if m <= 3.5 else "strong",
                               rank[e], high, len(high_ids), removed_share])

    tags = _dbscan([(r(e)["x"], r(e)["y"]) for e in clean])
    groups = _group(clean, dict(zip(clean, tags)).get)

    def profile(i):
        members = groups[i]
        return math.fsum(map(pressure, members)), len(members), fmean(r(e)["distance"] for e in members)

    def priority(i):
        s, count, mean = profile(i)
        return -s, -count, mean, i

    ordered = sorted((i for i in groups if i >= 0), key=priority)
    relabel = {old: new for new, old in enumerate(ordered)}
    if -1 in groups:
        relabel[-1] = -1
    out["Q06"] = []
    for old, label in relabel.items():
        total, n, mean = profile(old)
        core = sorted(set(candidates) & set(groups[old]))
        out["Q06"].append([label, n, total, mean, 100*sum(r(e)["belt"] for e in groups[old])/n,
                           100*len(high_ids.intersection(groups[old]))/len(high_ids),
                           _names(core) if core else None])
    surviving = high_ids.intersection(groups[ordered[0]], retained[dense])
    out["Q07"] = [[e, *lookup[e][:2], r(e)["family"], r(e)["mag"], r(e)["depth"],
                   r(e)["distance"], pressure(e)] for e in sorted(surviving, key=lambda e: (-pressure(e), e))]
    # Compare consolidation drops only. The common far-filter removals are
    # upstream of the grid operation, and do not enter either pressure sum.
    _, coarse = grid(16)
    sums = [math.fsum(map(pressure, group)) for group in (drops, coarse)]
    out["Q08"] = [[*(_names(sorted(group)) for group in (drops, coarse, coarse-drops, drops-coarse)),
                   *sums, sums[1] - sums[0]]]
    return out


def _rides():
    def daypart(h):
        if 5 <= h <= 10:
            return "morning"
        if 11 <= h <= 14:
            return "midday"
        if 15 <= h <= 18:
            return "afternoon"
        return "evening" if 19 <= h <= 22 else "night"

    raw = _rows("U")
    rides = []
    for line in raw:
        begin, end, cat, start, stop, miles, purpose = [field.strip() or None for field in line]
        if begin.lower().startswith("total"):
            continue
        t, u = (datetime.strptime(v, "%m/%d/%Y %H:%M") for v in (begin, end))
        mins = (u-t).total_seconds()/60
        mi = float(miles)
        rides.append(dict(begin=t, end=u, month=t.month, part=daypart(t.hour), category=cat,
                          purpose=purpose, pocket=(daypart(t.hour), purpose), miles=mi,
                          minutes=mins, unusual=mins <= 0 or mins > 180,
                          speed=60 * mi / mins if mins > 0 else None, original=mi <= 5,
                          route=tuple(sorted((start, stop))), direction=(start, stop)))

    def business(r):
        return r["category"] == "Business" and r["purpose"] is not None

    by_pocket = _group(filter(business, rides), lambda r: r["pocket"])
    original = {p: fmean(r["original"] for r in rows) for p, rows in by_pocket.items()}
    tracked = {p for p in by_pocket if len(by_pocket[p]) >= 8 and original[p] >= .55}
    cleaning = ["cleaning", len(raw), len(rides), len(raw)-len(rides),
                fmean(r["purpose"] is None for r in rides), sum(r["unusual"] for r in rides)]
    out = {"U01": [[*cleaning, *([None]*5)]]}
    for p in sorted(tracked, key=lambda p: (-original[p], p))[:5]:
        out["U01"].append(["pocket", *([None]*5), *p, len(by_pocket[p]), original[p], None])
    months = Counter(r["month"] for p in tracked for r in by_pocket[p])
    for month, n in sorted(months.items(), key=lambda pair: (-pair[1], pair[0]))[:3]:
        out["U01"].append(["month", *([None]*7), n, None, month])

    breaks = [_percentile((r["miles"] for r in rides), q) for q in (.25, .5, .75, .9)]
    for r in rides:
        r["tier"] = 1 + sum(r["miles"] > x for x in breaks)
        r["compact"] = r["tier"] <= 2
    compact = {p: [r for r in by_pocket[p] if r["compact"]] for p in tracked}
    new = {p: len(compact[p])/len(by_pocket[p]) for p in tracked}
    change = {p: new[p] - original[p] for p in tracked}
    weakening = sorted(tracked, key=lambda p: (change[p], p))
    out["U02"] = [[*p, original[p], new[p], change[p], int(new[p] >= .55), i if i <= 5 else None]
                  for i, p in enumerate(weakening, 1)]
    denom = Counter(r["part"] for r in rides if business(r) and r["compact"])
    concentration = {p: len(compact[p]) / denom[p[0]] for p in tracked}
    drift = {p: concentration[p] - original[p] for p in tracked}
    supported = {p for p in tracked if concentration[p] >= .5}
    out["U03"] = [[*p, original[p], concentration[p], drift[p], int(p in supported)]
                  for p in sorted(tracked, key=lambda p: (-abs(drift[p]), p))[:5]]

    speeds = _group((r for r in rides if r["speed"] is not None), lambda r: r["tier"])
    cutoffs = {tier: _percentile((r["speed"] for r in group), .85) for tier, group in speeds.items()}
    for r in rides:
        r["fast"] = r["speed"] is not None and r["speed"] >= cutoffs[r["tier"]]
    fast = {p: sum(r["fast"] for r in compact[p]) for p in tracked}
    fast_sources = {p for p in tracked if fast[p] > 0}
    fast_share = {p: fast[p]/len(compact[p]) if compact[p] else 0. for p in tracked}
    # Compare the intensity of the fast signal by fraction, not raw volume.
    out["U04"] = [[*p, len(compact[p]), fast[p], fast_share[p]]
                  for p in sorted(tracked, key=lambda p: (-fast_share[p], p))[:5]]
    strict, keeps = {}, set()
    for p in tracked:
        short = [r for r in by_pocket[p] if r["tier"] == 1]
        short_share = len(short)/len(by_pocket[p])
        short_fast = fmean(r["fast"] for r in short) if short else 0.
        ok = p in supported and p in fast_sources and short_share >= .35 and short_fast > 0
        strict[p] = (int(p in supported), int(p in fast_sources), short_share, short_fast, int(ok))
        if ok:
            keeps.add(p)
    order = sorted(tracked, key=lambda p: (tuple(-x for x in strict[p][:4]), p))
    # All non-qualifiers are the lost table. When there are no keepers, the
    # closest diagnostic rows intentionally overlap the loss table.
    out["U05"] = []
    for section, pool in (("kept" if keeps else "closest", keeps or tracked), ("lost", tracked-keeps)):
        for p in [p for p in order if p in pool][:5]:
            out["U05"].append([section, *p, *strict[p]])

    routes = _group(rides, lambda r: r["route"])
    direct, risk, alt = {}, {}, {}
    for pair, members in routes.items():
        if any(loc.lower().startswith("unknown") for loc in pair) or len(members) < 6:
            continue
        n = len(members)
        directions = Counter(r["direction"] for r in members)
        dom = min(directions, key=lambda d: (-directions[d], d))
        asymmetry = (2*directions[dom]-n)/n if pair[0] != pair[1] else 0.
        projected = fmean(r["pocket"] in fast_sources for r in members)
        fraction = fmean(r["compact"] for r in members)
        fixed = math.log1p(n) * (1+asymmetry) * projected
        risk[pair] = fixed * (.5 + fraction)
        alt[pair] = fixed * (.5 + fmean(r["original"] for r in members))
        direct[pair] = [*pair, *dom, n, asymmetry, projected, fraction, risk[pair]]

    def ranks(metric):
        return {pair: i for i, pair in enumerate(sorted(metric, key=lambda pair: (-metric[pair], pair)), 1)}

    current, alternate = ranks(risk), ranks(alt)
    top = list(current)[:10]
    out["U06"] = [direct[pair] for pair in top]
    moved = {pair: abs(current[pair]-alternate[pair]) for pair in top}
    affected = sorted(top, key=lambda pair: (-moved[pair], pair))[:8]
    out["U07"] = [[*pair, current[pair], alternate[pair], moved[pair], risk[pair], alt[pair]]
                  for pair in affected]

    def modal(labels):
        counts = Counter(labels)
        label = min(counts, key=lambda s: (-counts[s], s))
        return label, counts[label]

    levels = [("route_family", lambda r: r["route"]),
              ("month_category", lambda r: (r["month"], r["category"])),
              ("category", lambda r: r["category"])]
    modes = {}
    for source, key in levels:
        groups = _group((r for r in rides if r["purpose"] is not None), key)
        modes[source] = {g: modal(r["purpose"] for r in rows) for g, rows in groups.items()}
    for r in rides:
        r.update(filled=r["purpose"], source="recorded", support=None)
        if r["purpose"] is None:
            for source, key in levels:
                choice = modes[source].get(key(r))
                if choice:
                    r.update(filled=choice[0], source=source, support=choice[1])
                    break
    changes = []
    for pair in affected:
        members = routes[pair]
        recorded = Counter(r["purpose"] for r in members if r["purpose"] is not None)
        filled = Counter(r["filled"] for r in members)
        source, volume = modal(r["source"] for r in members)
        for purpose in filled:
            before = recorded[purpose]/sum(recorded.values()) if recorded else 0.
            after = filled[purpose]/len(members)
            changes.append([*pair, purpose, before, after, after-before, source, volume/len(members)])
    out["U08"] = sorted(changes, key=lambda row: (-abs(row[5]), row[:3]))[:5]
    return out


def solve():
    """Return every contract turn as rows in public column order."""
    data = {**_energy(), **_quakes(), **_rides()}
    assert data.keys() == LAYOUT.keys()
    for k, rows in data.items():
        decimals = 3 if k.startswith("U") else 4
        assert all(len(row) == len(columns(k)) for row in rows), k
        data[k] = [[round(v, decimals) if isinstance(v, float) else v for v in row] for row in rows]
    return data
