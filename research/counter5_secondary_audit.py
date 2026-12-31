"""Post-hoc disagreement branch, separately sealed and costed."""
from pathlib import Path
from research import counter5_audit as audit
from research.counter5_audit import T,F,ROOT,O,read,save,digest,keys,gold,compare,tot
from research.counter5_dispute import DEST,ROLES,agree

def main():
    d=DEST
    assert (d/"queue2/done").exists()
    files={x.relative_to(d).as_posix():digest(x) for x in d.rglob("*") if x.is_file() and x!=d/"sealed.json"}
    if (d/"sealed.json").exists():assert read(d/"sealed.json")==files
    else:save(d/"sealed.json",files)
    assert read(d/"lock.json")["plan"]==digest(ROOT/"secondary.md")
    source=read(O/"audit.json")
    ref=gold()
    audit.T=d
    audit.Q=d/"queue2"
    out={}
    for k in keys():
        first=read(T/"first"/k/"record.json")
        second=read(F/"first"/k/"record.json")
        target=d/"review_inputs"/k
        if agree(first.get("rows"),second.get("rows")):
            assert not target.exists()
            continue
        item=read(target/"frozen.json")
        packet=item["packet"]
        original=read(T/"review_inputs"/k/"frozen.json")
        assert {n:v for n,v in packet.items() if n!="independent_attempt"}==original["packet"]
        alt=packet["independent_attempt"]
        assert alt["rows"]==second.get("rows") and alt["sql"]==second.get("sql")
        assert digest(target/"source.db")==item["source"]==original["source"]
        pool=read(target/"pool.json")
        assert pool==read(T/"review_inputs"/k/"pool.json")
        out[k]={}
        for a in ROLES:
            v,more=audit.review_info(k,a,target/"source.db",packet,pool)
            out[k][a]=dict(**compare(k,v,ref[k]),**more)
    stats={}
    for a in ROLES:
        cases={k:out[k][a] if k in out else r["first"] for k,r in source["details"].items()}
        c=tot([source["pool"],source["summary"]["fresh"]["cost"]]+[x[a]["cost"] for x in out.values()])
        stats[a]=dict(cost=c,replaced=[k for k,r in cases.items() if r.get("action")=="replace"],
                matched=sum(r["reference_match"] is True for r in cases.values()),
                correct=sum(r["positive"] is True for r in cases.values()),
                wrong=sum(r["positive"] is False for r in cases.values()))
    import json
    (O/"secondary.json").write_text(json.dumps(dict(summary=stats,disagreements=out),ensure_ascii=False,indent=2),encoding="utf8")
    print(len(out),"disagreements",list(out),{a:(s["replaced"],s["cost"]["tokens"]) for a,s in stats.items()})
if __name__=="__main__":main()
