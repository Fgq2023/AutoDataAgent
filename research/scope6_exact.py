"""Offline exact common-prefix CTE reuse on immutable C6 first trajectories.

No benchmark answers, later attempts, reviewer or reference queries enter the
planner. The original rows are used only after plan selection to verify replay.
One prefix includes the entire WITH clause through a complete CTE. The key is
its exact DuckDB lexical token sequence, preserving quoted text, case and token
boundaries. Cached pre-cut variants are never eligible.
"""
import argparse
from collections import defaultdict
from contextlib import closing
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from statistics import median
import time

import duckdb
from sqlglot import exp
from research.scope6_cache import BANK,arm_lock
from research.scope6_live import ROOT,T,cases,keys,ident,lit,read,digest,ns,run_sql,core
from research.scope6_views import _parse,_prefixes,_tokens


def _key(sql, tokens, end):
    return tuple((t.token_type.name,sql[t.start:t.end+1]) for t in tokens if t.start < end)


def _record(k):
    return T/"first"/k/"record.json"


def _packet(k):
    return T/"first"/k/"packet.json"


def _path(k):
    return T/"first"/k/"input/source.db"


def _bank(k):
    return BANK/(k+".duckdb")


def _meta(k):
    return BANK/(k+".json")


def _same(a,b):
    if isinstance(a,list):
        return isinstance(b,list) and len(a)==len(b) and all(_same(x,y) for x,y in zip(a,b))
    if type(a) in (int,float) and type(b) in (int,float):
        return math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-9)
    return a==b


def _deps(expr):
    result=set()
    for table in expr.find_all(exp.Table):
        if not isinstance(table.this,exp.Identifier) or table.db or table.catalog:
            raise ValueError("unbound, qualified or table-valued source")
        result.add(table.name.lower())
    return result


def _guard(sql,tree):
    """Conservative cutoffs before testing repeatability on the recorded task."""
    if tree is None or not tree.ctes:return "no plain CTE"
    if sum(1 for _ in tree.find_all(exp.With))!=1 or tree.args["with_"].args.get("recursive"):
        return "recursive or nested WITH"
    if tree.find(exp.TableSample):return "sampling"
    if any(q.args.get("distinct") and q.args["distinct"].args.get("on") for q in tree.find_all(exp.Select)):
        return "distinct on"
    for q in tree.find_all(exp.Query):
        if (q.args.get("limit") or q.args.get("offset")) and not q.args.get("order"):
            return "unordered slice"
    for w in tree.find_all(exp.Window):
        if isinstance(w.this,(exp.RowNumber,exp.Lag,exp.Lead,exp.FirstValue,exp.LastValue,exp.Ntile)) and not w.args.get("order"):
            return "unordered positional window"
    # Conservative for implicit ordering, dynamic SQL, session state and external I/O.
    if re.search(r"(?i)\b(random|uuid\w*|now|current_(?:date|time|timestamp|role|database|schema|user|catalog|setting)|today|nextval|currval|setseed|gen_random_uuid|"
                 r"row_number\s*\(\s*\)\s*over\s*\(\s*\)|sample|reservoir|TABLESAMPLE|read_\w+|"
                 r"query_table|query|glob|attach|pragma|duckdb_\w+|information_schema|"
                 r"any_value|(?:first|last|arg_min|arg_max|list|array_agg|string_agg|group_concat)(?=\s*\()|positional)\b",sql):
        return "volatile, dynamic or positional expression"
    return None


def _index(j,meta,sql):
    """Precompute prefix keys from the producer, verifying every cache declaration."""
    entries={}
    if not sql:return entries
    spans=_prefixes(sql)
    defs=[x for x in meta["items"] if x["kind"]=="cte"]
    if not spans or len(spans)!=len(defs):return entries
    tokens=_tokens(sql)
    for item,(_,_,end) in zip(defs,spans):
        if "error" in item or "rows" not in item:continue
        prefix,sep,_=item["sql"].rpartition("\nSELECT * FROM ")
        if not sep or prefix!=sql[:end] or not item["table"].startswith("full_"+j+"_c_"):continue
        if len({x.lower() for x in item["columns"]})!=len(item["columns"]):continue
        entries[_key(sql,tokens,end)]=item["table"]
    return entries


