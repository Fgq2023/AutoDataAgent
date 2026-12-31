"""Prospective equal-capability runtime for original ambiguity and decision probes."""
from concurrent.futures import ThreadPoolExecutor
import time
from research.clarify7_live import T,ROOT,keys,core,read,save,digest,ns,code
from research.natural3_live import request
from research.clarify7_cache import bank

ARMS={
"self":"Self-check your analysis as a careful expert. Decide how to handle ambiguity and whether to ask. Use any strategy, including running contrasting interpretations if useful.",
"manager":"Act as an independent analytical state manager. Inspect relevant dependencies, competing definitions and ongoing validity. Select probes and interventions freely to secure the requested decision. Reuse or roll back assumptions as appropriate. Clarify unresolved business choices if useful.",
"air":"Act as an active disambiguator. Treat the submitted SQL as anchor. Seek its strongest plausible competing reading grounded in this conversation. Run competing queries to compare actual results where useful. Prune equivalent outputs and favor a concrete contrastive question when a material difference remains. Use judgment, including conditional answers.",
"av":"Track the exact decisions the user needs. Seek unresolved business choices. Use the cheapest sufficient evidence to test whether plausible interpretations actually change a requested decision. Separate score changes from changed decisions. Prefer a targeted question when a single decision is needed and depends on the missing preference, otherwise state conditions or assumptions."}
COMMON="""Audit the CURRENT analysis before delivery. No known error or ambiguity. Maximize correctness and useful coverage, minimize unnecessary user interruptions, probes and model cost. No gold, future instructions or preference prior. Be faithful to the original questions and history. Do not invent ambiguity, faults, thresholds or additional decisions. An explicitly requested scenario comparison is not missing intent. Separate ordinary bugs from ambiguity. All roles can test alternative interpretations, reuse, rerun from scratch, and give conditional results. Before probing record what you would do now in initial. Payment is per model call and SQL. No need to probe resolved questions. If testing, isolate one choice at a time, hold all else fixed and give concrete observed contrasts. A stable comparison is useful too.
Use only the supplied text and read-only DuckDB 2.0 SELECT/WITH. No external tools, paths or files. Each original CSV is a table named by its stem (blank=NULL, rowid from 0). Do not emit individual student names. prev_F01 etc are prior submitted answers. Stage catalog: [table name, kind, limited, rows, fields]. Includes current and previous full named CTE results, and supported before-limit/rank tables. A saved stage describes its producer only. Use any, or the original data and SQL. Stage names are literal. SQL diagnostics up to 300 rows, 50 columns, aggregate where necessary.
Return one JSON object only, no fences. At most 3 calls total including errors. Last call must decide.
{"initial":"answer|state|ask|withhold","action":"probe|answer|state|ask|withhold","issue":"specific unresolved choice or none","reason":"concise concrete explanation with observations if any","question":"if asking give actual concise clarification, otherwise empty","tests":[{"choice":"controlled interpretation change","sql":"full alternate SELECT or independent probe"}]}
answer = proceed. state = proceed with explicit assumptions or conditional branches (give them in reason). ask = interrupt to clarify. withhold = cannot deliver. probe = request tests, receive actual results, then decide. Only probe actions run tests. Can batch up to 6 tests in one call. Instead of sql, a test can use "edits":[["literal substring in current_answer.sql","replacement"],...] applied in order, each old substring must occur exactly once. Can also run both alternatives together in one SQL. Keep questions and reasons short. Do not claim unobserved flips."""
Q=T/"review"
OUT=T/"decisions"
FINAL=("answer","state","ask","withhold")

def sql_for(anchor,test):
    if test.get("sql"):return test["sql"]
    if not test.get("edits") or not anchor:raise ValueError("specify sql or edits")
    sql=anchor
    for a,b in test["edits"]:
        if not a or sql.count(a)!=1:raise ValueError(f"expected one occurrence of {a[:170]!r}, got {sql.count(a)}")
        sql=sql.replace(a,b)
    return sql

def packet(k):
    base=T/"first"/k
    data=read(base/"packet.json")
    data["stages"]=bank.ledger(k,True)
    r=read(base/"record.json")
    data["current_answer"]={n:r.get(n) for n in ("sql","status","rows","attempts")}
    return data

def message(a,p,h):
    return COMMON+"\n"+ARMS[a]+"\n"+core.dump(dict(**p,call=len(h)+1,feedback=h))
def evaluate(k,anchor,test):
    r=dict(test=test)
    start=ns()
    try:
        sql=sql_for(anchor,test)
        df,clock=bank.lookup(T/"first"/k/"input/source.db",sql,bank.paths_for(k,True))
        result=dict(columns=list(df),rows=core.rows(df))
        if len(core.dump(result))>26000:raise ValueError("aggregate long output further")
        r.update(**result,**clock)
    except Exception as e:r["error"]=str(e)[:550]
    r["elapsed_ns"]=ns()-start
    return r
def run(k,a):
    t=ns()
    p=packet(k)
    h=[]
    answer=None
    for i in range(3):
        name=k+"_"+a+str(i)
        prompt=message(a,p,h)
        event=dict(call=name)
        h.append(event)
        if len(prompt)>287000:
            event["error"]="context overflow"
            break
        try:
            msg=request(Q,name,prompt)
            obj=core.decode(msg)
            act=obj["action"]
            event.update({s:obj.get(s,"") for s in ("initial","action","issue","reason","question")})
            if act in FINAL:
                if act=="ask" and not obj.get("question"):raise ValueError("ask requires a question")
                answer=act
                break
            if act!="probe" or i>=2 or not 1<=len(obj["tests"])<=6:raise ValueError("invalid probe or action")
            event["tests"]=[evaluate(k,p["current_answer"]["sql"],x) for x in obj["tests"]]
        except Exception as exc:event["error"]=str(exc)[:500]
    save(OUT/a/(k+".json"),dict(id=k,role=a,history=h,action=answer,elapsed_ns=ns()-t))
    print(k,a,len(h),answer,flush=True)

def main():
    Q.mkdir(exist_ok=True)
    for a in ARMS:(OUT/a).mkdir(parents=True,exist_ok=True)
    lock=dict(first=digest(T/"lock.json"),bank=digest(bank.BANK/"lock.json"),roles=ARMS,
              scripts=code("clarify7_review clarify7_cache scope6_cache scope6_views"),
              notes={p:digest(ROOT/p) for p in ("blind_issues.md","second_opinion.md")})
    if not (T/"review_lock.json").exists():save(T/"review_lock.json",lock)
    else:assert read(T/"review_lock.json")==lock
    with ThreadPoolExecutor(8) as ex:
        pending=keys()
        jobs=[]
        while pending:
            for k in pending.copy():
                if not all((bank.BANK/(j+".json")).exists() for j in bank.paths_for(k,True)):continue
                idx=keys().index(k)%4
                for a in list(ARMS)[idx:]+list(ARMS)[:idx]:
                    if not (OUT/a/(k+".json")).exists():jobs.append(ex.submit(run,k,a))
                pending.remove(k)
            for j in jobs:
                if j.done():j.result()
            if pending:time.sleep(.4)
        for j in jobs:j.result()
    (Q/"done").touch()
if __name__=="__main__":main()
