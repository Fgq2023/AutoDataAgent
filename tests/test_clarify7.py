"""Mechanics only, not additional benchmark turns."""
from dataclasses import replace

import pytest

from research.clarify7_policy import Output,compare,project

def sample():
    return Output(("orders-v1",),{"population":"eligible","weights":"equal"},[["x",1]],{"leader":"x"})

def check(a,b):
    return compare(a,b,admissible=True,can_show_both=True)

def test_disclosure_does_not_claim_universal_resolution():
    a=sample()
    z=check(a,replace(a,choices=dict(a.choices,population="pool")))
    assert z["status"]=="compared" and not z["delivery_changed"]
    assert z["policies"]["ask_on_disagreement"] and z["policies"]["allow_conditionals"]=="disclose"

def test_number_change_does_not_force_decision_change():
    a=sample()
    z=check(a,replace(a,choices=dict(a.choices,population="pool"),delivery=[["x",2]]))
    assert z["delivery_changed"] and not z["any_decision_changed"]
    assert z["policies"]["allow_conditionals"]=="report_both"

def test_no_business_endpoint():
    a=replace(sample(),decisions={})
    z=check(a,replace(a,choices=dict(a.choices,population="pool"),delivery=[["x",2]]))
    assert z["any_decision_changed"] is None and z["delivery_changed"]

def test_full_difference_and_costless_parallel_alternative():
    a=sample()
    b=replace(a,choices=dict(a.choices,population="pool"),delivery=[["y",2]],decisions={"leader":"y"})
    z=check(a,b)
    assert z["any_decision_changed"] and z["policies"]["ask_on_answer_change"]
    assert compare(a,b,admissible=True,can_show_both=False)["policies"]["allow_conditionals"]=="ask"
    assert compare(a,b,admissible=False,can_show_both=False)["status"]=="unresolved"

@pytest.mark.parametrize("fields",[
    dict(ok=False),dict(versions=("v2",)),dict(decisions={}),dict(delivery=float("nan")),
    dict(choices={}),dict(choices=dict(population="pool",weights="different")),dict(decisions={"leader":"y"})])
def test_incomparable_is_not_stable(fields):
    a=sample()
    b=replace(a,choices=dict(a.choices,population="pool"))
    assert check(a,replace(b,**fields))["status"]=="unresolved"

def test_do_not_count_reordering_when_no_sort_asked():
    r=[["a","quality"],["b","reach"]]
    assert project("F06",r)==project("F06",r[::-1])
    assert project("F02",r)!=project("F02",r[::-1])

def test_separate_risk_and_identity():
    l=[["a",True,True,False]]
    r=l+[["b",True,True,False]]
    dl,el=project("F08",l)
    dr,er=project("F08",r)
    z=check(Output(("v",),{"eq":False},dl,el),Output(("v",),{"eq":True},dr,er))
    assert z["decision_changes"]["units"] and not z["decision_changes"]["any_crossing"]

def test_unknown_on_empty():
    with pytest.raises(ValueError):project("F07",[])

def test_guard_native_sql_and_changes(tmp_path):
    duckdb=pytest.importorskip("duckdb")
    pytest.importorskip("sqlglot")
    from research.clarify7_review import sql_for
    from research.scope6_live import query
    db=tmp_path/"a.db"
    duckdb.connect(str(db)).close()
    sql="select 1 > 1 as result"
    alt=sql_for(sql,{"edits":[[">",">="]]})
    assert not query(db,sql)[0].iloc[0,0] and query(db,alt)[0].iloc[0,0]
    with pytest.raises(ValueError):sql_for("select 1,1",{"edits":[["1","2"]]})
    with pytest.raises(ValueError):query(db,"select 1; select 2")
    with pytest.raises(Exception):query(db,"select * from read_csv('local-input.csv')")

def test_shapes_have_endpoint_handling():
    pytest.importorskip("duckdb")
    from research.clarify7_live import keys,columns,SHAPES
    assert len(set(keys()))==24 and set(keys())==set(SHAPES)
    for k in keys():
        row=[1]*len(columns(k))
        project(k,[row])

def test_c7_import_never_redirects_other_experiments():
    pytest.importorskip("duckdb")
    pytest.importorskip("sqlglot")
    from research import scope6_cache
    from research.clarify7_cache import bank
    assert bank is not scope6_cache
    assert scope6_cache.T.parent.name=="scope6"
    assert bank.T.parent.name=="clarify7"

def test_consistent_median_small_domains():
    from itertools import product
    from statistics import median
    from research.clarify7_bounds import certify
    for n in [3,4]:
        for bands in product(((0,0),(0,1),(0,2),(1,2),(2,2)),repeat=n):
            for base in (0,1,2):
                answer=certify({0:0,1:base},dict(enumerate(bands)))
                if answer:
                    for x in product(*(range(l,h+1) for l,h in bands)):
                        costs=[abs(x[0]-median(x)),base+abs(x[1]-median(x))]
                        w=answer["winner"]
                        assert costs[1-w]-costs[w]>=answer["margin"]>0

def test_uncertain_tie_or_unknown_finalists():
    from research.clarify7_bounds import certify,finalists
    assert certify({0:0,1:0},{0:(0,1),1:(0,1)}) is None
    assert not finalists([1],{0:(0,0),1:(0,1),2:(2,2)},1)
    assert finalists([1],{0:(0,0),1:(1,1),2:(2,2)},1)
    with pytest.raises(ValueError):certify({0:0,1:0},{0:(2,1),1:(1,1)})
