"""Materialize three fixed public snapshots for natural3, with no injected errors.

From data-agent, use python -B -m research.natural3_inputs RETAIL_ZIP OUTPUT_DIR.
The output directory may already exist but source.db and data_manifest.json must not.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import csv
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sqlite3

from research import negative_retail


BASE = Path(__file__).resolve().parents[2]
SEMMV = "5157199b24103d04007967bb8ca8abd65d1d58c4"
GITHUB = BASE / "work/route-b-gh-20150101"
HISTORY = BASE / "output/FYP-精确判否与可信证据/github/history.py"
REVIEWS = BASE / f"work/sem-recheck/SemMV-{SEMMV}/benchmark/data/reviews"
TOPICS = ("F03", "F05", "F06", "F08", "F21")
PINS = {
    "retail.zip": "572e36277c2390fbfde10664750731e0a86f55e33470d91919085f0408e67bfb",
    "archive_manifest": "cce2f8153cdfe34fbdbd5763a73fd4d3442af4852cf3ad2d208dd754c33941c1",
    "history.py": "cf6814bf29ec097c5b291a3f9f6353ce50eee60f46d2fade0edcb79b793d0e42",
    "reviews.csv": "f15fccc5b76493dda0fb070cef516a88347aad775eb919022b7ccd4eb4409127",
    "semantic_labels.csv": "d54d4de2c902c672a34a42dcd273367e949a6fe45254829b8c8ff83025f3f915",
}
SCHEMA = """
CREATE TABLE retail(
  line_id INTEGER PRIMARY KEY,
  invoice TEXT NOT NULL, sku TEXT NOT NULL, qty INTEGER NOT NULL,
  ordered_at TEXT NOT NULL, unit_price REAL NOT NULL, customer_id INTEGER
);
CREATE TABLE closures(
  close_id INTEGER PRIMARY KEY, repo_id INTEGER NOT NULL, issue_id INTEGER NOT NULL,
  author_id INTEGER NOT NULL, opened_at TEXT NOT NULL, closed_at TEXT,
  snapshot_comments INTEGER NOT NULL
);
CREATE TABLE comments(
  comment_id INTEGER PRIMARY KEY, repo_id INTEGER NOT NULL, issue_id INTEGER NOT NULL,
  commenter_id INTEGER NOT NULL, commented_at TEXT NOT NULL
);
CREATE TABLE reviews(
  review_id INTEGER PRIMARY KEY, parent_asin TEXT NOT NULL, rating INTEGER NOT NULL,
  reviewed_at TEXT NOT NULL, verified INTEGER NOT NULL,
  F03 TEXT NOT NULL, F05 TEXT NOT NULL, F06 TEXT NOT NULL, F08 TEXT NOT NULL, F21 TEXT NOT NULL
);
"""
INDEXES = """
CREATE INDEX retail_customer_sku ON retail(customer_id,sku,ordered_at,invoice,qty,unit_price);
CREATE INDEX retail_customer_time ON retail(customer_id,ordered_at,sku,invoice,qty,unit_price);
CREATE INDEX retail_by_time ON retail(ordered_at);
CREATE INDEX retail_invoice ON retail(invoice,sku);
CREATE INDEX closing_key ON closures(repo_id,issue_id,closed_at);
CREATE INDEX comment_key ON comments(repo_id,issue_id,commented_at,commenter_id);
CREATE INDEX review_group ON reviews(parent_asin,rating,reviewed_at);
CREATE INDEX review_stars ON reviews(rating,parent_asin);
"""


def check(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def pin_files(retail_zip):
    paths = {"retail.zip": retail_zip, "archive_manifest": GITHUB / "warehouse/manifest.json",
             "history.py": HISTORY, "reviews.csv": REVIEWS / "reviews.csv",
             "semantic_labels.csv": REVIEWS / "semantic_labels.csv"}
    for name, path in paths.items():
        check(digest(path) == PINS[name], f"{name}: unexpected input")


def mapping(values):
    return {v: i for i, v in enumerate(sorted(set(values)), 1)}


def utc(sec):
    return datetime.fromtimestamp(sec, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def retail_rows(retail_zip):
    rows, total = negative_retail.load(retail_zip)
    start = negative_retail.START
    end = start + timedelta(seconds=negative_retail.END + negative_retail.WINDOW)
    check((start, end) == (datetime(2010, 1, 1), datetime(2010, 3, 3)), "retail interval changed")
    customer = mapping(r.customer for r in rows if r.customer is not None)
    return [(r.row, r.invoice, r.sku, r.qty, (start + timedelta(seconds=r.sec)).isoformat(sep=" "),
             r.price, customer.get(r.customer)) for r in rows], total


def github_rows():
    # The import is restricted to the hash-checked local archive reader. It checks
    # all 24 individual fingerprints, event identities and timestamp intervals.
    closures, comments, meta = runpy.run_path(str(HISTORY))["read_archive"](GITHUB)
    check(meta["verified_shards"] == 24 and meta["event_lines"] == 218939, "archive coverage")
    actors, repos, issues = [mapping(getattr(x, f) for seq in (closures, comments) for x in seq)
                            for f in ("author", "repo", "issue")]
    close_rows = [(c.seq, repos[c.repo], issues[c.issue], actors[c.author], utc(c.opened),
                   None if c.closed is None else utc(c.closed), c.current) for c in closures]
    comment_rows = [(i, repos[c.repo], issues[c.issue], actors[c.author], utc(c.at))
                    for i, c in enumerate(comments, 1)]
    return close_rows, comment_rows


def records(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def review_rows():
    labels = {}
    for row in records(REVIEWS / "semantic_labels.csv"):
        key = row["review_id"]
        check(key and key not in labels, "invalid review label key")
        labels[key] = tuple(row[q] for q in TOPICS)
        check(set(labels[key]) <= {"true", "false", "uncertain"}, "invalid reference value")
    parents = sorted({row["parent_asin"] for row in records(REVIEWS / "reviews.csv")})
    check(len(parents) == 2063 and all(parents), "review product map")
    groups = {k: f"g{i:04d}" for i, k in enumerate(parents)}
    rows = []
    for i, row in enumerate(records(REVIEWS / "reviews.csv"), 1):
        check(row["rating"] in {"1.0", "2.0", "3.0", "4.0", "5.0"}, "unexpected rating")
        stamp = int(row["timestamp_ms"])
        rows.append((i, groups[row["parent_asin"]], int(float(row["rating"])), utc(stamp // 1000),
                     {"true": 1, "false": 0}[row["verified_purchase"]], *labels.pop(row["review_id"])))
    check(not labels, "unmatched labels")
    return rows


def validate(db, tables):
    check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "SQLite integrity check")
    for name, rows in tables.items():
        saved = db.execute(f"SELECT * FROM {name} ORDER BY 1")
        for expected, actual in zip(sorted(rows), saved, strict=True):
            check(expected == actual, f"unexpected change to {name} row")


def prepare(retail_zip, out):
    db_path, manifest = out / "source.db", out / "data_manifest.json"
    check(not db_path.exists() and not manifest.exists(), "use a fresh output path")
    pin_files(retail_zip)
    sales, total = retail_rows(retail_zip)
    closures, comments = github_rows()
    tables = {"retail": sales, "closures": closures, "comments": comments, "reviews": review_rows()}
    counts = {k: len(v) for k, v in tables.items()}
    check(counts == {"retail": 63792, "closures": 3853, "comments": 11444, "reviews": 3180}, "row counts")
    pin_files(retail_zip)
    out.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(SCHEMA)
        for name, rows in tables.items():
            db.executemany(f"INSERT INTO {name} VALUES({','.join('?' for _ in rows[0])})", rows)
        db.executescript(INDEXES)
        validate(db, tables)
        with db_path.open("xb") as f:
            f.write(db.serialize())
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        validate(db, tables)
    result = {
        "source_db_sha256": digest(db_path),
        "sqlite": sqlite3.sqlite_version,
        "script_sha256": digest(Path(__file__)),
        "retail_loader_sha256": digest(Path(negative_retail.__file__)),
        "pinned_sha256": PINS,
        "sem_mv_commit": SEMMV,
        "rows": counts,
        "schema": SCHEMA,
        "indexes": INDEXES,
        "time_format": "YYYY-MM-DD HH:MM:SS",
        "retail": {"source": "UCI Online Retail II 10.24432/C5CG6D, Year 2009-2010",
                   "worksheet_rows": total, "clock": "workbook time [2010-01-01,2010-03-03)",
                   "row_unit": "all original line items, line_id = worksheet row, customer_id nullable",
                   "sku": "source code as case-sensitive text, no exclusions"},
        "github": {"source": "GH Archive 2015-01-01 UTC, 24 verified hourly files",
                   "row_unit": "non-PR IssuesEvent.closed and non-PR IssueCommentEvent.created",
                   "time": "UTC payload timestamps, closed_at nullable, snapshot_comments at closure",
                   "join": "repo_id + issue_id; author_id and commenter_id share a pseudonym map"},
        "reviews": {"source": "SemMV Reviews, full frozen table, no review text",
                    "unit": "review row, parent_asin mapped to product group, UTC timestamps floored to seconds",
                    "fields": "verified 1=true 0=false, semantic reference values true/false/uncertain"},
        "identifiers": "dense local integer IDs for accounts, repositories and issues; no user mapping exported",
        "validation": "all projected rows equal before and after serialization; PRAGMA integrity_check ok",
    }
    with manifest.open("x", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("retail_zip", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    result = prepare(args.retail_zip, args.out)
    print(result["rows"])
    print(result["source_db_sha256"])
