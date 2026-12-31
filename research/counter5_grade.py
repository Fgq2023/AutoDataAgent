"""Offline C5 reference projection. Never import in solving/review processes.

The scoring protocol is frozen without access to model outputs. No downloaded
code is executed. Gold uses only the first 8 JSON answers per source. Some
additional columns required by the public layouts are derived below.

The primary endpoint is the requested tabular conclusion. This is not exact
notebook replay or an official LongDS score. An underdetermined task gets
positive=None for BOTH agreements and disagreements, plus reference_match for
sensitivity analysis. Unknown categorical encodings also abstain. Ordered rows
enforce the displayed tie policies where rankings are requested; comparisons
of sets and of independent sections are insensitive to serialization order.
"""
from collections import Counter, defaultdict
import csv
from datetime import datetime
from functools import lru_cache
import json
import math
import re
from statistics import pstdev

from research.counter5_contract import KEYS, LAYOUT, ROOT, columns


AMBIGUOUS = {
    "E04": "Reference switches inclusion access to 2019 without saying whether E02's later endpoint carries forward.",
    "E05": "Reference fits access on log income with an intercept. Neither transform nor model is specified. Inherits E04.",
    "E06": "Inherits E04-05. Reference compares ALL qualifying entities. An entrant outside the displayed five cannot be expressed in the frozen layout.",
    "E07": "Inherits the unannounced endpoint and unspecified regression in E04-05.",
    "E08": "Inherits E04-05. Reference refits log income for 2019 and preserves the prior inclusion screen.",
}
PROJECTIONS = {
    "E01": "Check counts, endpoint years and a nonempty distinct sample of actual exclusions. Sample size/order unspecified. Separate and joint data availability yield the same endpoint.",
    "E02": "Compare transition, access and overlap counts, group counts/shares and the ordered five countries/gains. Extra sample rows may give the stronger pool, median, or excluded count. Omitted zero band counts allowed.",
    "E03": "Compare ordered names, all five changes and mean ordinal rank, including alphabetical breaking of tied means.",
    "E06": "Reference projection lists the first five current countries, then exits. Cannot show an entry outside those five.",
    "E08": "Check all memberships and the ordered five displayed residuals. Ignore non-displayed residuals.",
    "Q01": "Check counts and full timestamps. Descriptive names of carried fields are not graded.",
    "Q02": "Check family and sector counts, belt percent and threshold. Descriptive names not graded. Missing zero sectors allowed. A planar bearing moves one event from W to SW and is treated as ambiguous.",
    "Q03": "Compare every retained and dropped key, minute, cell and repeated cleaning totals.",
    "Q04": "Check the two hours, counts, ordered triples, magnitude and depth. Extra reference lists of removed events and future candidates are not in the public layout.",
    "Q05": "Check pressure ranks within each role, classes and scores, removed share and recomputed high group. If only retained ranking differs between magnitude and pressure, flag for review.",
    "Q06": "Independently rebuild clusters for percentages absent in JSON. Permit one-based non-noise labels. Core lists mean the five early candidates.",
    "Q08": "Reconstruct main and counterfactual consolidated ID lists from Q03 and Q08. Remote outliers are outside both sets.",
    "U01": "Compare ledger summary, ordered five pockets and ordered three months by rides. Personal rides do not have tracked purposes here.",
    "U02": "All 8 pockets improve or stay unchanged and clear both 0.50 and 0.55. The reference ranks smallest changes as weakening. Missing diagnostic ranks alone are ambiguous.",
    "U04": "Half-tie 10/32 may be 0.312 or 0.313. Rank by fast share.",
    "U05": "Near misses and lost support overlap. Compare each section separately and in order.",
    "U06": "No eligible unlike-endpoint pair has only one observed direction, avoiding the reference min-observed vs zero-count issue.",
    "U07": "Check ordered eight pairs, full-order ranks and both risks. Recover unrounded input shares from integer counts using U06 and U07.",
    "U08": "Check ordered pairs, purposes, both shares, drift, source and source proportion. Source names permit equivalent route-family labels.",
}


