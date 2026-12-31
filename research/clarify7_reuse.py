"""Diagnostic on frozen adjacent responses. No manual SQL or gold in the edit trigger."""
from research.clarify7_review import ARMS,OUT,T,ROOT,keys,bank,read,save,sql_for,ns,core,message,packet
from research.clarify7_policy import compare,Output,project
from research.clarify7_audit import stats,digest

def apply_previous(previous,rec):
    seen=set()
    events=[]
    for h in previous['history']:
        for z in h.get("tests",[]):
            test=z["test"]
            if "error" in z or not test.get("edits") or test.get("sql"):continue
            start=ns()
            ev=dict(edits=test["edits"])
            events.append(ev)
            try:
                s=sql_for(rec["sql"],test)
            except ValueError:
                ev.update(status="no unique match",ns=ns()-start)
                continue
            if s in seen:
                ev.update(status="already tested",ns=ns()-start)
                continue
            seen.add(s)
            try:
                # The anchor programs predate the stage store. No materialized CTE required.
                df,clock=bank.lookup(T/"first"/rec["id"]/"input/source.db",s,[])
                assert list(df)==rec["task"]["columns"]
                alt=core.rows(df)
                def view(x,b):return Output((rec["source"],),{"previous SQL choice":b},*project(rec["id"],x))
                changes=compare(view(rec["rows"],0),view(alt,1),admissible=True,can_show_both=True)
                ev.update(status="check semantics",out=alt,sql=s,structural_difference=changes,**clock)
            except Exception as ex:ev.update(status="failed",error=str(ex)[:250])
            ev["ns"]=ns()-start
    return events

def main():
    assert (T/"review/done").exists()
    results=[]
    for k in keys():
        if k[1:]=="01":continue
        prev=k[0]+str(int(k[1:])-1).zfill(2)
        r=read(T/"first"/k/"record.json")
        for a in ARMS:
            past=read(OUT/a/(prev+".json"))
            results.append(dict(id=k,previous=prev,role=a,events=apply_previous(past,r)))
    save(ROOT/"reuse.json",results)
    print('adjacent histories',len(results))
    for r in results:
        for e in r['events']:print(r["id"],r["role"],e["status"],round(e["ns"]/1e6,2))

def supplement():
    q=ROOT/"prior/review"
    assert (q/"done").exists()
    lock=read(q.parent/"lock.json")
    k="F08"
    for a in ARMS:
        p=packet(k)
        old=read(OUT/a/"F07.json")["history"]
        assert digest(OUT/a/"F07.json")==lock["history"][a]
        rec=read(q.parent/"decisions"/a/(k+".json"))
        calls=[]
        for i,e in enumerate(rec["history"]):
            name=e["call"]
            calls.append(name)
            ext=dict(p,prior_review=dict(turn="F07",history=old,user_reply=None))
            assert read(q/(name+".request"))["prompt"]==message(a,ext,rec["history"][:i])
            if i==0:assert message(a,p,[])==read(T/"review"/(name+".request"))["prompt"]
            for t in e.get('tests',[]):
                if 'error' in t:continue
                sql=sql_for(p["current_answer"]["sql"],t['test'])
                df,_=bank.lookup(T/"first"/k/"input/source.db",sql,bank.paths_for(k,True))
                assert core.rows(df)==t["rows"] and list(df)==t["columns"]
        print(a,rec["action"],stats(q,calls),rec["history"][-1]["reason"][:400])
if __name__=="__main__":
    if not (ROOT/"reuse.json").exists():main()
    supplement()
