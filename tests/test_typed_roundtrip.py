"""Typed source and checkpoint round trips across the real built-ins."""
from contextlib import closing
from pathlib import Path

import pandas as pd
import pytest

from agent.core.context import profile_data_sources
from agent.core.types import Artifact, Step, TaskGraph
from agent.state.store import RunStore
from agent.tools.base import get_tool
from agent.tools.builtins._io import read_df, write_df_artifact
from agent.verification.schema import check_artifact
from tests.test_tools import ctx


def as_art(spec):
    return Artifact(spec.name, spec.name, spec.kind, spec.path, meta=spec.meta)


def test_padded_csv_ids_do_not_collapse(orchestrator, data_root):
    path = data_root / "codes.csv"
    path.write_text("customer_id,amount\n001,100\n001,-15\n1,70\n", encoding="utf-8")
    profile = next(p for p in profile_data_sources(data_root).profiles if p.name == "codes")
    assert profile.schema["columns"][0]["dtype"] in ("object", "string", "str")

    class Fixed:
        def plan(self, goal, context):
            return TaskGraph(goal, [
                Step("src", "src", "load_data", {"source": str(path), "name": "sales"},
                     output_name="sales"),
                Step("dim", "dim", "sql_query", {
                    "source": str(data_root / "orders.db"), "name": "keys",
                    "query": "SELECT '001' AS customer_id UNION ALL SELECT '1'"},
                     output_name="keys"),
                Step("join", "join", "join", {
                    "left": "sales", "right": "keys", "on": "customer_id", "how": "inner",
                    "require_left_match": True, "cardinality": "many_to_one", "name": "net"},
                     ["src", "dim"], ["schema"], "net"),
                Step("sum", "sum", "aggregate", {
                    "name": "totals", "input": "net", "group_by": "customer_id",
                    "value_columns": ["amount"]}, ["join"], ["schema", "semantic"], "totals"),
            ])

    orchestrator.planner = Fixed()
    r = orchestrator.run("Group signed amounts by literal customer_id")
    assert r.status == "finished", Path(r.trace_path).read_text(encoding="utf-8")
    with closing(RunStore(Path(r.run_dir) / "state.db")) as store:
        (totals,) = store.artifacts_named("totals")
        df = read_df(r.run_dir, totals)
    assert dict(zip(df.customer_id, df.amount)) == {"001": 85, "1": 70}


def test_explicit_csv_text_keys_join_and_na(ctx, tmp_path):
    path = tmp_path / "data.csv"
    path.write_text("code,label,value\n1,NA,12\n2,,\n", encoding="utf-8")
    load = get_tool("load_data")
    args = {"name": "left", "source": str(path), "text_columns": ["code"]}
    load.validate_args(args)
    left = as_art(load.run(args, ctx)[0])
    df = read_df(ctx.run_dir, left)
    assert df.label.iloc[0] == "NA"
    assert pd.isna(df.label.iloc[1]) and pd.isna(df.value.iloc[1])
    assert pd.api.types.is_numeric_dtype(df.value)
    right = as_art(write_df_artifact(ctx.run_dir, "right", pd.DataFrame(
        {"code": ["1", "2"], "region": ["A", "B"]})))
    result = get_tool("join").run({"left": left, "right": right, "on": "code",
        "name": "joined", "cardinality": "one_to_one", "how": "inner",
        "require_left_match": True}, ctx)[0]
    assert read_df(ctx.run_dir, as_art(result)).code.tolist() == ["1", "2"]
    with pytest.raises(ValueError, match="text_columns"):
        load.run({**args, "text_columns": ["missing"]}, ctx)


def test_sql_null_empty_and_literal_na_survive_python(ctx, data_root):
    sql = get_tool("sql_query")
    pair = {"source": str(data_root / "orders.db")}
    query = ("SELECT 1 AS k, NULL AS label UNION ALL SELECT 2, '' "
             "UNION ALL SELECT 3, 'NA' UNION ALL SELECT 4, '001'")
    data = as_art(sql.run(dict(pair, query=query, name="raw"), ctx)[0])
    output = get_tool("python_exec").run({
        "input": data, "code": "result = df.copy()", "name": "after"}, ctx)[0]
    for art in (data, as_art(output)):
        result = read_df(ctx.run_dir, art)
        assert pd.isna(result.label.iloc[0])
        assert result.label.iloc[1:].tolist() == ["", "NA", "001"]
        assert art.meta["null_cells"]["label"] == [0]
    for q, k, expected in [("SELECT '1' AS k", "text", "1"), ("SELECT 1 AS k", "numeric", 1)]:
        a = as_art(sql.run(dict(pair, query=q, name=k), ctx)[0])
        assert read_df(ctx.run_dir, a).k.iloc[0] == expected


def test_sql_null_does_not_round_large_integer(ctx, data_root):
    args = {"source": str(data_root / "orders.db"), "name": "large",
            "query": "SELECT NULL AS k UNION ALL SELECT 9007199254740993"}
    art = as_art(get_tool("sql_query").run(args, ctx)[0])
    key = read_df(ctx.run_dir, art).k
    assert pd.isna(key.iloc[0])
    assert int(key.iloc[1]) == 9007199254740993


def test_schema_rejects_invalid_null_bitmap(ctx):
    data = as_art(write_df_artifact(ctx.run_dir, "x", pd.DataFrame({"s": ["a", "b"]})))
    for mask in ([0], [99], [-1]):
        data.meta["null_cells"]["s"] = mask
        assert not check_artifact(data, ctx.run_dir, "dataframe").passed


def test_large_null_bitmap_does_not_overflow_subprocess_argv(ctx):
    frame = pd.DataFrame({"label": [None] * 8000 + ["", "NA"]})
    data = as_art(write_df_artifact(ctx.run_dir, "x", frame))
    result = get_tool("python_exec").run({
        "input": data, "code": "result = df.tail(3).copy()", "name": "out"}, ctx)[0]
    values = read_df(ctx.run_dir, as_art(result)).label
    assert pd.isna(values.iloc[0]) and values.iloc[1:].tolist() == ["", "NA"]
