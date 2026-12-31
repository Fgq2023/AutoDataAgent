"""Structural and offline replay checks only; never invoke the model."""
import json
import pytest
from research.scope6_contract import ROOT,columns,cases,KEYS

def test_shapes():
    assert list(KEYS)==["B","R","W"]
    for f in KEYS:
        assert cases(f)==[f"{f}{i:02}" for i in range(1,9)]
        for k in cases(f):assert len(columns(k))==len(set(columns(k)))>0

def components():
    pytest.importorskip("sqlglot")
    pytest.importorskip("duckdb")
    from research import scope6_views as v
    return v

def test_limits_and_preserving_filters():
    v=components()
    sql="WITH t AS (SELECT x FROM data WHERE active=1) SELECT x FROM t ORDER BY x DESC LIMIT 5"
    x=v.views(sql)
    assert len(x)==2 and x[0]["kind"]=="cte"
    assert x[1]["kind"]=="before_limit" and "LIMIT" not in x[1]["sql"].upper()
    assert "ACTIVE" in x[1]["sql"].upper()
    assert v.signals(sql)["truncated"]
    assert not v.signals("SELECT * FROM data WHERE active=1")["truncated"]
    assert v.views("SELECT 1; DROP TABLE data")==[]

def test_rank_filter_and_business_predicate():
    v=components()
    sql="SELECT x FROM data WHERE x>1 QUALIFY row_number() OVER(ORDER BY x) <= 5"
    out=v.views(sql)
    assert len(out)==1 and out[0]["kind"]=="before_rank"
    assert "WHERE" in out[0]["sql"].upper()
    assert not v.views("SELECT * FROM data WHERE ranking<=5")

def test_reference_audit_includes_semi_anti_right():
    components()
    from research.scope6_audit import references
    for kind in ("SEMI","ANTI","LEFT"):
        assert set(references(f"SELECT x FROM raw {kind} JOIN prev_B01 USING(x)"))=={"raw","prev_b01"}
    assert references("WITH prev_B01 AS (SELECT * FROM raw) SELECT * FROM prev_B01")==["raw"]

def test_no_widening_if_offset_or_questionable_prefix():
    components()
    from research.scope6_frontier import split
    assert split("select * from items limit 2") is None
    assert split("select * from items order by key offset 2 limit 3") is None
    assert split("select * from items order by key limit 3")[1]==3

def test_targeting_only_uses_visible_previous_ids():
    components()
    from research.scope6_cache import route
    a={"W01":{"truncated":True},"W02":{"truncated":True,"history":[]}}
    assert route("W02",a)["conservative"] and not route("W02",a)["targeted"]
    a["W02"]["history"]=["prev_W01"]
    assert route("W02",a)["targeted"]

def test_boundary_inclusive_requires_strict_separation():
    components()
    from research.scope6_bounds import covers_threshold
    params=dict(same_order=True,uncut_beyond_display=False,exact=True)
    assert covers_threshold(4,4,False,**params)
    assert covers_threshold(4,4,True,**params) is None
    assert covers_threshold(3,4,True,**params)
    assert covers_threshold(3,4,True,**dict(params,same_order=False)) is None
    assert covers_threshold(3,4,True,**dict(params,exact=False)) is None
    assert covers_threshold(None,4,True,**dict(params,uncut_beyond_display=True))

@pytest.mark.skipif(not (ROOT/"sealed.json").exists(),reason="sealed local run only")
def test_local_grading_and_locks():
    components()
    from research.scope6_audit import seal
    from research.scope6_grade import gold,compare,AMBIGUOUS
    assert seal()>0
    refs=gold()
    assert len(refs)==24
    for k,v in refs.items():
        result=compare(k,v,v)
        assert result["reference_match"] is True
        assert result["positive"] is (None if k in AMBIGUOUS else True)
        assert compare(k,None,v)["positive"] is None

@pytest.mark.skipif(not (ROOT/"trial/banks/B01.json").exists(),reason="local C6 snapshot")
def test_cte_read_only():
    components()
    from research.scope6_cache import lookup,T
    p=T/"first/B01/input/source.db"
    info=json.loads((T/"banks/B01.json").read_bytes())
    x=next(x for x in info["items"] if x["kind"]=="cte" and "rows" in x)
    df,clock=lookup(p,"SELECT COUNT(*) FROM "+x["table"],["B01"])
    assert df.iat[0,0]==x["rows"]
    assert clock["attach_ns"]>0
    with pytest.raises(Exception):lookup(p,"SELECT * FROM read_csv('cannot_read.csv')",["B01"])
    with pytest.raises(ValueError):lookup(p,"SELECT 1; SELECT 2",[])
