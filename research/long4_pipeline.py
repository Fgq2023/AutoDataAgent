"""Overlap CLI wait time for already frozen independent reviews, once the old transport exits.

No additional draws. Round zero has no review feedback. The normal runner
still produces the request, and its hash must equal the staged request.
Rounds 1 and 2 can only be submitted by the normal runner. SQL stays local.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse,json,re,time
from research.long4_contract import ROOT,LAYOUT
from research.natural3_bridge import exchange

TR=ROOT/"trial"
Q=TR/"queue2"
P=TR/"pipeline"
def stage():
    from research.long4_review import build_prompt,ARMS,save,read,keys
    assert len(list((TR/"review_inputs").glob("*.json")))==24
    P.mkdir()
    order=[]
    for k in keys():
        packet=read(TR/"review_inputs"/(k+".json"))["packet"]
        for a in ARMS:
            name=k+"_"+a+"0"
            if (Q/(name+".request")).exists():continue
            prompt=build_prompt(a,packet,[])
            save(P/(name+".request"),dict(prompt=prompt))
            order.append(name)
    save(P/"staged.json",order)
    print("staged",len(order))

def transport():
    # Only run after the previous CLI dispatcher has exited and its
    # temporary completion marker has been archived by the coordinator.
    if not (P/"retired.flag").is_file() or (Q/"done").exists():raise ValueError("not handed over")
    blank=TR/"empty"
    if not blank.is_dir() or list(blank.iterdir()):raise ValueError("expected blank directory")
    order=json.loads((P/"staged.json").read_bytes())
    def call(path):
        name=path.stem
        if path.is_symlink() or path.parent not in (P,Q):raise ValueError(name)
        if name[:3] not in LAYOUT or not re.fullmatch("[GRV][0-9]{2}_(self|redo|evidence|manager)[012]",name):
            raise ValueError(name)
        req=json.loads(path.read_bytes())
        if set(req)!={"prompt"} or len(req["prompt"])>90000 or not req["prompt"].startswith("You are checking a live data analysis."):
            raise ValueError(name)
        if path.parent==P and not name.endswith("0"):raise ValueError(name)
        if (Q/(name+".reply")).exists():raise ValueError("duplicate "+name)
        try:result=exchange(req["prompt"],blank)
        except Exception as ex:result=dict(answer=None,usage=None,errors=[type(ex).__name__])
        temp=Q/(name+".tmp")
        with temp.open("x",encoding="utf8") as f:json.dump(result,f,ensure_ascii=False)
        temp.rename(Q/(name+".reply"))
        print(name,"received" if result["answer"] else "failed",result.get("elapsed"),flush=True)
    sent=set()
    deadline=time.monotonic()+460
    with ThreadPoolExecutor(max_workers=8) as pool:
        active=[]
        while time.monotonic()<deadline and not (Q/"done").exists():
            for f in active.copy():
                if f.done():
                    active.remove(f)
                    f.result()
            if len(active)<8:
                paths=sorted(Q.glob("*.request"))+[P/(name+".request") for name in order]
                for path in paths:
                    name=path.stem
                    if name in sent or (Q/(name+".reply")).exists():continue
                    sent.add(name)
                    active.append(pool.submit(call,path))
                    deadline=time.monotonic()+460
                    if len(active)==8:break
            time.sleep(.25)
        for f in active:f.result()
    print("new calls",len(sent))
    if not (Q/"done").exists():raise RuntimeError("review still pending")
    for name in order:
        if (P/(name+".request")).read_bytes()!=(Q/(name+".request")).read_bytes():
            raise ValueError("mismatched review context")
    print("all staged prompts byte-identical")
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["stage","transport"])
    if p.parse_args().action=="stage":stage()
    else:transport()
