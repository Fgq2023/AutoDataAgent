"""Retrospective check on the naturally produced B07/B08 SQL, no output intervention."""
import json,statistics
from research.scope6_live import T,ROOT,read,query
from research.scope6_cache import lookup

# The union is taken exactly from the live plan. Membership premise is checked
# independently against each underlying monitoring set by the trajectory audit.
def main():
    out={}
    for k in ("B07","B08"):
        rec=read(T/"first"/k/"record.json")
        db=T/"first"/k/"input/source.db"
        union=rec["sql"].split("stable_keys AS (",1)[1].split("), ",1)[0]
        assert "prev_B02" in union and "prev_B05" in union and "prev_B06" in union
        count_check=f"""WITH candidate AS ({union}), n AS (
          SELECT min(current_count) AS lo,max(current_count) AS hi,count(current_count) as known,count(*) AS total FROM prev_B05)
        SELECT count(*) AS unique_keys, count(book_key) AS known_keys,
          (SELECT lo FROM n) AS low, (SELECT hi FROM n) AS high,
          (SELECT known=total AND total>0 FROM n) AS no_missing FROM candidate"""
        full="SELECT book_key FROM full_B06_c_stable_keys ORDER BY book_key"
        proof=query(db,count_check)[0].iloc[0].tolist()
        got=query(db,"SELECT book_key FROM ("+union+") ORDER BY book_key")[0].book_key.tolist()
        original=lookup(db,full,["B06"])[0].book_key.tolist()
        partial=set(query(db,"SELECT book_key FROM prev_B05 WHERE membership IN ('retained','entered') UNION SELECT book_key FROM prev_B06")[0].book_key)
        assert len(got)==proof[0]==proof[1]==proof[2]==proof[3] and proof[4]
        assert got==original
        times={"count":[],"full":[]}
        for i in range(8):
            for name in (("count","full") if i%2 else ("full","count")):
                _,tm=query(db,count_check) if name=="count" else lookup(db,full,["B06"])
                if i:times[name].append(tm)
        out[k]=dict(query=union,full=original,earlier_union=sorted(partial),supplement=sorted(set(got)-partial),
                    output_order=[r[0] for r in rec["rows"]],median_ns={name:{metric:statistics.median(x[metric] for x in samples)
                    for metric in ("total_ns","sql_ns")} for name,samples in times.items()})
    (ROOT/"union.json").write_text(json.dumps(out,indent=2),encoding="utf8")
    print([(k,x["supplement"],x["median_ns"]) for k,x in out.items()])
if __name__=="__main__":main()
