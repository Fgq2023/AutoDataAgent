"""Offline verification of task isolation, table provenance, model decisions, score and spend."""
import argparse,collections,csv,json,math,sqlite3
from pathlib import Path
from contextlib import closing
import duckdb
from research import long4_live as live, long4_review as review, long4_contract as layout
from research.long4_grade import gold,compare
from research.long4_live import ROOT,INPUT,TRIAL,KEYS,cases,columns,context,query,rows,dump,decode,digest,read,read_table
from research.long4_invariants import check
from research.long4_ties import diagnostic

def require(ok,reason):
    if not ok:raise ValueError(reason)

def sql_relations(sql,names):
    def tables(node):
        if isinstance(node,dict):
            if node.get("table_name"):yield node["table_name"].lower()
            for value in node.values():yield from tables(value)
        elif isinstance(node,list):
            for v in node:yield from tables(v)
    with closing(duckdb.connect(config={"enable_external_access":"false","threads":"1"})) as d:
        parsed=json.loads(d.execute("SELECT json_serialize_sql(?)",[sql]).fetchone()[0])
    require(not parsed.get("error"),"cannot inspect query")
    used=set(tables(parsed))
    return sorted(n for n in names if n.lower() in used)

def usage(queue,names,root=TRIAL):
    u=collections.Counter()
    for name in names:
        x=read(root/queue/(name+".reply"))
        require(x["model_requested"]==live.MODEL and not x["tools"] and x["cli_returncode"]==0 and x["answer"],name)
        u["calls"]+=1
        u.update(x["usage"])
        u["cli_seconds"]+=x["elapsed"]
    u["cli_seconds"]=round(u["cli_seconds"],3)
    u["noncached_input"]=u["input_tokens"]-u["cached_input_tokens"]
    return dict(u)

def same(raw,computed):
    if isinstance(raw,list):return isinstance(computed,list) and len(raw)==len(computed) and all(same(x,y) for x,y in zip(raw,computed))
    if type(raw) in (float,int) and type(computed) in (float,int):return math.isclose(raw,computed,rel_tol=1e-12,abs_tol=1e-9)
    return raw==computed

def score(k,values,ref):
    return compare(k,values,ref[k])

def summary(details,arm):
    flags=collections.Counter()
    by_family={}
    for family in KEYS:
        num=0
        for k in cases(family):
            r=details[k][arm]
            num+=int(r["correct"])
            first=details[k]["first"]["correct"]
            flags["wrong_to_right"]+=int(not first and r["correct"])
            flags["right_to_wrong"]+=int(first and not r["correct"] and r["delivered"])
            flags["lost_correct"]+=int(first and not r["correct"])
            flags["missing"]+=int(not r["delivered"])
            flags["flagged_on_incorrect"]+=int(not first and r.get("suspect",False))
            flags["flagged_on_correct"]+=int(first and r.get("suspect",False))
            for what in ("probes","replace_queries","sql_errors","sql_ns","tool_total_ns","issue_attempts","elapsed_ns"):
                if what in r: flags[what]+=r[what]
            if r.get("action"): flags[r["action"]]+=1
        by_family[family]=num
    return dict(correct=sum(by_family.values()),by_family=by_family,macro=sum(by_family[f]/len(cases(f)) for f in KEYS)/len(KEYS),**flags)

