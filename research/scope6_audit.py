"""Offline replay for C6. Seal model outputs before loading answer projections."""
from __future__ import annotations
import collections,csv,hashlib,json,re,statistics,time
from contextlib import closing
from pathlib import Path
import duckdb,pandas as pd
from research.scope6_live import T,I,ROOT,MODEL,core,keys,columns,context,query,read,save,digest,cases,KEYS,GUIDE
from research.scope6_cache import BANK,ledger,route,paths_for,lookup
from research.scope6_review import ARMS,OUT,Q,payload,message
from research.scope6_views import _parse,exp,traverse_scope
from research.long4_audit import same,sql_relations

O=ROOT.parents[1]/"output/FYP-历史结果覆盖盲测"

def seal():
    paths=[]
    for folder in (T/"first",Q):
        assert (folder/"done").exists()
        calls={p.stem for p in folder.glob("*.request")}
        assert calls=={p.stem for p in folder.glob("*.reply")}
        paths+=list(folder.glob("*.request"))+list(folder.glob("*.reply"))
    for k in keys():
        paths+=[T/"first"/k/f for f in ("packet.json","record.json")]
        paths+=[BANK/(k+".json"),BANK/(k+".duckdb")]
        paths+=[OUT/a/(k+".json") for a in ARMS]
    for p in (T/"lock.json",T/"review_lock.json",BANK/"lock.json"):
        data=read(p)
        for script,sha in data.get("scripts",data).items():assert digest(Path(__file__).with_name(script))==sha,script
        paths.append(p)
    for f in KEYS:
        meta=read(I/(f+".manifest.json"))
        assert read(T/"lock.json")["inputs"][f]==digest(I/(f+".manifest.json"))
        assert meta["source"]==digest(I/(f+".db"))
        assert meta["stream"]==digest(I/(f+".json"))
        task=ROOT/"download"/f/"task.json"
        assert digest(task)==meta["task"]["sha256"]
        for p in (task.parent/"data").glob("*.csv"):assert meta["tables"][p.stem]["sha256"]==digest(p)
    assert digest(ROOT/"protocol.md")==read(T/"lock.json")["protocol"]
    assert digest(ROOT/"selection.md")==read(T/"lock.json")["selection"]
    assert digest(ROOT/"opportunities.md")==read(T/"review_lock.json")["opportunities"]
    lock={p.relative_to(ROOT).as_posix():digest(p) for p in paths}
    if (ROOT/"sealed.json").exists():assert lock==read(ROOT/"sealed.json")
    else:save(ROOT/"sealed.json",lock)
    return len(paths)

def references(sql):
    """Independent scope traversal including right sides of SEMI and ANTI joins."""
    if not sql:return []
    try:
        tree=_parse(sql)
        return sorted({src.name.lower() for s in traverse_scope(tree) for name,node in s.references
                        if isinstance((src:=s.sources.get(name,node)),exp.Table)})
    except Exception:
        return sorted(set(re.findall(r"\b(?:prev_[brw]\d+|full_[brw]\d+_\w+)\b",sql.lower())))

def usage(path,calls):
    c=collections.Counter()
    for name in calls:
        r=read(path/(name+".reply"))
        assert r.get("model_requested")==MODEL and r["answer"] and not r["tools"] and r["cli_returncode"]==0,name
        c.update(r["usage"])
        c["calls"]+=1
        c["cli_s"]+=r["elapsed"]
        c["transport_events"]+=int(bool(r.get("errors")))
    c["tokens"]=c["input_tokens"]+c["output_tokens"]
    c["uncached_plus_output"]=c["tokens"]-c["cached_input_tokens"]
    return c

def timed(c,obs):
    c["sql_attempts"]+=1
    c["sql_errors"]+=int("error" in obs)
    c["sql_ns"]+=obs.get("sql_ns",0)
    c["attach_ns"]+=obs.get("attach_ns",0)
    c["tool_ns"]+=obs.get("total_ns",obs.get("elapsed_ns",0))

