"""Interleave original solve and one-pass persistent exact reuse across fresh trials."""
import json
from pathlib import Path
from statistics import median
import tempfile
from research.scope6_exact import _record,_packet,_path,_run,_retry,digest,read,keys,ns,ROOT
from research.scope6_compact import _layout,_integrate,_valid,_index_file


def pair(k,rec,packet,store,index,reverse):
    assert all(j[0]!=k[0] or j<k for j in index)
    sql=rec["sql"]
    row=dict(id=k,order=["original","fused"] if not reverse else ["fused","original"])
    for arm in row["order"]:
        if arm=="original":
            cols,returned,cost=_retry(lambda:_run(k,sql,()))
            row["original_ns"]=cost["total_ns"]
            row["original_sql_ns"]=cost["sql_ns"]
        else:
            start=ns()
            spec=_layout(k,packet,sql,index)
            elapsed=ns()-start
            if "skip" in spec:
                cols,returned,cost=_retry(lambda:_run(k,sql,()))
                wall=cost["total_ns"]
                row["skip"]=spec["skip"]
                row.update(ctas_ns=0,db_bytes=0,attach_ns=0,answer_sql_ns=cost["sql_ns"])
            else:
                cols,returned,details=_integrate(k,rec,spec,store)
                row.update(details)
                wall=details["fused_ns"]
            idx,save_ns,bytes_used=_index_file(k,store,sql,spec,"skip" not in spec)
            index[k]=idx
            row.update(plan_ns=elapsed,save_index_ns=save_ns,index_bytes=bytes_used,
                       persisted=len(idx),duplicates=spec.get("known",0),
                       integrated_ns=wall+save_ns+elapsed)
        row[arm+"_same"]=_valid(cols,returned,rec)
    return row


def summary(rows):
    result={}
    for group in ("B","R","W","all"):
        chosen=[r for r in rows if group=="all" or r["id"].startswith(group)]
        acc={name:sum(r.get(name,0) for r in chosen) for name in
             ("original_ns","integrated_ns","original_sql_ns","ctas_ns","attach_ns","plan_ns",
              "save_index_ns","index_bytes","db_bytes","answer_sql_ns","persisted","duplicates")}
        acc["mismatch"]=[r["id"] for r in chosen if not (r["original_same"] and r["fused_same"])]
        result[group]=acc
    return result


def main():
    runs=[]
    for turn in range(4):
        index={}
        rows=[]
        with tempfile.TemporaryDirectory(dir=ROOT,prefix="paired_") as tmp:
            store=Path(tmp).resolve()
            assert store.parent==ROOT.resolve() and store.name.startswith("paired_")
            for i,k in enumerate(keys()):
                rec=read(_record(k))
                assert rec["status"]=="finished" and digest(_path(k))==rec["source"]
                rows.append(pair(k,rec,read(_packet(k)),store,index,(i+turn)%2))
            results=summary(rows)
            assert results["all"]["db_bytes"]+results["all"]["index_bytes"]==sum(p.stat().st_size for p in store.iterdir())
        runs.append(dict(sequence=turn,details=rows,summary=results))
        print(turn,results["all"],flush=True)
    compare={}
    for f in ("B","R","W","all"):
        a=[r["summary"][f]["original_ns"] for r in runs]
        b=[r["summary"][f]["integrated_ns"] for r in runs]
        compare[f]=dict(original_ns=median(a),integrated_ns=median(b),
                        paired_delta_ns=median(x-y for x,y in zip(a,b)),
                        faster=sum(x>y for x,y in zip(a,b)))
    result=dict(sha256=digest(Path(__file__)),runs=runs,summary=compare)
    lines=["# 首次物化与去重的联合求解，四遍配对复核","",
           "使用 compact 的保守判据。每遍空目录、空索引，严格按历史到达顺序建表。每轮原样执行和联合求解交替先后，每个任务各先运行两遍。使用只读输入库，重写侧实际持久化、检查点、索引写入及 fsync，轮末保持索引驻留。每遍结束核实总文件字节后释放本遍独立临时目录，已有 compact 主记录和落盘文件不变。这里统计每遍遍历的实测总时间，单位 ms。结果之差为原样减联合，正数表示联合省时。",
           "","| 序列 | 遍次 | 原样总执行 | 联合含落盘 | 差额 | 保存 MiB | 回放差异 |","|---|---:|---:|---:|---:|---:|---|"]
    for f in compare:
        for n,run in enumerate(runs,1):
            v=run["summary"][f]
            lines.append(f"| {f} | {n} | {v['original_ns']/1e6:.2f} | {v['integrated_ns']/1e6:.2f} | {(v['original_ns']-v['integrated_ns'])/1e6:.2f} | {(v['db_bytes']+v['index_bytes'])/2**20:.2f} | {','.join(v['mismatch']) or '无'} |")
        v=compare[f]
        lines.append(f"| {f} | 中位数 | {v['original_ns']/1e6:.2f} | {v['integrated_ns']/1e6:.2f} | {v['paired_delta_ns']/1e6:.2f} | — | {v['faster']}/4 遍更快 |")
    lines.extend(["","差额列使用逐遍差额中位数，可能不同于两列中位数之差。四遍使用相同的查询和数据，只反映本机运行波动。共同的模型请求、原始文件准备、离线审计和目录回收不在 SQL 计时内。"])
    for name,body in (("pairs.json",json.dumps(result,ensure_ascii=False,indent=2)),("pairs.md","\n".join(lines)+"\n")):
        tmp=ROOT/(name+".part")
        tmp.write_text(body,encoding="utf8")
        tmp.replace(ROOT/name)
    print(compare,flush=True)


if __name__=="__main__":main()
