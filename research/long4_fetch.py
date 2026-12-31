"""Download only allowlisted public non-competition material for this LongDS pilot."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote
import argparse, hashlib, json, subprocess, tempfile

REV="6b448459c333ecc050a2e89fcc65c0e044d763ac"
BASE=Path(__file__).resolve().parents[2]/"work/long4"
TASKS={"lang":"community/github_programming_languages_data/task1",
       **{f"video{i}":f"business/netflix_movies_and_tv_shows/task{i}" for i in range(1,5)},
       **{f"food{i}":f"business/nyc_restaurants_data_food_ordering_and_delivery/task{i}" for i in range(1,4)},
       **{f"rank{i}":f"education/world_university_rankings/task{i}" for i in range(1,4)}}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def fetch(job):
    name,remote=job
    file=BASE/"download"/name
    file.parent.mkdir(parents=True,exist_ok=True)
    if file.exists():return
    if not file.resolve().is_relative_to((BASE/"download").resolve()):raise ValueError(name)
    tmp=file.with_suffix(".part")
    for url in [f"https://hf-mirror.com/datasets/zjunlp/LongDS/resolve/{REV}/",
                "https://hf-mirror.com/datasets/zjunlp/LongDS/resolve/main/"]:
        proc=subprocess.run(["curl.exe","--proto","=https","--proto-redir","=https","-fsSL","--max-filesize",
            "32000000","--connect-timeout","12","--max-time","50","--retry","1",url+quote(remote),"-o",str(tmp)],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        if not proc.returncode and tmp.exists() and tmp.stat().st_size>20:
            data=tmp.read_bytes()
            if data.lstrip().lower().startswith((b"<!doctype",b"<html",b"version https://git-lfs")):continue
            if name.endswith(".json"):json.loads(data)
            tmp.rename(file)
            file.with_suffix(file.suffix+".origin").write_text(json.dumps(dict(
                url=url+quote(remote),path=remote,sha256=sha(file),size=file.stat().st_size),indent=2),encoding="utf8")
            print(name,file.stat().st_size,"pin" if REV in url else "main",flush=True)
            return
    print("Unavailable",name,proc.stderr.decode(errors="replace")[:170],flush=True)
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("choice",nargs="+",choices=["index",*TASKS])
    parser.add_argument("--inputs",action="store_true")
    parser.add_argument("--references",action="store_true")
    opt=parser.parse_args()
    catalog=json.loads((BASE/"catalog.json").read_bytes())
    if catalog["sha"]!=REV:raise ValueError("different LongDS revision")
    paths={v["rfilename"] for v in catalog["siblings"]}
    jobs=[]
    for key in opt.choice:
        if key=="index":
            jobs.extend([("README.md","README.md"),("lite.json","task/longds_v1.1/task_list_lite.json")])
        elif opt.inputs:
            prefix=f"data/longds/{TASKS[key]}/data/"
            jobs.extend((key+"/data/"+p[len(prefix):],p) for p in sorted(paths)
                        if p.startswith(prefix) and p.endswith(".csv"))
        else:
            for f in (["task.py"] if opt.references else ["task.json","metadata.json"]):
                jobs.append((key+"/"+f,f"task/longds_v1.1/{TASKS[key]}/{f}"))
    if not jobs or not all(p in paths for _,p in jobs):raise ValueError("not in catalog")
    with ThreadPoolExecutor(max_workers=5) as pool:list(pool.map(fetch,jobs))
