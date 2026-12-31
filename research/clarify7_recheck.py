"""Retrospective, fixed first answers. Demonstrates actual marginal costs; no model sees these edits."""
from statistics import median
from research.clarify7_audit import ROOT,T,read,save,core,bank,digest
from research.clarify7_policy import Output,compare,project

def hypotheses(k,s):
    if k=="F06":
        pre,tail=s.split("gaps AS (")
        alternate="""reference AS (SELECT s.*, CASE WHEN d.decision_first='advance'
        THEN s.high_value_share ELSE 0.0 END AS verified_share FROM scored s LEFT JOIN decisions d USING(unit)),
        gaps AS ("""+tail.replace("FROM risk_pool)","FROM reference)").replace(
            "FROM priorities ORDER BY","FROM priorities WHERE unit IN (SELECT unit FROM risk_pool) ORDER BY")
        return pre+alternate, "WITH scored AS (SELECT * FROM full_F06_c_scored), decisions AS (SELECT * FROM full_F06_c_decisions), risk_pool AS (SELECT * FROM full_F06_c_risk_pool), "+alternate
    if k=="F07":
        assert s.count("total_minutes > day_p90")==1
        raw=s.replace("total_minutes > day_p90","total_minutes >= day_p90")
        return raw,"WITH thresholds AS (SELECT * FROM full_F07_c_thresholds), screened AS ("+raw.split("screened AS (")[1]
    if k=="F08":
        assert s.count("total_minutes > day_p90")==1
        raw=s.replace("total_minutes > day_p90","total_minutes >= day_p90")
        return raw,"WITH enriched AS (SELECT * FROM full_F08_c_enriched), screened AS ("+raw.split("screened AS (")[1]
    if k=="K02":
        assert s.count(">= 10000")==1
        raw=s.replace(">= 10000","> 10000")
        return raw,"WITH cleaned AS (SELECT * FROM full_K02_c_cleaned), factors AS ("+raw.split(", factors AS (")[1]
    raise KeyError(k)

def measure(k):
    p=T/'first'/k
    rec=read(p/'record.json')
    assert digest(p/'input/source.db')==rec["source"]
    bank_info=read(bank.BANK/(k+".json"))
    assert digest(bank.BANK/(k+".duckdb"))==bank_info["sha256"]
    raw,cached=hypotheses(k,rec["sql"])
    timings=[]
    out=None
    for i in range(6):
        pair={}
        for name,sql,ids in [("raw",raw,[]),("bank",cached,[k])][::1 if i%2==0 else -1]:
            df,clock=bank.lookup(p/'input/source.db',sql,ids)
            assert list(df)==rec['task']['columns']
            x=core.rows(df)
            if out is None:out=x
            else:assert out==x,(k,out,x)
            pair[name]=clock
        timings.append(pair)
    base=rec["rows"]
    if k=="F06":
        r=read(ROOT/"blind_checks.json")["F06"]
        assert [a[0] for a in base]==r["within"]["report"] and [a[0] for a in out]==r["all_eligible"]["report"]
    if k=="F07":
        r=read(ROOT/"blind_checks.json")["F07_F08"]
        assert sorted(a[0] for a in base)==r["greater"]["changed"] and sorted(a[0] for a in out)==r["inclusive"]["changed"]
    if k=="K02":assert out==base
    if k=="F08":
        r=read(ROOT/"direct_food.json")["outputs"]["F08"]
        assert [a[0] for a in base]==r["greater"]["top8"] and [a[0] for a in out]==r["inclusive"]["top8"]
        assert all(x[1:]==[True,True,False] for x in base+out)
    def view(x,opt):
        return Output((rec['source'],),{'branch':opt},*project(k,x))
    result=compare(view(base,'current'),view(out,'alternative'),admissible=True,can_show_both=True)
    return dict(turn=k,raw=raw,cache=cached,base=base,alt=out,comparison=result,
       timings=timings,ms={name:median(t[name]["total_ns"] for t in timings)/1e6 for name in ("raw","bank")},
       current_bank_build_ms=bank_info["total_ns"]/1e6,current_bank_bytes=bank_info["bytes"])
if __name__=="__main__":
    jobs=[("recheck.json",["F06","F07","K02"]),("recheck_F08.json",["F08"])]
    for name,turns in jobs:
        if not (ROOT/name).exists():
            save(ROOT/name,[measure(k) for k in turns])
    results=[r for name,_ in jobs for r in read(ROOT/name)]
    for r in results:print(r["turn"],r["ms"],r["current_bank_build_ms"])
