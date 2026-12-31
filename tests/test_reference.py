"""Small hand-computed examples for the independent raw-table reference."""

from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from research.reference import answers


def sample(**data):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "fixture.db"
        db = sqlite3.connect(path)
        try:
            for table, columns in {
                "calendar": "d,working,holiday,weekday,total",
                "bike": "d,hr,registered,casual,cnt",
                "sale": "line,invoice,sku,qty,d,pence,customer,country",
                "air": "station,d,hr,pm,temp",
            }.items():
                db.execute(f"CREATE TABLE {table} ({columns})")
                params = ",".join("?" for _ in columns.split(","))
                db.executemany(f"INSERT INTO {table} VALUES ({params})", data.get(table, ()))
            db.commit()
        finally:
            db.close()
        return answers(path)


class ReferenceTests(unittest.TestCase):
    def test_rides_cross_month_windows_and_internal_gaps(self):
        dec = "2011-12-31"
        jan = [f"2012-01-0{i}" for i in range(1, 7)]
        days = [(dec, 0, 0, 6, 48), (jan[0], 0, 0, 0, 72)]
        days += [(jan[i], 1, 0, i, n) for i, n in enumerate([4, 6, 0, 8, 16], 1)]
        bike = [(dec, h, 1, 1, 2) for h in range(24)]
        bike += [(jan[0], h, 1, 2, 3) for h in range(24)]
        for day, counts in zip(jan[1:], [{7: 2, 9: 2}, {8: 1, 9: 2, 10: 3}, {8: 0}, {10: 8}, {11: 16}]):
            bike.extend((day, h, n, 0, n) for h, n in counts.items())
        got = sample(calendar=days[::-1], bike=bike)
        self.assertEqual(got["N01"], {"2012-01": 0.375})
        self.assertEqual(got["N02"], {"2011-12": 0, "2012-01": 1})
        self.assertEqual(got["N03"], {"2011-12": 0, "2012-01": 0})
        self.assertEqual(got["N04"], {"2011-12": 0, "2012-01": 1})
        self.assertEqual(got["N06"], {"2012-01": 154})
        self.assertEqual(got["N07"], {"6": 0.5, "0": 1 / 3})
        self.assertEqual(got["N08"], {"2011-12": 0, "2012-01": 2})

    def test_sales_duplicate_lines_same_day_and_later_cancellations(self):
        d1, d2 = "2009-12-01", "2009-12-02"
        rows = [
            (1, "B", "x", 2, d1, 10, "alice", "GB"),
            (2, "B", "x", 2, d1, 10, "alice", "GB"),
            (3, "B", "x", 1, d1, 10, "alice", "GB"),
            (4, "A", "y", 1, d1, 1, "alice", "GB"),
            (5, "C1", "x", -1, d1, 10, "alice", "GB"),
            (6, "C2", "x", -1, d2, 10, "alice", "GB"),
            (7, "D", "y", 1, d1, 4, "bob", "GB"),
            (8, "E", "y", 1, d2, 6, "bob", "GB"),
            (9, "F", "x", 1, d2, 10, "eve", "GB"),
            (10, "C3", "x", -1, d2, 5, None, "FR"),
        ]
        got = sample(sale=rows[::-1])
        self.assertEqual(got["N09"], {"GB": 31})
        self.assertEqual(got["N10"], {d1: 1, d2: 0})
        self.assertEqual(got["N11"], {"GB": 1 / 3})
        self.assertEqual(got["N12"], {"GB": 4, "FR": -5})
        self.assertEqual(got["N13"], {d1: 50, d2: 6})
        self.assertEqual(got["N14"], {"GB": 51})
        self.assertEqual(got["N15"], {"GB": 1, "FR": 0})
        self.assertEqual(got["N16"], {d1: 30, d2: 0})

    def test_air_independent_means_and_cross_midnight_lag(self):
        a, b = "Aotizhongxin", "Changping"
        d1, d2 = "2014-01-31", "2014-02-01"
        # January has 18 observations each but only 12 pairs.
        air = [(a, d1, h, 800, 0) for h in range(6, 24)]
        air += [(b, d1, h, 900, 0) for h in range(17)] + [(b, d1, 23, 750, -1)]
        air += [(a, d2, h, 800, -1) for h in range(5)]
        air += [(b, d2, h, pm, -1) for h, pm in enumerate([750, 0, None, 500, 600])]
        got = sample(air=air)
        self.assertEqual(got["N17"], {})
        self.assertEqual(got["N18"], {"2014-01": 1, "2014-02": 0})
        self.assertEqual(got["N20"], {"2014-01": 1, "2014-02": 2})
        self.assertEqual(got["N21"], {a: 0, b: 0})
        self.assertEqual(got["N22"], {a: 4 / 16, b: 10 / 15})
        self.assertEqual(got["N23"], {"2014-02": 250})
        self.assertEqual(got["N24"], {"2014-01": 11 / 12, "2014-02": 0})
