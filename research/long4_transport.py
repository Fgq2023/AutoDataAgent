"""Prompt-only bridge for blind reviews, separate from SQL and grading."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json,re,time
from research.natural3_bridge import exchange
from research.long4_contract import ROOT,LAYOUT

def main():
    root=ROOT/"trial"/"queue2"
    blank=root.parent/"empty"
    if not blank.is_dir() or list(blank.iterdir()):raise ValueError("expected blank directory")
    def dispatch(path):
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):raise ValueError(path)
        req=json.loads(path.read_bytes())
        prompt=req["prompt"]
        if set(req)!={"prompt"} or len(prompt)>90000 or not prompt.startswith("You are checking a live data analysis."):
            raise ValueError("bad review prompt")
        started=time.monotonic()
        try:response=exchange(prompt,blank)
        except Exception as exc:response=dict(answer=None,usage=None,errors=[type(exc).__name__])
        temp=path.with_suffix(".tmp")
        temp.write_text(json.dumps(response,ensure_ascii=False),encoding="utf8")
        temp.rename(path.with_suffix(".reply"))
        print(path.stem,"received" if response.get("answer") else "unavailable",
              round(time.monotonic()-started,2),flush=True)
    seen=set()
    deadline=time.monotonic()+330
    jobs=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        while time.monotonic()<deadline and len(seen)<24*4*3:
            if (root/"done").exists() or (root/"stop").exists():break
            for p in sorted(root.glob("*.request")):
                if p in seen or p.with_suffix(".reply").exists():continue
                if p.stem[:3] not in LAYOUT or not re.fullmatch(r"[GRV]\d\d_(self|redo|manager|evidence)[012]",p.stem):continue
                seen.add(p)
                jobs.append(pool.submit(dispatch,p))
                deadline=time.monotonic()+330
            for job in jobs:
                if job.done():job.result()
            time.sleep(.25)
    print("review calls",len(seen),flush=True)
if __name__=="__main__":main()