def replay(path,sql,ids,observed):
    try:
        df,_=lookup(path,sql,ids) if ids is not None else query(path,sql)
        got=core.rows(df)
        want=observed["rows"]
        if list(df)!=observed["columns"]:return "columns"
        if same(got,want):return "ok"
        for c in df:
            if pd.api.types.is_datetime64_any_dtype(df[c]):df[c]=df[c].astype(str)
        if same(core.rows(df),want):return "dates"
        if sorted(map(str,got))==sorted(map(str,want)):return "order"
        return "values"
    except Exception as exc:return type(exc).__name__+": "+str(exc)[:170]

def first(k):
    p=T/"first"/k
    path=p/"input/source.db"
    r=read(p/"record.json")
    bank=read(BANK/(k+".json"))
    assert bank["source"]==r["source"]==digest(path) and bank["sha256"]==digest(BANK/(k+".duckdb"))
    tasks=read(I/(k[0]+".json"))
    public=read(ROOT/"blind"/(k[0]+".json"))[k]
    assert tasks[k]==r["task"] and all(r["task"][z]==public[z] for z in ("context","question"))
    hist=[read(T/"first"/j/"record.json") for j in paths_for(k,False)]
    pkt=read(p/"packet.json")
    assert pkt==context(hist,dict(**tasks[k],id=k),path),k+" history"
    with core_db(path) as con:
        tables={x[0] for x in con.execute("SHOW TABLES").fetchall()}
        names=set(pkt["tables"])
        for old in hist:
            if old["status"]!="finished":continue
            name="prev_"+old["id"]
            names.add(name)
            assert same(core.rows(con.sql("SELECT * FROM "+name).df()),old["rows"])
        assert names==tables
    c=usage(T/"first",[x["call"] for x in r["attempts"]])
    c["prepare_ns"]=r["prepare_ns"]
    checks=[]
    for i,x in enumerate(r["attempts"]):
        name=x["call"]
        assert name==k+"_p"+str(i)
        msg=read(T/"first"/(name+".request"))["prompt"]
        data=json.loads(msg.splitlines()[-1])
        data.pop("tool")
        assert data==dict(**pkt,attempt=i+1,feedback=r["attempts"][:i])
        if "result" in x:
            timed(c,x["result"])
            if "rows" in x["result"]:checks.append(replay(path,x["probe"],None,x["result"]))
        elif "error" in x and "sql" in x:timed(c,dict(error=True))
    if r["status"]=="finished":
        a=r["artifact"]
        assert digest(T/a["path"])==a["sha256"] and same(core.rows(core.read_table(T/a["path"],a["meta"])),r["rows"])
        assert r["checks"] and all(m["ok"] for m in r["checks"])
        step,=core.decode(read(T/"first"/(r["attempts"][-1]["call"]+".reply")))["steps"]
        assert step["args"]["query"]==r["sql"]
        timed(c,a["meta"])
        checks.append(replay(path,r["sql"],None,dict(rows=r["rows"],columns=columns(k))))
    sig=ledger(k,True)
    rules=route(k,sig)
    refs=references(r.get("sql"))
    direct={j[5:].upper() for j in refs if j.startswith("prev_")}
    rules["observed_read"]=sorted(direct)
    rules["crosscheck"]=sorted(direct & set(rules["prior"]))
    rules["rescanned"]=bool(rules["crosscheck"])
    try:rules["duckdb"]=sql_relations(r.get("sql",""),[x for x in names if x.startswith("prev_")])
    except Exception:rules["duckdb"]=None
    return r.get("rows"),dict(cost=c,refs=refs,status=r["status"],replay=checks),rules

def core_db(path):
    from research.scope6_live import database
    return database(path)

