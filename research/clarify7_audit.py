"""Seal and audit a completed C7 trial. Do not use reference answers for inference."""
from pathlib import Path
import json,hashlib,csv,math,sys,collections,re
from research.clarify7_live import T,ROOT
from research.clarify7_live import I,keys,cases,KEYS,read,save,digest,core,live,columns
from research.clarify7_review import Q,OUT,ARMS,packet,message,bank,sql_for
O=ROOT.parents[1]/"output/FYP-口径歧义与决策盲测"
SEAL=ROOT/"sealed.json"
def seal():
    assert (T/"first/done").exists() and (Q/"done").exists()
    files=[p for d in (T,I,ROOT/"blind",ROOT/"download") for p in d.rglob("*")
        if p.is_file() and p.suffix in (".reply",".request",".json",".db",".duckdb",".csv",".origin",".md")]
    files+=list(ROOT/name for name in ("selection.md","protocol.md","blind_issues.md","second_opinion.md"))
    hashes={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(files)}
    if SEAL.exists():assert hashes==read(SEAL)
    else:save(SEAL,hashes)
    for name in ("lock","review_lock","banks/lock"):
        lock=read(T/(name+".json"))
        for file,sha in lock.get("scripts",lock).items():
            current=Path(__file__).with_name(file)
            if file=="clarify7_cache.py" and digest(current)!=sha:
                # Original isolated process used the shared import. Preserve its locked bytes.
                assert digest(ROOT/"runtime"/file)==sha
            else:assert digest(current)==sha,file
    assert read(T/"lock.json")["protocol"]==digest(ROOT/"protocol.md")
    assert read(T/"lock.json")["selection"]==digest(ROOT/"selection.md")
    for file,sha in read(T/"review_lock.json")["notes"].items():assert digest(ROOT/file)==sha
    return len(hashes)

def equal(a,b):
    if type(a) in (int,float) and type(b) in (int,float):
        return a==b if type(a)==type(b)==int else math.isclose(a,b,rel_tol=1e-11,abs_tol=1e-10)
    if type(a)!=type(b):return False
    if isinstance(a,list):return len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
    return a==b
def tab(name,rows):
    with (O/name).open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
def stats(q,calls):
    r=[read(q/(c+".reply")) for c in calls]
    u=[s["usage"] for s in r if s.get("usage")]
    return dict(calls=len(calls),unknown_usage=len(r)-len(u),
         failures=sum(not s.get("answer") or bool(s.get("tools")) for s in r),
         transport_events=sum(bool(s.get("errors")) for s in r),
         tokens=sum(s["input_tokens"]+s["output_tokens"] for s in u),
         cached_in=sum(s.get("cached_input_tokens",0) for s in u),
         output_tokens=sum(s["output_tokens"] for s in u))
def labor(h):
    return [e["call"] for e in h if e.get("call")]
def replay(k,source,anchor,r,a,packet_k,results):
    log=r["history"]
    prior=[]
    for e in log:
        name=e["call"]
        assert read(Q/(name+".request"))["prompt"]==message(a,packet_k,prior)
        prior.append(e)
        for index,z in enumerate(e.get("tests",[])):
            entry=dict(id=k,arm=a,call=name,idx=index,choice=z["test"].get("choice",""),
                 elapsed_ms=z["elapsed_ns"]/1e6,error=z.get("error",""),replay="",cached="")
            if not entry["error"]:
                sql=sql_for(anchor,z["test"])
                entry["cached"]=int(bool(re.search(r"\bfull_\w+",sql,re.I)))
                df,_=bank.lookup(source,sql,bank.paths_for(k,True))
                seen=core.rows(df)
                entry["replay"]="same" if list(df)==z["columns"] and equal(z["rows"],seen) else "inspect"
            results.append(entry)

