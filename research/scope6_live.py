"""C6 prospective raw AutoDataAgent streams; no gold, cache, or grading imports."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager,closing
import csv,threading,time,re,shutil
from pathlib import Path
import duckdb,pandas as pd
from research import long4_live as core
from research.natural3_live import read,save,digest,MODEL,request
from research.scope6_contract import ROOT,KEYS,columns,cases,NOTES
from research.long4_fetch import REV

T=ROOT/"trial"
I=ROOT/"input"
ns=time.perf_counter_ns
GUIDE="""Use DuckDB 2.0 SELECT/WITH on the registered tables only. Blanks are NULL. Raw tables are named for each CSV file stem. The physical rowid on each raw table starts at zero in CSV order. Where required in the user's loading instructions, malformed CSV lines are already skipped. No other cleaning has been done. Use exact schema names. CTEs, windows, joins and statistics are supported. prev_B01 etc are actual earlier submitted tables. You can reuse or recompute from scratch using the full previous context, plans, and results. Follow the business requirements across turns. Output only the required columns in the order and spelling given. No fabricated or hardcoded answers. No external tools, files or browsing. Return just JSON, no fences."""
def keys():return [f"{f}{i:02d}" for i in range(1,9) for f in KEYS]
def ident(x):return '"'+x.replace('"','""')+'"'
def lit(x):return "'"+str(x).replace("'","''")+"'"

def prepare(f):
    folder=ROOT/"download"/f
    origin=read(folder/"task.json.origin")
    assert REV in origin["url"] and digest(folder/"task.json")==origin["sha256"]
    view=read(ROOT/"blind"/(f+".json"))
    assert list(view)==cases(f)
    data={k:dict(**x,columns=columns(k),layout=NOTES.get(k,"")) for k,x in view.items()}
    stream=I/(f+".json")
    if stream.exists():assert read(stream)==data
    else:save(stream,data)
    db=I/(f+".db")
    tables={}
    t=ns()
    with closing(duckdb.connect(str(db),config={"threads":1})) as con:
        for p in sorted((folder/"data").glob("*.csv")):
            o=read(p.with_suffix(".csv.origin"))
            assert digest(p)==o["sha256"] and REV in o["url"]
            name=p.stem
            with p.open(encoding="utf-8-sig",newline="") as h:
                src=csv.reader(h)
                header=next(src)
                bad=[]
                n=0
                for j,row in enumerate(src,2):
                    if len(row)==len(header):n+=1
                    else:bad.append(j)
            assert not bad or (f=="R" and bad==[3350,4704,5879,8981])
            # Parse quoted fields faithfully. Preserve ISBNs, publication dates, and identifiers with leading zeros.
            types={col:"VARCHAR" for col in header if col.lower() in ("isbn","isbn13","publication_date","date_added","show_id")}
            opts=f",types={types}" if types else ""
            sql=f"""CREATE TABLE {ident(name)} AS SELECT * FROM read_csv({lit(p)},header=true,
               delim=',',quote='"',escape='"',auto_detect=true,sample_size=-1,parallel=false,
               ignore_errors={'true' if bad else 'false'},nullstr='',allow_quoted_nulls=true{opts})"""
            if bad:
                # R01 specifies skip malformed. Check arity with csv.reader, retaining every valid row.
                with p.open(encoding="utf-8-sig",newline="") as h:
                    src=csv.reader(h)
                    next(src)
                    frame=pd.DataFrame([r for r in src if len(r)==len(header)],columns=header)
                for col in header:
                    if col.strip() in ("bookID","average_rating","num_pages","ratings_count","text_reviews_count"):
                        frame[col]=pd.to_numeric(frame[col],errors="raise")
                    else:frame[col]=frame[col].replace("",None)
                con.register("source",frame)
                con.execute(f"CREATE TABLE {ident(name)} AS SELECT * FROM source")
                con.unregister("source")
            else:con.execute(sql)
            count=con.execute(f"SELECT count(*) FROM {ident(name)}").fetchone()[0]
            cols=[r[0] for r in con.execute("describe "+ident(name)).fetchall()]
            assert count==n and cols==header,(f,name,n,count,cols,header)
            tables[name]=dict(rows=n,omitted_malformed=bad,sha256=o["sha256"])
        assert len(tables)==(6 if f=="B" else 1)
    save(I/(f+".manifest.json"),dict(tables=tables,source=digest(db),stream=digest(I/(f+".json")),task=origin,ns=ns()-t))

