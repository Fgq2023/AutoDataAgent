"""Offline replay and scoring of the recorded natural3 pilot. No model calls."""
from pathlib import Path
from contextlib import closing
from collections import Counter
import argparse, csv, json, sqlite3
from research import natural3_keys_r, natural3_keys_g, natural3_keys_v
from research.natural3_grade import score, reference
from research.natural3_live import read, digest, SOURCE, ALIAS, TASKS, tasks, scalar
from research.natural3_review import ARMS, execute, prepare, parse, make_groups, database
from research import natural3_review as protocol

def require(condition,desc):
    if not condition: raise ValueError(desc)

def usages(paths):
    total=Counter()
    for path in paths:
        r=read(path)
        total["calls"]+=1
        total["replies"]+=int(bool(r.get("answer")))
        if r.get("usage") is None:total["unmetered"]+=1
        else:total.update(r["usage"])
        if r.get("elapsed") is not None:total["seconds_sum"]+=r["elapsed"]
    total["uncached_input"]=total["input_tokens"]-total["cached_input_tokens"] if "input_tokens" in total else None
    total["seconds_sum"]=round(total["seconds_sum"],3) if "seconds_sum" in total else None
    return dict(total)

def compare(gold,initial,result):
    a,b=score(gold,initial),score(gold,result)
    first_bad={k for k,v in a["items"].items() if v["status"]=="wrong"}
    fixed=[k for k in first_bad if b["items"][k]["status"]=="correct"]
    lost=[k for k,v in b["items"].items() if a["items"][k]["status"]=="correct" and v["status"]!="correct"]
    return dict(correct=b["correct"],wrong=b["wrong"],unanswered=b["invalid"]+b["missing"],
                wrong_to_right=len(fixed),right_to_wrong=sum(b["items"][k]["status"]=="wrong" for k in lost),
                lost_correct=len(lost),recovery_rate=len(fixed)/len(first_bad) if first_bad else None)

def base(root):
    t=root/"trial"
    snapshot=t/"source.db"
    lock=read(t/"lock.json")
    require(digest(Path(__file__).with_name("natural3_live.py"))==lock["planner"],"planner changed")
    original=root/"bridge_110.py"
    if original.exists():require(digest(original)==lock["bridge"],"original transport changed")
    require(SOURCE==digest(snapshot)==digest(root/"source.db")==lock["source"],"source")
    require(lock["tasks"]==digest(TASKS),"different questions")
    data=read(t/"first.json")
    rules=read(root/"rule/predictions.json")
    plans={}
    traces={}
    for k in tasks():
        folder=t/"first"/k
        r=read(folder/"record.json")
        msg=read(t/"queue1"/(k+".reply"))
        request_text=read(t/"queue1"/(k+".request"))["prompt"]
        packet=json.loads(request_text.splitlines()[-1])
        require(tasks()[k] in json.dumps(packet,ensure_ascii=False).replace("\\n","\n"),k)
        require([x["name"] for x in packet["tools"]]==["sql_query"] and
                [x["path"] for x in packet["data_sources"]]==[ALIAS],k)
        require(not msg["tools"] and msg["usage"] and msg["model_requested"]==lock["model"],k)
        require(r["status"]=="finished" and r["id"]==k and r["source"]==SOURCE,k)
        require(digest(folder/"input/source.db")==SOURCE,k)
        require(json.loads(msg["answer"].strip().removeprefix("```json").removesuffix("```"))==r["plan"],k)
        step,=r["plan"]["steps"]
        require(step["tool"]=="sql_query" and step["args"]["source"]==ALIAS,k)
        plans[k]=step["args"]["query"]
        run,=(folder/"runs").iterdir()
        artifact=run/"artifacts/answer.csv"
        require(digest(artifact)==r["artifact_sha"] and scalar(artifact)==r["value"]==data[k]["value"],k)
        trace=read(run/"trace.json")
        require([x["payload"]["usage"] for x in trace if x["event"]=="model_response"]==[msg["usage"]],k)
        require(sum(x["event"]=="step_succeeded" for x in trace)==1,k)
        replay=execute(snapshot,plans[k],True)
        require(replay.get("rows")==[(r["value"],)],k)
        traces[k]=r
    with closing(database(snapshot)) as db:
        db.row_factory=sqlite3.Row
        gold,_=reference(db)
        require(read(root/"grading/gold.json")==gold,"gold reference drift")
        sets={}
        for module in (natural3_keys_r,natural3_keys_g,natural3_keys_v):
            sets.update(module.audit(db,plans))
    require(set(sets)==set(gold),"key audit coverage")
    for k,v in sets.items():
        require(v["difference"]==0 and v["duplicate"]==0 and v["size"]==data[k]["value"],k)
    schema,records=prepare(t)
    require(read(t/"review_input.json")==dict(schema=schema,records=records),"review input drift")
    cheap={k:{"value":r["value"]} for k,r in records.items() if all(r["checks"].values())}
    out=dict(model=lock["model"],source=SOURCE,n=len(tasks()),key_total=sum(x["size"] for x in sets.values()),
             native_passes=sum(x["checks"]["native"] for x in records.values()),
             first=compare(gold,data,data)|usages((t/"queue1").glob("*.reply")),
             structural=compare(gold,data,cheap),full_rule=compare(gold,data,rules),
             first_before_transport_fix=usages((root/"queue1").glob("*.reply")))
    rows={k:dict(id=k,gold=gold[k]["value"],first=data[k]["value"],rules=rules[k]["value"],
                 key_diff=sets[k]["difference"],duplicates=sets[k]["duplicate"]) for k in sorted(gold)}
    return out,rows,gold,data

