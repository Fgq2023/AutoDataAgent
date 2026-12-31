"""Post-hoc demonstration of the native certificate on three real cohorts.

Uses explicit definitions supplied by a developer, independent of any answer
labels. This is not an autonomous treatment and cannot repair a wrong mapping.
"""
from collections import Counter
from contextlib import closing
from pathlib import Path
from time import perf_counter_ns
import argparse, json, sqlite3

from agent.verification.threshold import CountBounds, Decision
from agent.state.snapshots import digest
from research.natural3_rules import RETAIL, GITHUB, SNAPSHOT_SHA256

# Reuse the very same witness queries as the full rule. A binary witness is
# sufficient for k=1; the unknown maximum must allow every unlinked candidate.
PURCHASE=RETAIL.split("), multi_no_repeat AS (")[0].replace(
    "SELECT a.customer_id, a.sku,","SELECT a.customer_id, a.sku, a.line_id, a.ordered_at,") + """
) SELECT * FROM evidence ORDER BY line_id"""
ISSUE=GITHUB.split("), repeated AS (")[0]+"""
) SELECT * FROM event_evidence ORDER BY close_id"""
PARENT="""
SELECT parent_asin, count(*) FILTER (WHERE rating<3) AS low_n,
   count(*) FILTER (WHERE rating<3 AND F06='true') AS yes,
   count(*) FILTER (WHERE rating<3 AND F06='uncertain') AS unknown
FROM reviews GROUP BY parent_asin ORDER BY parent_asin"""

def classify(db):
    examples={}
    sizes=Counter()
    def note(tag,bound,label,details):
        decision=bound.decide(1)
        if bound.verify(1,"NO").passed != (decision==Decision.NO):
            raise AssertionError("certificate mismatch")
        sizes[tag+"_"+decision.value]+=1
        if label and label not in examples:
            examples[label]=dict(details,lower=bound.yes,upper=bound.upper,decision=decision.value)
        return decision

    for r in db.execute(PURCHASE):
        same=int(r["first_same"] is not None)
        anon=int(r["first_unlinked"] is not None)
        # Two events of interest are the first known and the first anonymous
        # occurrence. For pointwise existence any one anonymous witness suffices.
        sizes["account_negative"]+=not same
        name="anonymous_candidate" if anon and not same else None
        note("repurchase",CountBounds(same,0,anon,0,0),name,
             {k:r[k] for k in ("line_id","sku","ordered_at","first_same","first_unlinked")})
    for r in db.execute(ISSUE):
        closed=r["closed_at"] is not None
        if not closed:
            sizes["close_missing"]+=1
            note("lifetime",CountBounds(0,0,0,0,None),None,{})
            continue
        prior=r["external_prior"]
        sizes["archive_negative"]+=not prior
        complete=r["opened_at"]>="2015-01-01 00:00:00"
        label=None
        if not prior:
            label="open_before_archive" if not complete else "inside_archive"
        details={k:r[k] for k in ("close_id","opened_at","closed_at","external_prior","external_tied")}
        note("lifetime",CountBounds(prior,0,0,0,0 if complete else None),label,details)
    for r in db.execute(PARENT):
        y,u,n=r["yes"],r["unknown"],r["low_n"]
        sizes["no_confirmed_damage"]+=not y
        sizes["no_low_reviews"]+=not n
        note("damage",CountBounds(y,n-y-u,u,0,0),"uncertain_damage" if u and not y else None,dict(r))
    return dict(sizes),examples

def run(source,first):
    if digest(source)!=SNAPSHOT_SHA256:raise ValueError("different source")
    start=perf_counter_ns()
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        sizes,examples=classify(db)
    cost=perf_counter_ns()-start
    checks={"R02":"account_negative","R04":"repurchase_NO","R05":"repurchase_UNKNOWN",
            "G01":"archive_negative","G02":"lifetime_NO","G03":"lifetime_UNKNOWN","V01":"damage_NO"}
    actual=json.loads(first.read_bytes())
    agreement={k:actual[k]["value"]==sizes.get(v,0) for k,v in checks.items()}
    return dict(counts=sizes,examples=examples,agreement_with_first=agreement,
                local_elapsed_ns=cost,scope="post-hoc fixed definitions; no model; preflight, artifact read and output excluded")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("trial",type=Path)
    parser.add_argument("dest",type=Path)
    p=parser.parse_args()
    result=run(p.trial/"source.db",p.trial/"first.json")
    with p.dest.open("x",encoding="utf8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps(result,ensure_ascii=False,indent=2))