@contextmanager
def database(path,banks=()):
    with closing(duckdb.connect(str(path),read_only=True,config={"threads":2,"memory_limit":"1450MB",
            "allow_unsigned_extensions":"false"})) as con:
        for alias,p in banks:
            assert re.fullmatch(r"\w+",alias)
            con.execute(f"ATTACH {lit(p)} AS {alias} (READ_ONLY)")
            for name, in con.execute("SELECT table_name FROM information_schema.tables WHERE table_catalog=?",[alias]).fetchall():
                con.execute(f"CREATE TEMP VIEW {ident(name)} AS SELECT * FROM {alias}.main.{ident(name)}")
        con.execute("SET enable_external_access=false")
        con.execute("SET lock_configuration=true")
        yield con

def run_sql(con,sql,limit=300):
    stmts=con.extract_statements(sql)
    if len(stmts)!=1 or stmts[0].type!=duckdb.StatementType.SELECT:raise ValueError("one SELECT required")
    timer=threading.Timer(60,con.interrupt)
    timer.start()
    try:
        begin=ns()
        res=con.execute(sql)
        cols=[x[0] for x in res.description]
        if len(set(cols))!=len(cols) or len(cols)>50:raise ValueError("ambiguous columns or contract too wide")
        raw=res.fetchmany(limit+1)
        if len(raw)>limit:raise ValueError("over 300 output rows, use requested summaries")
        return pd.DataFrame.from_records(raw,columns=cols,coerce_float=True),ns()-begin
    finally:timer.cancel()

def query(path,sql,limit=300,banks=()):
    start=ns()
    with database(path,banks) as con:
        opened=ns()-start
        frame,elapsed=run_sql(con,sql,limit)
    return frame,dict(sql_ns=elapsed,open_ns=opened,total_ns=ns()-start)

def materialize(f,path,history):
    t=ns()
    orig=I/(f+".db")
    assert digest(orig)==read(I/(f+".manifest.json"))["source"]
    shutil.copyfile(orig,path)
    with closing(duckdb.connect(str(path))) as db:
        for h in history:
            if h["status"]!="finished":continue
            a=h["artifact"]
            file=T/a["path"]
            assert digest(file)==a["sha256"]
            df=core.read_table(file,a["meta"])
            assert core.rows(df)==h["rows"]
            name="prev_"+h["id"]
            db.register("to_save",df)
            db.execute(f"CREATE TABLE {name} AS SELECT * FROM to_save")
            db.unregister("to_save")
            assert core.rows(db.sql(f"SELECT * FROM {name}").df())==h["rows"]
    return ns()-t

def context(history,current,path):
    tables={}
    with database(path) as db:
        for table, in db.execute("SHOW TABLES").fetchall():
            if table.startswith("prev_"):continue
            desc=db.execute("DESCRIBE "+ident(table)).fetchall()
            tables[table]=dict(schema={r[0]:r[1] for r in desc},
                 n=db.execute("SELECT COUNT(*) FROM "+ident(table)).fetchone()[0],
                 example=[str(x)[:105] if type(x) not in (int,float,type(None)) else x for x in db.execute("SELECT * FROM "+ident(table)+" LIMIT 1").fetchone()])
    return dict(tables=tables,history=[{n:h.get(n) for n in ("id","task","sql","status","rows")} for h in history],current=current)

def dispatch(unused,name,prompt):
    return request(T/"first",name,prompt)

def configure():
    from agent.core import context as profiles
    previous=profiles._profile_sqlite
    def native(path):
        if not path.resolve().is_relative_to(T.resolve()):return previous(path)
        tables={}
        with database(path) as db:
            for name, in db.execute("SHOW TABLES").fetchall():
                schema=[dict(name=r[0],dtype=r[1]) for r in db.execute("DESCRIBE "+ident(name)).fetchall()]
                tables[name]=dict(columns=schema,n_rows=db.execute("SELECT COUNT(*) FROM "+ident(name)).fetchone()[0])
        return profiles.DataProfile(name=path.stem,path=str(path.resolve()),kind="duckdb",schema={"tables":tables})
    profiles._profile_sqlite=native
    core.ROOT,core.TRIAL,core.INPUT,core.KEYS,core.cases,core.columns=ROOT,T,I,KEYS,cases,columns
    core.materialize,core.context,core.query,core.GUIDE,core.request=materialize,context,query,GUIDE,dispatch

def main():
    configure()
    T.mkdir()
    for d in ("empty","first"):(T/d).mkdir()
    save(T/"lock.json",dict(model=MODEL,duckdb=duckdb.__version__,protocol=digest(ROOT/"protocol.md"),selection=digest(ROOT/"selection.md"),
        scripts={p.name:digest(p) for p in (Path(__file__),Path(core.__file__),Path(__file__).with_name("scope6_contract.py"),
                    Path(__file__).with_name("scope6_bridge.py"))},inputs={f:digest(I/(f+".manifest.json")) for f in KEYS}))
    with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(core.stream,KEYS))
    (T/"first/done").touch()
if __name__=="__main__":main()