def review(root,out,rows,gold,data):
    t=root/"trial"
    run=root/"finish" if (root/"finish").is_dir() else t
    lock=read(run/"review_lock.json")
    require(lock["script"]==digest(Path(protocol.__file__)),"review prompt drift")
    require(digest(run/"source.db")==SOURCE and digest(run/"review_input.json")==lock["inputs"]==
            digest(t/"review_input.json"),"review source drift")
    require((run/"queue2/done").exists(),"blind review still running")
    if run!=t:
        resume=read(run/"resume.json")
        for name in resume["retained"]:
            for suffix in (".request",".reply"):
                p=Path("queue2")/(name+suffix)
                require(digest(t/p)==digest(run/p),name)
        out["review_early_timeouts"]=usages(t/"queue2"/(k+".reply") for k in resume["transport_timeouts"])
    inputs=read(run/"review_input.json")
    out["arms"]={}
    for a in ARMS:
        records={k:read(run/"reviews"/a/(k+".json")) for k in data}
        predictions={k:dict(value=r["value"]) for k,r in records.items() if r["value"] is not None}
        actions=Counter()
        counts=Counter()
        calls=set()
        for k,r in records.items():
            hist=r["decisions"]
            require(r["id"]==k and r["arm"]==a and 1<=len(hist)<=2,k)
            require(hist[-1].get("value")==r["value"],k)
            flagged=any(x["suspect"] is True for x in hist)
            counts["flagged"]+=flagged
            counts["flagged_correct"]+=flagged and data[k]==gold[k]
            counts["flagged_wrong"]+=flagged and data[k]!=gold[k]
            for x in hist:
                calls.add(x["call"])
                actions[x["action"]]+=1
                if x["action"]=="accept":require(x["value"]==data[k]["value"],k)
                if "execution" in x:
                    ex=x["execution"]
                    counts["sql_ns"]+=ex["ns"]
                    counts["sql_errors"]+=int("error" in ex)
                    rerun=execute(run/"source.db",x["sql"],x["action"]=="replace")
                    require(json.loads(json.dumps(rerun.get("rows")))==ex.get("rows") and
                            ("error" in rerun)==("error" in ex),k)
                    if x["action"]=="replace" and "error" not in ex:
                        require(x["value"]==ex["rows"][0][0],k)
            rows[k].update({a:r["value"],a+"_actions":"+".join(x["action"] for x in hist),
                            a+"_suspect":int(flagged),a+"_diagnosis":hist[-1]["diagnosis"]})
        for name in calls:
            packet=read(run/"queue2"/(name+".request"))["prompt"]
            bunch=json.loads(packet.splitlines()[-1])
            instructions=protocol.COMMON+ARMS[a]+"\n"+(protocol.ROUND1 if name.endswith("1") else protocol.ROUND2)
            require(packet==instructions+"\n"+json.dumps(bunch,ensure_ascii=False),name)
            ids=[x["id"] for x in bunch["tasks"]]
            batch=next(g for g in make_groups(data) if g[0]==name[:3])
            if name.endswith("1"):require(ids==batch,name)
            require(bunch["schema"]==inputs["schema"],name)
            msg=read(run/"queue2"/(name+".reply"))
            require(msg.get("answer") and not msg["tools"] and msg["model_requested"]==lock["model"],name)
            answer=parse(msg["answer"],ids,name.endswith("2"))
            for item in bunch["tasks"]:
                k=item["id"]
                history=records[k]["decisions"]
                n=int(name[-1])-1
                require(item==inputs["records"][k]|dict(history=history[:n]),name)
                require(history[n]["call"]==name and all(history[n][f]==v for f,v in answer[k].items()),name)
        out["arms"][a]=compare(gold,data,predictions)|dict(actions=dict(actions),**counts)|usages(
            run/"queue2"/(k+".reply") for k in sorted(calls))
        recorded={p.stem for p in (run/"queue2").glob("*_"+a+"*.reply")}
        require(calls==recorded,"unaccounted responses")

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("root",type=Path)
    ap.add_argument("output",type=Path)
    ap.add_argument("--first-only",action="store_true")
    a=ap.parse_args()
    out,rows,gold,data=base(a.root.resolve())
    if not a.first_only:review(a.root.resolve(),out,rows,gold,data)
    print(json.dumps(out,ensure_ascii=False,indent=2))
    a.output.mkdir(parents=True,exist_ok=True)
    (a.output/"summary.json").write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    with (a.output/"tasks.csv").open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(next(iter(rows.values()))))
        w.writeheader()
        w.writerows(rows.values())

if __name__=="__main__":main()
