"""Post-lock replay. Never import this module in the generation or recovery process."""
import collections,csv,json,sqlite3,time,statistics
from contextlib import closing
from pathlib import Path
import pandas as pd
from research.counter5_live import ROOT,T,I,keys,core,cases,columns,read,save,digest,MODEL,GUIDE
from research.counter5_review import D,Q,ARMS,CHECK,make_prompt,execute,priority
from research.counter5_grade import compare,gold
from research.counter5_rules import solve
from research.long4_audit import same,require,sql_relations
from research.long4_live import rows,query,context,decode,dump,read_table

F=ROOT/"fresh"
O=ROOT.parents[1]/"output/FYP-可执行反例盲测"

def seal():
    files=[]
    for folder in (T/"queue1",F/"queue1",Q):
        require((folder/"done").exists(),"finish all predictions first")
        req=list(folder.glob("*.request"))
        rep=list(folder.glob("*.reply"))
        require({x.stem for x in req}=={x.stem for x in rep},folder.name)
        files+=req+rep
    for name,h in read(T/"blind_lock.json").items():
        require(digest(Path(__file__).with_name(name))==h,name+" changed")
    for dest in (T,F):
        lock=read(dest/"lock.json")
        for name,h in lock["scripts"].items():
            require(digest(Path(__file__).with_name(name))==h,name+" changed")
        require(lock["protocol"]==digest(ROOT/"protocol.md") and lock["selection"]==digest(ROOT/"selection.md"),"protocol")
        require(lock["inputs"]==digest(I/"manifest.json"),"manifest")
        for k in keys():
            files.extend([dest/"first"/k/name for name in ("packet.json","record.json")])
    for k in keys():
        files+=[D/k/"pool.json",D/k/"frozen.json"]+[T/"reviews"/a/(k+".json") for a in ARMS]
    manifest={p.relative_to(ROOT).as_posix():digest(p) for p in files}
    path=ROOT/"sealed.json"
    if path.exists():require(read(path)==manifest,"prediction lock")
    else:save(path,manifest)
    return len(files)

def spend(folder,names):
    c=collections.Counter()
    for name in names:
        rep=read(folder/(name+".reply"))
        require(rep["model_requested"]==MODEL and rep["cli_returncode"]==0 and rep["answer"] and not rep["tools"],name)
        c["calls"]+=1
        c.update(rep["usage"])
        c["cli_seconds"]+=rep["elapsed"]
        c["with_transport_events"]+=bool(rep.get("errors"))
    c["tokens"]=c["input_tokens"]+c["output_tokens"]
    c["noncached_plus_out"]=c["tokens"]-c["cached_input_tokens"]
    return c

def timing(cost,obs):
    cost["sql_calls"]+=1
    cost["sql_errors"]+=int("error" in obs)
    cost["sql_ns"]+=obs.get("sql_ns",0)
    cost["tool_ns"]+=obs.get("elapsed_ns",obs.get("total_ns",0))

def again(db,sql,obs):
    try:
        df,_=query(db,sql)
    except Exception as exc:return type(exc).__name__
    if list(df)!=obs.get("columns"):return "columns"
    if not same(rows(df),obs["rows"]):
        if sorted(dump(x) for x in rows(df))==sorted(dump(x) for x in obs["rows"]):return "order only"
        return "values"
    return "ok"

