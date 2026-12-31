"""Extra paired solve of all 24 turns with the exact same historical inputs.

Unlike role prompts, this always generates a new plan. Independent draws do not
see the current first answer; previous turns are always the *original* history.
No selection between drafts. Never read correctness or the other reviewers.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from research import long4_live as base
from research.long4_contract import ROOT,LAYOUT,KEYS,cases
from research.natural3_live import read,save,digest

ORIGINAL=ROOT/"trial"
FRESH=ROOT/"fresh"

def rerun_one(k):
    old=read(ORIGINAL/"first"/k/"record.json")
    task=read(base.INPUT/(k[0]+".json"))[k]
    histories=[]
    for prev in cases(k[0])[:int(k[1:])-1]:
        h=read(ORIGINAL/"first"/prev/"record.json")
        if h["status"]=="finished":
            h["artifact"]["path"]=str(ORIGINAL/h["artifact"]["path"])
        histories.append(h)
    result=base.turn(k,task,histories)
    if old["source"]!=result["source"]:raise ValueError(k+" input hash differs")
    for name in ("first/"+k+"/packet.json","queue1/"+k+"_p0.request"):
        if digest(ORIGINAL/name)!=digest(FRESH/name):raise ValueError(k+" different initial prompt")

def main():
    FRESH.mkdir()
    for d in ("queue1","empty"):(FRESH/d).mkdir()
    base.TRIAL=FRESH
    keys=[f"{f}{n:02d}" for n in range(1,16) for f in KEYS if f"{f}{n:02d}" in LAYOUT]
    if len(keys)!=24:raise ValueError("must reproduce all cases")
    save(FRESH/"lock.json",dict(assessment="supplemental independent second draw; fixed first trajectory",
        use_current_answer=False,all_turns=keys,model=base.MODEL,max_requests_per_turn=3,
        live=digest(Path(base.__file__)),adapter=digest(Path(__file__)),initial=digest(ORIGINAL/"lock.json")))
    with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(rerun_one,keys))
    (FRESH/"queue1"/"done").touch()
if __name__=="__main__":main()
