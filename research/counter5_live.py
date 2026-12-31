"""C5 initial stream, then independent solves on frozen histories. No referee imports."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3,sys,time
import pandas as pd
from agent.tools.table_codec import read_csv_source
from research import long4_live as core
from research import long4_fresh as redo
from research.long4_fetch import REV
from research.counter5_contract import ROOT,KEYS,LAYOUT,cases,columns,NOTES
from research.natural3_live import read,save,digest,MODEL

T=ROOT/"trial"
I=ROOT/"input"
GUIDE=core.GUIDE.replace("named by its file stem","with the alias in tables").replace("prev_G01","prev_E01")
def configure(dest=T):
    core.GUIDE=GUIDE
    core.ROOT,core.INPUT,core.TRIAL,core.KEYS,core.cases,core.columns=ROOT,I,dest,KEYS,cases,columns

def inputs():
    inv={}
    start=time.perf_counter_ns()
    I.mkdir()
    for f,alias in KEYS.items():
        src=ROOT/"download"/f
        view=read(ROOT/"blind"/(f+".json"))
        assert list(view)==cases(f) and len(view)==8
        csv,=(src/"data").glob("*.csv")
        task=read(src/"task.json.origin")
        orig=read(csv.with_suffix(".csv.origin"))
        assert all(REV in o["url"] and digest(p)==o["sha256"] for o,p in [(orig,csv),(task,src/"task.json")])
        db=I/(f+".db")
        frame=read_csv_source(csv)
        with closing(sqlite3.connect(db)) as con:
            frame.to_sql(alias,con,index=False)
            back=pd.read_sql_query(f'SELECT * FROM "{alias}"',con)
            pd.testing.assert_frame_equal(frame,back,check_dtype=False,check_exact=True)
        data={k:dict(**x,columns=columns(k),layout=NOTES.get(k,"")) for k,x in view.items()}
        save(I/(f+".json"),data)
        inv[f]=dict(source=digest(db),stream=digest(I/(f+".json")),csv=orig,task=task,rows=len(frame))
    save(I/"manifest.json",dict(families=inv,revision=REV,prepare_ns=time.perf_counter_ns()-start))

def keys():
    return [f"{f}{i:02d}" for i in range(1,9) for f in KEYS]

def main(fresh=False):
    dest=ROOT/"fresh" if fresh else T
    configure(dest)
    if not fresh:inputs()
    dest.mkdir()
    for d in ("queue1","empty"):(dest/d).mkdir()
    save(dest/"lock.json",dict(model=MODEL,duckdb=core.duckdb.__version__,inputs=digest(I/"manifest.json"),
         protocol=digest(ROOT/"protocol.md"),selection=digest(ROOT/"selection.md"),fresh=fresh,
         scripts={p.name:digest(p) for p in map(Path,[__file__,core.__file__,redo.__file__,
                Path(__file__).with_name("counter5_contract.py"),Path(__file__).with_name("counter5_transport.py")])}))
    if fresh:
        redo.ORIGINAL,redo.FRESH,redo.cases=T,dest,cases
        with ThreadPoolExecutor(max_workers=5) as pool:list(pool.map(redo.rerun_one,keys()))
    else:
        with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(core.stream,KEYS))
    (dest/"queue1/done").touch()
if __name__=="__main__":main("fresh" in sys.argv)
