"""Generate and verify a synthetic retail delivery star schema.

Run `python star_scale.py OUTPUT_DIR` with NumPy and DuckDB available. Each
prefix of part0.parquet ... part7.parquet contributes one million deliveries
per file. All times are signed minutes relative to a promised delivery time.
The sampling parameters model a possible workload and are not empirical data.

Keys start at one. Region/category/channel labels start at zero and are shuffled
across keys. An extra share of orders goes to the most active accounts, popular
products and busy stores. The CSV export includes fictitious contact details.
Only its first two columns are needed to reproduce the Parquet customer table.

gold(n_parts) independently evaluates the SQL generator's formulas in NumPy.
It reads no files and runs no SQL. Both paths share only the seed-controlled
input draws and dimension maps. The CLI checks each dimension and all joint
histograms for 1, 4 and 8 files before reporting success.
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from time import perf_counter

import duckdb
import numpy as np


SEED = 20261230
ROWS = 1_000_000
PARTS = 8
DIMS = (
    ("customers", "cid", "region", 500_000, (18, 15, 14, 14, 12, 10, 9, 8)),
    ("products", "pid", "category", 50_000, (20, 16, 14, 12, 12, 11, 8, 7)),
    ("stores", "sid", "channel", 10_000, (55, 30, 15)),
)


def _rng(stream: int) -> np.random.Generator:
    return np.random.Generator(np.random.PCG64([SEED, stream]))


def _maps() -> tuple[np.ndarray, ...]:
    maps = []
    for stream, (_, _, _, size, weights) in enumerate(DIMS):
        labels = np.repeat(np.arange(len(weights), dtype=np.int32),
                           np.array(weights) * (size // 100))
        _rng(stream).shuffle(labels)
        maps.append(labels)
    return tuple(maps)


def _draws(part: int) -> dict[str, np.ndarray]:
    """Sample independent inputs for a single file, in a fixed stream order."""
    rng = _rng(100 + part)

    def uniform(limit: int) -> np.ndarray:
        return rng.integers(0, limit, ROWS, dtype=np.int32)

    return {
        "c": uniform(500_000), "p": uniform(50_000), "s": uniform(10_000),
        "uc": uniform(100), "up": uniform(100), "us": uniform(100),
        "j1": uniform(23), "j2": uniform(23), "event": uniform(100),
        "tail": rng.exponential(32, ROWS).astype(np.int32),
    }


def gold(n_parts: int) -> dict[str, Counter[int]]:
    """Exact group -> {delay: frequency} for the first n_parts files."""
    if type(n_parts) is not int or not 1 <= n_parts <= PARTS:
        raise ValueError("n_parts must be an integer from 1 to 8")
    regions, categories, channels = _maps()
    counts = np.zeros(8 * 8 * 3 * 211, dtype=np.int64)
    for part in range(n_parts):
        x = _draws(part)
        # Zero-based offsets into the three dimension arrays.
        r = regions[np.where(x["uc"] < 18, x["c"] % 25_000, x["c"])]
        k = categories[np.where(x["up"] < 33, x["p"] % 2_500, x["p"])]
        h = channels[np.where(x["us"] < 12, x["s"] % 1_000, x["s"])]
        delay = x["j1"] - x["j2"] + 2
        delay += np.array([-6, -3, -1, 0, 1, 3, 5, 8], np.int32)[r]
        delay += np.array([-4, -2, -1, 0, 2, 3, 5, 7], np.int32)[k]
        delay += np.array([-3, 1, 8], np.int32)[h]
        delay += np.where(x["event"] < 7 + r + k + 2 * h, x["tail"], 0)
        delay[x["event"] >= 96] -= 8
        group = (r * 8 + k) * 3 + h
        bins = group * 211 + np.clip(delay, -30, 180) + 30
        counts += np.bincount(bins, minlength=counts.size)
        del x
    result = {}
    for (r, k, h), hist in zip(np.ndindex(8, 8, 3), counts.reshape(-1, 211)):
        result[f"{r}|{k}|{h}"] = Counter(
            {int(i) - 30: int(hist[i]) for i in np.flatnonzero(hist)}
        )
    return result


# A triangular jitter on top of group-specific shifts, with occasional early
# deliveries and a right tail whose frequency also depends on all dimensions.
FACT_SQL = """
    WITH orders AS (
        SELECT seq,
            1 + CASE WHEN uc < 18 THEN c % 25000 ELSE c END AS cid,
            1 + CASE WHEN up < 33 THEN p % 2500 ELSE p END AS pid,
            1 + CASE WHEN us < 12 THEN s % 1000 ELSE s END AS sid,
            j1, j2, event, tail
        FROM draws
    )
    SELECT cid, pid, sid, greatest(-30, least(180,
        2 + j1 - j2
        + [-6, -3, -1, 0, 1, 3, 5, 8][region+1]
        + [-4, -2, -1, 0, 2, 3, 5, 7][category+1]
        + [-3, 1, 8][channel+1]
        + CASE WHEN event >= 96 THEN -8
               WHEN event < 7 + region + category + 2*channel THEN tail
               ELSE 0 END
    ))::INTEGER AS delay
    FROM orders
    JOIN customers USING (cid)
    JOIN products USING (pid)
    JOIN stores USING (sid)
    ORDER BY seq
