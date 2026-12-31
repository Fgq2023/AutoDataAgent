"""Small offline fixtures exercise both the independent grader and the native DAG."""
from pathlib import Path

import pytest

from research.negative_reviews import (
    ARMS, TOPICS, STAGES, Row, evaluate, execute, grade, read, write,
)


def stop(n,k,seen,yes):
    return yes>=k or yes+n-seen<k


def fixture():
    rows = [Row(0,"a",2,"text-1",False), Row(1,"a",4,"text-2",False),
            Row(2,"b",3,"text-3",None), Row(3,"b",3,"text-3",None)]
    values = {"text-1":False, "text-2":True, "text-3":None}
    return (rows,{q:q+"/v1" for q in TOPICS},{q:[0]*len(rows) for q in TOPICS},
            lambda key:values[key.input_version],{})


@pytest.mark.parametrize("arm",ARMS)
def test_full_framework_history_and_no_duplicate_charges(tmp_path,arm):
    reports,files,run = execute(fixture(),stop,arm,tmp_path/arm)
    assert (run/"trace.json").is_file()
    assert [reports[s]["new_calls"] for s in STAGES]==[5,5,5,0]
    view = {s:{(r["group"],r["topic"],r["k"]):r["decision"] for r in read(p)}
            for s,p in files.items()}
    for q in TOPICS:
        assert [view[s]["a",q,"1"] for s in STAGES]==["NO","NO","YES","NO"]
        assert [view[s]["b",q,"1"] for s in STAGES]==["NO","UNKNOWN","UNKNOWN","NO"]
        assert all(view[s][g,q,"5"]=="NO" for s in STAGES for g in ("a","b"))


def test_count_bound_prevents_any_probe():
    def forbidden(_):
        raise AssertionError("unnecessary read")
    rows,versions,ranks,_,_ = fixture()
    df, s = evaluate(rows,versions,ranks,forbidden,stop,"guard","all_reviews",{},None,(5,))
    assert s["new_calls"]==0 and len(df)==10 and (df.decision=="NO").all()


@pytest.mark.parametrize("mode",["false_boolean","unproven","missing","duplicate","wrong_scope"])
def test_external_grader_rejects_incomplete_proof(tmp_path,mode):
    expected = {("a","F06",1):(3,0,0,"NO","NO")}
    p = tmp_path/"out.csv"
    row = dict(group="a",topic="F06",k=1,prior="-",decision="NO",lower=0,upper=0,eligible=3)
    if mode=="false_boolean":
        row["decision"]="YES"
    elif mode=="unproven":
        row["upper"]=3
    elif mode=="wrong_scope":
        row["eligible"]=2
    write(p, [row,row] if mode=="duplicate" else [row])
    if mode=="missing":
        p.write_text(p.read_text().splitlines()[0]+"\n")
    with pytest.raises(ValueError):
        grade(p,expected,None)
