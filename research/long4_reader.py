"""Self-contained local view of all recorded turns. No external assets or model requests."""
from html import escape
from pathlib import Path
import sys
from research.long4_contract import columns
from research.natural3_live import read
from research.long4_live import TRIAL,ROOT

TITLES={
"G01":"汇总 Issue 十强","G02":"年度总量与峰值","G03":"旧榜单里的当年五强","G04":"Issue 份额升降",
"G05":"两个时段的增长","G06":"合并请求十强","G07":"年度合并请求增量","G08":"两份旧榜单合成新排名",
"G09":"合并请求份额升降","G10":"旧人群与合并请求总量","G11":"年度分布与四分位数","G12":"仓库数十强",
"G13":"跨表计算活跃密度","G14":"回归模型和残差极值","G15":"合并多轮趋势与仓库规模",
"R01":"按六项指标重算分数","R02":"回到被替换前的原分数","R03":"校名、别名与国家映射",
"R04":"各国上榜学校数","R05":"各国最高分","R06":"各国最低分的两端",
"V01":"按首个制作国分配","V02":"多国合制片均摊","V03":"口径切换后，哪些市场升降最多？"}
LABEL={"first":"首答","self":"普通自检","manager":"管理器提示","evidence":"证据条件提示","redo":"独立重算提示"}
ACTION={"probe":"探查","accept":"保留","replace":"重算替换","abstain":"放弃","failed":"未完成"}
def e(v):return escape(str(v))
def table(head,body):
    def cell(v):
        if v is None:return "NULL"
        if isinstance(v,float):return f"{v:.12g}"
        return e(v)
    return ('<div class="scroll"><table><thead><tr>'+''.join('<th>'+e(n)+'</th>' for n in head)+
        '</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+cell(v)+'</td>' for v in r)+'</tr>' for r in body)+
        '</tbody></table></div>')
def detail(label,body):
    return f"<details><summary>{e(label)}</summary>{body}</details>"
def chip(ok):
    return '<span class="ok">符合参考</span>' if ok else '<span class="bad">偏离参考</span>'
