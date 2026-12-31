"""Public response layout only. No reference answers, labels or future tasks are sent."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]/"work/long4"
KEYS={"G":"lang","R":"rank3","V":"video4"}
LAYOUT={
"G01":"language total_issues",
"G02":"year total_issues is_peak",
"G03":"language issues_2021",
"G04":"language share_2011 share_2021 change",
"G05":"language first_half_avg second_half_avg growth_rate overall_growth_rate",
"G06":"language total_prs",
"G07":"year total_prs yoy_increase is_peak_increase",
"G08":"language issues_rank prs_rank composite_score",
"G09":"language share_2011 share_2021 change",
"G10":"language issues_share_growth total_prs",
"G11":"mean median std min max q25 q75 iqr",
"G12":"language num_repos",
"G13":"language total_issues total_prs num_repos activity_density avg_density is_highest gap_vs_average",
"G14":"language total_prs predicted_prs residual slope intercept r_squared",
"G15":"language issues_share_change pr_share_change num_repos category avg_repos_by_category",
"R01":"year world_rank total_score",
"R02":"pearson_r",
"R03":"country avg_score",
"R04":"country university_count",
"R05":"country max_score",
"R06":"band country min_score",
"V01":"market score scale_component format_balance_component momentum_component",
"V02":"market score membership",
"V03":"direction market rank_gain scale_shift balance_shift momentum_shift"}
NOTES={
"G02":"One row per year; is_peak is 1 for the requested maximum, 0 otherwise.",
"G04":"Positive movers in descending change, then negative movers in ascending change.",
"G05":"Repeat the overall statistic on each row.",
"G07":"One row per year. First change NULL. is_peak_increase is 1 for the requested maximum, 0 otherwise.",
"G09":"Positive movers in descending change, then negative movers in ascending change.",
"G13":"One row per requested language. Repeat the average. is_highest is 1 for the winner, 0 otherwise. gap_vs_average only required on the winner row.",
"G14":"List requested positive residuals descending then negative ascending. Repeat model coefficients and R squared on each row.",
"G15":"Category labels dual-rising, dual-declining or mixed. Repeat each category mean on its member rows.",
"R06":"Use band top or bottom. Within each band report in the requested ranking order.",
"V02":"Output current leaders in rank order with membership retained or entered. Also include any dropped leaders as dropped with score NULL.",
"V03":"Use direction gain or loss. Use positive rank_gain for improvement, negative for decline. Component shifts are new minus previous. Report strongest movement first per direction."}
def columns(k):return LAYOUT[k].split()
def cases(f):return [k for k in LAYOUT if k.startswith(f)]
