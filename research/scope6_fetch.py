"""Read only LongDS v1.1 public CSV inputs and fixed task files. No benchmark code execution."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
import subprocess,json,hashlib
from research.long4_fetch import REV
ROOT=Path(__file__).resolve().parents[2]/"work/scope6"
TASKS={"B":"business/goodbooks_10k/task1","R":"business/goodreads_books/task1","W":"geoscience/water-potability/task1"}
def fetch(job):
    f,p,rel=job
    if not p.resolve().is_relative_to((ROOT/"download").resolve()):raise ValueError(p)
    if p.exists():return
    p.parent.mkdir(exist_ok=True,parents=True)
    url=f"https://hf-mirror.com/datasets/zjunlp/LongDS/resolve/{REV}/"+quote(rel)
    tmp=p.with_suffix(p.suffix+".part")
    subprocess.run(["curl.exe","-fsSL","--proto","=https","--proto-redir","=https","--max-filesize","140000000",
                    "--connect-timeout","15","--max-time","150","--retry","2",url,"-o",str(tmp)],check=True)
    b=tmp.read_bytes()
    assert len(b)>20 and not b.lstrip().lower().startswith((b"<!doctype",b"<html",b"version https://git-lfs"))
    if p.suffix==".json":
        a=json.loads(b)
        assert len(a)>=8 and all(t["turn_id"]==i for i,t in enumerate(a[:8],1))
        view={f"{f}{i:02}":{k:x[k] for k in ("question","context")} for i,x in enumerate(a[:8],1)}
        (ROOT/"blind"/(f+".json")).write_text(json.dumps(view,indent=2,ensure_ascii=False),encoding="utf8")
    tmp.rename(p)
    p.with_suffix(p.suffix+".origin").write_text(json.dumps(dict(url=url,sha256=hashlib.sha256(b).hexdigest(),size=len(b))),encoding="utf8")
    print(f,p.name,len(b),flush=True)
def main():
    (ROOT/"blind").mkdir(exist_ok=True)
    c=json.loads((ROOT.parent/"long4/catalog.json").read_bytes())
    assert c["sha"]==REV
    paths={r["rfilename"] for r in c["siblings"]}
    jobs=[]
    for f,t in TASKS.items():
        jobs.append((f,ROOT/"download"/f/"task.json",f"task/longds_v1.1/{t}/task.json"))
    for f,t in TASKS.items():
        jobs.extend((f,ROOT/"download"/f/"data"/Path(p).name,p) for p in sorted(paths)
                    if p.startswith("data/longds/"+t+"/data/") and p.endswith(".csv"))
    assert all(p in paths for _,_,p in jobs) and len({p for _,p,_ in jobs})==11
    with ThreadPoolExecutor(5) as pool:list(pool.map(fetch,jobs))
if __name__=="__main__":main()
