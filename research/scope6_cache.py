"""Materialize complete stage results and named cut alternatives. Never overwrite a delivered result."""
import hashlib,re,time,threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import duckdb
from research.scope6_live import T,I,KEYS,ns,read,save,digest,lit,ident,cases,keys,run_sql
from research.scope6_views import _prefixes,views,signals
BANK=T/"banks"

def arm_lock(db):
    db.execute("SET enable_external_access=false")
    db.execute("SET lock_configuration=true")

def open_source(db,path):
    db.execute(f"ATTACH {lit(path)} AS rawdb (READ_ONLY)")
    db.execute("USE rawdb")

def common(sql,replacements):
    """Use a stored upstream expression only for a byte-identical leading WITH prefix."""
    try:spans=_prefixes(sql)
    except Exception:return sql
    edits=[]
    for l,r,n in spans:
        name=replacements.get(sql[:n])
        if name:edits.append((l,r,name))
    for l,r,name in reversed(edits):
        sql=sql[:l]+"SELECT * FROM "+ident(name)+sql[r:]
    return sql

def build(k):
    base=T/"first"/k
    record=read(base/"record.json")
    assert digest(base/"input/source.db")==record["source"]
    path=BANK/(k+".duckdb")
    assert not path.exists()
    begin=ns()
    sql=record.get("sql","")
    sig=signals(sql) if sql else dict(truncated=False,markers=[],history=[])
    plan=views(sql) if sql else []
    parse=ns()-begin
    start=ns()
    items=[]
    reused={}
    with closing(duckdb.connect(str(path),config={"threads":2,"memory_limit":"1600MB",
            "allow_unsigned_extensions":"false"})) as con:
        dest=ident(con.execute("SELECT current_database()").fetchone()[0])
        open_source(con,base/"input/source.db")
        arm_lock(con)
        setup=ns()-start
        for v in plan:
            name="full_"+k+"_"+v["name"]
            s=v["sql"]
            t=ns()
            item=dict(table=name,kind=v["kind"],limited=v["limited"],sql=s)
            short=common(s,reused)
            item.update(upstream_reuse=short!=s)
            timer=threading.Timer(75,con.interrupt)
            timer.start()
            try:
                # CTAS persists every row, not a preview. Scope relaxation is separate from CTEs.
                for statement in dict.fromkeys([short,s]):
                    expr=con.extract_statements(statement)
                    if len(expr)!=1 or expr[0].type!=duckdb.StatementType.SELECT:raise ValueError("unsafe view")
                    try:
                        con.execute(f"CREATE TABLE {dest}.main.{ident(name)} AS "+statement)
                        break
                    except Exception as e:
                        if statement==s:raise
                        item["fallback"]=str(e)[:250]
                con.execute(f"CREATE TEMP VIEW {ident(name)} AS SELECT * FROM {dest}.main.{ident(name)}")
                cols=[r[0] for r in con.execute("DESCRIBE "+ident(name)).fetchall()]
                n=con.execute("SELECT COUNT(*) FROM "+ident(name)).fetchone()[0]
                item.update(rows=n,columns=cols,executed=statement)
                if v["kind"]=="cte" and "\nSELECT * FROM " in s:
                    reused[s.rsplit("\nSELECT * FROM ",1)[0]]=name
            except Exception as exc:item["error"]=str(exc)[:440]
            finally:timer.cancel()
            item["build_ns"]=ns()-t
            items.append(item)
        t=ns()
        con.execute("CHECKPOINT "+dest)
    flush=ns()-t
    total=ns()-begin
    result=dict(id=k,source=record["source"],signals=sig,items=items,rows=len(record.get("rows",[])),
            parse_ns=parse,setup_ns=setup,flush_ns=flush,total_ns=total,bytes=path.stat().st_size,sha256=digest(path))
    save(BANK/(k+".json"),result)
    print(k,len(items),sum("error" in x for x in items),path.stat().st_size,flush=True)
    return result

def paths_for(k,current):
    return cases(k[0])[:int(k[1:])-(0 if current else 1)]
def ledger(k,current=True):
    """Summaries for every role. Count coverage of each stored relation, never certify the requested intent."""
    result={}
    for j in paths_for(k,current):
        m=read(BANK/(j+".json"))
        result[j]=dict(result_rows=m["rows"],**m["signals"],materializations=[
            [x["table"],x["kind"],x["limited"],x.get("rows"),",".join(x.get("columns",[]))] for x in m["items"] if "error" not in x],
            unavailable=[x["table"] for x in m["items"] if "error" in x])
    return result

def route(k,summaries):
    prior={j for j,x in summaries.items() if j!=k and x["truncated"]}
    used={s[5:].upper() for s in summaries[k]["history"] if s.lower().startswith("prev_")}
    return dict(prior=sorted(prior),direct=sorted(used & prior),referenced=sorted(used),
                conservative=bool(prior),targeted=bool(used & prior))

def lookup(path,sql,ids):
    """One isolated database for each read. Access to full source and prior/current persisted results."""
    t=ns()
    with closing(duckdb.connect(":memory:",config={"threads":2,"memory_limit":"1450MB",
                    "allow_unsigned_extensions":"false"})) as con:
        open_source(con,path)
        base_ns=ns()-t
        b=ns()
        for k in ids:
            p=BANK/(k+".duckdb")
            db="bank"+k
            con.execute(f"ATTACH {lit(p)} AS {db} (READ_ONLY)")
            for name, in con.execute("SELECT table_name FROM information_schema.tables WHERE table_catalog=?",[db]).fetchall():
                con.execute(f"CREATE TEMP VIEW {ident(name)} AS SELECT * FROM {db}.main.{ident(name)}")
        attach=ns()-b
        arm_lock(con)
        df,sql_ns=run_sql(con,sql)
    return df,dict(base_ns=base_ns,attach_ns=attach,sql_ns=sql_ns,total_ns=ns()-t)

def main():
    BANK.mkdir(exist_ok=True)
    if not (BANK/"lock.json").exists():
        save(BANK/"lock.json",{p.name:digest(p) for p in (Path(__file__),Path(__file__).with_name("scope6_views.py"))})
    pending=[k for k in keys() if not (BANK/(k+".json")).exists()]
    with ThreadPoolExecutor(2) as ex:
        jobs=[]
        while pending:
            for k in pending.copy():
                if (T/"first"/k/"record.json").exists():
                    jobs.append(ex.submit(build,k))
                    pending.remove(k)
            for j in jobs:
                if j.done():j.result()
            if pending:time.sleep(.5)
        for j in jobs:j.result()
if __name__=="__main__":main()
