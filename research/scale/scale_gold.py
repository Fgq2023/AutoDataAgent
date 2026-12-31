"""Independent score histograms from the original TLC and nycflights13 files."""

import csv
import io
import tarfile
import zipfile
from collections import Counter, defaultdict
from operator import itemgetter
from pathlib import Path


def gold(raw: Path, family: str) -> dict[str, Counter[int]]:
    """Return all nonempty groups, including groups with only one observation."""
    if family in ("T1", "T2"):
        return _taxi(Path(raw), family)
    if family in ("F1", "F2"):
        return _flights(Path(raw), "arr_delay" if family == "F1" else "dep_delay")
    raise ValueError(f"Unknown family {family!r}")


def _taxi(raw, family):
    import duckdb
    import numpy as np

    label = "Borough" if family == "T1" else "service_zone"
    labels, zones = {}, {}
    with (raw / "zones.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            key = int(row["LocationID"])
            if key in zones:
                raise ValueError(f"Duplicate LocationID {key}")
            # N/A is a real category in this file.
            zones[key] = labels.setdefault(row[label], len(labels))

    columns = ["PULocationID", "DOLocationID"]
    if family == "T1":
        columns.extend(["tpep_pickup_datetime", "tpep_dropoff_datetime"])
    else:
        columns.append("fare_amount")
    with duckdb.connect() as reader:
        rows = reader.read_parquet(str(raw / "taxi.parquet")).project(
            ", ".join(columns)
        ).fetchnumpy()

    # Small nonnegative TLC keys allow direct lookup. Unmatched keys get -1.
    lookup = np.full(max(zones) + 1, -1, dtype=np.int32)
    for key, code in zones.items():
        lookup[key] = code

    def join(column):
        keys = np.ma.filled(rows[column], -1)
        found = (keys >= 0) & (keys < len(lookup))
        return np.where(found, lookup.take(keys, mode="clip"), -1)

    pu, do = join("PULocationID"), join("DOLocationID")
    keep = (pu >= 0) & (do >= 0)
    if family == "T1":
        pickup = np.ma.filled(rows["tpep_pickup_datetime"], np.datetime64("NaT"))
        dropoff = np.ma.filled(rows["tpep_dropoff_datetime"], np.datetime64("NaT"))
        keep &= dropoff >= pickup  # Comparisons with NaT are false.
        scores = (dropoff[keep] - pickup[keep]).astype("timedelta64[s]").astype("int64")
    else:
        fares = np.ma.filled(rows["fare_amount"], np.nan)
        keep &= np.isfinite(fares) & (fares >= 0)
        scores = np.floor(fares[keep]).astype("int64")

    names = list(labels)
    pairs = pu[keep] * len(names) + do[keep]
    ordered_scores = scores[np.argsort(pairs, kind="stable")]
    result, start = {}, 0
    for pair, size in enumerate(np.bincount(pairs).tolist()):
        if size:
            i, j = divmod(pair, len(names))
            values, counts = np.unique(ordered_scores[start:start + size], return_counts=True)
            result[f"{names[i]}|{names[j]}"] = Counter(dict(zip(values.tolist(), counts.tolist())))
            start += size
    return result


def _flights(raw, delay):
    prefix = "nycflights13-0.0.3/nycflights13/data/"
    files = {}
    with tarfile.open(raw / "flights.tgz", "r|gz") as archive:
        for member in archive:
            if member.isfile() and member.name.startswith(prefix):
                files[member.name[len(prefix):]] = archive.extractfile(member).read()

    nulls = {"", "NA"}

    def dimension(name, key, value, transform=str):
        table = {}
        with io.TextIOWrapper(io.BytesIO(files[name + ".csv"]), encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                k = key(row)
                if k in table:
                    raise ValueError(f"Duplicate {name} key {k!r}")
                if any(part in nulls for part in (k if isinstance(k, tuple) else (k,))):
                    continue
                table[k] = None if row[value] in nulls else transform(row[value])
        return table

    airlines = dimension("airlines", itemgetter("carrier"), "name")
    airports = dimension("airports", itemgetter("faa"), "tzone")
    planes = dimension("planes", itemgetter("tailnum"), "seats",
                       lambda s: "S" if int(s) <= 100 else "L")
    weather = dimension("weather", itemgetter("origin", "time_hour"), "visib",
                        lambda v: "poor" if float(v) < 10 else "clear")

    result = defaultdict(Counter)
    with zipfile.ZipFile(io.BytesIO(files["flights.csv.zip"])) as z:
        with io.TextIOWrapper(z.open("flights.csv"), encoding="utf-8", newline="") as f:
            rows = csv.reader(f)
            header = next(rows)
            columns = ("carrier", "dest", "tailnum", "origin", "time_hour", delay)
            select = itemgetter(*(header.index(col) for col in columns))
            for row in rows:
                carrier, dest, tail, origin, hour, score = select(row)
                if score in nulls:
                    continue
                parts = (airlines.get(carrier), airports.get(dest),
                         planes.get(tail), weather.get((origin, hour)))
                if None not in parts:
                    result["|".join(parts)][int(score)] += 1
    return dict(result)
