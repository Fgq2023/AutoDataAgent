"""Budget-free development microbenchmark. No labels, faults, scores or timings here.

Each strategy sees one read-only database, the visible plan's expressions, and
one request. Correct recomputation is supplied to every strategy. This measures
opportunity given a patch, never autonomous program repair.
"""
from collections import defaultdict
from dataclasses import dataclass
import json


@dataclass(frozen=True)
class Request:
    operation: str
    threshold: int = 0

    @property
    def columns(self):
        if self.operation in ("ratio", "rate_flag", "mean_flag", "pair"):
            return ("x", "y")
        return ("y",) if self.operation == "secondary" else ("x",)


def requests(fid):
    return {
        "D01": (Request("exact"), Request("total")),
        "D02": (Request("exact"), Request("region")),
        "D03": (Request("exact"), Request("positive")),
        "D04": (Request("exact"), Request("flag", 80)),
        "D05": (Request("secondary"), Request("pair")),
        "D06": (Request("rate_flag", 45), Request("rate_flag", 50)),
        "D07": (Request("ratio"), Request("rate_flag", 70)),
        "D08": (Request("month"), Request("peak")),
        "D09": (Request("exact"), Request("secondary")),
        "D10": (Request("total"), Request("top")),
        "D11": (Request("ratio"), Request("mean_flag", 750)),
        "D12": (Request("secondary"), Request("pair")),
    }[fid]


def render(req, rows):
    # All endpoints are encoded losslessly, including rational results.
    op, t = req.operation, req.threshold
    if not rows:
        raise ValueError("empty delivery")
    if op == "total":
        return sum(r[1] for r in rows)
    if op == "positive":
        return sum(r[1] > 0 for r in rows)
    if op in ("region", "month", "peak"):
        result = defaultdict(int)
        for g, x in rows:
            key = g.split("|")[0] if op == "region" else g[:7]
            if op == "peak":
                result[key] = max(result.get(key, x), x)
            else:
                result[key] += x
        return dict(result)
    if op == "top":
        # A membership decision, not a request for the revenues.
        ordered = sorted((x for _, x in rows), reverse=True)
        return sorted(g for g, x in rows if x >= ordered[min(2, len(rows)-1)])
    if op in ("exact", "secondary"):
        return dict(rows)
    if op == "flag":
        return {g: x >= t for g, x in rows}
    if op == "pair":
        return {g: [x, y] for g, x, y in rows}
    if any(y <= 0 for g, x, y in rows):
        raise ValueError("non-positive denominator")
    if op == "ratio":
        from fractions import Fraction
        return {g: str(Fraction(x, y)) for g, x, y in rows}
    if op in ("rate_flag", "mean_flag"):
        factor = 100 if op == "rate_flag" else 1
        return {g: x * factor >= t*y for g, x, y in rows}
    raise ValueError(op)


def run_action(action, db, expressions, request):
    """Include query selection, reads, reductions, fallback and serialization."""
    outer, inner = expressions  # visible first aggregation and final projection
    cols = request.columns
    sums = ",".join(f"SUM({c})" for c in cols)
    select = ",".join(cols)
    route = []
    def query(label, sql, args=()):
        route.append(label)
        return db.execute(sql, args).fetchall()

    def fetch(name):
        if name == "keep":
            return query(name, f"SELECT g,{select} FROM terminal")
        if name == "suffix":
            return query(name, f"SELECT g,{sums} FROM joined GROUP BY g")
        if name == "direct":
            # Strong baseline. Denormalized group key, requested columns only.
            return query(name, f"SELECT g,{sums} FROM facts GROUP BY g")
        if name == "local":
            return query(name, f"""SELECT d.g,{sums} FROM facts f JOIN cached_dim d
                                  USING(k) GROUP BY d.g""")
        if name == "full":
            return query(name, f"""WITH pre AS MATERIALIZED (
                  SELECT k,SUM(x) x,SUM(y) y FROM facts GROUP BY k),
                  j AS MATERIALIZED (SELECT k,g,x,y FROM pre JOIN dim USING(k))
                  SELECT g,{sums} FROM j GROUP BY g""")
        if name == "spot":
            group = query("first", "SELECT MIN(g) FROM terminal")[0][0]
            corrected = query("sample", f"SELECT {sums} FROM facts WHERE g=?", (group,))
            cached = query("cached", f"SELECT {select} FROM terminal WHERE g=?", (group,))
            return fetch("keep" if cached == corrected else "direct")
        if name in ("code", "distance"):
            # Code and column slice: compare the visible program to the supplied patch.
            if "x" not in cols or (outer, inner) == ("x", "x"):
                return fetch("keep")
            if name == "distance" and request.operation in ("rate_flag", "mean_flag", "flag"):
                candidate = fetch("keep")
                factor = 100 if request.operation == "rate_flag" else 1
                if all(abs(r[1]*factor/(r[2] if len(r) == 3 else 1)-request.threshold)
                       >= 0.1*request.threshold for r in candidate):
                    return candidate
            return fetch("suffix" if outer == "x" else "direct")
        raise ValueError(name)
    result = render(request, fetch(action))
    return json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(",", ":")), route
