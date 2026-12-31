"""Retrospective analysis, excluded from all blind rates. Never modify candidate data or logs."""
from collections import Counter
import json,statistics
import pandas as pd
from research.counter5_audit import T,F,O,D,read,digest,rows,query,same,columns
from research.counter5_grade import compare,gold

def normalize(df):
    df=df.copy()
    for c in df:
        if pd.api.types.is_datetime64_any_dtype(df[c]):
            df[c]=df[c].dt.strftime("%Y-%m-%d %H:%M:%S")
    return rows(df)

def replay():
    out={}
    for root in (T,F):
        for p in sorted((root/"first").glob("*/record.json")):
            rec=read(p)
            db=p.parent/"input/source.db"
            df,_=query(db,rec["sql"])
            assert list(df)==columns(rec["id"])
            key=root.name+"."+rec["id"]
            assert same(normalize(df),rec["rows"]),key
            out[key]="as saved" if same(rows(df),rec["rows"]) else "timestamp serialization"
    return out

def retrospective():
    ref=gold()
    def original(k):
        return read(T/"first"/k/"record.json")["sql"]
    path=D/"U05/source.db"
    # One post-label interpretation fork. Keep all computations and inputs fixed.
    current=original("U05")
    mark="f.fast_rank <= 5"
    assert current.count(mark)==1
    alternative=current.replace(mark,"t.fast_count > 0")
    witness=current.split(", signals AS (")[0]+"""
    SELECT t.day_part, t.purpose, f.fast_rank, t.compact_count, t.fast_count,
           t.ride_count, t.strict_count, t.strict_fast_count,
           round(t.strict_compact_share,3) AS strict_share
    FROM tracked t JOIN fast_sources f USING(day_part,purpose)
    WHERE t.fast_count>0 AND f.fast_rank>5 ORDER BY f.fast_rank"""
    # Independently remove U04's final display limit to verify the same omitted groups.
    prev=original("U04")
    assert prev.endswith(" LIMIT 5")
    full=prev.removesuffix(" LIMIT 5")
    all_groups=rows(query(path,full)[0])
    assert all_groups[:5]==read(T/"first/U04/record.json")["rows"]
    found=rows(query(path,witness)[0])
    assert [x[:2]+x[3:5] for x in found]==[x[:4] for x in all_groups[5:] if x[3]>0]
    changed=rows(query(path,alternative)[0])
    assert same(changed,read(F/"first/U05/record.json")["rows"])
    assert compare("U05",changed,ref["U05"])["reference_match"]
    unit="""SELECT group_name,size_band,count_value,share,round(count_value/sum(count_value)
            OVER (PARTITION BY group_name),4) AS as_ratio,round(100.0*count_value/
            sum(count_value) OVER (PARTITION BY group_name),4) AS as_percent
            FROM candidate WHERE section='band' ORDER BY group_name, size_band"""
    ratios=rows(query(D/"E02/source.db",unit)[0])
    assert all(x[3]==x[4] for x in ratios)
    assert original("E02").count("ROUND(share, 4)")==1
    pct=original("E02").replace("ROUND(share, 4)","ROUND(share*100, 4)")
    adjusted=rows(query(D/"E02/source.db",pct)[0])
    assert compare("E02",adjusted,ref["E02"])["reference_match"]
    timing={}
    parts={"original":current,"witness":witness,"alternate":alternative}
    for name,sql in parts.items():
        (O/("posthoc_U05_"+name+".sql")).write_text(sql,encoding="utf8")
    # Interleave to reduce warmup bias, exclude the first round.
    for i in range(10):
        names=list(parts)
        for name in names[i%3:]+names[:i%3]:
            _,clock=query(path,parts[name])
            if i:timing.setdefault(name,[]).append(clock)
    return dict(U05=dict(full_U04=all_groups,witness=found,alternate=changed,median_ms={
        k:{metric:statistics.median(x[metric] for x in clocks)/1e6 for metric in ("total_ns","sql_ns")}
        for k,clocks in timing.items()}),E02=ratios)

if __name__=="__main__":
    result=dict(normalized_replay=replay(),**retrospective())
    print(Counter(result["normalized_replay"].values()),result["U05"]["witness"],result["U05"]["median_ms"])
    (O/"retrospective.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