def _csv(f):
    path, = (ROOT / "download" / f / "data").glob("*.csv")
    with path.open(encoding="iso-8859-9" if f == "Q" else "utf-8-sig", newline="") as fh:
        return list(csv.reader(fh))[1:]


@lru_cache(maxsize=1)
def _excluded():
    rows = _csv("E")
    available = lambda year: {r[0] for r in rows if r[1] == year and r[6] and r[13]}
    eligible = available("2000") & available("2019")
    return {_word(r[0]) for r in rows if r[0] not in eligible}


def _quake_supplement(a):
    """Independently compute threshold and cluster shares, without sklearn."""
    raw = sorted(_csv("Q"), key=lambda r: (r[0], r[-1]))
    assert len(raw) == a["Q01"]["valid_events"] and not a["Q01"]["invalid_time_values"]
    cutoff = a["Q02"]["far_distance_threshold_km"]
    degrees = math.pi / 180
    radius = 6371
    lat0 = 41.0082 * degrees
    buckets = defaultdict(list)
    for i, (time, lat, lon, depth, mag, place) in enumerate(raw, 1):
        phi = float(lat) * degrees
        dx, dy = (float(lon) - 28.9784) * degrees, phi - lat0
        s = math.sin(dy / 2)**2 + math.cos(phi) * math.cos(lat0) * math.sin(dx / 2)**2
        d = 2 * radius * math.asin(math.sqrt(s))
        assert abs(d-cutoff) > 0.00005
        if d <= cutoff:
            x, y = radius * dx * math.cos(lat0), radius * dy
            buckets[time[:16], round(x/8), round(y/8)].append(
                (-float(mag), time, f"E{i:03}", x, y, float(depth)*float(mag)**2, d))
    events = sorted((min(g) for g in buckets.values()), key=lambda e: e[2])
    n = len(events)
    assert n == a["Q03"]["cleaned_events"]
    values = sorted(e[5] for e in events)
    h = 0.9 * (n-1)
    j = int(h)
    threshold = values[j] + (h-j)*(values[j+1]-values[j])
    high = {i for i,e in enumerate(events) if e[5] >= threshold}
    sx, sy = (pstdev(e[col] for e in events) for col in (3,4))
    near = [{j for j,b in enumerate(events)
             if math.hypot((e[3]-b[3])/sx, (e[4]-b[4])/sy) <= 0.2} for e in events]
    labels = {}
    groups = []
    for i in range(n):
        if i in labels or len(near[i]) < 5:
            continue
        stack = [i]
        group = set()
        while stack:
            p = stack.pop()
            if p in labels:
                continue
            group.add(p)
            labels[p] = len(groups)
            if len(near[p]) >= 5:
                stack.extend(near[p]-labels.keys())
        groups.append(group)
    pressure = lambda ids: sum(events[i][5] for i in ids)
    groups.sort(key=lambda ids: (-pressure(ids), -len(ids), sum(events[i][6] for i in ids)/len(ids)))
    groups.append(set(range(n))-labels.keys())
    shares = {}
    for r in a["Q06"]["cluster_profiles"]:
        label = int(r["cluster_spatial"])
        g = groups[label]
        assert len(g) == r["events"] and abs(pressure(g) - r["pressure_sum"]) < .00005
        shares[label] = round(100*len(high & g)/len(high), 4)
    assert shares[0] == a["Q06"]["high_pressure_events_in_dominant_cluster_percent"]
    return round(threshold, 4), len(high), shares


def _values(row, names):
    return [row[name] for name in names.split()]


def _risk(pair, fraction):
    n = pair["rides"]
    def ratio(x):
        assert n < 1000
        return round(n*x)/n
    return math.log1p(n)*(1 + ratio(pair["route_imbalance"]))*ratio(pair["fast_source_share"])*(0.5+ratio(fraction))


