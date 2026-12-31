"""A smaller strong cache baseline for ordered LIMIT k: persist the final relation in a single pass.

Only applies to SELECT with a literal outer LIMIT, no offset, and explicit ORDER BY.
No invented downstream questions or modifications to benchmark answers. This measures
system cost and snapshot equivalence only, not whether an agent uses the result.
"""
from contextlib import closing
import json,re,statistics
import duckdb
from research.scope6_live import ROOT,T,ns,read,save,keys,query,core,ident
from research.scope6_cache import open_source,arm_lock
from research.long4_audit import same

def split(sql):
    from research.scope6_views import _parse
    m=re.search(r"\s+LIMIT\s+([0-9]+)\s*;?\s*$",sql,re.I)
    if not m:return None
    tree=_parse(sql)
    if not tree or not tree.args.get("order") or not tree.args.get("limit") or tree.args.get("offset"):return None
    return sql[:m.start()],int(m[1])

def single(db,stmt,k,dest):
    import pandas as pd
    t=ns()
    with closing(duckdb.connect(str(dest),config={"threads":2,"memory_limit":"1450MB",
        "allow_unsigned_extensions":"false"})) as con:
        base=ident(con.execute("SELECT current_database()").fetchone()[0])
        open_source(con,db)
        arm_lock(con)
        start=ns()
        assert len(con.extract_statements(stmt))==1
        con.execute(f"CREATE TABLE {base}.main.prior AS SELECT ROW_NUMBER() OVER () AS __position, * FROM (\n{stmt}\n) ordered_stage")
        built=ns()
        res=con.execute(f"SELECT * EXCLUDE (__position) FROM {base}.main.prior WHERE __position <= {k} ORDER BY __position")
        cols=[v[0] for v in res.description]
        frame=pd.DataFrame.from_records(res.fetchall(),columns=cols,coerce_float=True)
        n=con.execute(f"SELECT COUNT(*) FROM {base}.main.prior").fetchone()[0]
        con.execute(f"CHECKPOINT {base}")
    done=ns()
    return core.rows(frame),dict(total_ns=done-t,ctas_ns=built-start,flush_and_deliver_ns=done-built,rows=n,bytes=dest.stat().st_size)

def one(key,folder):
    root=T/"first"/key
    r=read(root/"record.json")
    trial=split(r.get("sql",""))
    if not trial:return None
    sql,n=trial
    db=root/"input/source.db"
    trials=[]
    for i in range(4):
        record={}
        dest=folder/(key+str(i)+".duckdb")
        for use in ([False,True] if i%2==0 else [True,False]):
            if use:
                val,c=single(db,sql,n,dest)
                record.update(c)
            else:
                df,clock=query(db,r["sql"])
                val=core.rows(df)
                record["base_ns"]=clock["total_ns"]
            record["same_cache" if use else "same_raw"]=same(val,r["rows"])
        # This is a measured read of the saved result, not another assertion of correctness.
        _,tm=query(dest,f"SELECT * EXCLUDE (__position) FROM prior WHERE __position <= {n} ORDER BY __position")
        record["read_ns"]=tm["total_ns"]
        trials.append(record)
    return dict(displayed=len(r["rows"]),limit=n,trials=trials,all_match=all(x["same_raw"] and x["same_cache"] for x in trials),
        median={s:statistics.median(x[s] for x in trials) for s in ("total_ns","base_ns","ctas_ns","flush_and_deliver_ns","read_ns","rows","bytes")})

def main():
    folder=ROOT/"frontier"
    folder.mkdir(exist_ok=True)
    out={}
    for k in keys():
        path=folder/(k+".json")
        if not (T/"first"/k/"record.json").exists():continue
        if not path.exists():save(path,one(k,folder))
        v=read(path)
        if v:out[k]=v
    print(len(out),"applies","replay mismatches",[k for k,v in out.items() if not v["all_match"]])
    if (T/"first/done").exists():
        (ROOT/"frontier.json").write_text(json.dumps(out,indent=2),encoding="utf8")
if __name__=="__main__":main()