def first(k,dest):
    base=dest/"first"/k
    rec=read(base/"record.json")
    db=base/"input/source.db"
    task=read(I/(k[0]+".json"))[k]
    x=read(ROOT/"blind"/(k[0]+".json"))[k]
    require(task==rec["task"] and all(task[n]==v for n,v in x.items()) and digest(db)==rec["source"],k+" changed")
    hist=[read(T/"first"/j/"record.json") for j in cases(k[0])[:int(k[1:])-1]]
    packet=read(base/"packet.json")
    require(packet==context(hist,dict(id=k,**task),db),k+" context")
    if dest==F:
        for name in ("first/"+k+"/packet.json","queue1/"+k+"_p0.request"):
            require(digest(T/name)==digest(F/name),k+" unmatched fresh solve")
        require(rec["source"]==read(T/"first"/k/"record.json")["source"],k+" source")
    with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True)) as con:
        tables={t for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        require(tables==set(packet["tables"])|{"prev_"+h["id"] for h in hist if h["status"]=="finished"},k+" tables")
        for h in hist:
            if h["status"]=="finished":
                df=pd.read_sql_query(f"SELECT * FROM prev_{h['id']}",con)
                require(same(rows(df),h["rows"]),k+" history")
    q=dest/"queue1"
    c=spend(q,[a["call"] for a in rec["attempts"]])
    checks=[]
    for i,a in enumerate(rec["attempts"]):
        msg=read(q/(a["call"]+".request"))["prompt"]
        obj=json.loads(msg.splitlines()[-1])
        obj.pop("tool")
        require(obj==dict(**packet,attempt=i+1,feedback=rec["attempts"][:i]),k+" first payload")
        if "result" in a:
            timing(c,a["result"])
            if "rows" in a["result"]:checks.append(again(db,a["probe"],a["result"]))
        if "error" in a and a.get("sql"):timing(c,dict(error=True))
    rel=[]
    if rec["status"]=="finished":
        art=rec["artifact"]
        require(digest(dest/art["path"])==art["sha256"] and rows(read_table(dest/art["path"],art["meta"]))==rec["rows"],k+" artifact")
        require(rec["checks"] and all(m["ok"] for m in rec["checks"]),k+" native checks")
        step,=decode(read(q/(rec["attempts"][-1]["call"]+".reply")))["steps"]
        require(rec["sql"]==step["args"]["query"],k+" solver output")
        timing(c,art["meta"])
        checks.append(again(db,rec["sql"],dict(rows=rec["rows"],columns=columns(k))))
        rel=sql_relations(rec["sql"],tables)
    c["orchestrator_ns"]=rec["elapsed_ns"]
    return rec.get("rows"),dict(cost=c,relations=rel,replay=checks,status=rec["status"])

def stop(items,cheap):
    # Replay on observed successful + failed SQL attempts. Retain all generation charges.
    chosen=[]
    for block in items:
        for x in sorted(block,key=lambda a:a["priority"]) if cheap else block:
            chosen.append(x)
            if x["result"].get("rows"):return chosen
    return chosen

def pool_info(k):
    db=D/k/"source.db"
    frozen=read(D/k/"frozen.json")
    require(frozen["source"]==digest(db),k+" review db")
    packet=frozen["packet"]
    require({n:v for n,v in packet.items() if n!="first"}==read(T/"first"/k/"packet.json"),k+" review")
    rec=read(T/"first"/k/"record.json")
    require(packet["first"]["rows"]==rec.get("rows") and packet["first"]["trajectory"]==rec["attempts"],k+" trace")
    pool=read(D/k/"pool.json")
    c=spend(Q,[a["call"] for a in pool["attempts"]])
    c["materialize_ns"]=frozen["prep_ns"]
    executed=[]
    checks=[]
    blocks=[]
    for i,a in enumerate(pool["attempts"]):
        expected=CHECK+GUIDE+"\n"+dump(packet)
        if i:
            old=pool["attempts"][0]
            needed=min(3-sum("rows" in x["result"] for x in old["submitted"]),len(old["errors"]))
            expected+="\nOnly replace failed checks. No changes to executed checks. Return up to "+str(needed)+" new checks. Errors:\n"+dump(old["errors"])
        require(read(Q/(a["call"]+".request"))["prompt"]==expected,k+" probe context")
        blocks.append(a["submitted"])
        for x in a["submitted"]:
            require(list(priority(x["sql"],next(iter(packet["tables"]))))==x["priority"],k+" ordering")
            o=x["result"]
            timing(c,o)
            if "rows" not in o:continue
            again_result=execute(db,x["sql"])
            checks.append("ok" if same(again_result.get("rows"),o["rows"]) else "witness drift")
            executed.append(x)
    require(executed==pool["valid"] and pool["trigger"]==any(a["result"]["rows"] for a in executed),k+" triggers")
    replay={}
    for cheap in (True,False):
        chosen=stop(blocks,cheap)
        replay["cheap" if cheap else "original"]=dict(n=len(chosen),tool_ns=sum(x["result"]["elapsed_ns"] for x in chosen))
    return dict(cost=c,trigger=pool["trigger"],valid=len(executed),hits=sum(bool(x["result"]["rows"]) for x in executed),
        replay=checks,stop=replay),db,packet,pool

def review_info(k,arm,db,packet,pool):
    r=read(T/"reviews"/arm/(k+".json"))
    dec=r["decisions"]
    require(1<=len(dec)<=3 and arm==r["arm"] and r["id"]==k,k+" decisions")
    c=spend(Q,[a["call"] for a in dec])
    checks=[]
    for i,a in enumerate(dec):
        request=read(Q/(a["call"]+".request"))["prompt"]
        require(request==make_prompt(arm,packet,pool,dec[:i]),k+" mismatched review evidence")
        if a.get("action"):
            raw=decode(read(Q/(a["call"]+".reply")))
            require(all(a.get(n)==raw.get(n) for n in ("suspect","action","reason","sql")),k+" output")
        if "elapsed_ns" in a:
            obs=a.get("execution",dict(error=True))
            timing(c,{**obs,"elapsed_ns":a["elapsed_ns"]})
            if "rows" in obs:checks.append(again(db,a["sql"],obs))
    last=dec[-1]
    action=last.get("action","failed")
    if action=="accept":require(r["rows"]==packet["first"]["rows"],k+" accept")
    elif action=="replace" and r["rows"] is not None:require(r["rows"]==last["execution"]["rows"],k+" replaced")
    else:require(r["rows"] is None,k+" absent")
    return r["rows"],dict(cost=c,action=action,suspect=last.get("suspect"),replay=checks)

def methods(k,ref,rules):
    info={}
    def add(name,values,extra):
        info[name]=dict(**compare(k,values,ref[k]),delivered=values is not None,**extra)
    for arm,dest in [("first",T),("fresh",F)]:add(arm,*first(k,dest))
    add("rules",rules[k],dict(cost={}))
    info["pool"],db,packet,pool=pool_info(k)
    for a in ARMS:
        values,extra=review_info(k,a,db,packet,pool)
        add(a,values,extra)
    return info

def tot(items):
    counts=collections.Counter()
    for x in items:counts.update(x)
    return dict(counts)

def aggregate(results,a,gated=False):
    stats=collections.Counter()
    costs=[]
    for k,r in results.items():
        before=r["first"]
        decision=r[a]
        if a in ("self","manager","evidence"):costs.append(r["pool"]["cost"])
        if gated and not r["pool"]["trigger"]:decision=before
        else:costs.append(decision["cost"])
        x=before["positive"]
        y=decision["positive"]
        stats["correct"]+=int(y is True)
        stats["wrong"]+=int(y is False)
        stats["ambiguous_or_absent"]+=int(y is None)
        stats["missing"]+=int(not decision["delivered"])
        stats["match"]+=int(decision["reference_match"] is True)
        stats["fix"]+=int(x is False and y is True)
        stats["harm"]+=int(x is True and y is False)
        stats["lost"]+=int(x is True and y is None)
        stats["replace"]+=int(decision.get("action")=="replace")
        stats["detected"]+=int(x is False and decision.get("suspect") is True)
        stats["false_alarm"]+=int(x is True and decision.get("suspect") is True)
    return dict(**stats,cost=tot(costs))

def main():
    n=seal()
    O.mkdir(exist_ok=True,parents=True)
    ref=gold()
    samples=[]
    for _ in range(7):
        t=time.perf_counter_ns()
        rules=solve()
        samples.append(time.perf_counter_ns()-t)
    results={}
    for k in keys():
        results[k]=methods(k,ref,rules)
        print(k,flush=True)
    names=["first","fresh","rules",*ARMS]
    groups={a:aggregate(results,a) for a in names}
    for a in ("self","manager","evidence"):groups["gate_"+a]=aggregate(results,a,True)
    pool=tot(r["pool"]["cost"] for r in results.values())
    replay={m:tot(r["pool"]["stop"][m] for r in results.values()) for m in ("original","cheap")}
    report=dict(sealed=n,hash=digest(ROOT/"sealed.json"),rules_ns=samples,summary=groups,pool=pool,
                rule_median_ns=statistics.median(samples),early_stop=replay,details=results)
    (O/"audit.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    with (O/"turns.csv").open("w",encoding="utf-8-sig",newline="") as file:
        writer=csv.writer(file)
        writer.writerow(["id","valid","hits","trigger",*names,*[a+"_reference" for a in names],*[a+"_action" for a in ARMS],
                         *[a+"_tokens" for a in ["first","fresh","pool",*ARMS]],"first_note"])
        for k,r in results.items():
            p=r["pool"]
            writer.writerow([k,p["valid"],p["hits"],p["trigger"],*[r[a]["positive"] for a in names],
                    *[r[a]["reference_match"] for a in names],*[r[a]["action"] for a in ARMS],
                    *[r[a]["cost"]["tokens"] for a in ["first","fresh","pool",*ARMS]],r["first"]["reason"]])
    print("locked files",n,"replays",dict(collections.Counter(c for r in results.values() for v in r.values() for c in v.get("replay",[]))))
if __name__=="__main__":main()
