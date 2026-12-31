"""Same snapshots and rights for free review and AV; no reference answers or future states."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import time
from research.scope6_live import core,T,ROOT,GUIDE,keys,columns,read,save,digest,ns,request
from research.scope6_cache import BANK,route,lookup,ledger,paths_for

Q=T/"review"
OUT=T/"decisions"
ARMS={
"cache":"Solve the current task independently and accurately, using the saved analytical stages when useful or directly solving again. No current solution is supplied. Inspect, recompute, or reuse as you judge best.",
"self":"Critically self-check your current analysis. Use any strategy that improves correctness. Re-examine business definitions, evidence, inputs and SQL. Reuse or recompute as appropriate.",
"manager":"Manage analytical state independently. Determine relevant prior states and dependencies, their versions and validity, probe concrete hypotheses including possible missing data or wrong populations. If needed revert, repair affected logic, or rerun from scratch. Decide whether the current result should be delivered.",
"av":"For each claim needing historical evidence, distinguish the requested domain from the scope available at its producing stage. Could excluded keys change the requested decision? Use the cheapest discriminating check if needed. If the scope is wrong, repair using a sufficient stage or recompute. Respect requests explicitly restricted to displayed members."}
COMMON="""You are analyzing real data. No correctness labels, expected errors, or future turns are known. Optimize correct delivery first, then cost. Full access to original data, prior answers and saved analytical stages for the visible work. Use extra SQL to examine them, or recompute freely.
The stage catalog lists [SQL table name, kind, visible SQL cut remaining, actual stored rows, comma separated fields]. Each c_ table is a full materialization of the corresponding named CTE in that turn's actual SQL. all_ tables undo identified selection limits at the indicated stage and retain business filters. Kinds before_limit and before_rank denote this change. Table names may be shortened. A flag is syntactic, not proof of a fault or completeness. Compare previous and new intent. An ordered exact top-k may suffice for a threshold if its unrounded boundary excludes all unseen candidates under the same ordering, units and tie rule. A previous list may also be exactly what the new question requests.
Return only JSON {"action":"replace","suspect":false,"reason":"brief precise basis","sql":"SELECT ..."}.
Allowed actions: probe for any diagnostic SQL (including a complete recomputation); replace for the final full answer SQL matching the current output contract; abstain if impossible. If a current answer is supplied, accept is also allowed. suspect=true means a concrete diagnosis against the CURRENT proposed answer. Include any specific evidence and effect in reason. Successful replace is final. Probe returns up to 300 rows (prefer compact summaries). At most 3 calls including errors, final call must decide.
"""

def payload(k,current):
    p=T/"first"/k
    info=read(p/"packet.json")
    stages=ledger(k,current)
    info["stages"]=stages
    if current:
        rec=read(p/"record.json")
        info["current_answer"]={n:rec.get(n) for n in ("sql","status","rows","attempts")}
        info["rule_observations"]=route(k,stages)
    return info

def message(a,packet,history):
    return COMMON+GUIDE+"\n"+ARMS[a]+"\n"+core.dump(dict(**packet,call=len(history)+1,feedback=history))

def run(k,a):
    current=a!="cache"
    begin=ns()
    p=payload(k,current)
    init=ns()-begin
    history=[]
    db=T/"first"/k/"input/source.db"
    answer=None
    for i in range(3):
        key=k+"_"+a+str(i)
        prompt=message(a,p,history)
        t=ns()
        rep=request(Q,key,prompt)
        event=dict(call=key,wait_ns=ns()-t)
        history.append(event)
        try:
            obj=core.decode(rep)
            act=obj["action"]
            if type(obj["suspect"])!=bool or not obj["reason"]:raise ValueError("require boolean suspect and reason")
            if act not in ("accept","abstain","probe","replace") or (act=="accept" and not current) or (act=="probe" and i==2):
                raise ValueError("choose an available final action")
            event.update({n:obj.get(n) for n in ("suspect","reason","action","sql")})
            if act=="accept":
                answer=p["current_answer"]["rows"]
                break
            if act=="abstain":break
            started=ns()
            try:df,clock=lookup(db,obj["sql"],paths_for(k,current))
            finally:event["elapsed_ns"]=ns()-started
            observation=dict(columns=list(df),rows=core.rows(df),**clock)
            if len(core.dump(observation))>28500 and act=="probe":raise ValueError("please aggregate diagnostic output")
            event["observed"]=observation
            if act=="probe":continue
            if list(df)!=columns(k) or len(df)==0:raise ValueError("nonempty result with exact columns required")
            answer=observation["rows"]
            break
        except Exception as exc:event["error"]=str(exc)[:680]
    save(OUT/a/(k+".json"),dict(k=k,role=a,prepare_ns=init,elapsed_ns=ns()-begin,history=history,rows=answer))
    print(k,a,len(history),flush=True)

def main():
    Q.mkdir(exist_ok=True)
    for a in ARMS:(OUT/a).mkdir(parents=True,exist_ok=True)
    lock=dict(roles=ARMS,initial=digest(T/"lock.json"),cache=digest(BANK/"lock.json"),
        scripts={p.name:digest(p) for p in Path(__file__).parent.glob("scope6_*.py")},
        opportunities=digest(ROOT/"opportunities.md"))
    if not (T/"review_lock.json").exists():save(T/"review_lock.json",lock)
    else:assert read(T/"review_lock.json")==lock
    with ThreadPoolExecutor(8) as ex:
        pending=keys()
        jobs=[]
        while pending:
            for k in pending.copy():
                if not all((BANK/(j+".json")).exists() for j in paths_for(k,True)):continue
                idx=keys().index(k)%4
                for a in list(ARMS)[idx:]+list(ARMS)[:idx]:
                    if not (OUT/a/(k+".json")).exists():jobs.append(ex.submit(run,k,a))
                pending.remove(k)
            for job in jobs:
                if job.done():job.result()
            time.sleep(.4)
        for j in jobs:j.result()
    (Q/"done").touch()
if __name__=="__main__":main()
