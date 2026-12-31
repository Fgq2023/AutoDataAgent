"""Prospective one-shot SQL plans from a live Codex CLI transport. No grader imports."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse, csv, hashlib, json, re, shutil, time

from agent.core.orchestrator import Orchestrator
from agent.core.config import AgentConfig
from agent.core.task_spec import TaskSpec
from agent.planning.llm_planner import LLMPlanner
from agent.planning.replanner import Replanner
from agent.tools import REGISTRY
from agent.state.manager import StateManager
from agent.state.snapshots import digest
from research.natural3_bridge import MODEL

SOURCE = "0ca0cfcd7963d462a58776c7cf8a4c0c6d06f271b28b6ad49b91fb1633f53f63"
ALIAS = "C:/data/source.db"
TASKS = Path(__file__).with_name("natural3_tasks.json")
def read(p):return json.loads(p.read_bytes())
def save(p,obj):
    tmp=p.with_suffix(p.suffix+".part")
    with tmp.open("x",encoding="utf8") as f:
        json.dump(obj,f,ensure_ascii=False,indent=2)
    tmp.rename(p)
def tasks():
    cases=read(TASKS)
    return {f"{fam}{i+1:02d}":cases[fam]["scope"]+"\n"+cases[fam]["questions"][i]
            for i in range(8) for fam in "RGV"}
def request(folder,name,prompt):
    prefix=folder/name
    save(prefix.with_suffix(".request"),dict(prompt=prompt))
    reply=prefix.with_suffix(".reply")
    deadline=time.monotonic()+420
    while not reply.exists():
        if time.monotonic()>deadline or (folder/"stop").exists():
            raise TimeoutError("model bridge unavailable")
        time.sleep(.2)
    msg=read(reply)
    if not msg.get("answer") or msg.get("tools"):
        raise ValueError(f"transport failed for {name}")
    return msg

class CodexClient:
    is_live=True
    provider="codex-cli-chatgpt"
    model=MODEL
    base_url="codex exec"
    before_request=on_event=None
    def __init__(self,folder,sid):
        self.folder,self.session_id=folder,sid
        self.raw=None
    def complete(self,system,user):
        if self.before_request:self.before_request()
        packet=json.loads(user)
        packet["tools"]=[t for t in packet["tools"] if t["name"]=="sql_query"]
        db,=packet["data_sources"]
        path,db["path"]=db["path"],ALIAS
        prompt=("Return ONLY the requested planner JSON. Do not use any tools yourself, open files, "
                "or seek external information. An external executor will run your plan. "
                "Use the supplied source path literally. SQLite times are YYYY-MM-DD HH:MM:SS.\n"
                +system+"\n"+json.dumps(packet,ensure_ascii=False))
        msg=request(self.folder,self.session_id,prompt)
        if self.on_event:
            self.on_event("model_response",dict(model_requested=MODEL,usage=msg["usage"],elapsed=msg["elapsed"]))
        raw=re.sub(r"^\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60$","",msg["answer"].strip())
        self.raw=json.loads(raw)
        plan=json.loads(raw)
        for step in plan["steps"]:
            if step["tool"]!="sql_query" or step["args"]["source"]!=ALIAS:
                raise ValueError("only scoped SQL plans allowed")
            step["args"]["source"]=path
        return json.dumps(plan,ensure_ascii=False)

def capture(run):
    tr=read(run/"trace.json")
    return [x["payload"] for x in tr if x["event"] in ("verification","step_attempt_failed")]
def scalar(path):
    with path.open(encoding="utf-8-sig",newline="") as f:rows=list(csv.reader(f))
    if len(rows)!=2 or rows[0]!=["value"] or len(rows[1])!=1 or not re.fullmatch(r"-?\d+",rows[1][0]):
        raise ValueError("expected exactly one integer in value")
    return int(rows[1][0])

def one(root,folder,sid,goal):
    target=root/"first"/sid
    target.mkdir(parents=True,exist_ok=False)
    data=target/"input"
    data.mkdir()
    frozen=data/"source.db"
    shutil.copyfile(root/"source.db",frozen)
    if digest(frozen)!=SOURCE:raise ValueError("wrong source")
    client=CodexClient(folder,sid)
    cfg=AgentConfig(mode="llm",data_root=str(data),outputs_root=str(target/"runs"),
                    max_attempts=1,max_replans=0,run_timeout_s=495)
    agent=Orchestrator(planner=LLMPlanner(client),replanner=Replanner(),
                       registry={"sql_query":REGISTRY["sql_query"]},state_factory=StateManager.new_run,
                       config=cfg)
    task=TaskSpec(goal+"\n用 SQLite 只读查询交付 answer 表，恰好一行一列，列名 value，给出所求整数。无需绘图或解释。",sources=["source.db"],output_columns={"answer":["value"]})
    t=time.perf_counter()
    rec={"id":sid,"status":"planning_error","goal":goal,"source":SOURCE}
    try:
        result=agent.run(task)
        rec["status"]=result.status
        run=Path(result.run_dir)
        rec["trace"]=capture(run)
        if result.status=="finished":
            rec["status"]="invalid_output"
            art,=[a for a in result.artifacts if a["name"]=="answer" and a["valid"]]
            path=run/art["path"]
            if digest(path)!=art["sha256"]:raise ValueError("artifact changed")
            rec.update(value=scalar(path),status="finished",artifact_sha=art["sha256"])
    except Exception as e:
        rec["error"]=f"{type(e).__name__}: {e}"[:430]
    rec["plan"]=client.raw
    rec["elapsed"]=round(time.perf_counter()-t,3)
    if digest(frozen)!=SOURCE: raise ValueError("source mutated")
    save(target/"record.json",rec)
    print(sid,rec["status"],flush=True)
    return rec

def main():
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("--jobs",type=int,default=3)
    args=p.parse_args()
    root=args.root.resolve()
    cases=tasks()
    if len(cases)!=24 or digest(root/"source.db")!=SOURCE:raise ValueError("wrong batch")
    folder=root/"queue1"
    folder.mkdir(exist_ok=True)
    save(root/"lock.json",dict(model=MODEL,source=SOURCE,tasks=digest(TASKS),count=len(cases),
                                planner=digest(Path(__file__)),bridge=digest(Path(__file__).with_name("natural3_bridge.py"))))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        jobs=[pool.submit(one,root,folder,k,g) for k,g in cases.items()]
        results={r["id"]:r for j in jobs for r in [j.result()]}
    save(root/"first.json",{k:{"value":x["value"]} for k,x in results.items() if x["status"]=="finished"})
    (folder/"done").touch()
if __name__=="__main__":main()