def gold():
    a = {f"{f}{i:02}": row["answer"] for f in KEYS
         for i,row in enumerate(json.loads((ROOT / "download" / f / "task.json").read_bytes())[:8], 1)}
    g = {}
    v = a["E01"]
    assert len(_excluded()) == v["excluded_from_transition_count"]
    g["E01"] = [[v["rows"], v["columns_after_cleaning"], v["countries"],
                 v["access_endpoint"]["start"], v["access_endpoint"]["end"],
                 v["transition_endpoint"]["end"], v["excluded_from_transition_count"],
                 ", ".join(v["excluded_from_transition_first5"])]]
    v = a["E02"]
    g["E02"] = [["sample", label, None, None, v[key], None, None] for label,key in (
        ("comparable","transition_country_count"), ("access","access_endpoint_country_count"),
        ("overlap","overlap_count"), ("strong","strong_access_improvement_pool_count"))]
    for row in v["size_band_contrast"]:
        for label in ("comparable","excluded"):
            g["E02"].append(["band", label, row["size_band"], None,
                             row[label+"_count"], row[label+"_share_pct"], None])
    for row in v["top5_access_improvers"]:
        g["E02"].append(["gain", None, row["size_band"], row["entity"], None, None, row["access_gain"]])
    for key, section, names in [
        ("E03","top5_multidimensional_chasers","entity access_gain clean_gain renew_gain lc_orig_gain energy_intensity_improve watch_score"),
        ("E04","top5_low_inclusion_chasers","entity inclusion_start inclusion_end inclusion_gain"),
        ("E05","top5_income_adjusted_access","entity access_endpoint predicted_access access_residual"),
        ("E07","top5_equal_weight_low_inclusion","entity inclusion_gain access_residual still_current"),
        ("Q07","core_events","event_id reported_time reported_place place_family magnitude depth_km distance_km pressure_initial"),
        ("U03","largest_drifts","day_segment purpose original_compact_share current_purpose_share_within_compact_segment share_gap still_explains_compact_segment"),
        ("U04","strongest_sources","first_day_segment purpose_recorded rides fast_rides fast_share"),
    ]:
        g[key] = [_values(r,names) for r in a[key][section]]
    v = a["E06"]
    g["E06"] = [[r["entity"], "entered" if r["entity"] in v["entered"] else "retained",
                 r["inclusion_gain"], r["access_residual"]] for r in v["top5_current_low_inclusion_with_positive_residual"]]
    g["E06"] += [[name,"exited",None,None] for name in v["exited"]]
    v = a["E08"]
    selected = {r["entity"]:r["access_residual_cf"] for r in v["top5_temporary_positive_residual"]}
    g["E08"] = [[name,"retained" if name in v["retained"] else "entered",residual,1] for name,residual in selected.items()]
    for label, key in (("retained","retained"), ("entered","entered_under_temporary_endpoint"), ("exited","exited_under_temporary_endpoint")):
        g["E08"] += [[name,label,None,0] for name in v[key] if name not in selected]

    v = a["Q01"]
    g["Q01"] = [_values(v,"valid_events invalid_time_values time_start time_end densest_hour densest_hour_events") + [", ".join(v["working_time_fields"])]]
    v = a["Q02"]
    g["Q02"] = [[label,r[key],r["events"],v["main_activity_band_percent"],v["far_distance_threshold_km"],
                 ", ".join(v["working_spatial_fields"])] for label,key in (("family","place_family"),("sector","bearing_sector"))
                for r in v[key+"_counts"]]
    v = a["Q03"]
    g["Q03"] = [_values(v,"cleaned_events removed_as_remote removed_by_consolidation") +
                _values(r,"minute_bucket grid_x_8km grid_y_8km kept_event_id") + [", ".join(r["dropped_event_ids"])]
                for r in v["consolidation_groups"]]
    g["Q04"] = [[name]+_values(r,"hour_bucket original_events retained_events removed_event_count")+
                _values(e,"event_id magnitude depth_km")
                for name,r in zip(("densest","affected"),a["Q04"]["compared_hours"],strict=True)
                for e in r["strongest_retained"]]
    threshold, count, shares = _quake_supplement(a)
    v = a["Q05"]
    g["Q05"] = []
    for role, key in (("candidate","core_pressure_ranking"),("removed","removed_events_from_changed_hour"),("retained","changed_hour_retained_top3")):
        for i, r in enumerate(v[key],1):
            d, m = r["depth_km"], r["magnitude"]
            g["Q05"].append([role,r["event_id"],r["pressure_initial"],
                             "shallow" if d<=10 else "middle" if d<=20 else "deep",
                             "micro" if m<=2 else "minor" if m<=3.5 else "strong",
                             r.get("pressure_rank_if_retained",i),threshold,count,v["removed_pressure_share_percent"]])
    v = a["Q06"]
    g["Q06"] = []
    for r in v["cluster_profiles"]:
        label = int(r["cluster_spatial"])
        ids = [x["event_id"] for x in v["core_candidate_cluster_membership"] if x["cluster_spatial"]==label]
        g["Q06"].append([label,int(r["events"]),r["pressure_sum"],r["mean_distance_km"],r["main_band_percent"],shares[label],", ".join(ids)])
    v = a["Q08"]
    main = sorted(s for r in a["Q03"]["consolidation_groups"] for s in r["dropped_event_ids"])
    assert v["restored_event_count"] == 0
    additional = v["newly_dropped_event_ids"]
    g["Q08"] = [[", ".join(main),", ".join(sorted(main+additional)),", ".join(additional),""] +
                _values(v,"main_removed_pressure_sum counterfactual_removed_pressure_sum removed_pressure_difference")]

    v = a["U01"]
    g["U01"] = [["cleaning"] + _values(v["cleaning"],"raw_rows ride_rows removed_summary_rows missing_recorded_purpose_share unusual_duration_rows") + [None]*5]
    g["U01"] += [["pocket"]+[None]*5+_values(r,"first_day_segment purpose_recorded rides compact_share")+[None] for r in v["tracked_service_pockets"]]
    g["U01"] += [["month"]+[None]*7+[r["rides"],None,r["month"]] for r in v["highest_pocket_months"]]
    v = a["U02"]
    weak = {(r["day_segment"],r["purpose"]):i for i,r in enumerate(v["weakened_pockets"],1)}
    g["U02"] = [_values(r,"day_segment purpose first_compact_share current_compact_share share_change still_compact")+
                [weak.get((r["day_segment"],r["purpose"]))] for r in v["retained_pockets"]]
    assert len(g["U02"])==8
    g["U05"] = [[section]+_values(r,"day_segment purpose had_purpose_support had_fast_signal strict_compact_share strict_fast_share joint_support")
                for key,section in (("supported_or_closest","closest"), ("lost_support","lost")) for r in a["U05"][key]]
    pairs = {r["route_pair"]:r for r in a["U06"]["highest_route_risks"]}
    g["U06"] = [r["route_pair"].split(" <-> ")+r["route_dir"].split(" -> ")+
                _values(r,"rides route_imbalance fast_source_share compact_share route_risk_score") for r in pairs.values()]
    g["U07"] = []
    for r in a["U07"]["largest_reclassifications"]:
        pair = pairs[r["route_pair"]]
        current = _risk(pair,r["compact_share"])
        alternate = _risk(pair,r["first_compact_share"])
        assert round(current,3)==pair["route_risk_score"] and round(current-alternate,3)==r["score_shift"]
        g["U07"].append(r["route_pair"].split(" <-> ")+_values(r,"rank_current rank_first")+
                        [abs(r["rank_shift"]),round(current,3),round(alternate,3)])
    g["U08"] = [r["route_pair"].split(" <-> ")+_values(r,"purpose recorded_share filled_share share_drift purpose_fill_source source_share")
                for r in a["U08"]["largest_purpose_drifts"]]
    assert set(g)==set(LAYOUT) and all(rows and all(len(row)==len(columns(k)) for row in rows) for k,rows in g.items())
    return {k:g[k] for k in LAYOUT}


