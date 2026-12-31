"""Offline replenishment rule replay on UCI Online Retail II, fixed first sheet.

Run python -B -m research.negative_retail RETAIL_ZIP OUTPUT_DIR.
Neither an invoice event nor absence in this file establishes real-world need.
No messages are sent. Witness line numbers and identity keys stay in memory.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from contextlib import closing
import csv
from datetime import datetime, timedelta
import hashlib
import io
import json
from pathlib import Path
import sqlite3
from typing import NamedTuple
import zipfile


PIN = "572e36277c2390fbfde10664750731e0a86f55e33470d91919085f0408e67bfb"
START = datetime(2010, 1, 1)
DAY = 86400
END = 31 * DAY
WINDOW = 30 * DAY
HEADER = ("Invoice", "StockCode", "Description", "Quantity",
          "InvoiceDate", "Price", "Customer ID", "Country")


class Line(NamedTuple):
    row: int
    invoice: str
    sku: str
    qty: int
    sec: int
    price: float
    customer: int | None


class Witnesses(NamedTuple):
    any_item: int | None
    same_item: int | None
    unidentified_item: int | None

    @property
    def status(self):
        if self.same_item is not None:
            return "yes"
        return "unknown" if self.unidentified_item is not None else "no"


def load(path: Path):
    """Read the entire first sheet. Preserve per-row time, stock-code case and missing IDs."""
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("Different archive. Do not issue a negative for an unverified source.")
    import openpyxl
    rows = []
    with zipfile.ZipFile(io.BytesIO(raw)) as z, closing(openpyxl.load_workbook(
            io.BytesIO(z.read("online_retail_II.xlsx")), read_only=True, data_only=True)) as book:
        sheet = book.worksheets[0]
        src = sheet.values
        if tuple(next(src)) != HEADER or sheet.title != "Year 2009-2010":
            raise ValueError("Unexpected source schema or sheet")
        n = 0
        for n, values in enumerate(src, 1):
            inv, sku, _, qty, stamp, price, customer, _ = values
            if (not isinstance(stamp, datetime) or stamp.microsecond or stamp.tzinfo
                    or not isinstance(inv, (str, int)) or not str(inv).strip()
                    or not isinstance(sku, (str, int)) or not str(sku).strip()
                    or type(qty) is not int or not isinstance(price, (float, int))
                    or (customer is not None and type(customer) is not int)):
                raise ValueError(f"Unexpected cell type on row {n+1}")
            sec = int((stamp - START).total_seconds())
            if 0 <= sec < END + WINDOW:
                rows.append(Line(n+1, str(inv), str(sku), qty, sec, price, customer))
        if n != 525461:
            raise ValueError("Unexpected sheet length")
    return rows, n


def purchase(r):
    return r.qty > 0 and r.price > 0 and not r.invoice.upper().startswith("C")


def reference(rows):
    """Independent per-customer enumeration. No binary search, SQL or early stop."""
    by_customer = defaultdict(list)
    unlinked = defaultdict(list)
    candidates = defaultdict(list)
    for r in rows:
        if r.invoice[:1] in ("C", "c") or r.qty <= 0 or r.price <= 0:
            continue
        if r.customer is None:
            unlinked[r.sku].append(r)
        else:
            by_customer[r.customer].append(r)
            if 0 <= r.sec < END:
                candidates[r.customer, r.sku].append(r)

    def earliest(items):
        first = min(items, key=lambda x: (x.sec, x.row), default=None)
        return first.row if first is not None else None

    answers = {}
    for key, options in candidates.items():
        a = min(options, key=lambda x: (x.sec, x.row))
        later = [r for r in by_customer[key[0]]
                 if 0 < r.sec - a.sec <= WINDOW and r.invoice != a.invoice]
        possible = [r for r in unlinked[key[1]]
                    if 0 < r.sec - a.sec <= WINDOW and r.invoice != a.invoice]
        answers[a.row] = Witnesses(earliest(later), earliest(r for r in later if r.sku == a.sku),
                                    earliest(possible))
    return answers


def sql_index(rows):
    """Indexed SQLite anti-existence logic with a witness for every positive."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("""CREATE TABLE raw(r INTEGER PRIMARY KEY, inv TEXT, sku TEXT,
                    qty INTEGER, t INTEGER, price REAL, c INTEGER)""")
        db.executemany("INSERT INTO raw VALUES (?,?,?,?,?,?,?)", rows)
        db.executescript("""
            CREATE TEMP TABLE buy AS SELECT r, inv, sku, t, c FROM raw
              WHERE qty>0 AND price>0 AND UPPER(SUBSTR(inv,1,1)) <> 'C';
            CREATE INDEX all_skus ON buy(c,t,r,inv);
            CREATE INDEX one_sku ON buy(c,sku,t,r,inv);
        """)
        def lookup(key):
            return f"""(SELECT b.r FROM buy b WHERE {key} AND b.t>a.t
                        AND b.t<=a.t+:window AND b.inv<>a.inv ORDER BY b.t,b.r LIMIT 1)"""
        query = f"""
            WITH anchors AS (
              SELECT *, ROW_NUMBER() OVER (PARTITION BY c,sku ORDER BY t,r) AS pos
              FROM buy WHERE c IS NOT NULL AND t>=0 AND t<:end
            )
            SELECT a.r, {lookup("b.c=a.c")}, {lookup("b.c=a.c AND b.sku=a.sku")},
                   {lookup("b.c IS NULL AND b.sku=a.sku")}
            FROM anchors a WHERE a.pos=1
        """
        plan = [r[3] for r in db.execute("EXPLAIN QUERY PLAN "+query, {"window": WINDOW, "end": END})]
        data = {r: Witnesses(y, s, u) for r, y, s, u in db.execute(query, {"window": WINDOW, "end": END})}
        return data, plan


def ordered_index(rows):
    """All variants may use exact key/time metadata and short-circuit on first witness."""
    global_idx = defaultdict(list)
    sku_idx = defaultdict(list)
    anchors = {}
    for r in sorted(filter(purchase, rows), key=lambda x: (x.sec, x.row)):
        key = r.customer, r.sku
        sku_idx[key].append(r)
        if r.customer is not None:
            global_idx[r.customer].append(r)
            if 0 <= r.sec < END:
                anchors.setdefault(key, r)
    counts = Counter()

    def find(items, a, kind):
        counts[kind+"_seeks"] += 1
        i = bisect_right(items, a.sec, key=lambda x: x.sec)
        while i < len(items) and items[i].sec <= a.sec + WINDOW:
            counts[kind+"_checked_in_window"] += 1
            if items[i].invoice != a.invoice:
                return items[i].row
            i += 1
        return None

    result = {}
    for key, a in anchors.items():
        any_id = find(global_idx[a.customer], a, "any")
        # No later purchase across the entire account implies no repeat of this SKU.
        same = find(sku_idx[key], a, "same") if any_id is not None else None
        unknown = find(sku_idx.get((None, a.sku), ()), a, "anonymous")
        result[a.row] = Witnesses(any_id, same, unknown)
    return result, dict(counts)


def summarize(rows, answers):
    index = {r.row: r for r in rows}
    data, examples = [], {}
    ties = defaultdict(set)
    for r in rows:
        if purchase(r) and 0 <= r.sec < END and r.customer is not None:
            ties[r.customer, r.sku, r.sec].add(r.invoice)
    for i, row in enumerate(sorted(answers, key=lambda j: (index[j].sec, j)), 1):
        a, w = index[row], answers[row]
        item = dict(anchor=f"A{i:05d}", anchor_day=(START+timedelta(seconds=a.sec)).date().isoformat(),
                    digit_prefix=int(a.sku[0].isdigit()),
                    tied_distinct_invoices=int(len(ties[a.customer, a.sku, a.sec]) > 1),
                    any_repeat=int(w.any_item is not None), sku_repeat=int(w.same_item is not None),
                    anonymous_sku_in_window=int(w.unidentified_item is not None),
                    identity_sensitive_repeat=w.status,
                    wrong_block=int(w.any_item is not None and w.same_item is None))
        data.append(item)
        if item["digit_prefix"] and item["wrong_block"]:
            # Deterministic first example per uncertainty class. Do not expose invoice / customer numbers.
            examples.setdefault(w.status, dict(item, anchor_sku=a.sku, next_sku=index[w.any_item].sku,
                next_after_seconds=index[w.any_item].sec-a.sec,
                anonymous_after_seconds=(index[w.unidentified_item].sec-a.sec
                                         if w.unidentified_item is not None else None)))
    return data, examples


def aggregate(data):
    counts = {key: sum(x[key] for x in data) for key in
              ("any_repeat", "sku_repeat", "anonymous_sku_in_window", "wrong_block", "tied_distinct_invoices")}
    counts.update(anchors=len(data), no_account_repeat=len(data)-counts["any_repeat"],
                  no_sku_repeat=len(data)-counts["sku_repeat"],
                  wrong_block_known_even_with_anonymous=sum(
                      x["wrong_block"] and x["identity_sensitive_repeat"] == "no" for x in data),
                  identity_sensitive=dict(Counter(x["identity_sensitive_repeat"] for x in data)))
    return counts


def run(path, out):
    rows, line_count = load(path)
    gold = reference(rows)
    queried, plan = sql_index(rows)
    searched, visits = ordered_index(rows)
    if not gold or gold != queried or gold != searched:
        raise RuntimeError("Anchor or earliest-witness mismatch")
    data, examples = summarize(rows, searched)
    jan = [r for r in rows if 0 <= r.sec < END]
    result = dict(
        doi="10.24432/C5CG6D", archive_sha256=PIN, sheet="Year 2009-2010", worksheet_lines=line_count,
        anchor_rule="First known ID + StockCode purchase in Jan 2010 by InvoiceDate and sheet row.",
        purchase_rule="Positive quantity, positive price, invoice not starting with C (case insensitive).",
        clock="Workbook time without timezone conversion. Different invoice, (t, t+30 days].",
        sku_rule="StockCode as text, exact case. Digit-prefix restriction is anchor-only sensitivity.",
        uncertainty="Missing-ID purchase of the same SKU in window can belong to the customer. "
                    "A confirmed repeat always wins. No source completeness claim beyond this file.",
        window_pool_rows=len(rows), january_rows=len(jan),
        january_known_purchase_lines=sum(purchase(r) and r.customer is not None for r in jan),
        january_unknown_purchase_lines=sum(purchase(r) and r.customer is None for r in jan),
        canceled_positive_in_pool=sum(r.qty > 0 and r.price > 0 and r.invoice.upper().startswith("C") for r in rows),
        all_anchors=aggregate(data),
        digit_prefix_only=aggregate([x for x in data if x["digit_prefix"]]),
        examples=examples, index_diagnostics=visits, sqlite_version=sqlite3.sqlite_version,
        sqlite_plan=plan, checks=dict(anchors_verified=len(gold), sql_mismatches=0, ordered_mismatches=0),
        limitations="Counts describe indexed lookups after ingestion. No wall-time, model cost or performance claim.")
    out.mkdir(exist_ok=True, parents=True)
    with (out/"anchors.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)
    (out/"summary.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.archive, args.out), indent=2))
