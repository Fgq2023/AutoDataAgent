"""Isolated prompt transport only. No data operations or SQL here."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json,re,time,sys
from research.natural3_bridge import exchange

MODES={"first":("trial/queue1","p[012]",3,72),"fresh":("fresh/queue1","p[012]",5,72),
       "review":("trial/queue2","(?:check[01]|(?:plain|self|manager|evidence)[012])",8,336)}
def main(mode):
    route,pattern,workers,cap=MODES[mode]
    root=Path(__file__).resolve().parents[2]/"work/counter5"/route
    blank=root.parent/"empty"
    if not blank.is_dir() or list(blank.iterdir()):raise ValueError("expected blank directory")
    def dispatch(path):
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):raise ValueError(path)
        req=json.loads(path.read_bytes())
        prompt=req["prompt"]
        if set(req)!={"prompt"} or len(prompt)>135000 or "Use DuckDB 2.0 SQL" not in prompt:
            raise ValueError("unexpected request")
        try:msg=exchange(prompt,blank)
        except Exception as exc:msg=dict(answer=None,usage=None,errors=[type(exc).__name__])
        temp=path.with_suffix(".tmp")
        temp.write_text(json.dumps(msg,ensure_ascii=False),encoding="utf8")
        temp.rename(path.with_suffix(".reply"))
        print(path.stem,"ok" if msg.get("answer") else "unavailable",msg.get("elapsed"),flush=True)
    seen=set()
    deadline=time.monotonic()+470
    jobs=[]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while time.monotonic()<deadline and len(seen)<cap:
            if (root/"done").exists() or (root/"stop").exists():break
            for p in sorted(root.glob("*.request")):
                if p in seen or p.with_suffix(".reply").exists():continue
                if not re.fullmatch(r"[EQU]0[1-8]_"+pattern,p.stem):continue
                seen.add(p)
                jobs.append(pool.submit(dispatch,p))
                deadline=time.monotonic()+470
            for job in jobs:
                if job.done():job.result()
            time.sleep(.25)
    print(mode,"calls",len(seen),flush=True)
if __name__=="__main__":main(sys.argv[1])
