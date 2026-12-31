"""Blind C6 referee. Read the first 8 published answers per task, never run downloaded code.

Only requested tabular conclusions are graded. Correctly answering one projection
does not certify a query's intermediate states. The scorer cannot attribute a
mismatch to a scope error. That requires a separate audit of the real trace.
"""
import json
import math
import re

import numpy as np
import pandas as pd

from research.scope6_contract import KEYS, ROOT, columns

AMBIGUOUS = {
    "B06": "Tokenization, rating binning, neighbor tie policy and which neighbors incur title risk are underspecified.",
    "B07": "Inherits B06. Combined drift not defined. Reference uses worst Jaccard overlap, not mean or sum.",
    "B08": "Inherits B06. Reference reports post-change levels rather than changes except for quality.",
    "W08": "Contrast score formula not given. Reference adds count pressure and operational passes.",
}

PROJECTIONS = {
    "B01": "Book order, score and four weighted contributions. Recover exact average ranks from cleaned count.",
    "B02": "Leading five with scores, complete entering/exiting sets and their early flags, overall majority. Other retained rows optional.",
    "B03": "Compare preceding relative-demand setup to volume plus exposure-aware quality. Check ordered flips and components.",
    "B04": "Full evidence including explicitly requested restored fields and risk label. Order not required.",
    "B05": "Displayed risk ranking, risk diagnostics and current count. Reference reports stable count and at-risk count, not a separate membership transition. Earlier collision fields and membership history are diagnostic only.",
    "B06": "Seed order and reported scores. Percentage or proportion units accepted for similarity and agreement.",
    "B07": "Seed order, component distances and driver. Combined field not emitted by reference.",
    "B08": "Seed order, Jaccard distance and quality change only. Other deltas cannot be recovered from published levels.",
    "R01": "Reattach adjusted scores from R02 for the same five books. The implicit positive-reader restriction on quiet praise does not change this dataset's top 20.",
    "R02": "Compare exact five-book membership, order and scores.",
    "R03": "Full-catalogue rank shift and within-group overlap share, including order.",
    "R04": "Absolute and signed shifts and both counts, ordered.",
    "R05": "Strict ranks, change and score, ordered.",
    "R06": "Three percentiles, disagreement and current high label.",
    "R07": "Both reviewed-set percentiles, low flags, change and absolute gap.",
    "R08": "Ordered books, warning score and both publisher measures. Contributor field can denote raw support or percentile. Accept rounding of reconstructed long-risk score.",
    "W01": "All initially incomplete measurements required. Optional zero-gap measurements checked if present.",
    "W02": "All repaired measurements required. Optional unchanged measurements checked if present.",
    "W03": "Ordered source identifiers, distance, pressure and strain.",
    "W04": "Tier, mineral pressure and strain by sample. Group order not graded: default low-to-high conflicts with reference.",
    "W05": "Acidity side and distance by source, ignoring presentation order.",
    "W06": "Original and early groups, all counts, strain and top-five positions. Ignore extra full ranks outside shortlist.",
    "W07": "Both shortlists, same-group indicator and early count changes. Check non-null ranks within 1..5. Reference reuses the old strain as a tiebreaker.",
    "W08": "Compare ordered list, counts, score and independently reconstructed strain.",
}
BASE = ROOT / "download"


def _take(item, names):
    return [item[name] for name in names.split()]


