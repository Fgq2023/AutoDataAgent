"""Compare triggers on shared, independently hand-constructed pairs. Never send to the live agents."""
from research.clarify7_policy import compare,Output
from research.clarify7_audit import O,ROOT,read,tab
import json

def panel():
    b=read(ROOT/"blind_checks.json")
    d=read(ROOT/"direct_food.json")
    result=[]
    def pair(k,issue,options,left,right,root=None,qualification=""):
        def out(x,v):
            return Output((b["meta"]["blind\\"+k[0]+".json"],"independent-v1"),
                          {issue:v},x[0],x[1])
        l=out(left,options[0])
        r=out(right,options[1])
        z=compare(l,r,admissible=True,can_show_both=True)
        assert z["status"]=="compared"
        result.append(dict(turn=k,issue=issue,root=root or k,options=options,qualification=qualification,
                          left=left[0],right=right[0],**z))
    def simple(x,key):return x,{key:x}
    z=b["D02"]
    pair("D02","duplicate count",["excess","all repeated"],
          *[(z[a],{"duplicates_exist":z[a]>0}) for a in ("extra","all_duplicates")])
    pair("D03","standard deviation",["sample","population"],
          *[(b["D03"][a],{}) for a in ("sample","population")],qualification="age witnesses numeric change only")
    pair("F02","tie at pool cut",["label","commission"],
          *[simple(b["F02"][a]["shown"],"ordered_units") for a in ("label","commission")],
          qualification="no actual tie at boundary")
    pair("F06","rank reference",["risk pool","all eligible"],
          *[simple(b["F06"][a]["shortfalls"],"members_and_shortfalls") for a in ("within","all_eligible")])
    z=b["F07_F08"]
    def service(a):
        r=z[a]
        return simple({s:[r["detail"][s]["old"],r["detail"][s]["new"]] for s in r["changed"]},"flag_changes")
    pair("F07","slow threshold",[">",">="],service("greater"),service("inclusive"))
    pair("F07","average",["order","unit"],service("greater"),service("unit_average"))
    def risk(a):
        v=d["outputs"]["F08"][a]
        y=dict(members=sorted(v["top8"]),any_crossing=v["any_crossed"])
        return y,y
    pair("F08","slow threshold",[">",">="],risk("greater"),risk("inclusive"),"F07",
         "conditional on absolute slow-rate difference and label tiebreak, repeated cause")
    z=b["K02"]
    def award(a):
        y={s:z[a][s] for s in ("minimum","finalists","winner")}
        return y,dict(finalists=y["finalists"],winner=y["winner"])
    pair("K02","boundary income bin",["all out","all in"],award("conservative"),award("conventional"),
         qualification="uncertain measurements, not equally exact interpretations")
    pair("K02","ties at fifth place",["fixed 5","include ties"],award("conventional"),award("include_ties"),
         qualification="no actual tie at boundary")
    z=b["K04"]
    pair("K04","threshold inclusion",["strict","inclusive"],
         *[simple([len(z[x]),len(z[y])],"classification_counts") for x,y in [("gt","lt"),("ge","le")]])
    return result

if __name__=="__main__":
    records=panel()
    (O/"panel.json").write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding="utf8")
    tab("panel.csv",[dict(turn=x["turn"],issue=x["issue"],root=x["root"],qualification=x["qualification"],
        endpoints=json.dumps(x["decision_changes"]),**x["policies"]) for x in records])
    for x in records:print(x["turn"],x["issue"],x["delivery_changed"],x["decision_changes"])
