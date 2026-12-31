"""Blind counterexample generation and paired recovery, no references or expected diagnoses."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import re,sqlite3,shutil,time
import pandas as pd
from research.counter5_live import T,GUIDE,keys,cases,columns,core,read,save,digest
from research.long4_live import dump,decode,query,probe,rows,request
from research.long4_review import validate

Q=T/"queue2"
D=T/"review_inputs"
ARMS={
"plain":"As the original analyst critically self-check your work. Independently rederive the request and look for subtle errors. Choose your best strategy, including recomputation.",
"manager":"As a verification manager, extract a checklist of requirements. Probe the data and validate the SQL against it. Track versions, intermediate states, validity assumptions and dependencies. Resolve concrete hypotheses with independent executable checks when useful. Revert or recompute from the last valid state, up to full regeneration. You control the final answer.",
"evidence":"Audit each challenged claim against its required population, transformations, version and decision. Ask whether an observed witness is sufficient to change the requested result, whether it reflects an ambiguous assumption or a broken test. Seek the cheapest discriminating evidence for any remaining gap. Repair the affected computation or recompute freely when warranted."}
ARMS["self"]=ARMS["plain"]
CHECK="""You are auditing a live data analysis. There are no labels or known faults. Design one to three independent executable searches for concrete counterexamples that could falsify the current answer. Use real records only. Read the business request and prior requirements independently; the analyst's definitions might or might not be right.
The current answer is a table named candidate. You can join original tables and any prev_* table. Each check must be a single standalone read-only SQL returning ZERO rows when it finds NO violation, and informative witness rows only on suspected contradiction. No summaries that always return a row. Avoid restating the original SQL as the sole verification. You may use local invariants, independent computations including full recomputation, or a different method. Distinguish tolerance, ties and ambiguity. Seek high-value falsification at low cost. No fabricated data or constants as answers. If no faithful check is possible use an empty list with a reason. We run each SQL independently, returning at most five witness rows. Output only JSON:
{"checks":[{"claim":"necessary condition in brief","kind":"local or recompute","sql":"SELECT ..."}],"reason":"brief limits of coverage"}.
"""
COMMON="""You are checking a live data analysis. No error or answer key is given. Check the CURRENT result against the original business intent. The original output is also queryable as candidate when present. You can generate and run any independent checks, reuse results, or redo the entire task against all raw and previous tables. If provided, generated checks are fallible: nonempty means possible contradiction, empty does not establish correctness, SQL failure is not evidence against the answer. Use your own judgement. Aim for correctness first and avoid unnecessary work.
Return only {"suspect":false,"reason":"brief specific reasoning","action":"accept","sql":""}. suspect=true means you diagnose a specific error or unsupported assumption in the CURRENT original. accept keeps that answer, abstain withholds it, replace supplies complete SQL with exact requested columns, probe submits any diagnostic SQL including novel counterexamples or full recalculation (up to 100 rows). You will get execution feedback for probes and errors. A successful replacement is final. Three calls maximum including failed executions. On the last call accept, abstain or replace.
"""
def priority(sql,raw):
    """Pre-execution only. Prefer no raw scan, then fewer heavy operators, shorter SQL."""
    words=re.findall(r"\b\w+\b",sql.lower())
    return (words.count(raw.lower()),sum(words.count(x) for x in ("join","over","group","distinct","recursive")),len(sql))

def prepare(k):
    base=T/"first"/k
    rec=read(base/"record.json")
    packet=read(base/"packet.json")
    assert rec["source"]==digest(base/"input/source.db")
    assert [h["id"] for h in packet["history"]]==cases(k[0])[:int(k[1:])-1]
    assert packet["current"]==dict(id=k,**rec["task"])
    d=D/k
    d.mkdir()
    db=d/"source.db"
    start=time.perf_counter_ns()
    shutil.copyfile(base/"input/source.db",db)
    if rec["status"]=="finished":
        frame=core.read_table(T/rec["artifact"]["path"],rec["artifact"]["meta"])
        assert rows(frame)==rec["rows"]
        with closing(sqlite3.connect(db)) as con:
            frame.to_sql("candidate",con,index=False)
            assert rows(pd.read_sql_query("SELECT * FROM candidate",con))==rec["rows"]
    elapsed=time.perf_counter_ns()-start
    packet.update(first=dict(status=rec["status"],rows=rec.get("rows"),trajectory=rec["attempts"],
                       structure=[(c["name"],c["passed"]) for m in rec.get("checks",[]) for c in m.get("checks",[])]))
    save(d/"frozen.json",dict(packet=packet,source=digest(db),prep_ns=elapsed))
    return packet,db

def execute(db,sql):
    started=time.perf_counter_ns()
    result=probe(db,"SELECT * FROM (\n"+sql.strip().removesuffix(";")+"\n) AS witness LIMIT 5")
    result["elapsed_ns"]=time.perf_counter_ns()-started
    return result

def generate(k):
    packet,db=prepare(k)
    attempts=[]
    checks=[]
    if packet["first"]["status"]=="finished":
        for i in range(2):
            call=k+"_check"+str(i)
            prompt=CHECK+GUIDE+"\n"+dump(packet)
            if i:
                prompt+="\nOnly replace failed checks. No changes to executed checks. Return up to "+str(needed)+" new checks. Errors:\n"+dump(errors)
            reply=request(Q,call,prompt)
            a=dict(call=call,submitted=[])
            attempts.append(a)
            errors=[]
            try:
                obj=decode(reply)
                if not isinstance(obj["checks"],list):raise ValueError("checks array required")
                a["reason"]=obj.get("reason")
                for item in obj["checks"][:needed if i else 3]:
                    sql=item["sql"]
                    if not isinstance(sql,str) or not item["claim"]:raise ValueError("need claim and SQL")
                    result=execute(db,sql)
                    out=dict(claim=item["claim"],kind=item.get("kind"),sql=sql,result=result,
                             priority=priority(sql,next(iter(packet["tables"]))))
                    a["submitted"].append(out)
                    if result.get("error"):errors.append(dict(sql=sql,error=result["error"]))
                    else:checks.append(out)
            except (ValueError,TypeError,KeyError) as exc:
                errors.append(dict(error=str(exc)[:500]))
            a["errors"]=errors
            if not errors:break
            needed=min(3-len(checks),len(errors))
            if not needed:break
    save(D/k/"pool.json",dict(attempts=attempts,valid=checks,trigger=any(x["result"]["rows"] for x in checks)))
    return k

def make_prompt(arm,packet,pool,history):
    payload=dict(**packet,review_attempt=len(history)+1,own_feedback=history)
    if arm!="plain":
        payload["generated_audit"]=[dict(scope=a.get("reason"),checks=[
            {**{name:x[name] for name in ("claim","kind","sql")},
             "observed":{p:v for p,v in x["result"].items() if p in ("columns","rows","error")}}
            for x in a["submitted"]]) for a in pool["attempts"]]
    return COMMON+GUIDE+"\n"+ARMS[arm]+"\n"+dump(payload)

def review(k,arm):
    d=D/k
    item=read(d/"frozen.json")
    db=d/"source.db"
    assert digest(db)==item["source"]
    packet=item["packet"]
    pool=read(d/"pool.json")
    history=[]
    output=None
    for i in range(3):
        key=f"{k}_{arm}{i}"
        prompt=make_prompt(arm,packet,pool,history)
        reply=request(Q,key,prompt)
        entry=dict(call=key)
        history.append(entry)
        try:
            x=decode(reply)
            validate(x,i)
            entry.update({z:x.get(z) for z in ("action","reason","suspect","sql")})
            if x["action"]=="accept":
                output=packet["first"]["rows"]
                break
            if x["action"]=="abstain":break
            t=time.perf_counter_ns()
            try:
                if x["action"]=="probe":
                    entry["execution"]=probe(db,x["sql"])
                    continue
                df,timing=query(db,x["sql"])
                entry["execution"]=dict(columns=list(df),rows=rows(df),**timing)
                if list(df)!=columns(k) or not len(df):raise ValueError("nonempty table with exact output columns required")
                output=rows(df)
                break
            finally:entry["elapsed_ns"]=time.perf_counter_ns()-t
        except Exception as exc:entry["error"]=str(exc)[:650]
    assert digest(db)==item["source"]
    save(T/"reviews"/arm/(k+".json"),dict(id=k,arm=arm,decisions=history,rows=output))
    return k,arm

def main():
    Q.mkdir()
    D.mkdir()
    for a in ARMS:(T/"reviews"/a).mkdir(parents=True)
    save(T/"review_lock.json",dict(script=digest(Path(__file__)),arms=ARMS,initial=digest(T/"lock.json"),
                                   max_generate=2,max_review=3))
    with ThreadPoolExecutor(max_workers=8) as exe:
        pending=keys()
        jobs={}
        while pending or jobs:
            for k in pending.copy():
                if not (T/"first"/k/"record.json").exists():continue
                pending.remove(k)
                jobs[exe.submit(generate,k)]="generator"
            for job in list(jobs):
                if not job.done():continue
                result=job.result()
                if jobs.pop(job)=="generator":
                    idx=keys().index(result)%4
                    for arm in list(ARMS)[idx:]+list(ARMS)[:idx]:
                        jobs[exe.submit(review,result,arm)]=arm
                print(result,flush=True)
            time.sleep(.4)
    (Q/"done").touch()
if __name__=="__main__":main()