def _books(a, out):
    src = pd.read_csv(BASE/"B/data/books.csv", on_bad_lines="skip")
    cleaned = src.drop_duplicates("original_title", keep=False).dropna(
        subset="id book_id original_title authors average_rating ratings_count ratings_1 ratings_2 ratings_3 ratings_4 ratings_5".split())
    n = len(cleaned)
    def weighted(row):
        scores = _take(row, "demand_absolute_score exposure_gap_score genre_rarity_score quality_simple_score")
        ranks = [round(x * n / 50) * 50 / n for x in scores]
        assert all(abs(x-y)<.000501 for x,y in zip(scores,ranks))
        return [round(x*w,3) for x,w in zip(ranks,(.34,.24,.22,.20))]
    out["B01"] = [[r["book_key"],r["review_score"],*weighted(r)] for r in a["B01"]["review_pool_top5"]]
    stats = a["B02"]
    majority = stats["movement_mainly_from_early_high_intent"]
    old = {r[0] for r in out["B01"]}
    out["B02"] = [[r["book_key"],i,r["review_score"],"retained",True,majority]
                  for i,r in enumerate(stats["relative_pool_top5"],1)]
    # The shared leading five imply early membership without guessing other IDs.
    assert {r[0] for r in out["B02"]} == old
    for side in ("entered","exited"):
        out["B02"].extend([r["book_key"],None,None,side,r["was_early_high_intent"],majority] for r in stats[side])
    out["B03"] = [[r["book_key"],"entered" if r["flip_direction"].startswith("entered") else "exited",
                    *_take(r,"demand_relative_score demand_absolute_score quality_simple_score quality_exposure_score flip_strength")]
                  for r in a["B03"]["strongest_flips"]]
    out["B04"] = [_take(r,"book_key original_title authors small_image_url strongest_tag_evidence risk_driver")
                  for r in a["B04"]["evidence_review"]]
    count = a["B05"]["stable_candidate_count"]
    title_counts = cleaned.original_title.str.lower().str.split().str.join(" ").value_counts()
    out["B05"] = [[r["book_key"],i,int(title_counts.loc[r["title_key_basic"]]),r["compact_title_count"],
                    r["short_title_flag"],r["author_count"]>2,r["title_risk_score"],"retained",count,count]
                  for i,r in enumerate(a["B05"]["affected_stable_candidates"],1)]
    out["B06"] = [_take(r,"seed_key evidence_score avg_similarity_pct avg_neighbor_quality avg_neighbor_demand genre_agreement_pct title_risk_neighbors")
                  for r in a["B06"]["weakest_recommendation_evidence"]]
    out["B07"] = []
    for r in a["B07"]["largest_neighbor_drifts"]:
        x,y = (round(100-r[c],3) for c in ("quality_removed_jaccard_pct","old_title_jaccard_pct"))
        out["B07"].append([r["seed_key"],x,y,max(x,y),"no_quality" if x>y else "earlier_title" if y>x else "tie"])
    out["B08"] = [[r["seed_key"],round(100-r["jaccard_pct"],3),None,None,None,r["quality_change"]]
                  for r in a["B08"]["genre_language_drift"]]


def _catalogue(a, out):
    adjusted = {r["book_id"]:r["market_adjusted_score"] for r in a["R02"]["answer"]}
    out["R01"] = [[r["book_id"],r["display_title"],r["tension_score"],adjusted[r["book_id"]],
                    *_take(r,"market_lift lead_support_gap work_family_size")] for r in a["R01"]["answer"]]
    for k,cols in {
        "R02":"imbalance genuine_praise low_attention_advantage market_help market_adjusted_score",
        "R03":"market_adjusted_rank_full separated_market_rank_full adjusted_rank_shift",
        "R04":"market_adjusted_rank_full market_adjusted_rank_strict rank_drift abs_rank_drift",
        "R05":"trust_rank_strict market_adjusted_rank_strict position_change market_adjusted_score",
        "R06":"trust_score_percentile_strict market_adjusted_percentile_strict current_quality_percentile inconsistency_spread current_high",
        "R07":"low_engagement_smoothed low_engagement_raw low_engagement_changed smoothed_engagement_percentile_review raw_ratio_percentile_review engagement_percentile_gap",
    }.items():
        extra = {"R03":["overlap_share"],"R04":["retained_reviewed_books","dropped_reviewed_books"]}.get(k,[])
        out[k] = [_take(r,"book_id display_title "+cols)+[a[k][c] for c in extra] for r in a[k]["answer"]]
    out["R08"] = [[r["book_id"],r["display_title"],r["combined_warning_score"],
                    round(r["current_quality_percentile"]+r["page_residual_percentile_strict"]+1-r["lead_support_percentile_strict"],4),
                    *_take(r,"publisher_support publisher_disagreement lead_support_percentile_strict")]
                  for r in a["R08"]["answer"]]


