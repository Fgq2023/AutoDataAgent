"""C6 tabular answer formats based solely on the public question and context."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "work/scope6"
KEYS = {"B": "goodbooks", "R": "goodreads", "W": "water"}
LAYOUT = {
    "B01": "book_key score demand_contribution exposure_contribution scarcity_contribution quality_contribution",
    "B02": "book_key display_rank score membership early_high_intent mainly_early",
    "B03": "book_key membership old_demand_pct new_demand_pct old_quality_pct new_quality_pct flip_strength",
    "B04": "book_key display_title authors cover tag_evidence source_risk",
    "B05": "book_key display_rank earlier_collisions stricter_collisions short_title author_ambiguity title_risk membership prior_count current_count",
    "B06": "book_key evidence mean_similarity neighbor_quality neighbor_demand genre_agreement title_risk_count",
    "B07": "book_key no_quality_drift earlier_title_drift combined_drift driver",
    "B08": "book_key drift genre_change language_change title_risk_change quality_change",
    "R01": "book_id display_title tension market_adjusted_score market_lift contributor_support family_crowding",
    "R02": "book_id display_title imbalance genuine_praise attention_advantage market_help market_adjusted_score",
    "R03": "book_id display_title merged_rank separated_rank stability overlap_share",
    "R04": "book_id display_title full_rank stricter_rank signed_drift absolute_drift retained_count dropped_count",
    "R05": "book_id display_title trust_rank adjusted_rank position_change market_adjusted_score",
    "R06": "book_id display_title trust_pct adjusted_pct quality_pct inconsistency high_label",
    "R07": "book_id display_title smoothed_low raw_low label_changed smoothed_pct raw_pct absolute_gap",
    "R08": "book_id display_title warning_score long_risk publisher_support publisher_disagreement contributor_support",
    "W01": "measurement missing_count missing_share source_count measurement_count potability_share any_gap_count",
    "W02": "measurement initially_incomplete_mean initially_complete_mean",
    "W03": "sample_id acidity_distance mineral_pressure strain",
    "W04": "sample_id burden_tier mineral_pressure strain",
    "W05": "sample_id side acidity_distance",
    "W06": "sample_id failure_count strain early_strained count_shortlist shortlist_rank",
    "W07": "sample_id original_rank alternate_rank original_count alternate_count early_strained same_concerns",
    "W08": "sample_id failure_count operational_pass_count strain contrast_score",
}
NOTES = {
    "B01": "Report score contributions in score units.",
    "B02": "One row per book in any requested section, using display_rank for displayed leaders and membership entered, exited or retained where applicable. Repeat the overall mainly_early indicator. Use NULL for inapplicable fields.",
    "B03": "Use membership entered or exited. Old and new columns refer to the compared treatments. If no changes, emit one row with membership none and NULL book fields.",
    "B04": "Use risk labels duplicate_title, author_ambiguity, compressed_genre or low_source_risk.",
    "B05": "Use membership entered, exited or retained, display_rank for displayed cases, and repeat both set counts. Permit additional change rows outside the display. Use NULL for inapplicable fields.",
    "B07": "Use driver no_quality, earlier_title or tie.",
    "B08": "Express changes as new minus prior.",
    "R03": "Repeat overlap_share on the case rows.",
    "R04": "Repeat both counts on the case rows.",
    "W01": "One row per measurement with repeated overall figures.",
    "W02": "One row per measurement.",
    "W04": "Use tiers near_limit, elevated or extreme.",
    "W05": "Use side below, above or inside as applicable. If no cases, emit one row with side none and NULL sample fields.",
    "W06": "One row per distinct sample across requested sections, with NULL shortlist_rank when absent.",
    "W07": "One row per distinct sample across requested sections, including changes in either direction. Use NULL when absent from a ranking. Repeat the overall same_concerns indicator.",
}
NONSQL = set()


def columns(k):
    return LAYOUT[k].split()


def cases(f):
    return [k for k in LAYOUT if k.startswith(f)]
