"""Deterministic policies for paired results. Never infer that a proposed reading is valid from SQL success."""
from dataclasses import dataclass
from typing import Any
import json

def fingerprint(value):
    """Caller applies the requested precision, ordering and duplicate semantics."""
    return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(",",":"))

@dataclass(frozen=True)
class Output:
    versions:tuple
    choices:dict
    delivery:Any
    decisions:dict
    ok:bool=True

def compare(left:Output,right:Output,*,admissible:bool,can_show_both:bool):
    """One issue on one fixed state. This never certifies unexamined readings."""
    def unknown(reason):return dict(status="unresolved",reason=reason)
    if not admissible:return unknown("unsupported interpretation")
    if not left.ok or not right.ok:return unknown("failed execution")
    if not left.versions or left.versions!=right.versions:return unknown("different data or definitions")
    if left.choices.keys()!=right.choices.keys():return unknown("missing choice")
    different=[k for k in left.choices if fingerprint(left.choices[k])!=fingerprint(right.choices[k])]
    if len(different)!=1:return unknown("not one isolated choice")
    if left.decisions.keys()!=right.decisions.keys():return unknown("missing endpoint")
    try:
        changes={k:fingerprint(v)!=fingerprint(right.decisions[k]) for k,v in left.decisions.items()}
        full=fingerprint(left.delivery)!=fingerprint(right.delivery)
    except (ValueError,TypeError):return unknown("invalid result")
    flip=any(changes.values())
    if flip and not full:return unknown("inconsistent delivery projection")
    return dict(status="compared",choice=different[0],delivery_changed=full,decision_changes=changes,
        any_decision_changed=flip if changes else None,
        policies=dict(ask_on_disagreement=True,ask_on_answer_change=full,
          ask_on_decision_change=flip if changes else None,
          allow_conditionals="disclose" if not full else ("report_both" if can_show_both else "ask")))

def project(k,rows):
    """Deliveries are ordered only where ordering is itself relevant. Used for replay of exact-shape alternatives."""
    if not rows:raise ValueError("empty result needs interpretation")
    def bag(xs):return sorted(xs,key=fingerprint)
    decisions={}
    ordered=k in {"F01","F02","F03","F04","F05","D05","D06","D08","K03","K04","K05","K06","K07"}
    if k in {"F01","F02","F05","F06","F07","F08"}:
        decisions["units"]=[r[0] for r in rows] if ordered else bag([r[0] for r in rows])
        if k=="F06":decisions["shortfalls"]=bag(rows)
        if k=="F07":decisions["service_flags"]=bag(rows)
        if k=="F08":
            decisions["risk_flags"]=bag([r[:3] for r in rows])
            decisions["any_crossing"]=bag(list({r[3] for r in rows}))
    elif k=="F03":decisions["groups"]=rows
    elif k=="F04":decisions["moves"]=[r[:4] for r in rows]
    elif k=="D02":decisions["duplicates_remaining"]=[rows[0][1]>0,rows[0][2]>0]
    elif k=="D05":decisions["top_four"]=[r[2] for r in rows if r[4]]
    elif k=="K02":decisions["finalists_and_winner"]=bag([r[1:] for r in rows])
    elif k in ("K03","K04","K07"):
        decisions["named_groups"]={side:[r[1] for r in rows if r[0]==side] for side in {r[0] for r in rows}}
        if k in ("K04","K07"):
            j=5 if k=="K04" else 4
            decisions["category_counts"]=rows[0][j:j+2]
    elif k in ("K05","K06"):
        decisions["top_five"]=[r[0] for r in rows]
        if k=="K06":decisions["above_half"]=rows[0][2]
    elif k=="K08":decisions["memberships"]=bag([[r[0],*r[2:]] for r in rows])
    return rows if ordered else bag(rows),decisions
