"""Render the completed blind review as an offline, read-only Chinese casebook."""
import json,sys
from html import escape
from pathlib import Path
from research.natural3_live import read,tasks

ARMS={"self":"普通自检","manager":"独立管理器提示","evidence":"证据条件提示"}
ACTIONS={"probe":"主动查库","accept":"保留","replace":"重算替换","delegate":"请求复核","failed":"未返回","abstain":"放弃"}
def e(x):
    return escape(str(x))

def sql(text):
    return f'<pre>{e(text)}</pre>'

def decision(d):
    label=ACTIONS[d["action"]]
    detail=""
    if d.get("execution"):
        x=d["execution"]
        values=json.dumps({k:v for k,v in x.items() if k!="ns"},ensure_ascii=False,indent=2)
        detail=f'<details><summary>查看查询与返回值 · {x["ns"]/1e6:.2f} ms</summary>{sql(d["sql"])}{sql(values)}</details>'
    return f'<p><b>{label}</b> · {e(d["diagnosis"])}</p>{detail}'

def page(root,out):
    summary=read(out/"summary.json")
    gold=read(root/"grading/gold.json")
    rules=read(root/"rule/predictions.json")
    bounds=read(out/"bounds.json")
    finished=root/"finish" if (root/"finish").exists() else root/"trial"
    links=[]
    cases=[]
    hints={"R04":"anonymous_candidate","R05":"anonymous_candidate","G02":"inside_archive",
           "G03":"open_before_archive","V01":"uncertain_damage"}
    for k in sorted(tasks(),key=lambda key:(key!="G03",key)):
        r=read(root/"trial/first"/k/"record.json")
        scope,question=r["goal"].split("\n",1)
        query=r["plan"]["steps"][0]["args"]["query"]
        links.append(f'<a href="#{k}" title="{e(question)}">{k}</a>')
        arms=[]
        for arm,label in ARMS.items():
            record=read(finished/"reviews"/arm/(k+".json"))
            hist="".join(decision(x) for x in record["decisions"])
            val=record["value"] if record["value"] is not None else "未交付"
            arms.append(f'<div class="arm"><h3>{label} · {val}</h3>{hist}</div>')
        hint=""
        if k in hints:
            values=json.dumps(bounds["examples"][hints[k]],ensure_ascii=False,indent=2)
            hint=f'<details><summary>一条真实证据 · 事后提取，盲审未见此示例</summary>{sql(values)}</details>'
        cases.append(f'''<article id="{k}"><h2>{k}　{e(question)}</h2><p>{e(scope)}</p>
        <div class="facts">首答 <strong>{r["value"]}</strong>　独立参考 <strong>{gold[k]["value"]}</strong>　完整规则 <strong>{rules[k]["value"]}</strong></div>
        <details><summary>查看 AutoDataAgent 实际执行的首答 SQL</summary>{sql(query)}</details>
        {hint}<section>{"".join(arms)}</section></article>''')
    groups=[("首答",summary["first"])]+[(label,summary["arms"][arm]) for arm,label in ARMS.items()]
    rows="".join(f'<tr><td>{label}</td><td>{x["correct"]}/24</td><td>{x["calls"]}</td><td>{x["input_tokens"]:,}</td><td>{x["cached_input_tokens"]:,}</td><td>{x["output_tokens"]:,}</td><td>{x.get("actions",{}).get("probe","—")}</td></tr>' for label,x in groups)
    style="""*{box-sizing:border-box}body{margin:auto;max-width:1140px;padding:28px 22px 55px;color:#192f35;background:#f6f7f4;font:16px/1.7 system-ui,'Microsoft YaHei',sans-serif}h1,h2,h3{line-height:1.35;margin:.6em 0}h1{font-size:32px}h2{font-size:22px}h3{font-size:17px}small,b,summary{color:#0b625c}small{font-weight:700;letter-spacing:.07em}nav{display:grid;gap:6px;grid-template-columns:repeat(8,1fr);margin-bottom:12px}a{background:white;color:#0a635d;text-align:center;text-decoration:none;border:1px solid #bfd1cd;padding:6px 2px;border-radius:5px}a:hover,a:focus{background:#d0ece3}article{border-top:4px solid #14685f;background:white;padding:20px;display:none;scroll-margin-top:120px}article:target,body:not(:has(article:target)) article:first-of-type{display:block}.facts{font-variant-numeric:tabular-nums;padding:12px;background:#e8f4ef;margin:0 0 16px}summary{cursor:pointer}details{margin:9px 0}pre{font:14px/1.6 Consolas,monospace;background:#f3f4f0;padding:14px;white-space:pre-wrap;overflow-wrap:anywhere}section{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:22px;margin-top:20px}.arm{border-top:1px solid #c6d4d1;overflow-wrap:anywhere}aside{overflow-x:auto;margin-top:20px}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:9px 6px;border-bottom:1px solid #c9d6d3;text-align:right}th:first-child,td:first-child{text-align:left}footer{font-size:14px;color:#4c6266}@media(max-width:820px){body{padding:18px 12px}section{display:block}nav{grid-template-columns:repeat(6,1fr)}article{scroll-margin-top:8px}h1{font-size:26px}}"""
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>FYP 自然首答与盲审记录</title><style>{style}</style><body><small>FYP　/　AUTODATAAGENT　/　03</small>
    <h1>首答正确时，复核做了什么？</h1>
    <p>本批首答 {summary["first"]["correct"]}/24 正确。没有可恢复的数值错，无法估计恢复率。点击题号查看实际 SQL、各组意见与探查返回。G 为 GitHub，R 为零售，V 为商品评论。</p>
    <nav>{"".join(sorted(links))}</nav><main>{"".join(cases)}</main><aside><table><thead><tr><th>阶段</th><th>正确</th><th>模型调用</th><th>输入 token</th><th>其中缓存</th><th>输出 token</th><th>探查 SQL</th></tr></thead><tbody>{rows}</tbody></table></aside>
    <footer><p>首答逐题调用。各组复核按三题合批，表中单列各自增量，无从按题精确摊分。未计 5 次适配器拒收和 6 次用量未知的传输超时。独立管理器仅借鉴 StateGuard 的部分机制。证据条件组只改变复核指令。三组均可主动查库、重做或放弃。</p>
    <p>本地只读页，展开项目不会向模型发送任何请求。真实数据上的自拟题，不能推断真实企业流量的错误率。</p></footer></body></html>'''
if __name__=="__main__":
    root,out=map(Path,sys.argv[1:])
    (out/"逐题查看.html").write_text(page(root,out),encoding="utf8")
