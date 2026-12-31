"""Summarize locked per-deployment costs; no model or SQL requests."""
import csv,json,collections,re
from research.counter5_audit import O,ROOT,D,read,digest,tot

def format_cost(c):
    return [c.get(x,0) for x in ("calls","input_tokens","cached_input_tokens","output_tokens","tokens",
                                "noncached_plus_out","sql_calls","sql_errors")]+[
                    round(c.get("sql_ns",0)/1e6,2),round(c.get("tool_ns",0)/1e6,2),round(c.get("cli_seconds",0),2)]

def main():
    result=read(O/"audit.json")
    assert result["hash"]==digest(ROOT/"sealed.json")
    detail=result["details"]
    first=result["summary"]["first"]["cost"]
    pool=result["pool"]
    methods={"first":first,"checks_only":pool}
    for name,r in result["summary"].items():
        if name not in ("first","rules"):methods[name]=r["cost"]
    hits=[k for k,r in detail.items() if r["pool"]["trigger"]]
    methods["gate_fresh"]=tot([pool]+[detail[k]["fresh"]["cost"] for k in hits])
    with (O/"cost.csv").open("w",encoding="utf-8-sig",newline="") as file:
        w=csv.writer(file)
        w.writerow(["method","calls","input","cached","output","tokens","uncached_plus_output",
                    "sql_attempts","sql_errors","sql_ms_measured","tool_ms_measured","cli_seconds",
                    "total_tokens_including_first","total_calls_including_first"])
        for name,c in methods.items():
            total=c if name=="first" else tot([c,first])
            w.writerow([name,*format_cost(c),total["tokens"],total["calls"]])
    rows=[]
    for k,r in detail.items():
        packet=read(D/k/"frozen.json")["packet"]
        raw=next(iter(packet["tables"]))
        for a in read(D/k/"pool.json")["attempts"]:
            for idx,p in enumerate(a["submitted"],1):
                o=p["result"]
                words=re.findall(r"\b\w+\b",p["sql"].lower())
                rows.append([k,a["call"],idx,p["kind"],"error" if "error" in o else "hit" if o["rows"] else "empty",
                             len(o.get("rows",[])),raw in words,"candidate" in words,any(x.startswith("prev_") for x in words),
                             round(o["elapsed_ns"]/1e6,2),p["claim"],p["sql"],json.dumps({n:v for n,v in o.items()
                             if n in ("error","columns","rows")},ensure_ascii=False)])
    with (O/"checks.csv").open("w",encoding="utf-8-sig",newline="") as file:
        w=csv.writer(file)
        w.writerow(["turn","call","ordinal","model_kind","result","sample_size","mentions_raw","mentions_candidate",
                    "mentions_history","tool_ms","claim","sql","sample"])
        for row in rows:
            w.writerow([("'"+s if isinstance(s,str) and s.startswith(("=","+","-","@")) else s) for s in row])
    for name in ["first","checks_only","fresh","plain","self","manager","evidence","gate_self","gate_fresh"]:
        print(name,format_cost(methods[name]))
    print("hits",hits,"attempts",collections.Counter(r[4] for r in rows))
    print("pool cheaper than fresh",sum(r["pool"]["cost"]["tokens"]<r["fresh"]["cost"]["tokens"] for r in detail.values()))
    print("claim kind, raw, candidate, previous",collections.Counter(r[3] for r in rows),[sum(r[i] for r in rows) for i in [6,7,8]])
if __name__=="__main__":main()
