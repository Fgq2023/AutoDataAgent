"""Offline invariants for C5. No online actions. No injected benchmark faults."""
import json
import sqlite3
import pytest
from research.counter5_contract import ROOT,KEYS,columns,cases
from research.counter5_grade import compare,gold,AMBIGUOUS

def test_blind_shapes():
    for f in KEYS:
        assert cases(f)==[f"{f}{i:02}" for i in range(1,9)]
        for k in cases(f):
            assert len(set(columns(k)))==len(columns(k))>0

@pytest.mark.skipif(not (ROOT/"download/U/task.json").is_file(),reason="local LongDS data")
def test_reference_projection():
    refs=gold()
    assert set(refs)=={k for f in KEYS for k in cases(f)}
    for k,v in refs.items():
        assert all(len(x)==len(columns(k)) for x in v)
        score=compare(k,v,v)
        assert score["reference_match"] is True
        assert score["positive"] is (None if k in AMBIGUOUS else True)
        assert compare(k,None,v)["positive"] is None

def test_review_payload_equality():
    pytest.importorskip("duckdb")
    from research.counter5_review import make_prompt
    packet={"history":[],"first":{}}
    pool={"attempts":[{"submitted":[], "reason":"no available check"}]}
    def context(a):
        return json.loads(make_prompt(a,packet,pool,[]).splitlines()[-1])
    assert context("manager")==context("self")==context("evidence")
    assert "generated_audit" not in context("plain")
    assert context("manager")["generated_audit"][0]["scope"]=="no available check"

def test_evidence_three_outcomes_and_readonly(tmp_path):
    pytest.importorskip("duckdb")
    from research.counter5_review import execute
    db=tmp_path/"probe.db"
    con=sqlite3.connect(db)
    con.execute("CREATE TABLE candidate (id INTEGER)")
    con.close()
    assert execute(db,"SELECT * FROM candidate;")["rows"]==[]
    assert execute(db,"SELECT COUNT(*) AS n FROM candidate")["rows"]==[[0]]
    assert "error" in execute(db,"DROP TABLE candidate")
    assert "error" in execute(db,"SELECT * FROM read_csv_auto('not_available.csv')")
    assert execute(db,"SELECT COUNT(*) AS n FROM candidate")["rows"]==[[0]]

def test_stop_does_not_treat_errors_or_empty_as_witness():
    pytest.importorskip("duckdb")
    from research.counter5_audit import stop
    empty=dict(priority=[1],result=dict(rows=[]))
    hit=dict(priority=[0],result=dict(rows=[[0]]))
    fail=dict(priority=[1],result=dict(error="unavailable"))
    assert stop([[fail],[empty,hit]],False)==[fail,empty,hit]
    assert stop([[fail],[empty,hit]],True)==[fail,hit]
    assert stop([[empty,fail]],False)==[empty,fail]

def test_policy_accounting():
    pytest.importorskip("duckdb")
    from research.counter5_audit import aggregate
    row=dict(positive=True,reference_match=True,delivered=True,cost=dict(calls=3))
    r={"a":dict(first=row,self=row,pool=dict(trigger=False,cost=dict(calls=1)))}
    assert aggregate(r,"self",True)["cost"]["calls"]==1
    assert aggregate(r,"self",False)["cost"]["calls"]==4

@pytest.mark.skipif(not (ROOT/"sealed.json").exists(),reason="local sealed C5 run")
def test_sealed_trace_integrity():
    pytest.importorskip("duckdb")
    from research.counter5_audit import seal,read,D,keys
    from research.counter5_dispute import agree,DEST
    assert seal()>0
    for k in keys():
        pool=read(D/k/"pool.json")
        executed=[x for a in pool["attempts"] for x in a["submitted"] if "rows" in x["result"]]
        assert executed==pool["valid"]
        assert pool["trigger"]==any(len(x["result"]["rows"]) for x in executed)
        if (DEST/"queue2/done").exists():
            values=[read(ROOT/f/"first"/k/"record.json").get("rows") for f in ("trial","fresh")]
            assert (DEST/"review_inputs"/k).exists()==(not agree(*values))

@pytest.mark.skipif(not (ROOT/"sealed.json").exists(),reason="local sealed C5 run")
def test_saved_timestamp_normalization():
    pytest.importorskip("duckdb")
    from research.counter5_diagnostics import replay
    assert len(replay())==48
