"""Build blind question streams and original typed file projections. Never execute reference code."""
from pathlib import Path
from contextlib import closing
from time import perf_counter_ns
import sqlite3,json
import pandas as pd
from agent.tools.table_codec import read_csv_source
from research.long4_contract import ROOT,KEYS,cases,columns,NOTES
from research.natural3_live import read,save,digest
from research.long4_fetch import REV

def main():
    start=perf_counter_ns()
    dest=ROOT/"input"
    dest.mkdir()
    inv={}
    for f,name in KEYS.items():
        src=ROOT/"download"/name
        path=dest/(f+".db")
        tasks=read(src/"task.json")
        data={}
        for k in cases(f):
            x=tasks[int(k[1:])-1]
            assert x["turn_id"]==int(k[1:])
            data[k]=dict(context=x["context"],question=x["question"],columns=columns(k),layout=NOTES.get(k,""))
        save(dest/(f+".json"),data)
        manifest={}
        with closing(sqlite3.connect(path)) as db:
            for p in sorted((src/"data").rglob("*.csv")):
                origin=read(p.with_suffix(".csv.origin"))
                if origin["sha256"]!=digest(p) or REV not in origin["url"]:raise ValueError(p)
                frame=read_csv_source(p)
                frame.to_sql(p.stem,db,index=False,if_exists="fail")
                back=pd.read_sql_query(f'SELECT * FROM "{p.stem}"',db)
                pd.testing.assert_frame_equal(frame,back,check_dtype=False,check_exact=True)
                manifest[p.stem]=dict(path=origin["path"],sha256=origin["sha256"],rows=len(frame))
        q=read(src/"task.json.origin")
        if q["sha256"]!=digest(src/"task.json") or REV not in q["url"]:raise ValueError(name)
        inv[f]=dict(source=digest(path),task=q,inputs=manifest,stream=digest(dest/(f+".json")))
    save(dest/"manifest.json",dict(revision=REV,families=inv,prepare_ns=perf_counter_ns()-start))
if __name__=="__main__":main()