def analyze():
    sealed=seal()
    matches=[]
    checks=[]
    calls={"first":[],"review":[]}
    rows=[]
    for k in keys():
        base=T/"first"/k
        src=base/"input/source.db"
        rec=read(base/"record.json")
        assert digest(src)==rec["source"]
        p=packet(k)
        assert [x["id"] for x in p["history"]]==cases(k[0])[:int(k[1:])-1]
        for h in p["history"]:
            raw=read(T/"first"/h["id"]/"record.json")
            assert h=={s:raw.get(s) for s in h}
        assert p["current"]["question"]==read(ROOT/"blind"/(k[0]+".json"))[k]["question"]
        anchor=rec.get("sql")
        meta=rec.get("artifact",{}).get("meta",{})
        if anchor:
            path=T/rec["artifact"]["path"]
            assert digest(path)==rec["artifact"]["sha256"]
            assert core.rows(core.read_table(path,meta))==rec["rows"]
            df,_=live.query(src,anchor)
            matches.append(dict(id=k,equal=equal(rec["rows"],core.rows(df)),columns=list(df)==columns(k)))
        b=read(bank.BANK/(k+".json"))
        assert b["source"]==rec["source"] and digest(bank.BANK/(k+".duckdb"))==b["sha256"]
        firstcalls=labor(rec["attempts"])
        calls["first"]+=firstcalls
        for name in firstcalls:
            prompt=read(T/"first"/(name+".request"))["prompt"]
            assert core.dump(read(base/"packet.json"))[1:-1] in prompt
        basecost=stats(T/"first",firstcalls)
        rows.append(dict(id=k,arm="first",initial="",action=rec["status"],question="",issue="",reason="",
                  **basecost,first_tokens=stats(T/"first",firstcalls[:1])["tokens"],
                  sql_count=sum(bool(e.get("sql") or e.get("probe")) for e in rec["attempts"]),
                  sql_failures=sum(bool(e.get("error") or e.get("result",{}).get("error")) for e in rec["attempts"]),
                  db_ms=(meta.get("total_ns",0)+sum(e.get("result",{}).get("total_ns",0) for e in rec["attempts"]))/1e6,
                  save_ms=b["total_ns"]/1e6,save_bytes=b["bytes"],stages=len(b["items"]),
                  unsaved=sum("error" in j for j in b["items"])))
        for a in ARMS:
            r=read(OUT/a/(k+".json"))
            replay(k,src,anchor,r,a,p,checks)
            log=r["history"]
            tests=[t for e in log for t in e.get("tests",[])]
            c=labor(log)
            calls["review"]+=c
            rows.append(dict(id=k,arm=a,initial=log[0].get("initial",""),action=r["action"] or "no_action",
                 question=log[-1].get("question",""),issue=log[-1].get("issue",""),reason=log[-1].get("reason",""),
                 **stats(Q,c),first_tokens=stats(Q,c[:1])["tokens"],sql_count=len(tests),
                 sql_failures=sum("error" in t for t in tests),db_ms=sum(t["elapsed_ns"] for t in tests)/1e6,
                 save_ms=0,save_bytes=0,stages=0,unsaved=0))
    for d,names in calls.items():
        assert len(names)==len(set(names))
        for ext in ("reply","request"):assert sorted(names)==sorted(p.stem for p in (T/d).glob("*."+ext))
    tab("decisions.csv",rows)
    if checks:tab("probes.csv",checks)
    summary={}
    for a in ["first",*ARMS]:
        records=[r for r in rows if r["arm"]==a]
        counts={s:sum(r[s] for r in records) for s in list(records[0])[7:]}
        counts.update(initial=collections.Counter(r["initial"] for r in records),
                   action=collections.Counter(r["action"] for r in records),
                   probed=sum(r["sql_count"]>0 for r in records))
        summary[a]=counts
    audit=dict(files=sealed,sha256=digest(SEAL),summary=summary,replays=matches,
         probes=collections.Counter(s["replay"] for s in checks),
         probes_using_bank=sum(s["cached"]==1 for s in checks))
    (O/"audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps(audit,ensure_ascii=False))
if __name__=="__main__":analyze()
