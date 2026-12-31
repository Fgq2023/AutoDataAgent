"""Build a frozen, indexed SQLite development image from the three UCI archives."""
import argparse
import csv
import hashlib
import io
import itertools
import json
import sqlite3
import zipfile
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from time import perf_counter_ns


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def records(archive, name):
    with archive.open(name) as binary:
        yield from csv.DictReader(io.TextIOWrapper(binary, encoding="utf-8-sig"))


def scaled(value, factor):
    if value in (None, "NA", ""):
        return None
    return int((Decimal(str(value))*factor).to_integral_value(rounding=ROUND_HALF_UP))


def prepare(bike, retail, air, dest):
    import openpyxl
    if dest.exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    begin = perf_counter_ns()
    archive_hashes = {name: sha(path) for name, path in
                      [("bike", bike), ("air", air), ("retail", retail)]}
    with closing(sqlite3.connect(dest)) as db, db:
        db.executescript("""
        CREATE TABLE bike(d TEXT,hr INTEGER,registered INTEGER,casual INTEGER,cnt INTEGER,PRIMARY KEY(d,hr));
        CREATE TABLE calendar(d TEXT PRIMARY KEY,working INTEGER,holiday INTEGER,weekday INTEGER,total INTEGER);
        CREATE TABLE sale(line INTEGER PRIMARY KEY,invoice TEXT,sku TEXT,qty INTEGER,d TEXT,pence INTEGER,customer TEXT,country TEXT);
        CREATE TABLE air(station TEXT,d TEXT,hr INTEGER,pm INTEGER,temp INTEGER,PRIMARY KEY(station,d,hr));
        """)
        with zipfile.ZipFile(bike) as z:
            db.executemany("INSERT INTO bike VALUES (?,?,?,?,?)",
                ((r["dteday"], r["hr"], r["registered"], r["casual"], r["cnt"])
                 for r in records(z, "hour.csv")))
            db.executemany("INSERT INTO calendar VALUES (?,?,?,?,?)",
                ((r["dteday"], r["workingday"], r["holiday"], r["weekday"], r["cnt"])
                 for r in records(z, "day.csv")))
        with zipfile.ZipFile(air) as wrapper, zipfile.ZipFile(
                io.BytesIO(wrapper.read(wrapper.namelist()[0]))) as z:
            for station in ("Aotizhongxin", "Changping"):
                name, = [n for n in z.namelist() if f"_{station}_" in n and n.endswith(".csv")]
                db.executemany("INSERT INTO air VALUES (?,?,?,?,?)",
                    ((station, f"2014-{int(r['month']):02}-{int(r['day']):02}", r["hour"],
                      scaled(r["PM2.5"], 10), scaled(r["TEMP"], 10))
                     for r in records(z, name) if r["year"] == "2014"))
        with zipfile.ZipFile(retail) as z, closing(openpyxl.load_workbook(
                io.BytesIO(z.read("online_retail_II.xlsx")), read_only=True, data_only=True)) as book:
            rows = book.worksheets[0].values
            if list(next(rows))[:8] != ["Invoice", "StockCode", "Description", "Quantity",
                                        "InvoiceDate", "Price", "Customer ID", "Country"]:
                raise ValueError("unexpected retail header")
            for line, row in enumerate(itertools.islice(rows, 20000), 1):
                inv, sku, _, qty, date, price, cust, country = row[:8]
                if None in (inv, sku, qty, date, price, country):
                    raise ValueError(f"missing required field on line {line}")
                db.execute("INSERT INTO sale VALUES (?,?,?,?,?,?,?,?)", (
                    line, str(inv), str(sku), int(qty), date.date().isoformat(),
                    scaled(price, 100), None if cust is None else str(int(cust)), country))
        db.execute("CREATE INDEX purchases ON sale(customer,sku,country,d)")
        db.execute("CREATE INDEX invoice_lines ON sale(invoice,sku)")
        sizes = {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                 for table in ("bike", "calendar", "sale", "air")}
        if list(sizes.values()) != [17379, 731, 20000, 17520]:
            raise ValueError(sizes)
    manifest = dict(archives=archive_hashes, db_sha256=sha(dest), counts=sizes,
                    elapsed_ns=perf_counter_ns()-begin, bytes_written=dest.stat().st_size)
    dest.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(manifest)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("bike", "retail", "air", "dest"):
        p.add_argument("--"+arg, required=True, type=Path)
    prepare(**vars(p.parse_args()))
