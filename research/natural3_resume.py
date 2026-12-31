"""Resume an interrupted blind review, preserving every successful response by call ID."""
from pathlib import Path
import shutil,sys
from research import natural3_review as review
from research.natural3_live import digest, read, save

def resume(old,new):
    if not (old/"queue2"/"done").exists(): raise ValueError("wait for previous runner to close")
    lock=read(old/"review_lock.json")
    if lock["script"]!=digest(Path(review.__file__)) or lock["inputs"]!=digest(old/"review_input.json"):
        raise ValueError("review conditions changed")
    new.mkdir()
    (new/"empty").mkdir()
    (new/"queue2").mkdir()
    for f in ("source.db","review_input.json","review_lock.json"):
        shutil.copyfile(old/f,new/f)
    if digest(new/"source.db")!=lock["source"]: raise ValueError("source changed")
    schema,records=review.prepare(old)
    if read(new/"review_input.json")!=dict(schema=schema,records=records):
        raise ValueError("review inputs changed")
    carried=[]
    retries=[]
    for p in sorted((old/"queue2").glob("*.reply")):
        msg=read(p)
        if msg.get("answer") is not None:
            if not p.stem.endswith("1"):raise ValueError("retain second-turn probe timing when resuming")
            shutil.copyfile(p,new/"queue2"/p.name)
            carried.append(p.stem)
        elif msg.get("errors")==["TimeoutExpired"] and not msg.get("usage"):
            retries.append(p.stem)
        else:raise ValueError("refusing to retry model errors")
    save(new/"resume.json",dict(retained=carried,transport_timeouts=retries))
    for a in review.ARMS:(new/"reviews"/a).mkdir(parents=True)
    with review.ThreadPoolExecutor(max_workers=3) as pool:
        jobs=[]
        for i,group in enumerate(review.make_groups(records)):
            order=list(review.ARMS)
            for a in order[i%3:]+order[:i%3]:
                jobs.append(pool.submit(review.run_group,new,group,a,schema,records))
        for j in jobs:j.result()
    (new/"queue2"/"done").touch()
    if digest(new/"source.db")!=lock["source"]:raise ValueError("source changed")
    for k in carried:
        f="queue2/"+k+".request"
        if digest(old/f)!=digest(new/f):raise ValueError("carried call had different context")

if __name__=="__main__":resume(*(Path(x).resolve() for x in sys.argv[1:3]))