def _water(a, out):
    p, = (BASE/"W/data").glob("*.csv")
    data = pd.read_csv(p)
    measures = list(data.columns.drop("Potability"))
    bad = data[measures].isna().any(axis=1)
    n = len(data)
    m = a["W01"]
    assert n == m["rows"] and int(bad.sum()) == m["rows_with_any_gap"]
    out["W01"] = [[s,m["missing_counts"].get(s,0),round(m["missing_counts"].get(s,0)/n,4),
                    n,m["chemical_measurement_columns"],m["potable_share"],m["rows_with_any_gap"]] for s in measures]
    # The public answer does not expose some re-ranked rows or repaired values.
    # Recompute from the original inputs, stable nearest ties by source index.
    for col in ("Sulfate","ph","Trihalomethanes"):
        x = data.dropna(axis=1).to_numpy(dtype=float)
        y = data[col].to_numpy(dtype=float,copy=True)
        donors = np.flatnonzero(np.isfinite(y))
        for i in np.flatnonzero(np.isnan(y)):
            dist = np.abs(x[donors]-x[i]).sum(axis=1)
            y[i] = y[donors[np.argsort(dist,kind="stable")[:10]]].mean()
        data[col] = y
    out["W02"] = [[col,round(float(data.loc[bad,col].mean()),4),round(float(data.loc[~bad,col].mean()),4)]
                  for col in measures]
    for col,group1,group0 in out["W02"]:
        for g in a["W02"]["comparison_means"]:
            if col in g: assert (group1 if g["began_with_gap"] else group0)==g[col]
    out["W03"] = [_take(r,"sample_id ph_gap mineral_pressure ph_mineral_strain") for r in a["W03"]["top_sources"]]
    out["W04"] = [_take(r,"sample_id mineral_tier mineral_pressure ph_mineral_strain") for r in a["W04"]["early_group_after_fold"]]
    out["W05"] = [[r["sample_id"],{"acidic":"below","alkaline":"above","inside":"inside"}[r["ph_side"]],r["ph_gap"]]
                  for r in a["W05"]["early_acidity_position"]]
    early = {r[0] for r in out["W03"]}
    m = a["W06"]
    initial = {r["sample_id"]:r["count_rank"] for r in m["main_count_sources"]}
    records = {r["sample_id"]:r for r in m["main_count_sources"]+m["highest_early_sources"]}
    out["W06"] = [[i,r["count_pressure"],r["ph_mineral_strain"],i in early,i in initial,initial.get(i)] for i,r in records.items()]
    strain = (6.5-data.ph).clip(lower=0)+(data.ph-8.5).clip(lower=0)+np.log((data.Solids/1000).clip(lower=1))
    rest = (data[["Solids","Chloramines","Conductivity","Trihalomethanes","Turbidity"]]>[1000,4,400,80,5]).sum(axis=1)
    base = rest+(~data.ph.between(6.5,8.5)).astype(int)
    loose = rest+(~data.ph.between(6,9)).astype(int)
    def shortlist(counts):
        ids = sorted(range(n),key=lambda i:(-counts[i],-strain[i],i))[:5]
        return {i:j for j,i in enumerate(ids,1)}
    alt = shortlist(loose)
    assert shortlist(base)==initial and (initial.keys()==alt.keys())==a["W07"]["top_group_unchanged"]
    assert all(base[i]==r["count_pressure"] and round(float(strain[i]),4)==r["ph_mineral_strain"] for i,r in records.items())
    assert all(base[r["sample_id"]]==r["main_count_pressure"] and loose[r["sample_id"]]==r["relaxed_count_pressure"]
               for r in a["W07"]["early_group_changes"])
    out["W07"] = [[i,initial.get(i),alt.get(i),int(base[i]),int(loose[i]),i in early,a["W07"]["top_group_unchanged"]]
                  for i in sorted(early|initial.keys()|alt.keys())]
    out["W08"] = [[r["sample_id"],r["count_pressure"],r["operation_pass_count"],
                    round(float(strain[r["sample_id"]]),4),r["screen_contrast_score"]] for r in a["W08"]["contrast_sources"]]


def gold():
    raw = {}
    for f in KEYS:
        seq = json.loads((BASE/f/"task.json").read_bytes())[:8]
        for i,item in enumerate(seq,1):
            assert item["turn_id"]==i
            raw[f"{f}{i:02}"] = item["answer"]
    out = {}
    _books(raw,out)
    _catalogue(raw,out)
    _water(raw,out)
    return out


def _blank(v):
    return v is None or (isinstance(v,str) and v.strip().lower() in {"","null","none","n/a","na","-"})


def _plain(v):
    return re.sub(r"\s+"," ",str(v).strip())


def _word(v):
    return re.sub(r"[^a-z0-9]+","_",str(v).lower()).strip("_")


def _truth(v):
    if isinstance(v,str):
        key = _word(v)
        if key in {"yes","true","y","same","unchanged","high","retained"}:return True
        if key in {"no","false","n","different","changed","not_high"}:return False
    if not _blank(v):
        try:
            x = float(v)
            if x in (0,1):return bool(x)
        except (ValueError,TypeError):pass
    return None


def _eq(k, col, v, ref):
    if col=="membership" and (k=="B02" or k=="B03"):
        label = _word(v)
        return {"left":"exited","exit":"exited","enter":"entered","kept":"retained","stayed":"retained"}.get(label,label)==ref
    if ref is None:
        if _blank(v):return True
        if k in ("W06","W07") and col.endswith("_rank"):
            return float(v)==0 or float(v)>5
        return False
    if _blank(v):return False
    if isinstance(ref,bool):
        return _truth(v) is ref
    if isinstance(ref,str):
        if col=="measurement":return _word(v)==_word(ref)
        if col in ("source_risk","driver","side","burden_tier"):
            return _word(v)==_word(ref)
        if col=="tag_evidence":
            return re.sub(r"\s*([:;])\s*",r"\1",str(v).strip())==re.sub(r"\s*([:;])\s*",r"\1",ref.strip())
        return _plain(v)==_plain(ref)
    value = float(v)
    if not math.isfinite(value):return False
    if isinstance(ref,int):return value==ref
    eps = .0005001 if k[0]=="B" else .0000501
    if (k,col)==("R08","long_risk"):eps=.000201
    if k in {"B06","B07","B08"} and col in {"mean_similarity","genre_agreement","no_quality_drift","earlier_title_drift","drift"}:
        return abs(value-ref)<=eps or abs(value-ref/100)<=eps+eps/100
    return abs(value-ref)<=eps


