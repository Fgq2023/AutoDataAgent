"""Response shapes transcribed from the public C5 prompts alone."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "work/counter5"
KEYS = {"E": "energy", "Q": "quakes", "U": "rides"}
LAYOUT = {
    "E01": "panel_rows panel_columns countries start_year access_year transition_year excluded_count excluded_sample",
    "E02": "section group_name size_band country count_value share access_gain",
    "E03": "country access_gain cooking_gain renewable_gain low_carbon_gain intensity_improvement mean_rank",
    "E04": "country start_inclusion end_inclusion gain",
    "E05": "country access expected_access residual",
    "E06": "country membership inclusion_gain residual",
    "E07": "country inclusion_gain residual still_qualifies",
    "E08": "country membership residual is_displayed",
    "Q01": "valid_count invalid_time_count first_time last_time densest_hour densest_count time_fields",
    "Q02": "section label event_count main_belt_pct far_cutoff_km spatial_fields",
    "Q03": "retained_count far_removed_count consolidated_count minute_bucket cell_x cell_y kept_id removed_ids",
    "Q04": "role hour_bucket original_belt_count retained_belt_count gap event_id magnitude depth",
    "Q05": "role event_id pressure depth_class magnitude_class pressure_rank high_cutoff high_count removed_share_pct",
    "Q06": "cluster_label event_count pressure_sum mean_distance_km main_belt_pct high_pressure_pct core_ids",
    "Q07": "event_id reported_time reported_place place_family magnitude depth distance_km pressure",
    "Q08": "main_dropped coarse_dropped additional_ids restored_ids main_pressure coarse_pressure pressure_difference",
    "U01": "section raw_rows ride_rows removed_summary_rows missing_purpose_share unusual_count day_part purpose rides compact_share month",
    "U02": "day_part purpose original_share new_share change still_compact weakening_rank",
    "U03": "day_part purpose original_share concentration drift still_explains",
    "U04": "day_part purpose compact_rides fast_rides fast_share",
    "U05": "section day_part purpose had_purpose_support had_fast_signal strict_compact_share strict_fast_share keeps_support",
    "U06": "endpoint_a endpoint_b dominant_start dominant_stop rides imbalance fast_source_share compact_share risk",
    "U07": "endpoint_a endpoint_b current_rank alternate_rank absolute_movement current_risk alternate_risk",
    "U08": "endpoint_a endpoint_b purpose recorded_share filled_share drift source source_share",
}
NOTES = {
    "E01": "Use one row. List sample names as comma-separated text.",
    "E02": "Use section sample, band or gain for sample sizes and overlap, size breakdown or five gain cases respectively. Label the populations in group_name. Leave unrelated fields NULL.",
    "E06": "Use membership retained, entered or exited. List the current five in order, then exits. Leave inapplicable fields NULL.",
    "E07": "Use 1 for yes and 0 for no.",
    "E08": "Use membership retained, entered or exited. Mark the five displayed cases with is_displayed=1, others 0. Leave inapplicable residuals NULL.",
    "Q01": "Use one row. List time fields as comma-separated text.",
    "Q02": "Use section family or sector and one row per label. Repeat overall figures and a comma-separated spatial field list.",
    "Q03": "One row per affected group, repeating totals. List removed identifiers as comma-separated text. If none, emit totals with group fields NULL.",
    "Q04": "Use role densest or affected, one row per displayed event with repeated hour statistics.",
    "Q05": "Use role candidate, removed or retained. One row per event per role with repeated summary statistics.",
    "Q06": "One row per label. List core identifiers as comma-separated text. Leave inapplicable fields NULL.",
    "Q08": "One row. The four identifier lists should be comma-separated text.",
    "U01": "Use section cleaning, pocket or month. One cleaning row, one row per displayed pocket or month. Use rides for group counts and NULL for unrelated fields.",
    "U02": "One row per original qualifying pocket. Use weakening_rank for the five diagnostic ranks and NULL otherwise. Use 1 for yes and 0 for no.",
    "U03": "Use 1 for yes and 0 for no.",
    "U05": "Use section kept, closest or lost. One row per displayed pocket per section. Use 1 for yes and 0 for no.",
    "U06": "Put endpoint names in alphabetical order in endpoint_a and endpoint_b. Display direction in dominant_start and dominant_stop.",
    "U07": "Put endpoint names in alphabetical order in endpoint_a and endpoint_b.",
    "U08": "Put endpoint names in alphabetical order in endpoint_a and endpoint_b.",
}
# No turn explicitly asks for a non-tabular artifact. Q06 and Q07 require
# clustering, which is difficult in SQL but expressible via recursive CTEs.
NONSQL = set()


def columns(k):
    return LAYOUT[k].split()


def cases(f):
    return [k for k in LAYOUT if k.startswith(f)]
