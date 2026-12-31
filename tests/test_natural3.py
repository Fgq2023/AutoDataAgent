"""Protocol and transport tests. No model calls or alterations to pilot inputs."""
import json
import sqlite3
from types import SimpleNamespace
import pytest
from research import natural3_bridge as bridge
from research.natural3_audit import compare, usages
from research.natural3_live import tasks, scalar
from research.natural3_review import make_groups, parse, checks, execute

def test_same_denominators_and_cross_family_blind_batches():
    cases=tasks()
    batches=make_groups(cases)
    assert len(batches)==8 and len(cases)==24
    assert [k for group in batches for k in group]==list(cases)
    assert all([k[0] for k in group]==list("RGV") for group in batches)

def test_no_recovery_denominator():
    data={k:{"value":i} for i,k in enumerate(tasks())}
    result=compare(data,data,data)
    assert result["recovery_rate"] is None and result["correct"]==24
    assert result["wrong_to_right"]==0 and result["right_to_wrong"]==0
    lost=compare(data,data,{})
    assert lost["unanswered"]==lost["lost_correct"]==24 and lost["right_to_wrong"]==0

def test_scalar_contract(tmp_path):
    p=tmp_path/"answer.csv"
    p.write_bytes(b"\xef\xbb\xbfvalue\r\n123\n")
    assert scalar(p)==123
    for raw in ("value\n1.2","value\n2\n3","other\n3","value,x\n1,2"):
        p.write_text(raw)
        with pytest.raises(ValueError):scalar(p)

def test_structure_does_not_certify_semantics():
    assert not checks(dict(trace=[],value=1),1)["native"]
    assert not checks(dict(trace=[{"ok":True}],value=True),3)["integer"]
    assert not checks(dict(trace=[{"ok":True}],value=-1),3)["domain_bound"]

def test_review_permissions(tmp_path):
    path=tmp_path/"db"
    sqlite3.connect(path).close()
    assert execute(path,"SELECT 42 AS value",True)["rows"]==[(42,)]
    assert execute(path,"SELECT 0,1",False)["rows"]==[(0,1)]
    for sql in ("SELECT 1,2","SELECT 1.0 AS value","SELECT NULL AS value",
                "SELECT 1 AS value UNION ALL SELECT 2", "DELETE FROM example"):
        assert "error" in execute(path,sql,True)
    assert "error" in execute(path,"SELECT 'text'",False)

def test_review_bounds():
    row=dict(id="R01",suspect=False,action="probe",diagnosis="count",sql="SELECT count(*)")
    raw=json.dumps({"items":[row]})
    assert parse(raw,["R01"],False)["R01"]==row
    with pytest.raises(ValueError):parse(raw,["R01"],True)
    with pytest.raises(ValueError):parse(raw,["R01","G01"],False)
    with pytest.raises(ValueError):parse(json.dumps({"items":[row,row]}),["R01"],False)

@pytest.mark.parametrize("kind,allowed",[("error",True),("command_execution",False)])
def test_transport_separates_reconnect_from_tool(monkeypatch,tmp_path,kind,allowed):
    events=[{"type":"item.completed","item":{"type":kind,"message":"Reconnecting"}},
            {"type":"item.completed","item":{"type":"agent_message","text":"answer"}},
            {"type":"turn.completed","usage":{"input_tokens":30,"cached_input_tokens":20,"output_tokens":7}}]
    response=SimpleNamespace(stdout="\n".join(map(json.dumps,events)),stderr="",returncode=0)
    monkeypatch.setattr(bridge.shutil,"which",lambda exe:"codex")
    monkeypatch.setattr(bridge.subprocess,"run",lambda *a,**k:response)
    reply=bridge.exchange("diagnostic",tmp_path)
    assert bool(reply["answer"])==allowed and bool(reply["tools"])!=allowed
    path=tmp_path/"usage.json"
    path.write_text(json.dumps(reply))
    total=usages([path])
    assert total["uncached_input"]==10 and total["output_tokens"]==7