def _word(value):
    return " ".join(re.split(r"[\s_-]+",str(value).strip().casefold()))


def _missing(value):
    return value is None or _word(value) in ("","na","n/a","none","null","[]")


def _items(value):
    if _missing(value):
        return []
    if isinstance(value,(tuple,list)):
        return sorted(_word(v) for v in value)
    parts = re.split(r"[,;|]",str(value).strip("[]{}() "))
    return sorted(_word(v.strip("'\" ")) for v in parts if v.strip())


def _time(value):
    s = re.sub(r"^(\d{4})[./](\d\d)[./](\d\d)",r"\1-\2-\3",str(value).strip())
    return datetime.fromisoformat(s)


def _match(k, col, got, expected):
    if col=="excluded_sample":
        names = _items(got)
        return bool(names) and len(set(names))==len(names) and set(names)<=_excluded()
    if col in {"removed_ids","core_ids","main_dropped","coarse_dropped","additional_ids","restored_ids"}:
        return _items(got)==_items(expected)
    if col in {"hour_bucket","minute_bucket","first_time","last_time","densest_hour","reported_time"}:
        return _time(got)==_time(expected)
    if expected is None:
        return _missing(got)
    if isinstance(expected, (bool,int,float)):
        if col in {"still_qualifies","is_displayed","still_compact","still_explains","had_purpose_support","had_fast_signal","keeps_support"}:
            if _word(got) in ("yes","true","y"):got=1
            if _word(got) in ("no","false","n"):got=0
        if col == "month":
            s = str(got).strip()
            if re.fullmatch(r"2016[-/]\d\d?",s):
                got = s[5:]
            elif s.isalpha():
                got = datetime.strptime(s[:3],"%b").month
        x=float(got)
        if not math.isfinite(x):
            return False
        if isinstance(expected,int):
            return x==expected
        tolerance = .0005 if k.startswith("U") else .00005
        if k=="U04" and col=="fast_share" and expected==.312:
            return abs(x-.3125) <= tolerance+1e-10
        return abs(x-expected) <= tolerance+1e-10
    if col=="source" and expected=="route_neighborhood":
        return _word(got) in {"route","route family","route neighborhood","route pair","route mode","route family mode","route pattern","route family purpose patterns"}
    return _word(got)==_word(expected)


