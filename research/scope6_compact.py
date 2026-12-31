"""C6 append-only exact CTE cache. Supply the real chronological query stream.

The same kernels execute the original and cached read, then the fused stage
answers that very SQL while keeping each new named CTE once. No future
knowledge, no benchmark reference, no model calls, no before-cut variants.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
from statistics import median
import threading
import time

import duckdb
from research.scope6_exact import (_deps,_guard,_key,_path,_packet,_record,_same,_retry,_run,
                                  _median_cost,_parse,_tokens,_prefixes,plan)
from research.scope6_live import ROOT,cases,keys,ident,lit,read,digest,ns,run_sql,core
from research.scope6_cache import arm_lock,open_source


def _layout(k,packet,sql,index):
    if not sql:return {"skip":"no finished result"}
    try:
        tree=_parse(sql)
        reason=_guard(sql,tree)
        if reason:return {"skip":reason}
        spans=_prefixes(sql)
        tokens=_tokens(sql)
        ctes=tree.ctes
        if len(spans)!=len(ctes):return {"skip":"unparsed WITH"}
        raw={n.lower() for n in packet["tables"]}
        raw.update("prev_"+h["id"].lower() for h in packet["history"] if h["status"]=="finished")
        have=set()
        alias={}
        statements=[]
        saved={}
        known=candidate=0
        for i,(cte,(l,r,end)) in enumerate(zip(ctes,spans)):
            name=cte.alias_or_name
            if not name or name.lower() in have|raw:return {"skip":"ambiguous alias"}
            if cte.args["alias"].args.get("columns"):return {"skip":"named CTE columns"}
            deps=_deps(cte.this)
            if deps-raw-have:return {"skip":"unbound table"}
            key=_key(sql,tokens,end)
            matches=[(j,index[j][key]) for j in cases(k[0])[:int(k[1:])-1] if j in index and key in index[j]]
            if matches:
                assert len(matches)==1
                owner,table=matches[0]
                known+=1
            else:
                owner,table=k,"full_"+k+"_cte_"+str(i)
                saved[key]=table
                candidate+=1
            alias[name.lower()]=(owner,table)
            statements.append(dict(alias=name,owner=owner,table=table,body=sql[l:r],end=end,deps=sorted(deps&have)))
            have.add(name.lower())
        final=tree.copy()
        final.set("with_",None)
        deps=_deps(final)
        if deps-raw-have:return {"skip":"unknown final source"}
        # Keep previous tables only if needed to build or answer this request.
        use=deps&have
        for a in statements:
            if a["owner"]==k:use.update(a["deps"])
        banks=sorted({alias[n][0] for n in use if alias[n][0]!=k})
        return dict(statements=statements,saved=saved,known=known,candidate=candidate,use=use,banks=banks,
                    final=sql[spans[-1][-1]:])
    except Exception as exc:return {"skip":"unsupported "+str(exc)[:160]}


def _valid(cols,data,rec):
    return cols==rec["task"]["columns"] and _same(data,rec["rows"])


def _integrate(k,rec,spec,store):
    start=ns()
    target=store/(k+".duckdb")
    assert not target.exists()
    # No physical output file needed on a fully cached turn.
    conf={"threads":2,"memory_limit":"1450MB","allow_unsigned_extensions":"false"}
    dbfile=str(target) if spec["candidate"] else ":memory:"
    with closing(duckdb.connect(dbfile,config=conf)) as db:
        dest=ident(db.execute("SELECT current_database()").fetchone()[0])
        open_source(db,_path(k))
        t=ns()
        for j in spec["banks"]:
            assert j[0]==k[0] and j<k
            db.execute("ATTACH "+lit(store/(j+".duckdb"))+" AS "+ident("prefix_"+j)+" (READ_ONLY)")
        attach=ns()-t
        arm_lock(db)
        timings=[]
        for item in spec["statements"]:
            name=item["alias"]
            owner=item["owner"]
            ref=(dest if owner==k else ident("prefix_"+owner))+".main."+ident(item["table"])
            if owner==k:
                timer=threading.Timer(75,db.interrupt)
                timer.start()
                try:
                    t=ns()
                    expr=db.extract_statements(item["body"])
                    if len(expr)!=1 or expr[0].type!=duckdb.StatementType.SELECT:raise ValueError("unsafe CTE")
                    db.execute("CREATE TABLE "+ref+" AS "+item["body"])
                    timings.append(ns()-t)
                finally:timer.cancel()
            if name.lower() in spec["use"]:
                db.execute("CREATE TEMP VIEW "+ident(name)+" AS SELECT * FROM "+ref)
        frame,answer_ns=run_sql(db,spec["final"])
        t=ns()
        if spec["candidate"]:db.execute("CHECKPOINT "+dest)
    end=ns()
    return list(frame),core.rows(frame),dict(fused_ns=end-start,ctas_ns=sum(timings),answer_sql_ns=answer_ns,
        flush_close_ns=end-t,attach_ns=attach,db_bytes=target.stat().st_size if target.exists() else 0)


def _index_file(k,store,sql,spec,enabled):
    start=ns()
    manifest=store/(k+".json")
    entries=[(s["end"],s["table"]) for s in spec.get("statements",[]) if s["owner"]==k] if enabled else []
    obj=dict(id=k,sql=sql if entries else "",entries=entries)
    with manifest.open("x",encoding="utf8") as h:
        json.dump(obj,h,ensure_ascii=False,separators=(",",":"))
        h.flush()
        os.fsync(h.fileno())
    index=spec["saved"] if enabled else {}
    return index,ns()-start,manifest.stat().st_size


def _reopen(k,store):
    m=read(store/(k+".json"))
    assert m["id"]==k
    tokens=_tokens(m["sql"])
    return {_key(m["sql"],tokens,end):table for end,table in m["entries"]}


def _assess(k,rounds,index,store):
    rec=read(_record(k))
    packet=read(_packet(k))
    assert digest(_path(k))==rec["source"]
    assert [h["id"] for h in packet["history"]]==cases(k[0])[:int(k[1:])-1]
    sql=rec.get("sql","") if rec["status"]=="finished" else ""
    info=dict(id=k,status=rec["status"])
    if not sql:
        index[k]={}
        return info
    def bank(j):return store/(j+".duckdb")
    # Fused answer+save, before any observation of this turn's alternative plans.
    t=ns()
    spec=_layout(k,packet,sql,index)
    analysis_ns=ns()-t
    info.update(analysis_ns=analysis_ns,new=spec.get("candidate",0),known=spec.get("known",0),
                fused_banks=spec.get("banks",[]),fused_same=True,ctas_ns=0,answer_sql_ns=0,db_bytes=0)
    enabled=False
    if "skip" in spec:
        info["skip"]=spec["skip"]
    else:
        t=ns()
        try:
            cols,rows,measured=_integrate(k,rec,spec,store)
            info.update(measured)
            info["fused_same"]=_valid(cols,rows,rec)
            # The replay flag is audit-only. It cannot silently choose a faster
            # plan, repair an answer, or select a winner using labels.
            enabled=True
        except Exception as exc:
            info["skip"]="execution fallback: "+str(exc)[:240]
            info["failed_ns"]=ns()-t
            if bank(k).exists():info["db_bytes"]=bank(k).stat().st_size
    if not enabled:
        cols,rows,original=_retry(lambda:_run(k,sql,()))
        info.update(fused_ns=original["total_ns"]+info.get("failed_ns",0),answer_sql_ns=original["sql_ns"],
                    fused_same=_valid(cols,rows,rec))
    own,write_ns,index_bytes=_index_file(k,store,sql,spec,enabled)
    info.update(write_index_ns=write_ns,index_bytes=index_bytes,persisted=len(own))
    info["fused_total_ns"]=info["analysis_ns"]+info["fused_ns"]+write_ns
    # Literal read-only replay. Even though the current file exists by now,
    # it is not available to the lookup policy. Keep the in-memory index warm.
    p0=plan(k,sql,packet,index)
    dispatch=[]
    for i in range(rounds):
        t=ns()
        p=plan(k,sql,packet,index)
        dispatch.append(ns()-t)
        assert p==p0
    info.update(rewrite_reason=p0["reason"],planner_ns=int(median(dispatch)),tables=p0["tables"])
    hit=bool(p0["tables"])
    timings={"original":[],"reuse":[]}
    order=[]
    for i in range(rounds+1):
        which=["original","reuse"] if hit else ["original"]
        if (i+keys().index(k))%2:which.reverse()
        if i:order.append(which)
        for role in which:
            statement=sql if role=="original" else p0["sql"]
            banks=() if role=="original" else p0["tables"]
            cols,rows,measured=_retry(lambda:_run(k,statement,banks,bank))
            if not _valid(cols,rows,rec):info.setdefault("drift",[]).append([role,i])
            if i:timings[role].append(measured)
    if not hit:timings["reuse"]=timings["original"]
    info.update(order=order,timings=timings,original=_median_cost(timings["original"]),reuse=_median_cost(timings["reuse"]))
    # Cold index reloading is a separate sensitivity measurement.
    t=ns()
    cold=_reopen(k,store)
    info["cold_index_ns"]=ns()-t
    assert cold==own
    index[k]=own
    return info

def _sum(turns):
    finished=[x for x in turns if x["status"]=="finished"]
    stats={name:sum(x.get(name,0) for x in finished) for name in (
        "new","known","persisted","analysis_ns","ctas_ns","db_bytes","index_bytes","attach_ns","flush_close_ns",
        "write_index_ns","cold_index_ns","answer_sql_ns","fused_total_ns","planner_ns","failed_ns")}
    for name in ("original","reuse"):
        stats[name]={col:sum(x[name][col] for x in finished) for col in ("sql_ns","open_ns","attach_ns","total_ns")}
    stats.update(completed=len(finished),changed=[x["id"] for x in finished if x.get("drift") or not x["fused_same"]],
            hits=[x["id"] for x in finished if x["tables"]],
            fallback={x["id"]:x["skip"] for x in finished if x.get("skip")},
            loaded_by_fused=[x["id"] for x in finished if x["fused_banks"]])
    return stats


def _summary(result):
    lines=["# 只存首次出现的完整 CTE", "",
        "按同一数据流的真实首答 SQL 顺序到达，每轮在新问题不可见时先复用已有精确前缀，按依赖计算新 CTE 并直接落盘，最后从本轮临时视图计算答案。无物化扩展视图，无预知未来错题或命中率。整合求解不再重复支付原 SQL 执行。只收首次出现的完整原始 WITH 前缀，忽略词法空白，保留字面量、大小写、结构和别名。等价但非同前缀的结果不会命中。没有给模型添加、修改或隐藏任何输入，也没有用评分标签。", "",
        "联合求解成本是一次真实顺序到达时的墙钟累加，含解析、索引、必要的历史库只读挂接、新表创建、最终答题、检查点、关闭连接、索引文件落盘及 fsync。首次加载原始数据和已存在的生成模型成本两侧共同，不重复计入。索引在线常驻，另报冷启动重读重建。另做只读核验，每轮只能读取先前回合的表，命中时原样与复用各预热一次、交错测 "+str(result["rounds"])+" 次。未命中直接执行原语句，记为零执行收益。只读重放的逐题中位数之和仅用于分解，不能再叠加到联合成本。所有时间单位为 ms。", "",
        "| 流 | 已交付 | 新存表 | 跳过重复前缀 | 原样总执行 | 只读命中轮 | 只读执行含路由 | 联合求解含写入 | 其中 CTAS | 保存含索引 MiB |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    ms=lambda t:f"{t/1e6:.2f}"
    for f,r in result["totals"].items():
        row=[f,r["completed"],r["persisted"],r["known"],ms(r["original"]["total_ns"]),len(r["hits"]),
             ms(r["reuse"]["total_ns"]+r["planner_ns"]),ms(r["fused_total_ns"]),ms(r["ctas_ns"]),
             f"{(r['db_bytes']+r['index_bytes'])/1048576:.2f}"]
        lines.append("| "+" | ".join(map(str,row))+" |")
    s=result["totals"]["all"]
    lines.extend(["",f"联合制备解析 {ms(s['analysis_ns'])}，历史库挂接 {ms(s['attach_ns'])}，最终答题 SQL {ms(s['answer_sql_ns'])}，刷盘与关闭连接 {ms(s['flush_close_ns'])}，索引写入 {ms(s['write_index_ns'])}。另测索引冷重建 {ms(s['cold_index_ns'])}。只读对照中原样 SQL {ms(s['original']['sql_ns'])}，复用 SQL {ms(s['reuse']['sql_ns'])}，挂接 {ms(s['reuse']['attach_ns'])}，路由 {ms(s['planner_ns'])}。",
        "", "只读命中轮为 "+(", ".join(s["hits"]) or "无")+"。联合阶段确实挂接历史库的回合为 "+(", ".join(s["loaded_by_fused"]) or "无")+"。",
        "", "与首答回放不一致的轮次为 "+(", ".join(s["changed"]) or "无")+"。跳过或回退的轮次为 "+(", ".join(s["fallback"]) or "无")+"。检查原始列名、行序及所有值，数值容差为相对 1e-12、绝对 1e-9。运行顺序和机器负载会影响计时。此实验不含模型自主改写，也不能证明同一重写在未来数据上都保持相同语义。"])
    return "\n".join(lines)+"\n"


def run(rounds,wait,write):
    import tempfile
    store=Path(tempfile.mkdtemp(prefix="compact_",dir=ROOT))
    print("store",store,flush=True)
    index={}
    pending=keys()
    turns=[]
    while pending:
        progress=False
        for k in pending.copy():
            if any(j in pending for j in cases(k[0])[:int(k[1:])-1]):continue
            if not _record(k).is_file():continue
            info=_assess(k,rounds,index,store)
            print(k,info["status"],"new",info.get("persisted"),"known",info.get("known"),"ok",
                 info.get("fused_same"),info.get("drift"),info.get("skip",""),"ms",round(info.get("fused_total_ns",0)/1e6,2),flush=True)
            turns.append(info)
            progress=True
            pending.remove(k)
        if not wait:break
        if not progress:time.sleep(4)
    totals={f:_sum([x for x in turns if x["id"].startswith(f)]) for f in ("B","R","W")}
    totals["all"]=_sum(turns)
    result=dict(rounds=rounds,script=digest(Path(__file__)),shared=digest(Path(__file__).with_name("scope6_exact.py")),
                duckdb=duckdb.__version__,store=store.name,totals=totals,turns=turns)
    if write:
        assert not pending,"cannot publish incomplete run"
        for name,body in (("compact.json",json.dumps(result,ensure_ascii=False,indent=2)),("compact.md",_summary(result))):
            tmp=ROOT/(name+".part")
            tmp.write_text(body,encoding="utf8")
            tmp.replace(ROOT/name)
    return result


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--rounds",type=int,default=4)
    ap.add_argument("--wait",action="store_true")
    ap.add_argument("--write",action="store_true")
    args=ap.parse_args()
    if args.rounds<1:ap.error("--rounds must be positive")
    run(args.rounds,args.wait,args.write)
