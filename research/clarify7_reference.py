"""Post-lock comparison of first answer layouts with LongDS projections, not a preference oracle."""
from research.clarify7_audit import T,ROOT,keys,read,seal,tab,O
import json

def projection(k,q):
    def rr(group):return q[group]
    if k=="F01":return [[a["display_name"],a["pressure_count"],a["commission_first"],sorted(a["pressure_signals"])] for a in rr("top_watch_units")]
    if k=="F02":return [[a["display_name"],a["uncertainty_index"],sorted(a["unsafe_signals"])] for a in rr("highest_risk_overstatements")]
    if k=="F03":return [[g,q["decision_counts"][g],a["display_name"],a["primary_reason_first"]] for g in ("advance","diagnose","hold") for a in rr("leading_"+g)]
    if k=="F04":return [[q["moved_unit_count"],a["display_name"],a["decision_first"],a["decision_negative_feedback"],a["rating_shift"]] for a in rr("largest_moves")]
    if k=="F05":return [[a["display_name"],a["frequency_value_share_pct"],q["overall_high_value_order_share_pct"],a["coverage_gap_pct_points"]] for a in rr("weakest_forward_units")]
    if k=="F06":return [[a["display_name"],a["main_shortfall"]] for a in rr("top_subsidy_risks")]
    if k=="F07":return [[a["display_name"],a["absolute_service_flag"],a["relative_service_flag"]] for a in rr("flipped_units")]
    if k=="F08":return [[a["display_name"],a["absolute_risk_state"]=="risk",a["relative_risk_state"]=="risk",q["service_only_change_count"]>0] for a in rr("service_screen_diagnostics")]
    if k=="D01":return [[q["shape"]["rows"],q["shape"]["columns"],c,dt,q["missing_values"][c],q["total_missing"]] for c,dt in q["column_dtypes"].items()]
    if k=="D02":return [[q["python_fill_mean"],q["num_duplicates"],q["total_missing_after"]]]
    if k=="D03":return [[s]+[v[j] for j in ("count","mean","std","min","25%","50%","75%","max")] for s,v in rr("statistics").items()]
    if k=="D04":return [[v["original"],v["cleaned"]] for v in rr("mapping")]
    if k=="D05":return [[q["unique_before"],q["unique_after"],v["country"],v["student_count"],v in q["top4"]] for v in rr("all_countries")]
    if k=="D06":return [[q["unique_before"],q["unique_after"],v["education_level"],v["student_count"]] for v in rr("education_counts")]
    if k=="D07":return [[v["gender"],v["student_count"]] for v in rr("gender_counts")]
    if k=="D08":return [[v["residence"],v["student_count"]] for v in rr("residence_counts")]
    if k=="K01":return [[q["total_after"],q["raw_count"]-q["after_location_filter"],q["filter1_removed"],q["filter2_removed"],q["filter3_removed"],q["loss_pct"]]]
    if k=="K02":return [[q["most_median_extreme_count"],v,v==q["most_median_country_tiebroken"]] for v in rr("most_median_countries")]
    if k=="K03":return [[side,v["CountryName"],v["NumberOfUsers"],q["top1_share_pct"]] for group,side in (("top5","most"),("bottom5","fewest")) for v in rr(group)]
    if k=="K04":return [[side,v["CountryName"],v["ManRatio"],q["q88_threshold"],q["q04_threshold"],q["n_male_dominant"],q["n_gender_balanced"],q["man_ratio_std"]] for group,side in (("top3_highest","highest"),("top3_lowest","lowest")) for v in rr(group)]
    if k=="K05":return [[v["CountryName"],v["Lower30yoRatio"],q["youth_range"]] for v in rr("top5")]
    if k=="K06":return [[v["CountryName"],v["HigherThanBachelorRatio"],q["n_above_50pct"]] for v in rr("top5")]
    if k=="K07":return [[side,v["CountryName"],v["StudentRatio"],q["student_median"],q["n_student_dominant"],q["n_career_dominant"],q["student_ratio_multiplier"]] for group,side in (("top3","highest"),("bottom3","lowest")) for v in rr(group)]
    if k=="K08":return [[v["CountryName"],v["PublishedRatio"],True,v["CountryName"] in q["published_above_40pct"]] for v in rr("top5")]

def main():
    seal()
    report=[]
    for k in sorted(keys()):
        q=read(ROOT/"download"/k[0]/"task.json")[int(k[1:])-1]["answer"]
        if k=="K08":assert set(q["published_above_40pct"])<=set(q["top5_countries"])
        g=projection(k,q)
        r=read(T/"first"/k/"record.json")["rows"]
        if k in ("F01","F02"):
            for v in r:v[-1]=sorted(x.strip() for x in v[-1].split(","))
        if k=="F06":
            for v in r:
                if v[1]=="customer_coverage":v[1]="customer_gap"
        if k=="D01":
            for v in r:v[3]={"VARCHAR":"str","BIGINT":"int64","DOUBLE":"float64"}.get(v[3],v[3])
        diffs=[[x,y] for x,y in zip(r,g) if x!=y]
        match=r==g
        if not match:print(k,'same bag',sorted(r)==sorted(g),'first diff',diffs[:1])
        report.append(dict(id=k,rows=len(r),answer_rows=len(g),same_projection=match,same_multiset=sorted(r)==sorted(g),
            first_difference=json.dumps(diffs[:1],ensure_ascii=False)))
    tab("reference.csv",report)
if __name__=="__main__":main()