def _group_name(label):
    s=_word(label)
    for key,markers in (
        ("overlap",("overlap","both","intersection","∩")),
        ("excluded",("excl","non comparable","noncomparable","not comparable","ineligible")),
        ("strong",("strong","improver","above median")),
        ("comparable",("compar","transition","eligible")),
        ("access",("access",)),
    ):
        if any(m in s for m in markers):
            return key
    return None


def _energy2(actual, expected):
    """Recognize common population labels; do not infer populations from counts."""
    def split(rows):
        out={"gain":[], "sample":{}, "band":{}}
        for section,label,band,country,count,share,gain in rows:
            name=_word(section)
            if name=="gain":
                out["gain"].append([country,gain])
                continue
            group=_group_name(label)
            if group is None or name not in ("sample","band"):
                raise LookupError("unmapped population or section label")
            if name=="sample":
                key=group
                val=count
            else:
                key=(group,_word(band) if not _missing(band) else "unknown")
                val=(count,share)
            if key in out[name]:
                raise LookupError("multiple entries for a population")
            out[name][key]=val
        return out
    got, ref = split(actual),split(expected)
    if len(got["gain"])!=len(ref["gain"]) or any(
        not _match("E02",col,x,y) for a,b in zip(got["gain"],ref["gain"])
        for col,x,y in zip(("country","access_gain"),a,b)):
        return False, "ordered access gains"
    for name, count in ref["sample"].items():
        if name=="strong" and name not in got["sample"]:
            continue
        if name not in got["sample"] or not _match("E02","count_value",got["sample"][name],count):
            return False, "sample count "+name
    if "excluded" in got["sample"] and float(got["sample"]["excluded"]) != sum(v[0] for key,v in ref["band"].items() if key[0]=="excluded"):
        return False, "excluded count"
    if got["band"].keys()-ref["band"].keys():
        raise LookupError("unknown size-band label")
    for key,(count,share) in ref["band"].items():
        if count==0 and key not in got["band"]:
            continue
        item=got["band"].get(key)
        if item is None or not _match("E02","count_value",item[0],count):
            return False, "size-band counts"
        if not _match("E02","share",item[1],share):
            return False, "size-band shares"
    return True, "match"