def review(k,a):
    r=read(OUT/a/(k+".json"))
    path=T/"first"/k/"input/source.db"
    hist=r["history"]
    ids=paths_for(k,a!="cache")
    info=payload(k,a!="cache")
    cost=usage(Q,[x["call"] for x in hist])
    cost["prepare_ns"]=r["prepare_ns"]
    sql_refs=set()
    checks=[]
    for i,event in enumerate(hist):
        name=event["call"]
        assert name==k+"_"+a+str(i) and i<3
        assert read(Q/(name+".request"))["prompt"]==message(a,info,hist[:i]),name+" payload"
        if event.get("action"):
            raw=core.decode(read(Q/(name+".reply")))
            assert all(raw.get(n)==event.get(n) for n in ("sql","action","suspect","reason"))
        if "elapsed_ns" in event:
            obs=event.get("observed",dict(error=True,elapsed_ns=event["elapsed_ns"]))
            timed(cost,obs)
            if "observed" in event:
                sql_refs.update(references(event["sql"]))
                checks.append(replay(path,event["sql"],ids,obs))
    last=hist[-1]
    act=last.get("action","failed")
    if act=="accept":assert a!="cache" and r["rows"]==info["current_answer"]["rows"]
    elif act=="replace" and r["rows"] is not None:assert r["rows"]==last["observed"]["rows"]
    else:assert r["rows"] is None
    return r["rows"],dict(cost=cost,refs=sorted(sql_refs),action=act,suspect=last.get("suspect"),replay=checks,
        probes=sum(x.get("action")=="probe" for x in hist),full_tables=sorted(x for x in sql_refs if x.startswith("full_")))

def bank_info(k):
    path=BANK/(k+".duckdb")
    m=read(BANK/(k+".json"))
    assert m["bytes"]==path.stat().st_size
    available=[x for x in m["items"] if "rows" in x]
    with closing(duckdb.connect(str(path),read_only=True,config={"enable_external_access":"false"})) as db:
        names={x[0] for x in db.execute("SHOW TABLES").fetchall()}
        assert names=={x["table"] for x in available}
        for x in available:
            assert db.execute("SELECT COUNT(*) FROM "+x["table"]).fetchone()[0]==x["rows"]
            assert [r[0] for r in db.execute("DESCRIBE "+x["table"]).fetchall()]==x["columns"]
    return dict(bytes=m["bytes"],build_ns=m["total_ns"],parse_ns=m["parse_ns"],flush_ns=m["flush_ns"],
                stages=len(available),errors=len(m["items"])-len(available),
                ctes=sum(x["kind"]=="cte" for x in available),
                expanded=sum(x["kind"]!="cte" for x in available),
                materialized_rows=sum(x["rows"] for x in available),
                catalog_bytes=(BANK/(k+".json")).stat().st_size)

def summarize(details,a,gate=None):
    flags=collections.Counter()
    cost=collections.Counter()
    used=set()
    for k,d in details.items():
        old=d["first"]
        use=gate is None or d["rules"][gate]
        v=d[a] if use else old
        if use:
            cost.update(v["cost"])
            if a in ARMS:used.update(paths_for(k,a!="cache"))
            flags["triggered"]+=1
            flags["with_full_sql"]+=bool(v.get("full_tables"))
            flags["with_prev_sql"]+=any(t.startswith("prev_") for t in v.get("refs",[]))
        flags["ok"]+=v["positive"] is True
        flags["wrong"]+=v["positive"] is False
        flags["unknown"]+=v["positive"] is None
        flags["missing"]+=not v["delivered"]
        flags["match"]+=v["reference_match"] is True
        flags["flagged"]+=v.get("suspect") is True
        flags["fixed"]+=old["positive"] is False and v["positive"] is True
        flags["harm"]+=old["positive"] is True and v["positive"] is False
        flags["lost"]+=old["positive"] is True and v["positive"] is None
        flags["replace"]+=v.get("action")=="replace"
        flags["false_alarm"]+=v.get("suspect") is True and old["positive"] is True
        flags["correct_diagnosed"]+=v.get("suspect") is True and old["positive"] is False
    flags["needed_banks"]=len(used)
    return dict(**flags,cost=cost)

