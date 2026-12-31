"""C6 supplemental exact-prefix opportunity check: ignore string literals in volatility inspection.

Run alongside scope6_ordered.py. This affects only the expression guard. Prefix
keys, SQL statements, CTE bindings and projected outputs remain untouched.
"""
import argparse
import json
from pathlib import Path
import time

from research import scope6_exact as exact
from research.scope6_ordered import ordered_guard


def lexical_guard(sql,tree):
    why=ordered_guard(sql,tree)
    if why!="volatile, dynamic or positional expression":return why
    # Replace strings by spaces only in the text used for the volatile-name
    # regular expression. Preserve quoted identifiers, operators and AST checks.
    masked=list(sql)
    for t in exact._tokens(sql):
        if t.token_type.name in ("STRING","HEREDOC_STRING","RAW_STRING"):
            masked[t.start:t.end+1]=" "*(t.end+1-t.start)
    return ordered_guard("".join(masked),tree)


def probe(k,rounds,index,known):
    rec=exact.read(exact._record(k))
    packet=exact.read(exact._packet(k))
    sql=rec.get("sql") or ""
    original=exact._guard
    try:
        ordinary=exact.plan(k,sql,packet,index)
        exact._guard=ordered_guard
        ordered=exact.plan(k,sql,packet,index)
        exact._guard=lexical_guard
        lex=exact.plan(k,sql,packet,index)
        extra=None
        if lex["tables"] and not ordinary["tables"]:
            extra=exact._assess(k,rounds,index,known)
    finally:
        exact._guard=original
    if extra is None:
        meta=exact.read(exact._meta(k))
        exact._retry(lambda:exact._audit(k,rec,packet,meta,known))
        index[k]=exact._index(k,meta,sql) if rec["status"]=="finished" else {}
    return dict(id=k,ordinary=ordinary["reason"],ordered=ordered["reason"],lexical=lex["reason"],
                tables=lex["tables"],extra=extra)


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
            row=probe(k,rounds,index,known)
            if row["ordinary"]!=row["lexical"]:
                print(k,row["ordinary"],row["lexical"],row["tables"],row["extra"].get("same") if row["extra"] else "",flush=True)
            rows.append(row)
            progress=True
            pending.remove(k)
        if not wait:break
        if not progress:time.sleep(4)
    if pending:return
    hits=[x["extra"] for x in rows if x["extra"]]
    result=dict(rounds=rounds,code=exact.digest(Path(__file__)),base=exact.digest(Path(exact.__file__)),
                helper=exact.digest(Path(__file__).with_name("scope6_ordered.py")),
                extra=[x["id"] for x in hits],total_hits=sum(bool(x["tables"]) for x in rows),turns=rows)
    lines=["# 对有序字符串聚合与词法字面量的补充核查","",
        "包含 ordered.md 的有序 STRING_AGG 规则，再对所有 SQL 的字符串字面量进行词法识别。停用词列表里的 now 等字面量不能当时变函数。只在有副作用名称的正则校验阶段遮住字符串，前缀匹配键、查询 SQL、排序和实际执行都保留原文。其他禁止项和依赖检查不变。仅测对主项新增命中的回合。属于事后敏感性分析，不与另一次 ordered 计时叠加，不替代原主项。首轮已保存的完整缓存及其成本仍然适用，没有额外建库。",
        "",f"全部首答按这两条规则共命中 {result['total_hits']} 轮，较原主项新增 {len(hits)} 轮。预热后交错重放各四次，统计逐题中位数。"]
    ms=lambda n:f"{n/1e6:.2f}"
    for row in hits:
        names=", ".join(name for tables in row["tables"].values() for name in tables)
        lines.extend(["",f"{row['id']} 读取 {names}。原始执行 {ms(row['original']['total_ns'])} ms，复用执行 {ms(row['reuse']['total_ns'])} ms，挂接 {ms(row['reuse']['attach_ns'])} ms，查找与重写 {ms(row['planner_ns'])} ms，复用含路由 {ms(row['planner_ns']+row['reuse']['total_ns'])} ms。原样与复用所有回放均保持原行列及数值标志为 {row['same']}。"])
    for name,body in (("lexical.json",json.dumps(result,ensure_ascii=False,indent=2)),("lexical.md","\n".join(lines)+"\n")):
        tmp=exact.ROOT/(name+".part")
        tmp.write_text(body,encoding="utf8")
        tmp.replace(exact.ROOT/name)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--wait",action="store_true")
    main(p.parse_args().wait)
