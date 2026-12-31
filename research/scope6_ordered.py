"""Supplemental C6 opportunity audit for explicitly ordered string aggregation.

The original conservative policy remains locked. This script relaxes just
STRING_AGG clauses that parse as ordered aggregates, for every submitted query.
No alternate syntax enters the SQL itself. No grades or other predictions.
"""
import argparse
import json
from pathlib import Path
import re
import time

from sqlglot import exp
from research import scope6_exact as exact

_INITIAL=exact._guard
_FUNCTION=re.compile(r"(?i)\bstring_agg(?=\s*\()")


def ordered_guard(sql,tree):
    why=_INITIAL(sql,tree)
    if why!="volatile, dynamic or positional expression" or tree is None:return why
    n=len(_FUNCTION.findall(sql))
    aggregates=list(tree.find_all(exp.GroupConcat))
    if not n or n!=len(aggregates):return why
    if not all(isinstance(g.this,exp.Order) and g.this.expressions for g in aggregates):return why
    # The SQL remains byte-for-byte intact. Only bypass the generic regex for
    # the already-checked aggregate while retaining all other source safeguards.
    return _INITIAL(_FUNCTION.sub("ordered_text_aggregate",sql),tree)


def _probe(k,rounds,index,known):
    rec=exact.read(exact._record(k))
    packet=exact.read(exact._packet(k))
    sql=rec.get("sql") or ""
    ordinary=exact.plan(k,sql,packet,index)
    supplementary=None
    exact._guard=ordered_guard
    try:
        relaxed=exact.plan(k,sql,packet,index)
        if relaxed["tables"] and not ordinary["tables"]:
            supplementary=exact._assess(k,rounds,index,known)
    finally:
        exact._guard=_INITIAL
    if supplementary is None:
        meta=exact.read(exact._meta(k))
        exact._retry(lambda:exact._audit(k,rec,packet,meta,known))
        index[k]=exact._index(k,meta,sql) if rec["status"]=="finished" else {}
    return dict(id=k,ordinary=ordinary["reason"],relaxed=relaxed["reason"],tables=relaxed["tables"],
                supplementary=supplementary)


def main(wait=False):
    rounds=4
    pending=exact.keys()
    index={}
    known={}
    rows=[]
    while pending:
        progress=False
        for k in pending.copy():
            if not exact._meta(k).is_file() or not exact._record(k).is_file():continue
            if any(j in pending for j in exact.cases(k[0])[:int(k[1:])-1]):continue
            row=_probe(k,rounds,index,known)
            if row["ordinary"]!=row["relaxed"]:
                print(k,row["ordinary"],row["relaxed"],row["tables"],flush=True)
            rows.append(row)
            progress=True
            pending.remove(k)
        if not wait:break
        if not progress:time.sleep(4)
    if pending:return
    hits=[x["supplementary"] for x in rows if x["supplementary"]]
    result=dict(rounds=rounds,code=exact.digest(Path(__file__)),base=exact.digest(Path(exact.__file__)),
                extra=[x["id"] for x in hits],total_hits=sum(bool(x["tables"]) for x in rows),turns=rows)
    lines=["# 对显式排序字符串聚合的补充核查","",
        "主项保留原判据。补充规则先按 DuckDB 方言解析全部 SQL。仅在每个 STRING_AGG 调用均含局部 ORDER BY 时，取消对这种函数名的整体否决，其余外部依赖、顺序、前缀和同源检查不变。解析结构和实际改写的 SQL 从未删去 ORDER BY。仅新增命中的回合预热后各测四次交错回放。此项为事后机会审计，复用了主项已有的完整历史缓存，并非另一次从零建库。无新增储存，主项建库开销仍需承担。结果等价只适用于观察到的具体回放，不能证明任意并列输入均等价。",
        "",f"全部首答按此规则共命中 {result['total_hits']} 轮，较严格方案新增 {len(hits)} 轮。"]
    ms=lambda n:f"{n/1e6:.2f}"
    for row in hits:
        names=", ".join(name for tables in row["tables"].values() for name in tables)
        lines.extend(["",f"{row['id']} 读取 {names}。原始执行中位数 {ms(row['original']['total_ns'])} ms，复用执行中位数 {ms(row['reuse']['total_ns'])} ms，挂接 {ms(row['reuse']['attach_ns'])} ms，查找与重写 {ms(row['planner_ns'])} ms，复用含路由 {ms(row['planner_ns']+row['reuse']['total_ns'])} ms。原样及复用各次行、列和值与原交付完全一致标志为 {row['same']}。"])
    for name,body in (("ordered.json",json.dumps(result,ensure_ascii=False,indent=2)),("ordered.md","\n".join(lines)+"\n")):
        tmp=exact.ROOT/(name+".part")
        tmp.write_text(body,encoding="utf8")
        tmp.replace(exact.ROOT/name)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--wait",action="store_true")
    main(p.parse_args().wait)