def main():
    n=seal()
    O.mkdir(parents=True,exist_ok=True)
    from research.scope6_grade import gold,compare
    from research.scope6_rules import solve
    ref=gold()
    timings=[]
    for i in range(3):
        begin=time.perf_counter_ns()
        hand=solve()
        timings.append(time.perf_counter_ns()-begin)
    details={}
    for k in keys():
        d={}
        def score(a,v,x):
            d[a]=dict(**compare(k,v,ref[k]),delivered=v is not None,**x)
        v,x,rules=first(k)
        score("first",v,x)
        d.update(rules=rules,bank=bank_info(k))
        score("manual",hand.get(k),dict(cost={}))
        for a in ARMS:score(a,*review(k,a))
        details[k]=d
        print(k,flush=True)
    summary={a:summarize(details,a) for a in ["first","manual",*ARMS]}
    for gate in ("targeted","conservative","rescanned"):
        for a in ARMS:summary[gate+"_"+a]=summarize(details,a,gate)
    banks=collections.Counter()
    for d in details.values():banks.update(d["bank"])
    report=dict(seal=digest(ROOT/"sealed.json"),n=n,hand_ns=timings,banks=dict(banks),summary=summary,details=details)
    (O/"audit.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding="utf8")
    with (O/"turns.csv").open("w",encoding="utf-8-sig",newline="") as h:
        w=csv.writer(h)
        methods=["first","manual",*ARMS]
        w.writerow(["id","first_status","prior_cuts","logged_prev","actual_prev","static_target","corrected_target","cached_tables",
            "storage_bytes","build_ms",*methods,*[a+"_reference" for a in methods],*[a+"_action" for a in ARMS],
            *[a+"_full_sql" for a in ARMS],"first_reason"])
        for k,d in details.items():
            r=d["rules"]
            w.writerow([k,d["first"]["status"],",".join(r["prior"]),",".join(r["referenced"]),",".join(r["observed_read"]),
                    r["targeted"],r["rescanned"],d["bank"]["stages"],d["bank"]["bytes"],round(d["bank"]["build_ns"]/1e6,2),
                    *[d[a]["positive"] for a in methods],*[d[a]["reference_match"] for a in methods],
                    *[d[a]["action"] for a in ARMS],*[len(d[a]["full_tables"]) for a in ARMS],d["first"]["reason"]])
    with (O/"cost.csv").open("w",encoding="utf-8-sig",newline="") as h:
        w=csv.writer(h)
        w.writerow(["method","triggered","inputs","cached","outputs","extra_tokens","total_tokens_including_first",
             "calls","cli_seconds","sql_attempts","sql_errors","sql_ms","attach_ms","all_tool_ms","persist_ms","disk_bytes","total_tool_with_storage_ms"])
        for a,x in summary.items():
            c=collections.Counter(x["cost"])
            b=banks if a not in ("first","manual") else collections.Counter()
            orig=summary["first"]["cost"] if b else collections.Counter()
            w.writerow([a,x.get("triggered",0),c["input_tokens"],c["cached_input_tokens"],c["output_tokens"],c["tokens"],
                         c["tokens"]+orig["tokens"],c["calls"],round(c["cli_s"],3),c["sql_attempts"],c["sql_errors"],
                         round(c["sql_ns"]/1e6,2),round(c["attach_ns"]/1e6,2),round(c["tool_ns"]/1e6,2),
                         round(b["build_ns"]/1e6,2),b["bytes"],round((b["build_ns"]+c["tool_ns"]+orig["tool_ns"])/1e6,2)])
    print(n,"files",dict(banks))
    print("replay",collections.Counter(x for d in details.values() for v in d.values() for x in v.get("replay",[])))
if __name__=="__main__":main()
