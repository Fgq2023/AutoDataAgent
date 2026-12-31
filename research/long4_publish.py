"""Replay every blind replacement through native artifact validation, with no access to scores."""
from contextlib import closing
from pathlib import Path
import json,sqlite3,time
from agent.core.types import Step,TaskGraph
from agent.planning.base import BasePlanner
from research.long4_live import (TRIAL, AgentConfig,Orchestrator,TaskSpec,Replanner,
                                StateManager,REGISTRY,read,save,digest,capture,read_table,rows,columns)

class Selected(BasePlanner):
    label="long4-review-decision"
    def __init__(self,k,sql):
        self.k,self.sql=k,sql
    def plan(self,goal,ctx):
        step=Step("answer","Execute the blind reviewer's submitted SELECT","long_query",
                  args={"source":ctx.profiles[0].path,"name":"answer","query":self.sql},
                  output_name="answer",output_columns=columns(self.k),verify=["schema","semantic"])
        return TaskGraph(goal=goal,steps=[step])

def rerun(k,sql,location):
    source=TRIAL/"first"/k
    initial=read(source/"record.json")
    data=source/"input"
    if digest(data/"source.db")!=initial["source"]:raise ValueError("source changed")
    t0=time.perf_counter_ns()
    cfg=AgentConfig(mode="llm",data_root=str(data),outputs_root=str(location),
                    max_attempts=1,max_replans=0,run_timeout_s=180)
    agent=Orchestrator(planner=Selected(k,sql),replanner=Replanner(),
                       registry={"long_query":REGISTRY["long_query"]},state_factory=StateManager.new_run,config=cfg)
    task=initial["task"]
    res=agent.run(TaskSpec(task["context"]+"\n"+task["question"]+"\n"+task["layout"],
                      sources=["source.db"],output_columns={"answer":columns(k)}))
    run=Path(res.run_dir)
    if res.status!="finished":raise ValueError((k,capture(run)))
    art,=[a for a in res.artifacts if a["valid"] and a["name"]=="answer"]
    with closing(sqlite3.connect((run/"state.db").resolve().as_uri()+"?mode=ro",uri=True)) as store:
        meta=json.loads(store.execute("SELECT meta FROM artifacts WHERE valid=1 AND artifact_id=?",
                                           (art["artifact_id"],)).fetchone()[0])
    p=run/art["path"]
    if digest(p)!=art["sha256"] or art["typed_identity"]!=meta["typed_identity"]:
        raise ValueError("artifact identity mismatch")
    vals=rows(read_table(p,meta))
    return dict(id=k,rows=vals,artifact=str(p.relative_to(location)),checks=capture(run),
                sha256=digest(p),extra_native_ns=time.perf_counter_ns()-t0)

def main():
    if not (TRIAL/"queue2/done").exists():raise ValueError("reviews incomplete")
    files=list((TRIAL/"reviews").glob("*/*.json"))
    if len(files)!=96:raise ValueError("need all decisions")
    out=TRIAL/"replacement_runs"
    out.mkdir()
    log={}
    for path in sorted(files):
        rec=read(path)
        decision=rec["decisions"][-1]
        if decision.get("action")!="replace" or rec.get("rows") is None:continue
        pair=rec["arm"]+"_"+rec["id"]
        run=rerun(rec["id"],decision["sql"],out/pair)
        if run["rows"]!=rec["rows"]:raise ValueError(pair+" replay drift")
        log[pair]=run
    save(out/"index.json",log)
    print(f"{len(log)} decisions validated in independent native runs")
if __name__=="__main__":main()
