"""Live, forward-only LongDS turns in AutoDataAgent. No grader or reference files."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import json,re,shutil,sqlite3,threading,time
import duckdb
import pandas as pd
from agent.core.orchestrator import Orchestrator
from agent.core.config import AgentConfig
from agent.core.task_spec import TaskSpec
from agent.planning.llm_planner import LLMPlanner
from agent.planning.replanner import Replanner
from agent.tools.base import Tool,register,REGISTRY
from agent.tools.builtins._io import write_df_artifact
from agent.tools.table_codec import read_table
from agent.state.manager import StateManager
from research.natural3_live import read,save,digest,request,MODEL,capture
from research.long4_contract import ROOT,KEYS,cases,columns

TRIAL=ROOT/"trial"
INPUT=ROOT/"input"
ALIAS="C:/data/source.db"
GUIDE="""Use DuckDB 2.0 SQL on the registered tables. Each original CSV is a table named by its file stem.
Blanks are NULL, original text and numeric fields are preserved. The .db container has already been loaded for you.
No files, paths, extensions, browser or other tools. One SELECT/WITH (arbitrary CTEs, joins, windows, statistics, string functions etc.) per action.
prev_G01 etc. are actual earlier answer tables. Prior plans and results may be reused or recomputed freely. Keep the scope of prior requirements in mind.
The new turn includes an output column contract. Supply only those columns in that order with those names. Use exact spelling on entities and obey rounding and sort requirements.
Do not encode answers as constants. Only a JSON object, no code fences. No external tools of your own."""
def dump(x):return json.dumps(x,ensure_ascii=False,separators=(",",":"),allow_nan=False)
def decode(msg):
    return json.loads(re.sub(r"^\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60$","",msg["answer"].strip()))
def rows(df):
    return json.loads(df.to_json(orient="values",double_precision=15,force_ascii=False))

def query(path,sql,limit=100):
    start=time.perf_counter_ns()
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as src, closing(
        duckdb.connect(config={"enable_external_access":"false","threads":"2","memory_limit":"650MB",
                               "allow_unsigned_extensions":"false"})) as db:
        for (table,) in src.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            if not re.fullmatch(r"\w+",table):raise ValueError("unrecognized table name")
            db.register(table,pd.read_sql_query(f'SELECT * FROM "{table}"',src))
        db.execute("SET lock_configuration = true")
        stmts=db.extract_statements(sql)
        if len(stmts)!=1 or stmts[0].type!=duckdb.StatementType.SELECT:raise ValueError("one SELECT required")
        timer=threading.Timer(45,db.interrupt)
        timer.start()
        try:
            t=time.perf_counter_ns()
            res=db.execute(sql)
            cols=[x[0] for x in res.description]
            if len(set(cols))!=len(cols) or len(cols)>35:raise ValueError("ambiguous or excessive columns")
            raw=res.fetchmany(limit+1)
            if len(raw)>limit:raise ValueError("answer or probe exceeds row limit; aggregate or sample")
            df=pd.DataFrame.from_records(raw,columns=cols,coerce_float=True)
            sql_ns=time.perf_counter_ns()-t
        finally:timer.cancel()
    return df,dict(sql_ns=sql_ns,total_ns=time.perf_counter_ns()-start)

def probe(path,sql):
    try:
        df,t=query(path,sql)
        obs=dict(columns=list(df),rows=rows(df))
        if len(dump(obs))>7800:raise ValueError("aggregate probe output further")
        return dict(**obs,**t)
    except Exception as exc:
        return dict(error=str(exc)[:600])

@register
class LongQuery(Tool):
    name="long_query"
    description="Execute read-only DuckDB SQL on CSV tables and all previous answer tables."
    input_contract={"source":"provided container path","query":"one DuckDB SELECT or WITH","name":"answer"}
    output_contract={"kind":"dataframe","columns":"as specified"}
    required_args={"source":str,"query":str}
    semantic_rules=[{"name":"row_count_positive"}]
    def run(self,args,ctx):
        df,t=query(Path(args["source"]),args["query"])
        return [write_df_artifact(ctx.run_dir,"answer",df,**t)]

def materialize(f,path,history):
    start=time.perf_counter_ns()
    orig=INPUT/(f+".db")
    if digest(orig)!=read(INPUT/"manifest.json")["families"][f]["source"]:raise ValueError("source changed")
    shutil.copyfile(orig,path)
    with closing(sqlite3.connect(path)) as db:
        for item in history:
            if item["status"]!="finished":continue
            a=item["artifact"]
            file=TRIAL/a["path"]
            if digest(file)!=a["sha256"]:raise ValueError("changed prior artifact")
            df=read_table(file,a["meta"])
            if rows(df)!=item["rows"]:raise ValueError("prior result drift")
            name="prev_"+item["id"]
            df.to_sql(name,db,index=False)
            if rows(pd.read_sql_query(f'SELECT * FROM "{name}"',db))!=rows(df):
                raise ValueError("prior materialization changed")
    return time.perf_counter_ns()-start

def context(history,current,path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        tables={}
        for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            if table.startswith("prev_"):continue
            names=[c[1] for c in db.execute(f'PRAGMA table_info("{table}")')]
            types=[c[2] for c in db.execute(f'PRAGMA table_info("{table}")')]
            tables[table]=dict(schema=dict(zip(names,types)),n=db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0],
                               example=[str(v)[:110] if isinstance(v,str) else v for v in db.execute(f'SELECT * FROM "{table}" LIMIT 1').fetchone()])
    prev=[{k:r.get(k) for k in ("id","task","sql","status","rows")} for r in history]
    return dict(tables=tables,history=prev,current=current)

class Client:
    is_live=True
    provider="codex-cli-chatgpt"
    model=MODEL
    base_url="codex exec"
    before_request=on_event=None
    def __init__(self,k,path,packet):
        self.session_id=k
        self.path=path
        self.packet=packet
        self.attempts=[]
        self.sql=None
    def complete(self,system,user):
        if self.before_request:self.before_request()
        u=json.loads(user)
        if Path(u["data_sources"][0]["path"])!=self.path:raise ValueError("unbound input")
        tool,=[x for x in u["tools"] if x["name"]=="long_query"]
        name=self.session_id+"_p"+str(len(self.attempts))
        prompt=(system+"\n"+GUIDE+"\nUse one long_query step named answer with args.source='"+ALIAS+
                "'. Always use verify=[\"schema\",\"semantic\"]. You may first return {\"probe\":\"SQL\"} "
                "instead for a private data inspection. Up to three calls total, last call must be the final plan.\n"+
                dump(dict(tool=tool,**self.packet,attempt=len(self.attempts)+1,feedback=self.attempts)))
        msg=request(TRIAL/"queue1",name,prompt)
        if self.on_event:self.on_event("model_response",dict(usage=msg["usage"],name=name,elapsed=msg["elapsed"]))
        rec={"call":name}
        self.attempts.append(rec)
        raw=decode(msg)
        if "probe" in raw:
            rec.update(probe=raw["probe"],result=probe(self.path,raw["probe"]))
            raise ValueError("inspection")
        step,=raw["steps"]
        if (step["tool"]!="long_query" or step["output_name"]!="answer" or
            step["args"].get("name","answer")!="answer" or step["args"]["source"]!=ALIAS):
            raise ValueError("use long_query, correct source and output_name answer")
        self.sql=rec["sql"]=step["args"]["query"]
        step["args"]["source"]=str(self.path)
        return dump(raw)

def turn(k,task,history):
    dest=TRIAL/"first"/k
    data=dest/"input"
    data.mkdir(parents=True)
    db=data/"source.db"
    t=time.perf_counter_ns()
    elapsed=materialize(k[0],db,history)
    packet=context(history,dict(id=k,**task),db)
    save(dest/"packet.json",packet)
    orig=digest(db)
    client=Client(k,db,packet)
    rec=dict(id=k,task=task,source=orig,prepare_ns=elapsed,attempts=client.attempts,status="unanswered")
    for i in range(3):
        cfg=AgentConfig(mode="llm",data_root=str(data),outputs_root=str(dest/f"run{i}"),
                        max_attempts=1,max_replans=0,run_timeout_s=900)
        agent=Orchestrator(planner=LLMPlanner(client),replanner=Replanner(),registry={"long_query":REGISTRY["long_query"]},
                           state_factory=StateManager.new_run,config=cfg)
        spec=TaskSpec(task["context"]+"\n"+task["question"]+"\n"+task["layout"],sources=["source.db"],
                      output_columns={"answer":task["columns"]})
        try:
            result=agent.run(spec)
            run=Path(result.run_dir)
            checks=capture(run)
            if result.status!="finished":
                rec["status"]="execution_failed"
                raise ValueError(str(checks)[-750:])
            art,=[a for a in result.artifacts if a["name"]=="answer" and a["valid"]]
            p=run/art["path"]
            if digest(p)!=art["sha256"]:raise ValueError("bad artifact")
            with closing(sqlite3.connect((run/"state.db").resolve().as_uri()+"?mode=ro",uri=True)) as store:
                meta=json.loads(store.execute("SELECT meta FROM artifacts WHERE valid=1 AND artifact_id=?",
                                               (art["artifact_id"],)).fetchone()[0])
            if not meta.get("typed_identity") or meta["typed_identity"]!=art["typed_identity"]:
                raise ValueError("changed artifact identity")
            df=read_table(p,meta)
            if list(df)!=columns(k):raise ValueError("unexpected columns")
            rec.update(status="finished",sql=client.sql,rows=rows(df),checks=checks,
                       artifact=dict(path=p.relative_to(TRIAL).as_posix(),sha256=digest(p),meta=meta))
            break
        except Exception as exc:
            if len(client.attempts)!=i+1:raise
            if "probe" not in client.attempts[-1]:
                client.attempts[-1]["error"]=f"{type(exc).__name__}: {exc}"[:860].replace(str(db),ALIAS)
    if digest(db)!=orig:raise ValueError("source changed")
    rec["elapsed_ns"]=time.perf_counter_ns()-t
    save(dest/"record.json",rec)
    print(k,rec["status"],len(client.attempts),flush=True)
    return rec

def stream(f):
    tasks=read(INPUT/(f+".json"))
    history=[]
    for k in cases(f):history.append(turn(k,tasks[k],history))

def main():
    TRIAL.mkdir()
    for d in ("queue1","empty"):(TRIAL/d).mkdir()
    save(TRIAL/"lock.json",dict(model=MODEL,duckdb=duckdb.__version__,inputs=digest(INPUT/"manifest.json"),
             protocol=digest(ROOT/"protocol.md"),code=digest(Path(__file__)),
             layout=digest(Path(__file__).with_name("long4_contract.py"))))
    with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(stream,KEYS))
    (TRIAL/"queue1"/"done").touch()

if __name__=="__main__":main()
