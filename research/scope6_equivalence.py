"""Independently rerun the full producer SQL, checking the persisted relation as a multiset.

No caching is used to compute the comparison side, even if the bank builder reused
a preceding stage. This does not assert that a stage covers a future business domain.
"""
import duckdb,time
from contextlib import closing
from research.scope6_cache import BANK,arm_lock,open_source
from research.scope6_live import ROOT,T,keys,read,save,ident,lit,ns,digest

CHECK=ROOT/"equivalence"

def validate(k):
    bank=read(BANK/(k+".json"))
    p=BANK/(k+".duckdb")
    assert digest(p)==bank["sha256"]
    db=T/"first"/k/"input/source.db"
    assert digest(db)==bank["source"]
    out=[]
    with closing(duckdb.connect(":memory:",config={"threads":2,"memory_limit":"2200MB","allow_unsigned_extensions":"false"})) as con:
        open_source(con,db)
        con.execute(f"ATTACH {lit(p)} AS saved (READ_ONLY)")
        arm_lock(con)
        for j,item in enumerate(bank["items"]):
            if "error" in item:continue
            sql=item["sql"].rstrip().removesuffix(";")
            dst="saved.main."+ident(item["table"])
            t=ns()
            row=dict(table=item["table"],count=item["rows"],reused=item.get("upstream_reuse",False))
            try:
                assert len(con.extract_statements(sql))==1
                con.execute("CREATE TEMP TABLE verified_result AS\n"+sql)
                types=con.execute("DESCRIBE verified_result").fetchall()
                row["schema"]=[x[:2] for x in types]==[x[:2] for x in con.execute("DESCRIBE "+dst).fetchall()]
                row["recomputed"]=con.execute("SELECT count(*) FROM verified_result").fetchone()[0]
                def diff(proj):
                    return con.execute(f"SELECT COUNT(*) FROM (SELECT {proj} FROM verified_result EXCEPT ALL SELECT {proj} FROM {dst})").fetchone()[0]
                row["unmatched"]=diff("*")
                if row["unmatched"]:
                    proj=",".join(f"round({ident(x[0])},7)" if x[1] in ("DOUBLE","FLOAT","REAL") else ident(x[0]) for x in types)
                    row["unmatched_7dp"]=diff(proj)
            except Exception as exc:row["error"]=str(exc)[:300]
            finally:con.execute("DROP TABLE IF EXISTS temp.main.verified_result")
            row["elapsed_ns"]=ns()-t
            out.append(row)
    save(CHECK/(k+".json"),out)
    print(k,len(out),sum(not x.get("schema") or x.get("unmatched") or x.get("count")!=x.get("recomputed") for x in out),flush=True)

def main():
    CHECK.mkdir(exist_ok=True)
    pending=[k for k in keys() if not (CHECK/(k+".json")).exists()]
    while pending:
        for k in pending.copy():
            if not (BANK/(k+".json")).exists():continue
            validate(k)
            pending.remove(k)
        if pending:time.sleep(3)
if __name__=="__main__":main()
