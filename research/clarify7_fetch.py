"""Read public files only from the pinned LongDS catalog, without executing benchmark code."""
from research import scope6_fetch as base
from pathlib import Path
import json
from concurrent.futures import ThreadPoolExecutor

ROOT=Path(__file__).resolve().parents[2]/"work/clarify7"
TASKS={"F":"business/nyc_restaurants_data_food_ordering_and_delivery/task2",
       "D":"education/bi/task1","K":"community/kaggle-survey-2022/task1"}

def main():
    base.ROOT=ROOT
    (ROOT/"blind").mkdir(exist_ok=True)
    c=json.loads((ROOT.parent/"long4/catalog.json").read_bytes())
    assert c["sha"]==base.REV
    paths={r["rfilename"] for r in c["siblings"]}
    jobs=[]
    for f,t in TASKS.items():
        jobs.append((f,ROOT/"download"/f/"task.json",f"task/longds_v1.1/{t}/task.json"))
        jobs.extend((f,ROOT/"download"/f/"data"/Path(p).name,p) for p in sorted(paths)
                    if p.startswith("data/longds/"+t+"/data/") and p.endswith(".csv"))
    assert all(p in paths for _,_,p in jobs) and len(jobs)==6
    with ThreadPoolExecutor(6) as pool:list(pool.map(base.fetch,jobs))

if __name__=="__main__":main()
