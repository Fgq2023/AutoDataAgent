"""Materialize three unseen LongDS streams and a query-only view for output typing."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
from research import long4_fetch as old

ROOT=Path(__file__).resolve().parents[2]/"work/counter5"
TASKS={"E":"geoscience/global-data-on-sustainable-energy/task1",
       "Q":"geoscience/marmara-region-earthquakes-apr-2324-2025/task1",
       "U":"business/my_uber_drivers/task1"}
def main():
    catalog=json.loads((ROOT.parent/"long4/catalog.json").read_bytes())
    assert catalog["sha"]==old.REV
    paths={x["rfilename"] for x in catalog["siblings"]}
    jobs=[]
    for k,t in TASKS.items():
        prefix=f"data/longds/{t}/data/"
        files=[p for p in paths if p.startswith(prefix) and p.endswith(".csv")]
        assert len(files)==1
        jobs.extend([(k+"/data/"+Path(files[0]).name,files[0]),(k+"/task.json",f"task/longds_v1.1/{t}/task.json")])
    assert all(p in paths for _,p in jobs)
    old.BASE=ROOT
    with ThreadPoolExecutor(max_workers=5) as pool:list(pool.map(old.fetch,jobs))
    (ROOT/"blind").mkdir(exist_ok=True)
    for k in TASKS:
        tasks=json.loads((ROOT/"download"/k/"task.json").read_bytes())
        assert len(tasks)>=8
        view={f"{k}{i:02}":{name:x.get(name,"") for name in ("question","context")} for i,x in enumerate(tasks[:8],1)}
        (ROOT/"blind"/f"{k}.json").write_text(json.dumps(view,ensure_ascii=False,indent=2),encoding="utf8")
        print(k,len(tasks))
if __name__=="__main__":main()
