"""Secondary opportunity for all policies to arbitrate independent disagreements."""
import math,time,shutil
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from research.counter5_live import ROOT,T,keys,read,save,digest
from research import counter5_review as policy

DEST=ROOT/"dispute"
ROLES=["self","manager","evidence"]

def agree(x,y):
    if isinstance(x,list):return isinstance(y,list) and len(x)==len(y) and all(agree(a,b) for a,b in zip(x,y))
    if type(x) in (int,float) and type(y) in (int,float):return math.isclose(x,y,rel_tol=1e-12,abs_tol=1e-9)
    return x==y

def prepare(k):
    a=read(T/"first"/k/"record.json")
    b=read(ROOT/"fresh/first"/k/"record.json")
    assert a["source"]==b["source"]
    if agree(a.get("rows"),b.get("rows")):return False
    x=T/"review_inputs"/k
    y=DEST/"review_inputs"/k
    y.mkdir()
    for name in ("source.db","pool.json"):shutil.copyfile(x/name,y/name)
    item=read(x/"frozen.json")
    item["packet"]["independent_attempt"]=dict(
        note="A fresh solve of this same current task produced a different response. Either, both or neither may be correct. Compare against the business request. You can accept the original, submit the other SQL as a replacement, probe, devise your own solution or abstain. Do not equate a difference with error.",
        status=b["status"],sql=b.get("sql"),rows=b.get("rows"))
    save(y/"frozen.json",item)
    return True

def main():
    DEST.mkdir()
    policy.T=DEST
    policy.D=DEST/"review_inputs"
    policy.Q=DEST/"queue2"
    for d in (policy.Q,policy.D,DEST/"empty"):d.mkdir()
    for a in ROLES:(DEST/"reviews"/a).mkdir(parents=True)
    save(DEST/"lock.json",dict(plan=digest(ROOT/"secondary.md"),adapter=digest(Path(__file__)),
        policy=digest(Path(policy.__file__)),roles=ROLES))
    pending=keys()
    jobs=[]
    with ThreadPoolExecutor(max_workers=6) as pool:
        while pending:
            for k in pending.copy():
                if not (ROOT/"fresh/first"/k/"record.json").exists():continue
                pending.remove(k)
                if prepare(k):
                    i=keys().index(k)%3
                    for a in ROLES[i:]+ROLES[:i]:jobs.append(pool.submit(policy.review,k,a))
            for job in jobs:
                if job.done():job.result()
            time.sleep(.45)
        for job in jobs:job.result()
    (policy.Q/"done").touch()
    print("reviewed disagreements",len(jobs)//3)
if __name__=="__main__":main()
