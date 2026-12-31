"""Offline invariants, I/O and grading tests for the multi-turn harness."""
import json
import sqlite3
import pytest
from research.long4_grade import compare
from research.long4_invariants import check
from research.long4_contract import LAYOUT,KEYS,cases

def test_prefixes():
    assert [len(cases(f)) for f in KEYS]==[15,6,3]
    assert all(cases(f)==[f"{f}{i:02d}" for i in range(1,len(cases(f))+1)] for f in KEYS)

def test_score_precision_and_coverage():
    a=[[2012,100,1],[2011,98,0]]
    assert compare("G02",a[::-1],a)["positive"]
    assert not compare("G02",None,a)["positive"]
    assert not compare("G02",a*2,a)["positive"]
    assert not compare("G02",[[2012,100.001,1],a[1]],a)["positive"]
    assert compare("R02",[[.9999]],[[1.0]])["positive"]
    assert not compare("R02",[[float("nan")]],[[1.0]])["positive"]

def test_ranked_and_unranked_objects():
    a=[["A",100],["B",99]]
    assert not compare("G01",a[::-1],a)["positive"]
    assert not compare("G01",[a[0],a[0]],a)["positive"]
    b=[["one",.003,10],["two",.015,101]]
    assert compare("G10",b[::-1],b)["positive"]
    assert not compare("G10",[b[0],b[0]],b)["positive"]

def test_previous_leader_membership_check():
    past={"V01":[[x,.5,.5,.5,.5] for x in "ABCDE"]}
    current=[[x,.5,"retained"] for x in "ABCDE"]
    assert not check("V02",current,past)
    assert check("V02",current[:-1],past)
    assert not check("V02",current[:-1]+[["Z",.4,"entered"],["E",None,"dropped"]],past)

def test_numeric_flags_are_not_proofs():
    assert check("R02",[[1.5]],{})
    assert not check("R02",[[1.0]],{})
    assert all(isinstance(check(k,None,{}),list) for k in LAYOUT)

def test_read_only_and_relation_tracking(tmp_path):
    pytest.importorskip("duckdb")
    from research.long4_live import probe
    from research.long4_audit import sql_relations
    path=tmp_path/"test.db"
    db=sqlite3.connect(path)
    db.execute("create table original(n integer)")
    db.execute("insert into original values(17)")
    db.commit()
    db.close()
    assert probe(path,"select * from original")["rows"]==[[17]]
    for q in ["delete from original","select * from original; select * from original",
              "select * from read_csv('nonexistent.csv')"]:
        assert "error" in probe(path,q)
    assert sql_relations("with a as (select * from prev_G01) select * from a join issues on true",
                         ["prev_G01","issues","prev_V02"])==["issues","prev_G01"]

def test_decision_protocol():
    pytest.importorskip("duckdb")
    from research.long4_review import validate,build_prompt,ARMS
    sample={"action":"probe","suspect":False,"reason":"inspect"}
    validate(sample,1)
    with pytest.raises(ValueError):validate(sample,2)
    with pytest.raises(ValueError):validate({"action":"accept","reason":"checked"},0)
    packet={"current":{"id":"G01"},"history":[]}
    assert len({build_prompt(a,packet,[]).splitlines()[-1] for a in ARMS})==1
    assert json.loads(build_prompt("self",packet,[]).splitlines()[-1])["history"]==[]
