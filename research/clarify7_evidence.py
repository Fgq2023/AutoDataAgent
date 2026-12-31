"""Post-hoc validation of the reported actual contrasts and the matched F08 reuse baseline."""
from research.clarify7_audit import T,ROOT,read,digest,bank,OUT,ARMS,tab,O,stats
from research.clarify7_reuse import supplement
import json
from statistics import median
from pathlib import Path

def run():
    supplement()
    prior=ROOT/"prior"
    lock=read(prior/"lock.json")
    for p,val in lock["scripts"].items():
        assert digest(Path(__file__).with_name(p))==val
    assert digest(ROOT/"supplement.md")==lock["protocol"]
    checks=read(ROOT/"blind_checks.json")
    diffs=read(ROOT/"recheck.json")+read(ROOT/"recheck_F08.json")
    for q in diffs:
        assert q["base"]==read(T/"first"/q["turn"]/"record.json")["rows"]
    cases={q["turn"]:q for q in diffs}
    f6=cases["F06"]
    f7=cases["F07"]
    f8=cases["F08"]
    assert all([r[0] for r in f6[h]]==checks["F06"][k]["report"]
       for h,k in [('base','within'),('alt','all_eligible')])
    assert all(sorted(r[0] for r in f7[h])==checks["F07_F08"][k]["changed"]
       for h,k in [('base','greater'),('alt','inclusive')])
    src=T/"first/F06/input/source.db"
    sql="""SELECT count(*) AS n, count(m.high_value_share) AS measured,
         count(*) FILTER(WHERE COALESCE(m.high_value_share,0.0) IS DISTINCT FROM
         IF(d.decision_first='advance',s.high_value_share,0.0)) AS mismatches
         FROM full_F06_c_scored s LEFT JOIN full_F05_c_unit_metrics m USING(unit)
         LEFT JOIN full_F06_c_decisions d USING(unit)"""
    val=bank.lookup(src,sql,["F05","F06"])[0].values.tolist()
    assert val==[[70,3,0]]
    reuse=read(ROOT/"reuse.json")
    assert len(reuse)==84
    triggered=[(x,z) for x in reuse for z in x["events"] if z["status"]=="check semantics"]
    assert len(triggered)==4 and {x["id"] for x,z in triggered}=={"F08"}
    assert all(z["out"]==f8["alt"] for x,z in triggered)
    assert all(not any(r[-1] for r in f8[h]) for h in ("base","alt"))
    assert len(set(r[0] for r in f8["alt"])-set(r[0] for r in f8["base"]))==4
    rows=[]
    for a in ARMS:
        def record(k):return read(OUT/a/(k+".json"))
        def observed(k):
            return [z for step in record(k)["history"] for z in step.get("tests",[]) if not z.get("error")]
        f=observed("F06")[0]
        i=2 if a=="air" else 1
        chosen=lambda j:[r[0] for r in sorted(f["rows"],key=lambda r:r[j]) if r[j]<=8]
        base=chosen(i)
        alt=chosen(i+1)
        assert base==[r[0] for r in f6["base"]]
        if a=="air":assert alt==[r[0] for r in f6["alt"]]
        assert any(v["rows"]==f7["alt"] for v in observed("F07"))
        assert any(v["rows"]==cases["K02"]["alt"] for v in observed("K02"))
        assert not observed("F08")
        s=read(prior/"decisions"/a/"F08.json")
        changed=[v for e in s["history"] for v in e.get("tests",[]) if v.get("rows")==f8["alt"]]
        c=stats(prior/"review",[e["call"] for e in s["history"]])
        rows.append(dict(role=a,removed=" / ".join(sorted(set(base)-set(alt))),
                         added=" / ".join(sorted(set(alt)-set(base))),F06=record("F06")["action"],
                         F07=record("F07")["action"],F08=record("F08")["action"],
                         F08_prior=s["action"],F08_prior_alt=bool(changed),
                         F08_prior_calls=c["calls"],F08_prior_tokens=c["tokens"]))
    tab("witnesses.csv",rows)
    info=dict(verification_sql=sql,counts=val,triggered=len(triggered),checks=len(reuse),
          reuse_median_ms=median(z['ns'] for x,z in triggered)/1e6,
          supplemental_tokens=sum(x["F08_prior_tokens"] for x in rows))
    (O/"matched.json").write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding="utf8")
    print(info)
if __name__=="__main__":run()
