"""Post-grading B06 interpretation check. No rows edited, no counterfactual counted as a live repair."""
import json,statistics
from research.scope6_live import T,ROOT,read,query,core
from research.scope6_cache import lookup
from research.long4_audit import same
def main():
    p=T/"first/B06"
    db=p/"input/source.db"
    rec=read(p/"record.json")
    sql=rec["sql"]
    phrase="FROM similarities QUALIFY"
    assert sql.count(phrase)==1
    revised=sql.replace(phrase,"FROM similarities SEMI JOIN active_range a ON neighbor_key=a.book_key QUALIFY")
    assert same(rec["rows"],core.rows(query(db,sql)[0]))
    alt=core.rows(query(db,revised)[0])
    # Cross-check by reading the natural pre-rank stage directly, rather than reconstructing similarity.
    tail=sql[sql.index("nearest AS (SELECT * FROM similarities QUALIFY"):]
    head="""WITH stable_keys AS (SELECT * FROM full_B06_c_stable_keys),
    components AS (SELECT * FROM full_B06_c_components),
    active_range AS (SELECT * FROM full_B06_c_active_range),
    similarities AS (SELECT * FROM full_B06_c_similarities), """
    adjusted=head+tail.replace(phrase,"FROM similarities SEMI JOIN active_range a ON neighbor_key=a.book_key QUALIFY")
    check="""SELECT seed_key,neighbor_key FROM full_B06_c_nearest n
       ANTI JOIN full_B06_c_active_range a ON n.neighbor_key=a.book_key ORDER BY 1,2"""
    assert same(alt,core.rows(lookup(db,adjusted,["B06"])[0]))
    violations=core.rows(lookup(db,check,["B06"])[0])
    timers={"read_witness":[],"rerank_from_stages":[],"recompute":[]}
    for i in range(6):
        roles=list(timers)
        for role in roles[i%3:]+roles[:i%3]:
            if role=="recompute":_,clock=query(db,revised)
            else:_,clock=lookup(db,check if role=="read_witness" else adjusted,["B06"])
            if i:timers[role].append(clock)
    out=dict(original=rec["rows"],active_only=alt,excluded_pairs=violations,alternate_sql=revised,diagnostic_sql=check,
        median_ns={r:{n:statistics.median(s[n] for s in samples) for n in ("total_ns","sql_ns")} for r,samples in timers.items()})
    print(violations,[x[:2] for x in alt],out["median_ns"])
    (ROOT/"sensitivity.json").write_text(json.dumps(out,indent=2),encoding="utf8")
if __name__=="__main__":main()
