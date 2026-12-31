"""Online-view review of immutable LongDS histories. No reference or future context."""
from concurrent.futures import ThreadPoolExecutor
import json,time
from pathlib import Path
from research.long4_live import TRIAL,KEYS,GUIDE,cases,columns,dump,decode,probe,query,rows,read,save,digest,request
from research import long4_invariants as invariants

ARMS={
"self":"As the original analyst, critically self-check your answer. Rederive the task independently and look for subtle mistakes in reasoning, SQL and data. Choose your best strategy, including a full recomputation.",
"manager":"As an independent analytical-state manager, reconstruct the states, variables, versions, relations and dependencies, check their validity against the trajectory and executable evidence, and actively probe as needed. You may repair the result, invalidate derived logic or revert to a previous valid definition and recompute.",
"evidence":"Reconstruct the required population, time, version and aggregation from the business request. Compare required evidence with what was actually used. Identify any missing, mismatched or inconclusive evidence. Choose the least expensive discriminating probe if it would settle the decision. Repair only with sufficient evidence, recomputing from scratch when useful.",
"redo":"Independently solve this turn afresh. Prefer a complete, independent recomputation from the original data, then compare and deliver the most reliable result. You have full access to previous results, SQL and checks and may reuse them, accept the original or probe instead whenever better."
}
COMMON="""You are checking a live data analysis. Neither correctness nor error locations are known. Earlier results may be used as needed.
Carry forward the original business context. You may query any of the same original or previous tables, compute from scratch or reuse. No standard answers.
Aim for correct delivery, avoid unnecessary changes, minimize work conditional on correctness. Structural/invariant warnings are fallible.
Return exactly {"suspect":false,"reason":"brief concrete assessment","action":"accept","sql":""}. suspect is a boolean: true if you diagnosed a specific error or unsupported assumption in the CURRENT original answer, not just if you wish to check. Never copy constants as answers.
Actions: accept keeps the original, abstain withholds the result, replace submits complete SQL with the requested columns, probe submits any diagnostic query including a full recomputation, up to 100 rows. Probe results are returned. A successful replace is final. On the last call choose accept, replace or abstain. Three calls maximum including any SQL errors.
"""
def keys():
    return [f"{f}{i:02d}" for i in range(1,16) for f in KEYS if f"{f}{i:02d}" in cases(f)]

def prepare(k):
    base=TRIAL/"first"/k
    rec=read(base/"record.json")
    packet=read(base/"packet.json")
    if rec["source"]!=digest(base/"input/source.db"):raise ValueError(k)
    if rec["task"]!={a:b for a,b in packet["current"].items() if a!="id"}:raise ValueError(k)
    hist={h["id"]:h.get("rows") for h in packet["history"]}
    if list(hist)!=cases(k[0])[:int(k[1:])-1]:raise ValueError("not a prefix")
    t=time.perf_counter_ns()
    warnings=invariants.check(k,rec.get("rows"),hist) if rec.get("rows") is not None else ["unanswered"]
    ns=time.perf_counter_ns()-t
    attempt=[{z:v for z,v in a.items() if z not in ["call"]} for a in rec["attempts"]]
    packet.update(first=dict(status=rec["status"],rows=rec.get("rows"),trajectory=attempt,
                             structure=[(c["name"],c["passed"]) for m in rec.get("checks",[]) for c in m.get("checks",[])],
                             warnings=warnings))
    save(TRIAL/"review_inputs"/(k+".json"),dict(packet=packet,check_ns=ns,source=rec["source"]))

def build_prompt(arm,packet,decisions):
    return (COMMON+"\n"+GUIDE+"\n"+ARMS[arm]+"\n"+
            dump(dict(**packet,review_attempt=len(decisions)+1,own_feedback=decisions)))

def validate(x,turn):
    if type(x.get("suspect")) is not bool or not x.get("reason"):raise ValueError("provide suspect boolean and reason")
    if x.get("action") not in ["accept","replace","abstain"]+(["probe"] if turn<2 else []):
        raise ValueError("invalid action")

def run(k,arm):
    item=read(TRIAL/"review_inputs"/(k+".json"))
    db=TRIAL/"first"/k/"input/source.db"
    if digest(db)!=item["source"]:raise ValueError("input changed")
    packet=item["packet"]
    history=[]
    output=None
    for i in range(3):
        key=f"{k}_{arm}{i}"
        prompt=build_prompt(arm,packet,history)
        entry=dict(call=key)
        history.append(entry)
        reply=request(TRIAL/"queue2",key,prompt)
        try:
            x=decode(reply)
            validate(x,i)
            entry.update({k:x.get(k) for k in ("action","reason","suspect","sql")})
            action=x["action"]
            if action=="accept":
                output=packet["first"]["rows"]
                break
            if action=="abstain":break
            t=time.perf_counter_ns()
            if action=="probe":
                entry["execution"]=probe(db,x["sql"])
                entry["elapsed_ns"]=time.perf_counter_ns()-t
                continue
            df,timing=query(db,x["sql"])
            entry["execution"]=dict(columns=list(df),rows=rows(df),**timing)
            if list(df)!=columns(k) or not len(df):
                raise ValueError("deliver a nonempty table with exact column names and order")
            output=rows(df)
            break
        except Exception as exc:
            entry["error"]=str(exc)[:650]
            if "action" in entry and entry["action"] in ("replace","probe"):
                entry["elapsed_ns"]=time.perf_counter_ns()-t
    if digest(db)!=item["source"]:raise ValueError("source mutated")
    result=dict(id=k,arm=arm,decisions=history,rows=output)
    save(TRIAL/"reviews"/arm/(k+".json"),result)
    print(k,arm,len(history),flush=True)

def main():
    (TRIAL/"queue2").mkdir()
    (TRIAL/"review_inputs").mkdir()
    for a in ARMS:(TRIAL/"reviews"/a).mkdir(parents=True)
    save(TRIAL/"review_lock.json",dict(script=digest(Path(__file__)),checks=digest(Path(invariants.__file__)),
         arms=ARMS,max_calls=3,first_lock=digest(TRIAL/"lock.json")))
    # Keep every method paired to the same frozen first trajectory. Never feed peers' answers back.
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs=[]
        pending=keys()
        i=0
        while pending:
            for k in pending.copy():
                if not (TRIAL/"first"/k/"record.json").exists():continue
                pending.remove(k)
                prepare(k)
                arms=list(ARMS)
                for a in arms[i%4:]+arms[:i%4]:jobs.append(pool.submit(run,k,a))
                i+=1
            for job in jobs:
                if job.done():job.result()
            if pending:time.sleep(.5)
        for job in jobs:job.result()
    (TRIAL/"queue2"/"done").touch()
if __name__=="__main__":main()