def validate_first(k,history,first,ref,root=TRIAL):
    base=root/"first"/k
    path=base/"input/source.db"
    task=read(INPUT/(k[0]+".json"))[k]
    require(digest(path)==first["source"] and first["task"]==task,k+" snapshot or task changed")
    packet=read(base/"packet.json")
    require(context(history,dict(id=k,**task),path)==packet,k+" history mismatch")
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        names=[x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        require(set(names)==set(packet["tables"])|{"prev_"+h["id"] for h in history if h["status"]=="finished"},k)
        for h in history:
            if h["status"]=="finished":
                df=live.pd.read_sql_query(f"select * from prev_{h['id']}",db)
                require(list(df)==columns(h["id"]) and same(h["rows"],rows(df)),k+" bad prior materialization")
    calls=[]
    for i,at in enumerate(first["attempts"]):
        call=at["call"]
        require(call==k+"_p"+str(i) and i<3,k)
        calls.append(call)
        prompt=read(root/"queue1"/(call+".request"))["prompt"]
        payload=json.loads(prompt.splitlines()[-1])
        require({a:b for a,b in payload.items() if a!="tool"}==dict(**packet,attempt=i+1,feedback=first["attempts"][:i]),k+" unexpected first context")
        if "probe" in at:
            require(decode(read(root/"queue1"/(call+".reply")))["probe"]==at["probe"],call)
            if "rows" in at["result"]:
                df,_=query(path,at["probe"])
                require(list(df)==at["result"]["columns"] and same(rows(df),at["result"]["rows"]),call+" probe drift")
    values=first.get("rows")
    sources=[]
    sql_time=0
    tool_time=0
    if first["status"]=="finished":
        a=first["artifact"]
        source=root/a["path"]
        require(digest(source)==a["sha256"] and same(values,rows(read_table(source,a["meta"]))),k+" artifact")
        step,=decode(read(root/"queue1"/(calls[-1]+".reply")))["steps"]
        require(first["sql"]==step["args"]["query"]==first["attempts"][-1]["sql"],k+" changed plan")
        require(first["checks"] and all(m["ok"] for m in first["checks"]),k+" native verification")
        df,_=query(path,first["sql"])
        require(list(df)==columns(k) and same(values,rows(df)),k+" execution is not reproducible")
        sources=sql_relations(first["sql"],names)
        sql_time=a["meta"]["sql_ns"]
        tool_time=a["meta"]["total_ns"]
    for attempt in first["attempts"]:
        if "result" in attempt:
            sql_time+=attempt["result"].get("sql_ns",0)
            tool_time+=attempt["result"].get("total_ns",0)
    res=score(k,values,ref)
    return dict(correct=res["positive"],reason=res["reason"],delivered=values is not None,relations=sources,
                probes=sum("probe" in x for x in first["attempts"]),issue_attempts=sum("error" in x for x in first["attempts"]),
                elapsed_ns=first["elapsed_ns"],sql_ns=sql_time,tool_total_ns=tool_time,calls=calls)

def validate_arm(k,a,item,ref):
    r=read(TRIAL/"reviews"/a/(k+".json"))
    require((r["id"],r["arm"])==(k,a) and 1<=len(r["decisions"])<=3,k)
    before=item["packet"]["first"]["rows"]
    calls=[]
    probes=changes=errors=sql_time=tool_time=0
    for i,x in enumerate(r["decisions"]):
        name=x["call"]
        calls.append(name)
        require(name==f"{k}_{a}{i}",name)
        prompt=read(TRIAL/"queue2"/(name+".request"))["prompt"]
        require(prompt==review.build_prompt(a,item["packet"],r["decisions"][:i]),name+" unexpected information")
        if "action" in x:
            raw=decode(read(TRIAL/"queue2"/(name+".reply")))
            require(all(x.get(t)==raw.get(t) for t in ("action","reason","sql","suspect")),name+" answer mismatch")
        if x.get("action") in ("probe","replace"):
            probes+=int(x["action"]=="probe")
            changes+=int(x["action"]=="replace")
            out=x.get("execution",{})
            sql_time+=out.get("sql_ns",0)
            tool_time+=out.get("total_ns",x.get("elapsed_ns",0))
            errors+=int(bool(x.get("error") or out.get("error")))
            if "rows" in out:
                df,_=query(TRIAL/"first"/k/"input/source.db",x["sql"])
                require(list(df)==out["columns"] and same(out["rows"],rows(df)),name+" replay mismatch")
    last=r["decisions"][-1]
    action=last.get("action","failed")
    if last.get("error") or action=="probe":action="failed"
    values=before if action=="accept" else last["execution"]["rows"] if action=="replace" else None
    require(same(values,r.get("rows")),k+" delivered value changed")
    res=score(k,values,ref)
    return dict(correct=res["positive"],reason=res["reason"],delivered=values is not None,action=action,
                suspect=any(x.get("suspect") is True for x in r["decisions"]),
                probes=probes,replace_queries=changes,sql_errors=errors,sql_ns=sql_time,tool_total_ns=tool_time,calls=calls)

def evaluate(first_only=False,with_fresh=False):
    ref=gold()
    require(ref==read(ROOT/"grading/gold.json"),"reference drift")
    manifest=read(INPUT/"manifest.json")
    lock=read(TRIAL/"lock.json")
    require(lock["inputs"]==digest(INPUT/"manifest.json") and lock["code"]==digest(Path(live.__file__))
            and lock["protocol"]==digest(ROOT/"protocol.md") and lock["layout"]==digest(Path(layout.__file__)),"first lock")
    freeze=read(TRIAL/"review_lock.json")
    require(freeze["checks"]==digest(Path(review.invariants.__file__)) and freeze["script"]==digest(Path(review.__file__))
            and freeze["first_lock"]==digest(TRIAL/"lock.json"),"review lock")
    arms=[] if first_only else list(review.ARMS)
    fresh=ROOT/"fresh"
    if with_fresh:
        require((fresh/"queue1/done").exists(),"second draw is still running")
        require(read(fresh/"lock.json")["live"]==lock["code"],"second draw code drift")
    if arms:
        require((TRIAL/"queue2/done").is_file(),"reviews not complete")
        for staged in (TRIAL/"pipeline").glob("*.request"):
            require(digest(staged)==digest(TRIAL/"queue2"/staged.name),"pipeline prompt mismatch")
    rules=read(ROOT/"rules/gr.json")|read(ROOT/"rules/v.json")
    details={}
    for f in KEYS:
        m=manifest["families"][f]
        require(m["source"]==digest(INPUT/(f+".db")) and m["stream"]==digest(INPUT/(f+".json")),f)
        history=[]
        for k in cases(f):
            first=read(TRIAL/"first"/k/"record.json")
            result=validate_first(k,history,first,ref)
            item=read(TRIAL/"review_inputs"/(k+".json"))
            warnings=check(k,first.get("rows"),{h["id"]:h.get("rows") for h in history}) if "rows" in first else ["unanswered"]
            material=read(TRIAL/"first"/k/"packet.json")
            expected=dict(status=first["status"],rows=first.get("rows"),warnings=warnings,
                     trajectory=[{z:v for z,v in at.items() if z!="call"} for at in first["attempts"]],
                     structure=[[c["name"],c["passed"]] for tr in first.get("checks",[]) for c in tr.get("checks",[])])
            require(item["packet"]==dict(**material,first=expected) and item["source"]==first["source"],k+" review input mismatch")
            history.append(first)
            rule=score(k,rules[k],ref)
            details[k]=dict(first=result,warnings=warnings,check_ns=item["check_ns"],
                            rules=dict(correct=rule["positive"],reason=rule["reason"],delivered=True))
            for a in arms:details[k][a]=validate_arm(k,a,item,ref)
            if with_fresh:
                again=read(fresh/"first"/k/"record.json")
                require(again["source"]==first["source"],"second draw input drift")
                for rel in ["first/"+k+"/packet.json","queue1/"+k+"_p0.request"]:
                    require(digest(fresh/rel)==digest(TRIAL/rel),"second draw prompt drift")
                details[k]["fresh"]=validate_first(k,history[:-1],again,ref,fresh)
    out={a:summary(details,a) for a in ["first","rules"]+arms}
    if with_fresh:
        names=[n for x in details.values() for n in x["fresh"]["calls"]]
        require(set(names)=={p.stem for p in (fresh/"queue1").glob("*.reply")},"unexpected fresh requests")
        out["fresh"]=summary(details,"fresh")|usage("queue1",names,fresh)
    for a in ["first"]+arms:
        q="queue1" if a=="first" else "queue2"
        names=[c for v in details.values() for c in v[a]["calls"]]
        require(len(names)==len(set(names)),a)
        require(set(names)=={p.stem for p in (TRIAL/q).glob("*.reply") if a=="first" or p.stem[4:].startswith(a)},a)
        out[a].update(usage(q,names))
    out["invariants"]={"flagged":[k for k,v in details.items() if v["warnings"]],
                       "total_ns":sum(v["check_ns"] for v in details.values())}
    out["referenced_previous"]=[k for k,v in details.items() if any(n.startswith("prev_") for n in v["first"]["relations"])]
    out["multiple_raw"]=[k for k,v in details.items() if sum(not n.startswith("prev_") for n in v["first"]["relations"])>=2]
    return out,details

def export(dest,out,details):
    dest.mkdir(exist_ok=True,parents=True)
    for name,body in (("summary",out),("audit",details)):
        (dest/(name+".json")).write_text(json.dumps(body,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf8")
    records=[]
    for k,v in details.items():
        row=dict(id=k,first=v["first"]["correct"],first_reason=v["first"]["reason"],tables=" ".join(v["first"]["relations"]),
                 invariant_count=len(v["warnings"]),rule_correct=v["rules"]["correct"])
        if "fresh" in v:row.update(fresh=v["fresh"]["correct"],fresh_reason=v["fresh"]["reason"])
        for a in review.ARMS:
            if a not in v:continue
            x=v[a]
            for field in ("action","suspect","probes","correct","reason"):
                row[a+"_"+field]=x[field]
        records.append(row)
    with (dest/"turns.csv").open("w",encoding="utf-8-sig",newline="") as h:
        writer=csv.DictWriter(h,fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("dest",type=Path)
    p.add_argument("--first-only",action="store_true")
    p.add_argument("--with-fresh",action="store_true")
    args=p.parse_args()
    out,details=evaluate(args.first_only,args.with_fresh)
    export(args.dest,out,details)
    print(json.dumps(out,indent=2,ensure_ascii=False))
