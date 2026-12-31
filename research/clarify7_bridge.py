"""Isolated prompt-only client for the prospective decision sensitivity experiment."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import sys,json,time,re
from research.natural3_bridge import exchange
ROOT=Path(__file__).resolve().parents[2]/"work/clarify7/trial"
def main(which):
    pattern,jobs,cap={"first":("p[012]",3,72),"review":("(?:air|self|manager|av)[012]",8,288)}[which]
    q=ROOT/which
    blank=ROOT/"empty"
    assert blank.is_dir() and not list(blank.iterdir())
    def handle(p):
        assert p.resolve().is_relative_to(q.resolve()) and not p.is_symlink()
        d=json.loads(p.read_bytes())
        assert set(d)=={"prompt"} and len(d["prompt"])<=290000 and "DuckDB 2.0" in d["prompt"]
        try:r=exchange(d["prompt"],blank)
        except Exception as e:r={"answer":None,"errors":[type(e).__name__]}
        tmp=p.with_suffix(".tmp")
        tmp.write_text(json.dumps(r,ensure_ascii=False),encoding="utf8")
        tmp.rename(p.with_suffix(".reply"))
        print(p.stem,r.get("elapsed"),bool(r["answer"]),flush=True)
    seen=set()
    futures=[]
    deadline=time.monotonic()+750
    with ThreadPoolExecutor(jobs) as ex:
        while time.monotonic()<deadline and len(seen)<cap:
            if (q/"done").exists() or (q/"stop").exists():break
            for p in sorted(q.glob("*.request")):
                if p in seen or p.with_suffix(".reply").exists():continue
                if not re.fullmatch("[FDK]0[1-8]_"+pattern,p.stem):continue
                seen.add(p)
                futures.append(ex.submit(handle,p))
                deadline=time.monotonic()+750
            for f in futures:
                if f.done():f.result()
            time.sleep(.25)
        for f in futures:f.result()
    print(len(seen),"calls",flush=True)
if __name__=="__main__":main(sys.argv[1])
