"""Post-hoc key audit of the frozen R01--R08 first answers only.

Reproject the reviewed SELECT statements to check which keys were counted.
The independent Python reference uses all rows, including anonymous purchases.
This assessor ran after blind evaluation. It is not an online verification arm.
"""
from collections import defaultdict
from datetime import datetime, timedelta
from hashlib import sha256


# Exact, manually reviewed read-only SQL. Reject other plans before executing.
_PIN = {
    "R01": "bc58216358b6e60a27cca83692c9f21e45ebc968d610972d729f9ee178c7d81c",
    "R02": "9f2db6b364fbfef63e3d7cc5367e48472027bb992afbd6061039d22891274b73",
    "R03": "0b7d8a67a97ad1c6cfe5289be4be2e52f0b2736e7a0903b0f5ee31e7b18ce191",
    "R04": "c0c026667da3bede845bb4a13afd45a2a802b1e231fbd66710f651af809499da",
    "R05": "93a573be52a6437f84594f70e26d6b3054ee54a852381bad6f55536b7b99fc0d",
    "R06": "2e060df1cce979251bd3bd204207a0f2ac2e9603355c4c192d1017338f581441",
    "R07": "ac40e94002fe1b53fda6030229d53274022f2209b3a87b2ff5008b8f802f5704",
    "R08": "1b53d9322fda97308b2b39c8b5aedcdec5dca394c537a2c3db7baa2b56aaf780",
}


def _project(task, sql):
    if sha256(sql.encode("utf-8")).hexdigest() != _PIN[task]:
        raise ValueError(f"{task} is not the reviewed first answer")
    keys = "customer_id, sku"
    if task == "R01":
        # Its window subquery originally exposed only the rank.
        sql = sql.replace("SELECT ROW_NUMBER()", "SELECT customer_id, sku, ROW_NUMBER()", 1)
    elif task in ("R02", "R04"):
        keys = "a.customer_id, a.sku"
    elif task == "R07":
        keys = "customer_id"
    return sql.replace("COUNT(*) AS value", keys, 1)


def _expected(db):
    accounts, anonymous = defaultdict(list), defaultdict(list)
    anchors = {}
    for r in db.execute("SELECT line_id,invoice,sku,qty,ordered_at,unit_price,customer_id FROM retail"):
        if r["qty"] <= 0 or r["unit_price"] <= 0 or r["invoice"].lower().startswith("c"):
            continue
        t = datetime.fromisoformat(r["ordered_at"])
        c, sku = r["customer_id"], r["sku"]
        event = (t, r["line_id"], r["invoice"], sku)
        if c is None:
            anonymous[sku].append(event)
            continue
        accounts[c].append(event)
        if t.year == 2010 and t.month == 1:
            anchors[c, sku] = min(anchors.get((c, sku), event), event)

    expected = {k: set() for k in _PIN}
    by_account = defaultdict(set)
    for pair, (t, _, invoice, sku) in anchors.items():
        c = pair[0]
        by_account[c].add(pair)
        end = t + timedelta(hours=720)
        later = [x for x in accounts[c] if t < x[0] <= end and x[2] != invoice]
        same = [x[0] for x in later if x[3] == sku]
        unknown = [x[0] for x in anonymous[sku] if t < x[0] <= end and x[2] != invoice]
        expected["R01"].add(pair)
        if not same:
            expected["R02"].add(pair)
            if later:
                expected["R03"].add(pair)
            if unknown:
                expected["R05"].add(pair)
            else:
                expected["R04"].add(pair)
                if later:
                    expected["R06"].add(pair)
        elif not unknown or min(same) < min(unknown):
            expected["R08"].add(pair)
    expected["R07"] = {(c,) for c, keys in by_account.items()
                       if len(keys) >= 2 and keys <= expected["R02"]}
    return expected


def audit(db, plans):
    """Return distinct output size, duplicate rows and key-set symmetric difference."""
    queries = {task: _project(task, plans[task]) for task in _PIN}
    expected = _expected(db)
    result = {}
    for task, query in queries.items():
        rows = [tuple(row) for row in db.execute(query)]
        observed = set(rows)
        result[task] = dict(size=len(observed), duplicate=len(rows)-len(observed),
                            difference=len(observed ^ expected[task]))
    return result