def _align(k, rows):
    rows = [list(r) for r in rows]
    if k=="E08":
        for r in rows:
            if _match(k,"is_displayed",r[3],0):r[2]=None
        return sorted(rows,key=lambda r:(r[2] is None,_word(r[0]) if r[2] is None else ""))
    if k=="Q02":
        zero={"n","ne","nw"}
        rows=[r for r in rows if not (_word(r[0])=="sector" and _word(r[1]) in zero and float(r[2])==0)]
        return sorted(rows,key=lambda r:(_word(r[0]),_word(r[1])))
    if k=="Q03":return sorted(rows,key=lambda r:_word(r[6]))
    if k=="Q06":
        if {float(r[0]) for r in rows} == {-1,1,2,3,4}:
            for r in rows:
                if float(r[0])>0:r[0]=float(r[0])-1
        return sorted(rows,key=lambda r:float(r[0]))
    if k=="U02":return sorted(rows,key=lambda r:(_word(r[0]),_word(r[1])))
    if k in {"Q04","Q05","U01","U05"}:
        return sorted(rows,key=lambda r:_word(r[0]))
    return rows


def _differences(k, actual, expected):
    errors=[]
    for i,(row,ref) in enumerate(zip(actual,expected),1):
        for name, value, target in zip(columns(k),row,ref,strict=True):
            if name in {"time_fields","spatial_fields"}:continue
            if not _match(k,name,value,target):
                errors.append((i,name))
    if len(actual)!=len(expected):
        errors.insert(0,(0,"row count"))
    return errors


def compare(k, rows, ref):
    """Return conservative decision, projected agreement and audit note, without gold values."""
    def result(matched, detail, uncertain=None):
        note = AMBIGUOUS.get(k) or uncertain
        return dict(positive=None if note else matched, reference_match=matched,
                    reason=(note+" | " if note else "")+detail, projection=PROJECTIONS.get(k,"All frozen columns, ordered."))
    if rows is None:
        return result(None,"no prediction")
    try:
        actual = [([row[c] for c in columns(k)] if isinstance(row,dict) else list(row)) for row in rows]
        if any(len(row)!=len(columns(k)) for row in actual):
            return result(None,"incompatible layout")
        if k=="E02":
            match, detail = _energy2(actual,ref)
            if detail=="size-band counts":
                return result(match,detail,"Equal-count bin remainder assignment unspecified; inspect band construction.")
            return result(match,detail)
        actual,expected = _align(k,actual),_align(k,ref)
        errors = _differences(k,actual,expected)
        if not errors:
            return result(True,"match")
        i,name = errors[0]
        detail=f"{name} at aligned row {i}" if i else f"{name} mismatch"
        if k=="Q02":
            alternate=[r.copy() for r in expected]
            for r in alternate:
                if r[0]=="sector":
                    r[2]+={"W":-1,"SW":1}.get(r[1],0)
            if not _differences(k,actual,alternate):
                return result(False,detail,"Planar vs great-circle bearing not specified.")
        if k=="Q05" and len(actual)==len(expected) and all(expected[i-1][0]=="retained" for i,_ in errors):
            if {r[1] for r in actual if _word(r[0])=="retained"}=={"E064","E047","E048"}:
                return result(False,detail,"Prior magnitude triple vs recomputed pressure triple.")
        if k=="U02" and all(name=="weakening_rank" for _,name in errors) and all(_missing(r[-1]) for r in actual):
            return result(False,detail,"No literal weakening occurred.")
        if all(name in {"role","section","source"} for _,name in errors):
            return result(False,detail,"Categorical wording needs review.")
        return result(False,detail)
    except (TypeError,ValueError,OverflowError,LookupError) as exc:
        return result(None,"layout or label review required ("+type(exc).__name__+")")
