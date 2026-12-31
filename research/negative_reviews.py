"""Versioned evidence replay for AutoDataAgent. No model/network or live messages.

Run from data-agent: python -B -m research.negative_reviews SOURCE_ROOT OUTPUT_DIR
SOURCE_ROOT contains the pinned SemMV checkout and evergreen-accumulator.py.
The controlled oracle's stable, three-valued reference is not a human gold label.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Callable

import pandas as pd

from agent.core.config import AgentConfig
from agent.core.orchestrator import Orchestrator
from agent.core.task_spec import TaskSpec
from agent.core.types import Step, TaskGraph
from agent.planning.mock_planner import MockPlanner
from agent.planning.replanner import Replanner
from agent.state import snapshots
from agent.state.manager import StateManager
from agent.tools.base import Tool
from agent.tools.builtins._io import artifact_path, write_df_artifact
from agent.verification.threshold import CountBounds, EvidenceKey, collect, resolve


SHA = "5157199b24103d04007967bb8ca8abd65d1d58c4"
TABLE = "benchmark/data/reviews/"
STORE = "experiments/e2e/inputs/mv_store/vllm/trace/A2/run0/execution/"
PINS = {
    TABLE+"reviews.csv": "f15fccc5b76493dda0fb070cef516a88347aad775eb919022b7ccd4eb4409127",
    TABLE+"semantic_labels.csv": "d54d4de2c902c672a34a42dcd273367e949a6fe45254829b8c8ff83025f3f915",
    TABLE+"operator_templates.json": "c2ec45047f64eb887079e9b7bb55c09361b108be86fb452fb65a5b5608acf60f",
    STORE+"A2_2.json": "7f7999be723bd24f294b3091ba55449216a27c6d9e2402d7e386f5a52c107e6a",
}
TOPICS = ("F03", "F05", "F06", "F08", "F21")
SUBSET = frozenset(TOPICS[:4])
STAGES = {"critical": 2, "through3": 3, "all_reviews": 5, "repeat_critical": 2}
KS = (1, 5)
COLS = ["group", "topic", "k", "decision", "lower", "upper", "eligible", "prior", "before"]
ARMS = ("direct", "combined", "guard")


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write(path, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def load_stop(root):
    """Load the two audited methods from the previous, locally verified replay."""
    helper = Path(__file__).resolve().parents[2]/"output"/"FYP-SemMV-原始证据复核"/"evergreen_check.py"
    source = root/"evergreen-accumulator.py"
    code = helper.read_bytes()
    if (sha256(code).hexdigest() != "31fa0b8b5709d1e4ec662281eb02f401e0cf8181c1ab91faa87c72cb499560e7"
            or snapshots.digest(source) != "72d4ecb2d0a95e9eb6c9595ffbd817e6eaabff32b7b867d000b824b31c89f1f9"):
        raise ValueError("Unexpected Evergreen adapter or source version")
    env = {"__name__": "pinned_adapter"}
    exec(compile(code, str(helper), "exec"), env)
    return env["load"](source)


@dataclass(frozen=True)
class Row:
    ref: int
    group: str
    star: int
    content: str
    hint: bool | None


def key(row, topic, versions):
    return EvidenceKey(versions[topic], row.content)


def bm25(texts, queries):
    def tokens(s):
        return re.findall(r"[a-z0-9]+", s.lower())
    docs = [Counter(tokens(x)) for x in texts]
    df = Counter(k for doc in docs for k in doc)
    avg = sum(sum(doc.values()) for doc in docs) / len(docs)
    scores = {}
    for topic, query in queries.items():
        weights = {w: math.log((len(docs)+1)/(df[w]+0.5)) for w in sorted(set(tokens(query)))}
        scores[topic] = []
        for doc in docs:
            norm = 1.2*(0.25+0.75*sum(doc.values())/avg)
            scores[topic].append(sum(v*doc[w]*2.2/(doc[w]+norm) for w,v in weights.items()))
    return scores


def inputs(root):
    src = root/("SemMV-"+SHA)
    pins = {str((src/name).resolve()): h for name,h in PINS.items()}
    snapshots.check_inputs(pins)
    meta = json.loads((src/TABLE/"operator_templates.json").read_bytes())["templates"]
    specs = {x["template_id"]:x["semantic_spec"]["predicate"] for x in meta}
    old = json.loads((src/STORE/"A2_2.json").read_bytes())
    if old["predicate"] != specs["F02"] or old["model"] != "openai/llama-3.3-70b":
        raise ValueError("wrong view")
    hint = dict(old["decisions"])
    raw = read(src/TABLE/"reviews.csv")
    raw_labels = read(src/TABLE/"semantic_labels.csv")
    ids = {x["review_id"] for x in raw}
    labels = {x["review_id"]:x for x in raw_labels}
    if (ids != labels.keys() or len(ids) != len(raw) or len(ids) != len(raw_labels)
            or not hint.keys() <= ids or len(hint) != old["rows"]):
        raise ValueError("incomplete snapshot")
    groups = {g:f"g{i:04d}" for i,g in enumerate(sorted({r["parent_asin"] for r in raw}))}
    versions = {q:digest((q, specs[q], PINS[TABLE+"semantic_labels.csv"])) for q in TOPICS}
    rows, lookup, texts = [], {}, []
    for i, r in enumerate(raw):
        rid = r["review_id"]
        fields = (r["review_title"], r["review_text"])
        if not r["parent_asin"] or r["rating"] not in {f"{x}.0" for x in range(1,6)}:
            raise ValueError("missing or invalid eligibility field")
        row = Row(i, groups[r["parent_asin"]], int(float(r["rating"])), digest(fields), hint.get(rid))
        rows.append(row)
        texts.append(" ".join(fields))
        for q in TOPICS:
            value = {"true":True, "false":False, "uncertain":None}[labels[rid][q]]
            if lookup.setdefault(key(row,q,versions),value) is not value:
                raise ValueError("identical inputs disagree; cannot use content caching")
    rank = bm25(texts, {q:specs[q] for q in TOPICS})
    return rows, versions, rank, lookup.__getitem__, pins


def baseline(scope, cache, observe, stop, thresholds=KS):
    """Independent Evergreen counter + exact view cache, with unknowns left unresolved."""
    n = len(scope)
    freq = Counter(token for _, token in scope)
    pos = neg = unresolved = 0
    for token, w in freq.items():
        if token in cache:
            val = cache[token]
            pos += w*(val is True)
            neg += w*(val is False)
            unresolved += w*(val is None)
    for token, w in freq.items():
        if token in cache:
            continue
        if all(stop(n, k, pos+neg, pos) or n-neg-unresolved < k <= pos+unresolved for k in thresholds):
            break
        val = cache[token] = observe(token)
        pos += w*(val is True)
        neg += w*(val is False)
        unresolved += w*(val is None)
    return CountBounds(pos, neg, unresolved, n-pos-neg-unresolved, 0)


def evaluate(rows, versions, rank, judge: Callable, stop, arm, stage, cache, previous, thresholds=KS):
    # The group universe is deliberately fixed even when a group has no eligible rows.
    if arm not in ARMS:
        raise ValueError("unrecognized arm")
    by_group = defaultdict(list)
    for r in rows:
        by_group[r.group].append(r)
    start = len(cache)
    metrics = Counter()
    out = []
    for group, members in sorted(by_group.items()):
        eligible = [r for r in members if r.star <= STAGES[stage]]
        metrics["in_scope"] += len(eligible)
        for q in TOPICS:
            def order(r):
                # No old negatives are excluded. Missing history sorts between positive and negative.
                priority = {True:0, None:1, False:2}[r.hint] if q in SUBSET and arm != "direct" else 0
                return priority, -rank[q][r.ref], r.ref
            scope = [(r.ref, key(r,q,versions)) for r in sorted(eligible,key=order)]
            before = collect(scope, cache, missing_cap=0)
            if arm == "guard":
                # No trusted caller-supplied rate: recompute the interval from this scope.
                state = resolve(scope, cache, thresholds, judge, missing_cap=0)
            else:
                state = baseline(scope, cache, judge, stop, thresholds)
            if state != collect(scope,cache,missing_cap=0):
                raise ValueError("misaligned evidence")
            for k in thresholds:
                prior = previous[group,q,k] if previous is not None else "-"
                # Baselines use the Evergreen stop condition and their own classifications.
                choice = state.decide(k).value if arm=="guard" else (
                    "YES" if state.yes >= k else "NO" if len(scope)-state.no < k else "UNKNOWN")
                if choice != "UNKNOWN" and not state.verify(k,choice).passed:
                    raise ValueError("Boolean not certified")
                if choice=="UNKNOWN" and (state.decide(k).value != choice or not state.settled(k)):
                    raise ValueError("premature abstention")
                if prior == "NO":
                    metrics["previous_no"] += 1
                    if before.verify(k,prior).passed:
                        metrics["still_proven"] += 1
                    else:
                        metrics["reopened"] += 1
                    metrics["no_to_"+choice] += 1
                metrics[choice] += 1
                if len(scope) < k:
                    metrics["structural_no"] += 1
                out.append((group,q,k,choice,state.yes,state.upper,len(scope),prior,before.decide(k).value))
    metrics.update(dict(new_calls=len(cache)-start,cumulative=len(cache),decisions=len(out),
                        distinct_texts=len({x.input_version for x in cache})))
    return pd.DataFrame(out,columns=COLS),dict(metrics)


class ReviewTool(Tool):
    name = "review_threshold"
    input_contract = {"source":"Frozen review manifest","name":"Rating scope","parent":"Previous decision table"}
    required_args = {"source":str,"name":str}
    optional_args = {"parent":str}
    artifact_args = ["parent"]
    output_contract = {"kind":"dataframe"}
    semantic_rules = [{"name":"row_count_positive"}]

    def __init__(self, source, bundle, stop, arm):
        self.source, self.bundle, self.stop, self.arm = source, bundle, stop, arm
        self.cache = {}
        self.reports = {}
        self.probes = []
        self.previous = None

    def run(self,args,ctx):
        pins = self.bundle[-1]
        snapshots.check_inputs(pins)
        if Path(args["source"])!=self.source or json.loads(self.source.read_bytes())!=pins:
            raise ValueError("unexpected source")
        name = args["name"]
        if name!=list(STAGES)[len(self.reports)]:
            raise ValueError("unexpected query")
        prior = None
        if self.previous:
            art = args["parent"]
            path = artifact_path(ctx.run_dir,art)
            if not art.valid or (art.name,snapshots.digest(path))!=self.previous:
                raise ValueError("wrong history version")
            items = read(path)
            prior = {(x["group"],x["topic"],int(x["k"])):x["decision"] for x in items}
            if len(items)!=len(prior):
                raise ValueError("duplicate history entries")
        rows, versions, rank, judge, _ = self.bundle
        first = {}
        for row in rows:
            first.setdefault(row.content,row.ref)
        topics = {v:q for q,v in versions.items()}
        def logged(token):
            value = judge(token)
            self.probes.append(dict(stage=name,topic=topics[token.predicate],
                                    input_index=first[token.input_version],
                                    result="uncertain" if value is None else str(value).lower()))
            return value
        df, stats = evaluate(rows,versions,rank,logged,self.stop,self.arm,name,self.cache,prior)
        art = write_df_artifact(ctx.run_dir,name,df)
        self.previous = name,snapshots.digest(artifact_path(ctx.run_dir,art))
        self.reports[name] = stats
        snapshots.check_inputs(pins)
        return [art]


class Plan(MockPlanner):
    def plan(self,goal,ctx):
        source, = ctx.profiles
        steps = []
        for i,name in enumerate(STAGES):
            args = {"source":source.path,"name":name}
            if i:
                args["parent"] = steps[-1].output_name
            steps.append(Step(step_id=f"s{i}",description=f"Verify {name}",tool=ReviewTool.name,
                              args=args,depends_on=[f"s{i-1}"] if i else [],
                              output_name=name, output_columns=COLS.copy(),verify=["schema","semantic"]))
        return TaskGraph(goal,steps)


def execute(bundle,stop,arm,folder):
    source = (folder/"inputs"/"manifest.json").resolve()
    source.parent.mkdir(parents=True,exist_ok=False)
    source.write_text(json.dumps(bundle[-1],sort_keys=True),encoding="utf-8")
    tool = ReviewTool(source,bundle,stop,arm)
    cfg = AgentConfig(data_root=str(source.parent),outputs_root=str(folder.resolve()),
                      mode="mock",max_attempts=1,max_replans=0)
    engine = Orchestrator(planner=Plan(),replanner=Replanner(),registry={tool.name:tool},
                          state_factory=StateManager.new_run,config=cfg)
    result = engine.run(TaskSpec("Review alert audit",sources=[source.name],
                        output_columns={x:COLS.copy() for x in STAGES}))
    if result.status!="finished" or result.n_succeeded!=len(STAGES):
        raise RuntimeError(f"{arm} failed, see {result.run_dir}")
    outputs = {}
    for art in result.artifacts:
        path = Path(result.run_dir)/art["path"]
        if not art["valid"] or snapshots.digest(path)!=art["sha256"]:
            raise ValueError("untrusted artifact")
        outputs[art["name"]] = path
    if set(outputs)!=set(STAGES):
        raise ValueError("missing answer")
    write(folder/"probes.csv",tool.probes)
    return tool.reports, outputs, Path(result.run_dir)


def reference(root):
    """Offline only. Compute complete grouped results independently in SQLite."""
    src = root/("SemMV-"+SHA)
    reviews = read(src/TABLE/"reviews.csv")
    answers = read(src/TABLE/"semantic_labels.csv")
    view = dict(json.loads((src/STORE/"A2_2.json").read_bytes())["decisions"])
    db = sqlite3.connect(":memory:")
    try:
        db.executescript("""
            CREATE TABLE r(id TEXT PRIMARY KEY, product TEXT, score REAL, title TEXT, body TEXT, hint INT);
            CREATE TABLE l(id TEXT, topic TEXT, val TEXT, PRIMARY KEY (id,topic));
            CREATE INDEX rating ON r(product,score);
        """)
        db.executemany("INSERT INTO r VALUES(?,?,?,?,?,?)", (
            (x["review_id"],x["parent_asin"],float(x["rating"]),x["review_title"],x["review_text"],
             view.get(x["review_id"])) for x in reviews))
        db.executemany("INSERT INTO l VALUES(?,?,?)", (
            (x["review_id"],q,x[q]) for x in answers for q in TOPICS))
        result, summary = {}, []
        for stage,cap in (("critical",2),("through3",3),("all_reviews",5),("repeat_critical",2)):
            expected = {}
            duplicate_savings = db.execute("""
                SELECT sum(n-1) FROM (SELECT count(*) n FROM r WHERE score<=? GROUP BY title,body)
            """,(cap,)).fetchone()[0]
            # Count both complete and intentionally unsafe (old FALSE treated as decisive).
            table = db.execute("""
                WITH grouped AS (
                    SELECT product,topic,sum(score<=:cap) n,
                        sum(score<=:cap AND val='true') p,
                        sum(score<=:cap AND val!='false') possible,
                        sum(score<=:cap AND val='true' AND (topic='F21' OR hint IS NOT 0)) v,
                        sum(score<=:cap AND val!='false' AND (topic='F21' OR hint IS NOT 0)) maxv
                    FROM r JOIN l USING(id) GROUP BY product,topic
                )
                SELECT printf('g%04d',dense_rank() OVER (ORDER BY product)-1),
                       topic,n,p,possible,v,maxv FROM grouped
            """,dict(cap=cap)).fetchall()
            def decision(lo,hi,k):
                return "NO" if hi<k else "YES" if lo>=k else "UNKNOWN"
            lower = 0
            floor_by_group = defaultdict(dict)
            for g,q,n,p,possible,v,maxv in table:
                pos = neg = unknown = 0
                for k in (1,5):
                    d = decision(p,possible,k)
                    expected[g,q,k] = (n,p,possible,d,decision(v,maxv,k))
                    if d=="YES":
                        pos = max(pos,k)
                    elif d=="NO":
                        neg = max(neg,n-k+1)
                    else:
                        # Certifying a three-way UNKNOWN must rule out definite YES and definite NO.
                        unknown = max(unknown,k,n-k+1)
                lower += max(pos+neg,unknown)
                floor_by_group[g][q] = max(pos+neg,unknown)
            # Allow even perfect sharing within a trusted family per row.
            narrow = sum(max(s["F03"],s["F05"])+s["F06"]+s["F08"]+s["F21"]
                         for s in floor_by_group.values())
            broad = sum(max(s[q] for q in SUBSET)+s["F21"] for s in floor_by_group.values())
            result[stage] = expected
            summary.append(dict(stage=stage,lower_bound=max(0,lower-len(TOPICS)*duplicate_savings),
                narrow_bound=max(0,narrow-4*duplicate_savings),broad_cold_bound=max(0,broad-2*duplicate_savings),
                full_distinct_cost=sum(x[2] for x in table)-len(TOPICS)*duplicate_savings,
                old_hint_false_no=sum(d=="YES" and old=="NO" for _,_,_,d,old in expected.values()),
                old_hint_unknown_to_no=sum(d=="UNKNOWN" and old=="NO" for _,_,_,d,old in expected.values())))
        return result,summary
    finally:
        db.close()


def grade(path, expected, previous):
    got = set()
    diffs = []
    for r in read(path):
        key = r["group"],r["topic"],int(r["k"])
        if key in got or key not in expected:
            raise ValueError("duplicate or unrequested answer")
        got.add(key)
        n,p,possible,d,old = expected[key]
        prior = previous[key][3] if previous is not None else "-"
        implied = "NO" if int(r["upper"])<key[2] else "YES" if int(r["lower"])>=key[2] else "UNKNOWN"
        if (d != r["decision"] or d != implied or prior != r["prior"] or n != int(r["eligible"])
                or not 0<=int(r["lower"])<=p<=possible<=int(r["upper"])<=n):
            raise ValueError(f"invalid certificate or answer {key}")
        if (d!=prior and prior!="-") or d!=old:
            diffs.append(dict(group=key[0],topic=key[1],k=key[2],prior=prior,actual=d,
                              prior_eligible=previous[key][0] if previous is not None else "",
                              eligible=n,positive=p,possible=possible,hard_old_hint=old))
    if got != expected.keys():
        raise ValueError("partial output")
    return diffs


def standalone(bundle,stop,ref):
    """Separate single-threshold requests. No prior results from the four-stage run."""
    result = []
    for stage in ("critical","through3","all_reviews"):
        for k in KS:
            for arm in ARMS:
                df, s = evaluate(*bundle[:-1],stop,arm,stage,{},None,(k,))
                got = {(r.group,r.topic,r.k):r.decision for r in df.itertuples()}
                want = {u:v[3] for u,v in ref[stage].items() if u[2]==k}
                if got != want or len(df)!=len(want):
                    raise ValueError("standalone mismatch")
                result.append(dict(stage=stage,k=k,arm=arm,calls=s["new_calls"],texts=s["distinct_texts"],
                                   structural_no=s.get("structural_no",0),no=s.get("NO",0),yes=s.get("YES",0),
                                   unknown=s.get("UNKNOWN",0),graded=len(want)))
    return result


def certified_sensitivity(root,bundle,stop,ref):
    """Conditional experiment: trusted logical implications, not the old A2 model.

    The declared broad predicate F02 is the union of A,B,C,D,E. If it is
    definitely false so are all four fulfillment subqueries. Similarly F03
    is A OR B and F05 is B. Do not use this with independent model labels.
    A preflight consistency check is an offline diagnostic, not a proof that
    these rules would hold for a new model or the real world.
    """
    rows, versions, rank, observe, _ = bundle
    src = root/("SemMV-"+SHA)/TABLE
    expr = {x["template_id"]:x["semantic_spec"]["expression"]
            for x in json.loads((src/"operator_templates.json").read_bytes())["templates"]}
    for q,body in {"F02":"A or B or C or D or E","F03":"A or B","F05":"B","F06":"C","F08":"D"}.items():
        if expr[q]!=body:
            raise ValueError("unsupported implication")
    answers = {x["review_id"]:x for x in read(src/"semantic_labels.csv")}
    broad = {}
    for r,x in zip(rows,read(src/"reviews.csv"),strict=True):
        y = answers[x["review_id"]]
        if broad.setdefault(r.content,y["F02"])!=y["F02"]:
            raise ValueError("ambiguous broad result")
        if (y["F02"]=="false" and any(y[q]!="false" for q in SUBSET)) or (
                y["F03"]=="false" and y["F05"]!="false"):
            raise ValueError("assumed implication contradicted on this snapshot")
    topics = {v:q for q,v in versions.items()}
    data = []
    for arm in ARMS:
        for policy in ("narrow","broad_on_demand","broad_warm"):
            cache, parents, count = {},{},Counter()
            def access(token):
                q, text = topics[token.predicate], token.input_version
                if q=="F05" and cache.get(EvidenceKey(versions["F03"], text)) is False:
                    count["via_F03"] += 1
                    return False
                if q in SUBSET and policy!="narrow":
                    if text not in parents:
                        parents[text] = broad[text]
                    if parents[text]=="false":
                        count["via_F02"] += 1
                        return False
                count["leaf"] += 1
                return observe(token)
            for stage in STAGES:
                df, s = evaluate(rows,versions,rank,access,stop,arm,stage,cache,None)
                decisions = {(r.group,r.topic,r.k):r.decision for r in df.itertuples()}
                if len(df)!=len(ref[stage]) or decisions!={k:v[3] for k,v in ref[stage].items()}:
                    raise ValueError("conditional assumption changed output")
                if sum(count.values())!=s["cumulative"]:
                    raise ValueError("lost a logical probe")
                data.append(dict(arm=arm,policy=policy,stage=stage,leaf=count["leaf"],
                    via_F03=count["via_F03"],via_F02=count["via_F02"],broad_keys=len(parents),
                    parent_charged=len(parents) if policy=="broad_on_demand" else 0,
                    cumulative_paid=count["leaf"]+(len(parents) if policy=="broad_on_demand" else 0),
                    grading_errors=0))
    return data


def main():
    from time import perf_counter_ns
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--rounds",type=int,default=2)
    a = p.parse_args()
    if a.rounds<1:
        p.error("--rounds must be positive")
    out = a.out.resolve()
    root = a.root.resolve()
    out.mkdir(parents=True,exist_ok=False)
    stop = load_stop(root)
    runs, timing = {}, []
    for iteration in range(a.rounds):
        for arm in (ARMS if iteration%2==0 else ARMS[::-1]):
            start = perf_counter_ns()
            bundle = inputs(root)
            prepared = perf_counter_ns()
            stats, paths, audit = execute(bundle,stop,arm,out/f"r{iteration}_{arm}")
            finished = perf_counter_ns()
            verification = [e["payload"] for e in json.loads((audit/"trace.json").read_bytes())
                            if e["event"]=="verification"]
            if len(verification)!=len(STAGES) or not all(x["ok"] for x in verification):
                raise RuntimeError("missing framework checks")
            timing.append(dict(round=iteration,arm=arm,prepare_ms=round((prepared-start)/1e6,3),
                               framework_ms=round((finished-prepared)/1e6,3),
                               elapsed_ms=round((finished-start)/1e6,3)))
            runs[iteration,arm] = stats,paths
    # Grading never exposes the expected table to the running policy.
    ref, floors = reference(root)
    changes, totals, gates = [],[],[]
    for (iteration,arm),(metrics,paths) in runs.items():
        probes = read(out/f"r{iteration}_{arm}"/"probes.csv")
        counts = Counter(r["stage"] for r in probes)
        if len({(r["topic"],r["input_index"]) for r in probes})!=len(probes):
            raise ValueError("duplicate charge")
        if any(counts[s]!=metrics[s]["new_calls"] for s in STAGES):
            raise ValueError("inconsistent access counts")
        prev = None
        for stage in STAGES:
            expected = ref[stage]
            diffs = grade(paths[stage],expected,prev)
            if iteration==0 and arm=="guard":
                changes.extend(dict(stage=stage,**x) for x in diffs)
                for k in KS:
                    for q in TOPICS:
                        selected = [x for (_,qq,kk),x in expected.items() if q==qq and k==kk]
                        gates.append(dict(stage=stage,topic=q,k=k,groups=len(selected),
                                          structural_no=sum(n<k for n,*_ in selected),
                                          yes=sum(x[3]=="YES" for x in selected),
                                          no=sum(x[3]=="NO" for x in selected),
                                          unknown=sum(x[3]=="UNKNOWN" for x in selected)))
            prev = expected
            if metrics[stage] != runs[0,arm][0][stage]:
                raise ValueError("unstable costs")
            if arm=="guard" and snapshots.digest(paths[stage])!=snapshots.digest(runs[iteration,"combined"][1][stage]):
                raise ValueError("guard and exact combined execution diverged")
            if iteration==0:
                totals.append(dict(arm=arm,stage=stage,**metrics[stage]))
    for f in floors:
        if f["stage"]!="repeat_critical":
            for arm in ARMS:
                if runs[0,arm][0][f["stage"]]["cumulative"]<f["lower_bound"]:
                    raise ValueError("invalid bound")
    fields = dict.fromkeys((k for row in totals for k in row),0)
    write(out/"costs.csv",[fields|x for x in totals])
    write(out/"timing.csv",timing)
    write(out/"counts.csv",gates)
    write(out/"scope_changes.csv",changes)
    write(out/"bounds.csv",floors)
    write(out/"standalone.csv",standalone(bundle,stop,ref))
    sensitivity = certified_sensitivity(root,bundle,stop,ref)
    for x in sensitivity:
        f = next(r for r in floors if r["stage"]==x["stage"])
        bound = {"narrow":f["narrow_bound"],"broad_on_demand":f["broad_cold_bound"],"broad_warm":0}
        if x["cumulative_paid"]<bound[x["policy"]]:
            raise ValueError("invalid conditional lower bound")
    write(out/"certified.csv",sensitivity)
    report = dict(rounds=a.rounds,steps=len(timing)*len(STAGES),sources=PINS,commit=SHA,
                  evaluated=sum(map(len,ref.values()))*len(timing),failed=0,
                  groups=len({x.group for x in bundle[0]}),rows=len(bundle[0]),scopes=STAGES,
                  cached_identity="versioned fixed text predicate plus exact title and text",
                  comparison="guard and combined output files byte-identical per stage",
                  cost="one unseen text/predicate observation, three-valued weak labels",
                  planner="fixed, local",notes="UNKNOWN is abstention. Timing excludes SQL grading and model serving.")
    (out/"summary.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(report["evaluated"],"graded decisions",report["failed"],"errors")


if __name__=="__main__":
    main()