def _plan(k,sql,packet,index):
    prior=cases(k[0])[:int(k[1:])-1]
    empty=lambda why:dict(reason=why,sql=sql,tables={},matches=0)
    if not sql:return empty("no submitted SELECT")
    if not prior:return empty("no predecessor")
    if [h["id"] for h in packet["history"]]!=prior:return empty("unverified history")
    spans=_prefixes(sql)
    if not spans:return empty("no parsable CTE")
    toks=_tokens(sql)
    candidates={}
    for i,(_,_,end) in enumerate(spans):
        key=_key(sql,toks,end)
        choices={j:index[j][key] for j in prior if j in index and key in index[j]}
        if choices:candidates[i]=choices
        # A longer hit requires a textual prefix but an earlier materialization may have failed.
    if not candidates:return empty("no exact prefix")
    tree=_parse(sql)
    reject=_guard(sql,tree)
    if reject:return empty(reject)
    ctes=tree.ctes
    if len(ctes)!=len(spans):return empty("unknown WITH shape")
    names=[c.alias_or_name.lower() for c in ctes]
    if len(set(names))!=len(names):return empty("ambiguous alias")
    raw={t.lower() for t in packet["tables"]}
    loaded=raw|{"prev_"+h["id"].lower() for h in packet["history"] if h["status"]=="finished"}
    if loaded.intersection(names):return empty("source shadowed by CTE")
    deps=[_deps(c.this) for c in ctes]
    for i,d in enumerate(deps):
        if d-loaded-set(names[:i]):return empty("unknown external dependency")
    # Ordered CTEs do not confer sortedness on downstream consumers. Reject
    # order-sensitive operators above, and never infer uniqueness of tie keys.
    final=tree.copy()
    final.set("with_",None)
    required=_deps(final)
    if required-loaded-set(names):return empty("unknown final dependency")
    edits=[]
    for i in reversed(range(len(ctes))):
        if names[i] not in required:continue
        if i not in candidates:
            required.update(deps[i])
            continue
        # Prefix proven available under the same source family. Choose an
        # earlier bank covering the deepest needed CTE. Do not attach all banks.
        edits.append(i)
    if not edits:return empty("no live dependency")
    # Minimum number of bank attachments. At most seven prior banks, so the
    # small powerset search is inexpensive and does not use execution timings.
    from itertools import combinations
    group=next(ids for n in range(1,len(prior)+1) for ids in combinations(prior,n)
               if all(set(ids).intersection(candidates[i]) for i in edits))
    tables=defaultdict(list)
    for i in edits:
        j=next(j for j in group if j in candidates[i])
        assert j in prior
        table=candidates[i][j]
        tables[j].append(table)
        start,end,_=spans[i]
        # Fully qualified references avoid creating unrelated TEMP views.
        sql=sql[:start]+"SELECT * FROM "+ident("prefix_"+j)+".main."+ident(table)+sql[end:]
    return dict(reason="hit",sql=sql,tables=dict(tables),matches=len(candidates))


def plan(k,sql,packet,index):
    try:return _plan(k,sql,packet,index)
    except Exception as exc:
        return dict(reason="unsupported SQL: "+str(exc)[:150],sql=sql,tables={},matches=0)


def _run(k,sql,banks,bank_path=_bank):
    start=ns()
    with closing(duckdb.connect(str(_path(k)),read_only=True,
                 config={"threads":2,"memory_limit":"1450MB","allow_unsigned_extensions":"false"})) as con:
        opened=ns()
        for j in banks:
            assert j[0]==k[0] and j<k
            con.execute("ATTACH "+lit(bank_path(j))+" AS "+ident("prefix_"+j)+" (READ_ONLY)")
        attached=ns()
        arm_lock(con)
        frame,sql_ns=run_sql(con,sql)
    cost=dict(open_ns=opened-start,attach_ns=attached-opened if banks else 0,
              sql_ns=sql_ns,total_ns=ns()-start)
    return list(frame),core.rows(frame),cost


def _retry(fn):
    for n in range(12):
        try:return fn()
        except Exception as exc:
            if n==11 or not re.search(r"lock|in use|access is denied|being used|another process|sharing violation",str(exc),re.I):raise
            time.sleep(2)

def _audit(k,rec,packet,meta,known):
    # The live producer validates its snapshot before each turn. This separate
    # audit also fingerprints values and physical positions in the frozen copies.
    # No reference answers and no successful-replay filter are used in planning.
    assert meta["id"]==rec["id"]==k and meta["source"]==rec["source"]==digest(_path(k))
    assert meta["sha256"]==digest(_bank(k))
    assert [h["id"] for h in packet["history"]]==cases(k[0])[:int(k[1:])-1]
    with closing(duckdb.connect(str(_path(k)),read_only=True,
                 config={"threads":2,"memory_limit":"1450MB","allow_unsigned_extensions":"false"})) as db:
        arm_lock(db)
        tables={t for t, in db.execute("SHOW TABLES").fetchall()}
        expected=set(packet["tables"])|{"prev_"+h["id"] for h in packet["history"] if h["status"]=="finished"}
        assert tables==expected
        for table in tables:
            stats=db.execute("SELECT count(*), bit_xor(hash(y.rowid,y)) FROM "+ident(table)+" y").fetchone()
            names=db.execute("DESCRIBE "+ident(table)).fetchall()
            sig=(stats,[(c[0],c[1]) for c in names])
            assert known.setdefault((k[0],table),sig)==sig,(k,table,"changed relation")
    for h in packet["history"]:
        r=read(_record(h["id"]))
        assert all(r.get(n)==v for n,v in h.items())


