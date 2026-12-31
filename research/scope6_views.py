"""Extract read-only DuckDB cache candidates. Never rewrite the submitting query.

limited refers to syntactic truncation upstream, not proof of domain completeness.
A pre-cut table is an alternate, not an instruction to widen the business population.
No inference about user intent, comparison with labels, or execution happens here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import sqlglot as sg
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

_HISTORY = re.compile(r"(?:prev_[a-z]+\d{2,}|full_[a-z]+\d{2,}_[a-z0-9_]+)$", re.I)
_RANK = (exp.RowNumber, exp.Rank, exp.DenseRank)
_CMP = (exp.LTE, exp.LT, exp.EQ, exp.GTE, exp.GT)
_CUT = {"limit", "offset", "fetch", "rank_filter", "sample", "distinct_on"}


def _parse(sql):
    trees = [t for t in sg.parse(sql, read="duckdb") if t and not isinstance(t, exp.Semicolon)]
    if len(trees) != 1 or not isinstance(trees[0], exp.Query):
        return None
    # Avoid emitting derived statements for non-read-only or compound input.
    if any(isinstance(t, (exp.DDL, exp.DML, exp.Command, exp.Into)) for t in trees[0].walk()):
        return None
    return trees[0]


def _tokens(sql):
    return sg.tokenize(sql, read="duckdb")


def _prefixes(sql):
    """Keep exact dialect syntax and aliases in complete named CTE snapshots."""
    tokens = _tokens(sql)
    if not tokens or tokens[0].text.lower() != "with":
        return []
    level, start, spans = 0, None, []
    for i, tok in enumerate(tokens):
        typ = tok.token_type.name
        if typ == "L_PAREN":
            if level == 0:
                start = tok.end + 1
            level += 1
        elif typ == "R_PAREN":
            level -= 1
            if level != 0 or start is None:
                continue
            # May be the column-name list or recursive USING KEY list.
            if i + 1 < len(tokens) and tokens[i + 1].text.lower() in ("as", "using"):
                continue
            spans.append((start, tok.start, tok.end + 1))
            if i + 1 == len(tokens) or tokens[i + 1].token_type.name != "COMMA":
                break
    return spans


def _unparen(x):
    return x.unnest() if x is not None else None


def _rank(x):
    x = _unparen(x)
    return isinstance(x, exp.Window) and isinstance(x.this, _RANK)


def _bound(x):
    x = _unparen(x)
    return isinstance(x, exp.Literal) and x.is_int


def _column_rank(x, sources, aliases):
    x = _unparen(x)
    if _rank(x):
        return True
    if not isinstance(x, exp.Column):
        return False
    key = x.name.lower()
    if x.table:
        return key in sources.get(x.table.lower(), set())
    if key in aliases:
        return True
    # Do not unbind an ambiguous unqualified name across joins.
    return len(sources) == 1 and key in next(iter(sources.values()))


def _condition(x, sources, aliases):
    x = _unparen(x)
    def ranked(y):
        return _column_rank(y, sources, aliases)
    if isinstance(x, _CMP):
        return ((ranked(x.this) and _bound(x.expression)) or
                (ranked(x.expression) and _bound(x.this)))
    if isinstance(x, exp.Between):
        return ranked(x.this) and _bound(x.args["low"]) and _bound(x.args["high"])
    if isinstance(x, exp.In):
        return ranked(x.this) and bool(x.expressions) and all(_bound(t) for t in x.expressions)
    return False


def _relax(x, sources, aliases):
    """Only drop standalone rank conjuncts. Preserve ordinary predicates and OR."""
    z = _unparen(x)
    if isinstance(z, exp.And):
        a = _relax(z.this, sources, aliases)
        b = _relax(z.expression, sources, aliases)
        if a is None or b is None:
            return b if a is None else a
        return exp.and_(a, b)
    if _condition(z, sources, aliases):
        return None
    return x.copy()


@dataclass
class _Info:
    ranks: set
    upstream: bool
    markers: set
    before: dict
    residual_rank: bool

    @property
    def limited(self):
        return self.upstream or bool(self.markers & _CUT)


def _sources(s):
    # sqlglot may resolve e.g. FROM t against a physical table when the CTE
    # is spelled T. DuckDB is case-insensitive even for quoted identifiers.
    ctes = {k.lower(): v for k, v in s.cte_sources.items()}
    for label, (_, source) in s.selected_sources.items():
        if isinstance(source, exp.Table) and not source.db and not source.catalog:
            source = ctes.get(source.name.lower(), source)
        yield label, source


def _describe(s, known):
    q = s.expression
    markers, ranks, before, sources = set(), set(), {}, {}
    parents = []
    for label, source in _sources(s):
        info = known.get(id(source))
        sources[label.lower()] = info.ranks if info else set()
        if info:
            parents.append(info)
    for child in s.union_scopes + s.subquery_scopes:
        if id(child) in known:
            parents.append(known[id(child)])
    upstream = any(x.limited for x in parents)
    if q.args.get("limit") is not None:
        markers.add("fetch" if isinstance(q.args["limit"], exp.Fetch) else "limit")
    if q.args.get("offset") is not None:
        markers.add("offset")
    distinct = q.args.get("distinct")
    if isinstance(distinct, exp.Distinct) and distinct.args.get("on"):
        markers.add("distinct_on")
    for node in s.walk():
        if _rank(node):
            markers.add("rank_window")
        if isinstance(node, exp.TableSample):
            markers.add("sample")
        if isinstance(node, exp.Join):
            markers.add("join")
            if node.args.get("kind") in ("ANTI", "SEMI"):
                markers.add(node.args["kind"].lower() + "_join")
        if isinstance(node, exp.Not) and isinstance(_unparen(node.this), (exp.In, exp.Exists)):
            markers.add("negative_membership")
    aliases = set()
    if isinstance(q, exp.Select):
        for i, col in enumerate(q.expressions):
            value = col.this if isinstance(col, exp.Alias) else col
            if _column_rank(value, sources, set()):
                name = col.alias_or_name
                if name:
                    aliases.add(name.lower())
                if i < len(s.outer_columns):
                    name = s.outer_columns[i]
                if name:
                    ranks.add(name.lower())
            elif col.is_star and len(sources) == 1 and not s.outer_columns:
                star = col.this if isinstance(col, exp.Column) else col
                inherited = next(iter(sources.values())).copy()
                for arg in ("except_", "replace", "rename"):
                    for omit in star.args.get(arg) or ():
                        inherited.discard(omit.alias_or_name.lower())
                ranks.update(inherited)
    elif s.union_scopes:
        # Only propagate an identical rank name across all arms.
        ranks = set.intersection(*(known[id(c)].ranks for c in s.union_scopes))
    residual_rank = False
    for key in ("where", "qualify", "having"):
        clause = q.args.get(key)
        if clause is None:
            continue
        markers.add(key)
        # A newly-created window alias is only visible to QUALIFY. In WHERE
        # a column of that name binds to the input, possibly a business field.
        visible = aliases if key == "qualify" else set()
        def uses_rank(expr):
            return any(_condition(x, sources, visible) for x in expr.walk(
                prune=lambda z: isinstance(z, exp.Query)))
        if uses_rank(clause.this):
            markers.add("rank_filter")
            revised = _relax(clause.this, sources, visible)
            if revised != clause.this:
                before[key] = revised
            residual_rank |= revised is not None and uses_rank(revised)
    return _Info(ranks, upstream, markers, before, residual_rank)


def _scan(tree):
    known = {}
    for s in traverse_scope(tree):
        info = _describe(s, known)
        known[id(s)] = info
        yield s, info


def signals(sql: str) -> dict:
    """Inspection hints, including upstream cuts. Never interpret missing hints as a proof."""
    markers, history = set(), set()
    try:
        tree = _parse(sql)
        if tree is None:
            raise ValueError("need one SELECT")
        for s, info in _scan(tree):
            markers.update(info.markers)
            for _, source in _sources(s):
                if isinstance(source, exp.Table) and _HISTORY.fullmatch(source.name):
                    history.add(source.name)
    except Exception:
        markers.add("unparsed")
        # Only conservative hints on an unsupported dialect. Ignore strings and comments.
        try:
            for tok in _tokens(sql):
                if tok.token_type.name in ("IDENTIFIER", "VAR"):
                    if _HISTORY.fullmatch(tok.text):
                        history.add(tok.text)
                elif tok.token_type.name not in ("STRING", "HEREDOC_STRING"):
                    if tok.text.lower() in _CUT | {"qualify", "where", "having"}:
                        markers.add(tok.text.lower())
        except Exception:
            pass
    return dict(truncated=bool(markers & _CUT), history=sorted(history), markers=sorted(markers))


def _before(q, info):
    revised = q.copy()
    kinds = []
    if info.markers & {"limit", "offset", "fetch"}:
        revised.set("limit", None)
        revised.set("offset", None)
        kinds.append("limit")
    if info.before:
        kinds.append("rank")
    for key, cond in info.before.items():
        previous = revised.args[key]
        if cond is None:
            revised.set(key, None)
        else:
            previous.set("this", cond)
    return revised, "before_" + "_".join(kinds)


def views(sql: str) -> list[dict]:
    """Yield named top-level CTEs and before-cut alternatives with their dependencies."""
    result, used = [], set()

    def emit(label, statement, kind, limited):
        base = re.sub("[^a-z0-9_]+", "_", label.lower())[:32]
        name = base
        i = 1
        while name in used:
            i += 1
            name = base[:31-len(str(i))] + "_" + str(i)
        used.add(name)
        result.append(dict(name=name, sql=statement, kind=kind, limited=bool(limited)))

    try:
        tree = _parse(sql)
        if tree is None:
            return []
        ctes = tree.ctes
        spans = _prefixes(sql) if ctes else []
        scopes = list(_scan(tree))
    except Exception:
        return []
    exact = len(spans) == len(ctes)
    at = {id(c.this): i for i, c in enumerate(ctes)}
    byid = {id(s.expression): info for s, info in scopes}

    def cte_query(i, alt=None):
        name = ctes[i].args["alias"].this.sql(dialect="duckdb")
        if exact:
            start, end, closing = spans[i]
            prefix = sql[:closing] if alt is None else sql[:start] + alt.sql(dialect="duckdb") + sql[end:closing]
        else:
            clause = tree.args["with_"].copy()
            clause.set("expressions", clause.expressions[:i+1])
            if alt is not None:
                clause.expressions[-1].set("this", alt)
            prefix = clause.sql(dialect="duckdb")
        return prefix + "\nSELECT * FROM " + name

    for i, cte in enumerate(ctes):
        info = byid.get(id(cte.this))
        emit("c_" + cte.alias_or_name, cte_query(i), "cte", info is None or info.limited)
    for j, (s, info) in enumerate(scopes):
        q = s.expression
        if not (info.before or info.markers & {"limit", "offset", "fetch"}):
            continue
        if not isinstance(q, exp.Query):
            continue
        revised, kind = _before(q, info)
        if id(q) in at:
            i = at[id(q)]
            label = ctes[i].alias_or_name
            statement = cte_query(i, revised)
        elif q is tree:
            label, statement = "answer", revised.sql(dialect="duckdb")
        else:
            # A derived relation or UNION arm can be materialized by itself.
            # Skip scalar, correlated and nested WITH scopes rather than changing binding.
            node, count, safe = s, len(ctes), True
            while node.expression is not tree:
                if id(node.expression) in at:
                    count = at[id(node.expression)]
                elif node.scope_type.name not in {"UNION", "DERIVED_TABLE"}:
                    safe = False
                    break
                if node.parent is None or (node.parent.expression is not tree and node.parent.expression.ctes):
                    safe = False
                    break
                node = node.parent
            if not safe:
                continue
            label = "branch_" + str(j+1)
            if count and revised.args.get("with_"):
                continue
            if count:
                clause = tree.args["with_"].copy()
                clause.set("expressions", clause.expressions[:count])
                revised.set("with_", clause)
            statement = revised.sql(dialect="duckdb")
        residual = info.upstream or info.residual_rank or bool(info.markers & {"sample", "distinct_on"})
        emit("all_" + label, statement, kind, residual)
    return result
