"""Standalone deterministic diagnostic of coverage, never an instruction to broaden an analysis.

Only certified orders and unrounded values may be passed to covers_threshold.
This rule does not infer an unstated business threshold. All observed comparisons
in this run use the actual materialized pre-cut relation, not synthetic cases.
"""
from collections import Counter
import json,time
import duckdb
from contextlib import closing
from research.scope6_live import ROOT,T,keys,ns,read,digest,ident
from research.scope6_cache import BANK

def covers_threshold(boundary,cutoff,inclusive,*,same_order,uncut_beyond_display,exact):
    """Can membership above cutoff be reconstructed from a descending prefix?"""
    if not (same_order and exact):return None
    if uncut_beyond_display:return True
    if boundary is None:return None
    if (boundary<cutoff if inclusive else boundary<=cutoff):return True
    return None

def proof(k):
    bank=read(BANK/(k+".json"))
    item=next((x for x in bank["items"] if x["table"]=="full_"+k+"_all_answer" and "rows" in x),None)
    if not item:return None
    original=read(T/"first"/k/"record.json")
    if original["status"]!="finished":return None
    db=BANK/(k+".duckdb")
    assert digest(db)==bank["sha256"]
    t=ns()
    with closing(duckdb.connect(str(db),read_only=True,config={"enable_external_access":"false"})) as conn:
        cols=original["task"]["columns"]
        if item["columns"]!=cols:return dict(status="schema differs")
        raw=original["rows"]
        sql="WITH displayed AS (SELECT * FROM (VALUES "+",".join(["("+",".join(["?"]*len(cols))+")"]*len(raw))+"))"
        flat=[x for row in raw for x in row]
        rel=ident(item["table"])
        a=conn.execute(sql+" SELECT count(*) FROM (SELECT * FROM displayed EXCEPT ALL SELECT * FROM "+rel+")",flat).fetchone()[0]
        delta=conn.execute(sql+" SELECT * FROM ("+"SELECT * FROM "+rel+" EXCEPT ALL SELECT * FROM displayed) LIMIT 1",flat).fetchall()
    return dict(status="different" if a else "strict subset" if delta else "complete at this stage",
                remaining_cut=item["limited"],displayed=len(raw),above_cut=item["rows"],
                missing_display_rows=a,witness=delta,check_ns=ns()-t)
def main():
    assert (T/"first/done").exists()
    info={}
    for k in keys():
        try:v=proof(k)
        except Exception as exc:v=dict(status="inconclusive",reason=str(exc)[:200])
        if v:info[k]=v
    (ROOT/"bounds.json").write_text(json.dumps(info,indent=2,ensure_ascii=False,default=str),encoding="utf8")
    print(Counter(x["status"] for x in info.values()))
if __name__=="__main__":main()
