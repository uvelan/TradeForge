"""Independent configuration identity for Midnight workflows."""
from hashlib import sha256
import json
from pathlib import Path


def sequential_rules(original):
    settings = dict(original["variants"]["strict"], name="midnight-sequential-v2",
                    sweep="nearest_named_level_m3_reclaim",
                    reaction="later_full_m15_first_touch_directional_fvg",
                    confirmation="subsequent_m3_break_of_frozen_pivot",
                    expiry="sweep_extreme_or_session_end")
    return dict(original, rule_version="midnight-sequential-2", variants={"sequential": settings})


def external_rules(original, *, legacy=False):
    settings = dict(sequential_rules(original)["variants"]["sequential"],
                    name="midnight-external-v3", target="nearest_untouched_external",
                    target_sources=["d1_previous", "h4_17_21", "h4_21_01"],
                    boundary="outside_ny_midnight_range_at_decision")
    if not legacy:
        settings["require_time_to_confirm"] = True
    revision = "midnight-external-3" if legacy else "midnight-external-3.1"
    return dict(original, rule_version=revision, variants={"external": settings})


def context_rules(original):
    settings = dict(external_rules(original)["variants"]["external"],
                    name="midnight-context-first-v4",
                    reaction="prior_completed_m15_first_touch_directional_fvg",
                    context_seconds=900, context_uses=1,
                    confirmation="later_m3_break_of_pivot_frozen_at_sweep")
    return dict(original, rule_version="midnight-context-4", variants={"context": settings})


def normalized_rules(original):
    settings = dict(context_rules(original)["variants"]["context"],
                    name="midnight-normalized-v5", previous_day="verified_same_broker_m1_v1",
                    volume_gate="above_trailing_and_same_slot_medians", slot_weekdays=20, slot_minimum=10)
    return dict(original, rule_version="midnight-normalized-5", variants={"normalized": settings})


def reference_rules(original):
    settings = dict(normalized_rules(original)["variants"]["normalized"],
                    name="midnight-reference-v6", sweep="local_extreme_and_reclaim",
                    reaction="m15_retest_or_opposite_range_reversal",
                    confirmation="break_last_counter_candle_in_m3_gap",
                    structure_bars=5, target_cap_R=2, zone_validity="at_sweep_open",
                    midnight_filter="confirmation_on_rejection_side", context_uses="one_per_sweep")
    return dict(original, rule_version="midnight-reference-6", variants={"reference": settings})


def adaptive_rules(original):
    settings = dict(reference_rules(original)["variants"]["reference"],
                    name="midnight-adaptive", named_paths=["simultaneous","sweep_first","context_first"],
                    confirmation="path_specific_closed_m3_break_and_gap",
                    reaction="directional_reaction_or_range_reversal",
                    sweep="named_or_local_reclaim", conflict="veto_or_reject_different_plans")
    return dict(original, rule_version="midnight-adaptive", variants={"adaptive": settings})


def rules_digest(path, variant="strict", *, legacy=False):
    raw = Path(path).read_bytes()
    if variant == "adaptive":
        raw = json.dumps(adaptive_rules(json.loads(raw)), sort_keys=True, separators=(",", ":")).encode()
    elif variant == "reference":
        raw = json.dumps(reference_rules(json.loads(raw)), sort_keys=True, separators=(",", ":")).encode()
    elif variant == "normalized":
        raw = json.dumps(normalized_rules(json.loads(raw)), sort_keys=True, separators=(",", ":")).encode()
    elif variant == "context":
        raw = json.dumps(context_rules(json.loads(raw)), sort_keys=True, separators=(",", ":")).encode()
    elif variant in ("sequential", "external"):
        base = json.loads(raw)
        rules = external_rules(base, legacy=legacy) if variant == "external" else sequential_rules(base)
        raw = json.dumps(rules, sort_keys=True, separators=(",", ":")).encode()
    return sha256(raw).hexdigest()
