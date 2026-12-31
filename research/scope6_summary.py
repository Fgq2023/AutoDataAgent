"""Merge the sealed offline grading, physical cache, and scope results, preserving their denominators."""
import collections,json,csv
from research.scope6_audit import O,read,ROOT,keys,T,BANK,digest

def main():
    d=read(O/"audit.json")
    assert d["seal"]==digest(ROOT/"sealed.json")
    metrics=[]
    with (O/"stages.csv").open("w",encoding="utf-8-sig",newline="") as h:
        w=csv.writer(h)
        w.writerow(["turn","relation","kind","has_cut","stored_rows","replayed_rows","unmatched","unmatched_7dp",
                    "build_ms","reuse","errors"])
        for k in keys():
            rows=read(ROOT/"equivalence"/(k+".json"))
            ver={x["table"]:x for x in rows}
            for v in read(BANK/(k+".json"))["items"]:
                obs=ver.get(v["table"],{})
                metrics.append(obs)
                w.writerow([k,v["table"],v["kind"],v["limited"],v.get("rows"),obs.get("recomputed"),obs.get("unmatched"),
                    obs.get("unmatched_7dp",obs.get("unmatched")),round(v["build_ns"]/1e6,3),v["upstream_reuse"],v.get("error",obs.get("error"))])
    report=dict(exact=sum(x.get("schema") is True and x.get("count")==x.get("recomputed") and x.get("unmatched")==0 for x in metrics),
                 rounded=sum(x.get("schema") is True and x.get("count")==x.get("recomputed")
                         and x.get("unmatched_7dp",x.get("unmatched"))==0 for x in metrics))
    bounds=read(ROOT/"bounds.json")
    front=read(ROOT/"frontier.json")
    report["bounds"]={k:{z:v.get(z) for z in ("displayed","above_cut","status")} for k,v in bounds.items()}
    report["frontier"]={n:sum(x["median"][n] for x in front.values()) for n in ("total_ns","base_ns","read_ns","bytes","rows")}
    report["frontier"]["eligible"]=len(front)
    report["frontier"]["drift"]=[k for k,x in front.items() if not x["all_match"]]
    report["frozen_arms"]={}
    for a in ("first","manual","cache","self","manager","av"):
        z=report["frozen_arms"][a]={}
        for field in ("positive","reference_match"):
            z[field]={str(b):[k for k,r in d["details"].items() if r[a][field] is b] for b in (False,True,None)}
        z["probes"]=sum(r[a].get("probes",0) for r in d["details"].values())
        z["changes"]=[k for k,r in d["details"].items() if r[a].get("action")=="replace"]
    report["costs"]=dict(d["summary"])
    report["triggers"]={g:[k for k,r in d["details"].items() if r["rules"][g]] for g in ("targeted","conservative","rescanned")}
    report["prior_reads"]={k:r["rules"]["observed_read"] for k,r in d["details"].items() if r["rules"]["observed_read"]}
    report["independent_checks"]={k:r["rules"]["duckdb"] for k,r in d["details"].items() if r["rules"]["duckdb"]!=["prev_"+j for j in r["rules"]["observed_read"]]}
    report["calls"]=len(list(T.rglob("*.reply")))
    report["actual_tokens"]=sum(read(p)["usage"]["input_tokens"]+read(p)["usage"]["output_tokens"] for p in T.rglob("*.reply"))
    report["base_bytes"]=sum(p.stat().st_size for p in (ROOT/"input").glob("*.db"))
    report["banks"]=d["banks"]
    report["prior_only_storage"]={n:sum(r["bank"][n] for k,r in d["details"].items() if k[1:]!="08") for n in ("build_ns","bytes")}
    report["replay"]=dict(collections.Counter(x for r in d["details"].values() for v in r.values() for x in v.get("replay",[])))
    (O/"summary.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf8")
    print(report["exact"],report["rounded"],report["calls"],report["replay"],report["triggers"])
if __name__=="__main__":main()