def _median_cost(samples):
    return {k:int(median(x[k] for x in samples)) for k in samples[0]}


def _assess(k,rounds,idx,known):
    rec=read(_record(k))
    packet=read(_packet(k))
    meta=read(_meta(k))
    sql=rec.get("sql") or ""
    # The current bank is audited and indexed for *future* turns only.
    t=ns()
    _retry(lambda:_audit(k,rec,packet,meta,known))
    audit=ns()-t
    p0=plan(k,sql,packet,idx)
    measured=[]
    for _ in range(rounds):
        t=ns()
        p=plan(k,sql,packet,idx)
        measured.append(ns()-t)
        assert p==p0
    dispatch=int(median(measured))
    hit=bool(p0["tables"])
    info=dict(id=k,status=rec["status"],matches=p0["matches"],tables=p0["tables"],
              planner_ns=dispatch,reason=p0["reason"],audit_ns=audit,save_ns=meta["total_ns"],bytes=meta["bytes"],
              saved_ctes=sum("rows" in x and x["kind"]=="cte" for x in meta["items"]),
              cte_build_ns=sum(x["build_ns"] for x in meta["items"] if x["kind"]=="cte"))
    if rec["status"]=="finished":
        info.update(original_digest=sha256(sql.encode()).hexdigest(),
                    reuse_digest=sha256(p0["sql"].encode()).hexdigest())
        costs={"original":[],"reuse":[]}
        order=[]
        for i in range(rounds+1):
            which=["original","reuse"] if hit else ["original"]
            if (i+keys().index(k))%2:which.reverse()
            if i:order.append(which)
            for role in which:
                text=sql if role=="original" else p0["sql"]
                banks=() if role=="original" else p0["tables"]
                start=ns()
                try:
                    cols,rows,cost=_retry(lambda:_run(k,text,banks))
                    # Require ordered equality to the actual original artifact.
                    valid=cols==rec["task"]["columns"] and _same(rows,rec["rows"])
                    if not valid:info.setdefault("drift",[]).append([i,role])
                except Exception as exc:
                    if role=="original":raise
                    info.setdefault("rewrite_errors",[]).append([i,str(exc)[:300]])
                    extra=ns()-start
                    cols,rows,cost=_retry(lambda:_run(k,sql,()))
                    cost["total_ns"]+=extra
                    if cols!=rec["task"]["columns"] or not _same(rows,rec["rows"]):
                        info.setdefault("drift",[]).append([i,"fallback"])
                if i:costs[role].append(cost)
        if not hit:costs["reuse"]=costs["original"]
        info.update(order=order,costs=costs,original=_median_cost(costs["original"]),reuse=_median_cost(costs["reuse"]))
        info["same"]=not info.get("drift") and not info.get("rewrite_errors")
    start=ns()
    try:idx[k]=_index(k,meta,sql) if rec["status"]=="finished" else {}
    except Exception as exc:
        idx[k]={}
        info["index_error"]=str(exc)[:250]
    info["index_ns"]=ns()-start
    # Number of distinct token tuples and logical SQL payload, not RAM consumption.
    info["indexed"]=len(idx[k])
    info["token_bytes"]=sum(sum(len(token.encode()) for _,token in key) for key in idx[k])
    return info


def _totals(rows):
    done=[x for x in rows if x["status"]=="finished"]
    def total(label,group=rows):return sum(x[label] for x in group)
    out=dict(completed=len(done),hit_turns=sum(bool(x["tables"]) for x in done),
             matches=total("matches",done),tables=sum(sum(map(len,x["tables"].values())) for x in done),
             nonidentical=[x["id"] for x in done if not x["same"]],
             raw_reuse=[x["id"] for x in done if x["tables"]])
    for col in ("save_ns","audit_ns","bytes","index_ns","planner_ns","token_bytes","cte_build_ns","saved_ctes"):
        out[col]=total(col)
    for role in ("original","reuse"):
        out[role]={n:sum(x[role][n] for x in done) for n in ("sql_ns","open_ns","attach_ns","total_ns")}
    out["incremental_ns"]=out["reuse"]["total_ns"]+out["planner_ns"]+out["index_ns"]
    out["including_bank_ns"]=out["incremental_ns"]+out["save_ns"]
    out["net_before_save_ns"]=out["original"]["total_ns"]-out["incremental_ns"]
    out["terminal_bank_ns"]=sum(x["save_ns"] for x in rows if x["id"].endswith("08"))
    return out