"""


CSV_SQL = """
    SELECT cid, region,
        given_name || '.' || surname || cid || '@example.org' AS email,
        (1 + (cid * 3299) % 9989) || ' ' || street || ' ' || suffix
            || ', Unit ' || (1 + (cid * 179) % 899) AS shipping_address
    FROM (
        SELECT cid, region,
            ['marin','dara','noel','kai','sasha','lia','alex','robin',
             'ken','mei','chris','june','jules','ren','jamie','ari'][1+cid%16] AS given_name,
            ['lin','liu','evans','davis','lee','ray','zhang','wong','lopez',
             'shah','chan','young','jones'][1+(cid//16)%13] AS surname,
            ['Willow','Harbour','Bay','Garden','Highland','Cedar','Elm',
             'Pine','Hill','Broad','Station'][1+(cid//23)%11] AS street,
            ['Road','Avenue','Lane','Street','Drive'][1+(cid//139)%5] AS suffix
        FROM customers
    ) ORDER BY cid
"""


def _write(db: duckdb.DuckDBPyConnection, out: Path) -> None:
    def copy(query: str, file: str, fmt: str = "FORMAT PARQUET, COMPRESSION ZSTD"):
        db.execute(f"COPY ({query}) TO ? ({fmt})", [str(out / file)]).fetchall()

    for (name, key, label, size, _), values in zip(DIMS, _maps(), strict=True):
        db.register(name, {key: np.arange(1, size + 1, dtype=np.int32), label: values})
        copy(f"SELECT * FROM {name} ORDER BY {key}", f"{name}.parquet")
    copy(CSV_SQL, "customers.csv.gz", "FORMAT CSV, HEADER, COMPRESSION GZIP")
    for part in range(PARTS):
        db.register("draws", dict(seq=np.arange(ROWS, dtype=np.int32), **_draws(part)))
        copy(FACT_SQL, f"part{part}.parquet")
        db.unregister("draws")
    for name, *_ in DIMS:
        db.unregister(name)


def _verify(db: duckdb.DuckDBPyConnection, out: Path) -> None:
    for name, key, label, size, weights in DIMS:
        db.read_parquet(str(out / f"{name}.parquet")).create_view(name)
        actual = db.execute(f"""
            SELECT count(*), count(DISTINCT {key}), min({key}), max({key}),
                   count({label}), count(DISTINCT {label}), min({label}), max({label})
            FROM {name}
        """).fetchall()[0]
        if actual != (size, size, 1, size, size, len(weights), 0, len(weights) - 1):
            raise ValueError(f"{name} key or label error: {actual}")

    csv_file = out / "customers.csv.gz"
    diff = db.execute("""
        WITH customer_csv AS (
            SELECT cid, region FROM read_csv(?, header=true,
                columns={'cid':'INT','region':'INT','email':'VARCHAR','shipping_address':'VARCHAR'})
        )
        SELECT count(*) FROM (
            (SELECT * FROM customers EXCEPT ALL SELECT * FROM customer_csv)
            UNION ALL
            (SELECT * FROM customer_csv EXCEPT ALL SELECT * FROM customers)
        )
    """, [str(csv_file)]).fetchall()[0]
    if diff != (0,):
        raise ValueError(f"CSV vs Parquet customer discrepancy: {diff}")

    actual = {}
    for i in range(PARTS):
        file = str(out / f"part{i}.parquet")
        if db.execute("SELECT count(*) FROM read_parquet(?)", [file]).fetchall() != [(ROWS,)]:
            raise ValueError(f"Wrong physical row count in {file}")
        hist = db.execute("""
            SELECT region, category, channel, delay, count(*)
            FROM read_parquet(?)
            JOIN customers USING (cid)
            JOIN products USING (pid)
            JOIN stores USING (sid)
            GROUP BY ALL
        """, [file]).fetchall()
        if sum(row[-1] for row in hist) != ROWS:
            raise ValueError(f"Unmatched foreign keys in {file}")
        for r, k, h, delay, count in hist:
            if delay is None or not -30 <= delay <= 180:
                raise ValueError(f"Invalid delay in {file}: {delay}")
            actual.setdefault(f"{r}|{k}|{h}", Counter())[delay] += count
        n = i + 1
        if n in (1, 4, 8):
            start = perf_counter()
            if actual != gold(n):
                raise ValueError(f"Histogram mismatch for {n} parts")
            print(f"{n * ROWS:,} rows, {len(actual)} groups verified; "
                  f"gold {perf_counter() - start:.2f} s", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--check-only", action="store_true", help="verify existing files")
    args = parser.parse_args()
    out = args.output_dir.resolve()
    start = perf_counter()
    with duckdb.connect(config={"threads": 2, "memory_limit": "512MB"}) as db:
        if not args.check_only:
            out.mkdir(exist_ok=True, parents=True)
            _write(db, out)
            print(f"Generated in {perf_counter() - start:.2f} s", flush=True)
        _verify(db, out)
    size = sum(file.stat().st_size for file in out.iterdir() if file.is_file())
    print(f"{size:,} bytes in {out}, elapsed {perf_counter() - start:.2f} s")


if __name__ == "__main__":
    main()
