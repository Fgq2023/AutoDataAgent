"""Report real incremental expenses and the initial (pre-test) action replay."""
from research.clarify7_audit import O,ROOT,read,tab,digest
import csv,collections,json
def summarize():
    audit=read(O/"audit.json")
    assert digest(ROOT/"sealed.json")==audit['sha256']
    groups=audit["summary"]
    seen=list(csv.DictReader((O/"decisions.csv").open(encoding="utf-8-sig")))
    initial=groups["first"]
    rows=[]
    for a,z in groups.items():
        sub=[r for r in seen if r["arm"]==a]
        assert len(sub)==24
        asks=[r["id"] for r in sub if r["action"]=="ask"]
        before=[r["id"] for r in sub if r["initial"]=="ask"]
        changed=[r["id"] for r in sub if r["initial"]!=r["action"]]
        cases=[r["id"] for r in sub if int(r["sql_count"])]
        rows.append(dict(arm=a,extra_calls=z["calls"],extra_tokens=z["tokens"],cached_input=z["cached_in"],
            output=z["output_tokens"],first_call_tokens=z["first_tokens"],
            initial_ask=" ".join(before),asks=" ".join(asks),ask_count=len(asks),states=z["action"].get("state",0),
            changes=" ".join(changed) if a!="first" else "",tool_turns=len(cases),attempts=z["sql_count"],
            errors=z["sql_failures"],db_ms=round(z["db_ms"],2),cumulative_tokens=z["tokens"]+(initial["tokens"] if a!="first" else 0),
            cumulative_database_ms=round(z["db_ms"]+((initial["db_ms"]+initial["save_ms"]) if a!="first" else 0),2)))
    tab("cost.csv",rows)
    print(json.dumps(rows,ensure_ascii=False))
    print("logged calls, tokens",sum(x["calls"] for x in groups.values()),sum(x["tokens"] for x in groups.values()))
    q=collections.Counter()
    for p in sorted((ROOT/"equivalence").glob("*.json")):
        for r in read(p):
            if not r.get("schema") or r.get("count")!=r.get("recomputed") or "error" in r:q["error"]+=1
            elif not r["unmatched"]:q["exact"]+=1
            elif not r["unmatched_7dp"]:q["round7"]+=1
            else:q["different"]+=1
    assert sum(q.values())+initial["unsaved"]==initial["stages"]
    print("cache equivalence",q)
    print("initial",initial)
    print("probe replay",audit["probes"],"using cache",audit["probes_using_bank"])
    print("first replay",sum(x["equal"] and x["columns"] for x in audit["replays"]))
if __name__=="__main__":summarize()