def _summary(results):
    def ms(n):return f"{n/1e6:.2f}"
    lines=["# 完整 CTE 前缀自动复用", "",
        "仅以同一序列较早回合中已落盘的原始 CTE 为候选。词法键保留完整前缀、标识符、大小写和字符串字面值，允许不改变分词的空白差异。剥离 LIMIT 或排序条件后的扩展视图永不替代原 CTE。按实际依赖从输出回溯，选择所需库文件数量最少的一组并只读取被引用的表。无命中直接执行原 SQL，记为零执行收益并计路由开销。",
        "", "决策过程不读取标准答案、当前或未来缓存。按冻结快照的可验证来源绑定缓存，附加离线核验另计 SHA256、原表逐行位置与内容指纹、历史表和前缀状态。拒绝不受支持的外部依赖、无序截断及若干顺序敏感表达式。已写明的排序仍可能有并列，故对每轮最终列顺序、行顺序、全部值做重复回放，数值容差为相对 1e-12、绝对 1e-9。这是实测等价性，不能证明任意输入均等价。",
        "",f"命中时每臂各预热一遍，再交错测 {results['rounds']} 轮，无命中共用同次原查询观测。表中耗时为逐题中位数之和，单位 ms。SQL 计时含结果获取和转表，执行总时间另含打开只读原库、按需挂接和关闭连接。复用含路由计建索引和查询优化，不含初始建库。全成本在此基础上加所有已保存缓存库的真实生成和写盘耗时，包括无命中、扩展视图和末轮，不能当作按需保存下界。未增加任何模型调用。", "",
        "| 序列 | 交付 | 命中轮 | 引用表 | 原 SQL | 复用 SQL | 挂接 | 原执行 | 复用含路由 | 建库 | 全成本 | 保存 MiB |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for label,s in results["totals"].items():
        row=[label,s["completed"],s["hit_turns"],s["tables"],ms(s["original"]["sql_ns"]),ms(s["reuse"]["sql_ns"]),
             ms(s["reuse"]["attach_ns"]),ms(s["original"]["total_ns"]),ms(s["incremental_ns"]),
             ms(s["save_ns"]),ms(s["including_bank_ns"]),f"{s['bytes']/1048576:.2f}"]
        lines.append("| "+" | ".join(map(str,row))+" |")
    g=results["totals"]["all"]
    lines.extend(["",f"命中轮为 {', '.join(g['raw_reuse']) or '无'}。有回放差异或重写失败的轮次为 {', '.join(g['nonidentical']) or '无'}。离线完整性审计另耗 {ms(g['audit_ns'])} ms。建索引 {ms(g['index_ns'])} ms，逐题查找与改写 {ms(g['planner_ns'])} ms。完整原始 CTE 落盘阶段单项计时之和 {ms(g['cte_build_ns'])} ms，未含共用启动和刷盘，不能等同完整建库成本。", "",
        "缓存只复用原来计算，不校正业务解释、历史误用或语义错误。命中结果仍与原答案相同，不能计作修正。没有发生缓存复用不意味着人工或其他重写策略也无法复用。脚本不按计时事后挑选每题更快者。"])
    return "\n".join(lines)+"\n"


def run(rounds,wait,write):
    idx={}
    known={}
    rows=[]
    pending=keys()
    while pending:
        progressed=False
        for k in pending.copy():
            if any(j in pending for j in cases(k[0])[:int(k[1:])-1]):continue
            if not _meta(k).is_file() or not _record(k).is_file():continue
            info=_assess(k,rounds,idx,known)
            rows.append(info)
            pending.remove(k)
            progressed=True
            print(k,info["reason"],info.get("same"),info["tables"],
                  "ms",*[round(info.get(arm,{}).get("total_ns",0)/1e6,2) for arm in ("original","reuse")],flush=True)
        if not wait:break
        if not progressed:time.sleep(4)
    totals={f:_totals([x for x in rows if x["id"].startswith(f)]) for f in ("B","R","W")}
    totals["all"]=_totals(rows)
    result=dict(rounds=rounds,script=digest(Path(__file__)),duckdb=duckdb.__version__,totals=totals,turns=rows)
    if write:
        assert not pending,"do not publish incomplete results"
        for name,body in (("exact.json",json.dumps(result,ensure_ascii=False,indent=2)),("exact.md",_summary(result))):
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
