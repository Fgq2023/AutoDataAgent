"""Blind post-execution review. No reference loader or correctness-dependent routing."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import argparse, json, re, sqlite3, time

from agent.tools.builtins.sql_query import assert_read_only
from research.natural3_live import SOURCE, TASKS, MODEL, digest, read, save, request, tasks

ARMS={
    "self":"请以原分析师身份严谨自检。独立推导，核对口径、数据、SQL 与答案，尽力找出隐蔽的错误。"
           "可从头重算或作反证，权衡成本，自行决定最可靠的复核策略。",
    "manager":"你是独立的分析状态管理器。重建原目标、变量、数据关系、依赖及关键不变量，"
              "检查执行后状态，主动探查，判断是否需要让分析师修订、使依赖失效或回退到原答案。"
              "需修订时可直接给出新 SQL，或向下一轮分析师下达修复指示。",
    "evidence":"先从问题独立写明目标对象全集、结论成立的必要证据和范围，再审计当前 SQL 实际覆盖。"
               "考虑两个同样符合记录的解释是否导致不同判断。若有缺口，选能决定是否改答案的低成本检查，"
               "必要时从头重算。diagnosis 简述所需证据、实际覆盖和缺口或充分性。",
}
COMMON="""你在盲审三个独立的真实分析任务，首答可能全部正确，也可能有错。每题只交一个整数。
所有任务都可访问同一原始库，时间格式 YYYY-MM-DD HH:MM:SS。无标准答案。以正确交付为首要目标，避免误改和浪费。
不能使用外部工具、读文件或联网。只输出 JSON 对象 {"items":[{"id":"题号","diagnosis":"独立判断依据，简短",
"suspect":false,"action":"accept","sql":""}]}，每道待审题一个条目。suspect 是布尔值，表示认为原答或其依据有具体问题，
单纯想核对不算。accept 保留原答，replace 提供完整 SQLite SELECT/WITH，必须只返回一个整数列 value；
abstain 放弃交付。不得硬填常数答案。可使用任何正确解法和主动取证，包括完全重做。
"""
ROUND1="""本轮还可用 probe 给出一条你指定的检查 SQL（可含多项统计，可执行完整重算），
只返回不超过20行12列的数值统计；或用 delegate 在 diagnosis 中提出复核/修复指示。
这两种动作或 SQL 执行失败会得到一次后续决定机会。其余动作本轮结案。"""
ROUND2="""这是最后一轮。结合自己的前次判断、指示和探查返回，决定 accept、replace 或 abstain。
accept 总是保留原始值。若采纳新的数值请交付完整 replace SQL。只回答仍待审题目。"""

def checks(rec,cap):
    return {"native":all(t.get("ok",False) for t in rec["trace"]) and bool(rec["trace"]),
            "integer":type(rec.get("value")) is int,
            "domain_bound":type(rec.get("value")) is int and 0<=rec["value"]<=cap}

def database(path):
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)

def execute(path,sql,replace):
    start=time.perf_counter_ns()
    result={}
    try:
        assert_read_only(sql)
        with closing(database(path)) as db:
            db.execute("PRAGMA query_only=ON")
            db.set_progress_handler(lambda: int(time.perf_counter_ns()-start>90_000_000_000),100000)
            cur=db.execute(sql)
            rows=cur.fetchmany(21)
            cols=[c[0] for c in cur.description]
            if len(rows)>20 or len(cols)>12 or any(type(v) not in (int,float,type(None)) for row in rows for v in row):
                raise ValueError("need <=20 rows x <=12 numeric fields")
            if replace and (cols!=["value"] or len(rows)!=1 or type(rows[0][0]) is not int):
                raise ValueError("expected one integer named value")
            result.update(columns=cols,rows=rows)
    except Exception as exc:
        result["error"]=str(exc)[:180]
    result["ns"]=time.perf_counter_ns()-start
    return result

def parse(raw,ids,last):
    raw=re.sub(r"^\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60$","",raw.strip())
    items=json.loads(raw)["items"]
    if sorted(x["id"] for x in items)!=sorted(ids):raise ValueError("wrong batch")
    choices={"accept","replace","abstain"} | (set() if last else {"probe","delegate"})
    for x in items:
        if x["action"] not in choices or type(x["suspect"]) is not bool or not x["diagnosis"]:
            raise ValueError("invalid decision")
    return {x["id"]:x for x in items}

def run_group(root,group,arm,schema,records):
    group_dir=root/"reviews"/arm
    waiting=list(group)
    history={k:[] for k in group}
    for turn in (1,2):
        if not waiting:break
        name=f"{group[0]}_{arm}{turn}"
        packet={"schema":schema,"tasks":[records[i]|{"history":history[i]} for i in waiting]}
        prompt=COMMON+ARMS[arm]+"\n"+(ROUND1 if turn==1 else ROUND2)+"\n"+json.dumps(packet,ensure_ascii=False)
        try:
            reply=request(root/"queue2",name,prompt)
            decisions=parse(reply["answer"],waiting,turn==2)
        except Exception as exc:
            decisions={k:dict(id=k,action="failed",suspect=None,diagnosis=str(exc)[:200]) for k in waiting}
        unresolved=[]
        for k in waiting:
            x=decisions[k]
            x["call"]=name
            history[k].append(x)
            a=x["action"]
            if a in {"probe","replace"}:
                x["execution"]=execute(root/"source.db",x.get("sql",""),a=="replace")
                if a=="replace" and "error" not in x["execution"]:
                    x["value"]=x["execution"]["rows"][0][0]
                elif turn==1:
                    unresolved.append(k)
            elif a=="delegate":
                unresolved.append(k)
            elif a=="accept":
                x["value"]=records[k]["value"]
        waiting=unresolved
    for k,h in history.items():
        save(group_dir/(k+".json"),dict(id=k,arm=arm,decisions=h,value=h[-1].get("value")))
    print(group[0],arm,len(history),flush=True)

def prepare(root):
    path=root/"source.db"
    lock=read(root/"lock.json")
    if digest(path)!=SOURCE or digest(TASKS)!=lock["tasks"] or MODEL!=lock["model"]:
        raise ValueError("unexpected input change")
    with closing(database(path)) as db:
        schema=[x[0] for x in db.execute("SELECT sql FROM sqlite_master WHERE type='table' ORDER BY name")]
        caps=dict(zip("RGV",db.execute("SELECT (SELECT COUNT(*) FROM retail), (SELECT COUNT(*) FROM closures),"
                                      "(SELECT COUNT(DISTINCT parent_asin) FROM reviews)").fetchone()))
    records={}
    for k,g in tasks().items():
        r=read(root/"first"/k/"record.json")
        if g!=r["goal"] or r["status"]!="finished":raise ValueError("expected frozen completed batch")
        records[k]=dict(id=k,goal=g,plan=r["plan"],value=r["value"],checks=checks(r,caps[k[0]]))
    return schema,records

def make_groups(keys):
    return [[f"{f}{i:02d}" for f in "RGV"] for i in range(1,len(keys)//3+1)]

def main():
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    root=p.parse_args().root.resolve()
    schema,records=prepare(root)
    (root/"queue2").mkdir()
    for a in ARMS:(root/"reviews"/a).mkdir(parents=True)
    save(root/"review_input.json",dict(schema=schema,records=records))
    save(root/"review_lock.json",dict(script=digest(Path(__file__)),inputs=digest(root/"review_input.json"),
         source=SOURCE,arms=list(ARMS),model=MODEL,max_rounds=2))
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs=[]
        for i,group in enumerate(make_groups(records)):
            order=list(ARMS)
            for a in order[i%3:]+order[:i%3]:jobs.append(pool.submit(run_group,root,group,a,schema,records))
        for j in jobs:j.result()
    (root/"queue2"/"done").touch()
    if digest(root/"source.db")!=SOURCE:raise ValueError("source changed")

if __name__=="__main__":main()