def snippet(s):return '<pre>'+e(s)+'</pre>'
def render(dest):
    stats=read(dest/"summary.json")
    audit=read(dest/"audit.json")
    reference=read(ROOT/"grading/gold.json")
    tie=read(dest/"V03.json")
    cards=[]
    for k in ["V03"]+[z for z in TITLES if z!="V03"]:
        item=audit[k]
        orig=read(TRIAL/"first"/k/"record.json")
        out=orig.get("rows") or []
        section=f'<article id="{k}"><h2>{k}　{e(TITLES[k])}　{chip(item["first"]["correct"])}</h2>'
        section+=f'<p class="note">首答引用的关系表　{e(" · ".join(item["first"]["relations"]))}</p>'
        if k=="V03":
            section+='<p>法国和西班牙首轮分数相同。片量可以把法国排在展示列表的前面，两者仍应并列第 10。原 SQL 用片量拆开了并列，西班牙从第 11 名升到第 6 名，首答多算了 1 名。共享口径下，中国与墨西哥的并列同样被拆开。</p>'
            section+=detail("事后核查 · 同分市场与名次，仅用于解释",table(["口径","市场","得分","片量","原名次","并列名次"],
                [[p[x] for x in ("attribution","market","score","credits","market_rank","competition_rank")] for p in tie["peers"]]))
        section+='<h3>实际交付</h3>'+table(columns(k),out)
        gold=table(columns(k),reference[k])
        section+=detail("查看独立评分用的参考表",gold) if item["first"]["correct"] else "<h3>参考结果</h3>"+gold
        section+=detail("首答 SQL 与执行反馈","".join(snippet(step.get("sql",step.get("probe","")))+
                                       (snippet(step["error"]) if "error" in step else "") for step in orig["attempts"]))
        section+='<p class="note">一致性规则　'+e(" / ".join(item["warnings"]) or "未触发")+'</p>'
        if "fresh" in item:
            extra=read(ROOT/"fresh/first"/k/"record.json")
            same=extra.get("sql")==orig.get("sql")
            section+=detail("独立再求解 · 仅供对照，不读取当轮首答",chip(item["fresh"]["correct"])+
                (" 与首次 SQL 逐字一致" if same else " 与首次 SQL 不同")+table(columns(k),extra.get("rows") or [])+
                snippet(extra.get("sql","未交付")))
        section+='<h3>四组盲审</h3>'
        for a,label in list(LABEL.items())[1:]:
            x=item[a]
            r=read(TRIAL/"reviews"/a/(k+".json"))
            text=chip(x["correct"])
            for dec in r["decisions"]:
                text+='<p><b>'+e(ACTION.get(dec.get("action"),"未解析"))+'</b>　'+e(dec.get("reason",""))+'</p>'
                if dec.get("sql"):text+=snippet(dec["sql"])
                ex=dec.get("execution",{})
                if "rows" in ex:text+=table(ex["columns"],ex["rows"])
                if "error" in dec or "error" in ex:text+=snippet(dec.get("error",ex.get("error")))
            summ=f'{label}　{ACTION[x["action"]]}　·　{len(x["calls"])} 次请求　·　{"符合参考" if x["correct"] else "偏离参考"}'
            section+=detail(summ,text)
        cards.append(section+"</article>")
    lines=[]
    for a,label in (LABEL|({"fresh":"独立再求解"} if "fresh" in stats else {})).items():
        m=stats[a]
        lines.append([label,f'{m["correct"]}/24',m["calls"],f'{m["input_tokens"]:,}',f'{m["output_tokens"]:,}',
                      m["probes"],m.get("replace_queries","—")])
    overview=table(["阶段","符合参考","模型请求","输入 token","输出 token","主动探查","替换 SQL"],lines)
    nav=''.join(f'<a href="#{k}" title="{e(title)}">{k}</a>' for k,title in TITLES.items())
    style="""*{box-sizing:border-box}body{background:#f4f6f4;color:#172e34;max-width:1160px;margin:0 auto;padding:26px 28px 60px;font:16px/1.65 "Segoe UI","Microsoft YaHei",sans-serif}header{margin-bottom:24px}header small{font-weight:700;letter-spacing:2px;color:#26665a}h1{font-size:32px;margin:8px 0;line-height:1.35}h2{font-size:22px;margin:0;line-height:1.5}h3{font-size:17px;margin:16px 0 6px}a,summary{color:#155c59}nav{display:grid;grid-template-columns:repeat(8,1fr);gap:5px;margin:12px auto}nav a{text-align:center;border:1px solid #b1c9c2;border-radius:6px;padding:5px 0;font-size:15px;font-weight:600;text-decoration:none}a:hover,a:focus{background:#ceebe2}article{display:none;background:#fff;border-top:4px solid #14584e;padding:24px;scroll-margin-top:150px}article:target,body:not(:has(article:target)) article:first-of-type{display:block}.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;font-size:14px}th,td{text-align:right;border-bottom:1px solid #dce6e3;padding:6px 10px}th{background:#e5efec;color:#29524b}td:first-child,th:first-child{text-align:left}.ok,.bad{display:inline-block;padding:2px 9px;background:#def4e9;color:#12624b;font-size:14px;border-radius:5px}.bad{background:#ffeadb;color:#973e14}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#edf2f1;padding:12px;max-height:340px;overflow:auto;font:14px/1.65 Consolas,monospace}summary{cursor:pointer;font-weight:600}details{padding:11px 0;border-bottom:1px solid #e5ebe9}details p{overflow-wrap:anywhere}footer,.note{color:#4c6468;font-size:14px}footer{margin-top:24px}@media(max-width:760px){body{padding:18px 12px}article{padding:14px;scroll-margin-top:7px}nav{grid-template-columns:repeat(6,1fr)}h1{font-size:25px}}"""
    return f'''<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>AutoDataAgent 多轮分析复核</title><style>{style}</style><body>
    <header><small>FYP　 /　 LONGDS V1.1　 /　 24 轮</small>
    <h1>执行成功，结论是否正确？</h1><p>首答 {stats["first"]["correct"]}/24 轮符合参考。下方选题号可看真实输出和各组盲审依据。G 为 GitHub，R 为大学排名，V 为 Netflix。</p></header>
    <nav>{nav}</nav><main>{"".join(cards)}</main><footer><h3>本轮实际成本</h3>{overview}
    <p>复核按各组独立增量计费。输入含缓存。已编写的完整规则可共享重算，全部 {stats['rules']['correct']}/24 轮符合参考。单个错例没有统计排名意义。管理器与证据组是提示对照，不代表完整原系统。</p>
    <p>离线只读页面。仅使用真实记录，无模型请求。所列原文为模型的简短公开判断和执行 SQL。</p></footer></body></html>'''
if __name__=="__main__":
    p=Path(sys.argv[1])
    (p/"多轮复核记录.html").write_text(render(p),encoding="utf8")