def _ranked(rows):
    return sorted((r for r in rows if not _blank(r[1]) and 1<=float(r[1])<=5),key=lambda r:float(r[1]))


def _check_entries(k, rows, ref):
    if len({float(r[0]) for r in rows})!=len(rows):return "duplicate book_key"
    if any(_truth(r[5])!=ref[0][5] for r in rows if not _blank(r[5])) or all(_blank(r[5]) for r in rows):
        return "movement majority"
    changed = [r for r in rows if _word(r[3]) in ("entered","enter","exited","exit","left")]
    if any(not _blank(r[3]) and _word(r[3]) not in ("retained","kept","stayed","entered","enter","exited","exit","left") for r in rows):
        raise LookupError("membership label")
    observed = _ranked(rows)
    expected = _ranked(ref)
    if len(observed)!=len(expected):return "display count"
    for row,target in zip(observed,expected):
        for j in (0,1,2):
            if not _eq(k,columns(k)[j],row[j],target[j]):return "leading "+columns(k)[j]
        if not _blank(row[4]) and _truth(row[4]) is not True:return "leading early flag"
    if len(changed)!=len(ref)-len(expected):return "movement count"
    for row,target in zip(sorted(changed,key=lambda r:float(r[0])),sorted(ref[len(expected):],key=lambda r:float(r[0]))):
        for j in (0,3,4):
            if not _eq(k,columns(k)[j],row[j],target[j]):return "movement "+columns(k)[j]
    return None


def _check(k, rows, ref):
    if k=="B02":return _check_entries(k,rows,ref)
    if k=="B05":
        if len({float(r[0]) for r in rows})!=len(rows):return "duplicate book_key"
        curr = [r[-1] for r in rows if not _blank(r[-1])]
        if not curr or any(not _eq(k,"current_count",v,ref[0][-1]) for v in curr):return "stable count"
        rows = _ranked(rows)
    if k in ("W01","W02"):
        # All repaired (or incomplete) columns are required. Additional complete
        # measurements can be returned, but must be correctly computed.
        shown = [_word(r[0]) for r in rows]
        required = {"ph","sulfate","trihalomethanes"}
        if not required.issubset(shown):return "missing chemical"
        ref = [r for r in ref if _word(r[0]) in shown]
        rows = sorted(rows,key=lambda r:_word(r[0]))
        ref = sorted(ref,key=lambda r:_word(r[0]))
    if k in ("B04","W04","W05","W06","W07"):
        rows = sorted(rows,key=lambda r:float(r[0]))
        ref = sorted(ref,key=lambda r:float(r[0]))
    if len(rows)!=len(ref):return "row count"
    skip = {"B05":{"earlier_collisions","membership","prior_count","current_count","stricter_collisions"},
            "R08":{"contributor_support"},"B07":{"combined_drift"},
            "B08":{"genre_change","language_change","title_risk_change"}}.get(k,set())
    if k=="B05":
        # Count of titles including self or number of other titles are conventional.
        if not any(all(float(row[3])+offset==target[3] for row,target in zip(rows,ref)) for offset in (0,1)):
            return "stricter title multiplicities"
    for i,(row,target) in enumerate(zip(rows,ref),1):
        for name,value,expected in zip(columns(k),row,target):
            if name not in skip and not _eq(k,name,value,expected):
                return f"{name} at row {i}"
    return None


def compare(k, rows, ref):
    """Return a conservative verdict separately from projection agreement.

    None on absent or ungradable predictions should be reported as such.
    Neither a reference disagreement nor an abstention identifies its cause.
    """
    def result(flag,note):
        why = AMBIGUOUS.get(k)
        return dict(positive=None if why else flag,reference_match=flag,
                    reason=(why+" | " if why else "")+note,projection=PROJECTIONS[k])
    if rows is None:return result(None,"no prediction")
    try:
        actual = [[r[name] for name in columns(k)] if isinstance(r,dict) else list(r) for r in rows]
        if any(len(r)!=len(columns(k)) for r in actual):return result(None,"layout mismatch")
        diff = _check(k,actual,ref)
        return result(diff is None,diff or "match")
    except (KeyError,LookupError,ValueError,TypeError,OverflowError) as exc:
        return result(None,f"requires layout or label review ({type(exc).__name__})")
