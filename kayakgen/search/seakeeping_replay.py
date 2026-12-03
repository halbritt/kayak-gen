"""Replay the archived 10.9 full-grid bow-dip and seat-acceleration comparisons."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

CONTROLS_SHA256 = "233fb9932cb4e5fae66d622b33862dd1d91ae48806f62a1993c56144476a37b7"


def _floor(heading: str, epic: float, baseline: float) -> float:
    return epic if heading in ("following", "stern_quarter") else max(epic, baseline)


def _replay_rates(reference: dict, run: dict) -> dict:
    """Compare the recorded rates for the historical full 225 lb operating case."""
    failures = []
    bay_head = None
    for condition, epic, baseline, values in zip(
        reference["conditions"],
        reference["epic18x_225"],
        reference["k10_9_225"],
        run["values"],
        strict=True,
    ):
        margins = {}
        for metric, floor_value, base_value, value in zip(
            reference["metric_fields"], epic, baseline, values, strict=True
        ):
            limit = _floor(condition[1], floor_value, base_value)
            margins[metric] = {"value": value, "limit": limit, "margin": round(limit - value, 8)}
            if value > limit:
                failures.append({"condition": condition, "metric": metric, **margins[metric]})
        if condition[:2] == [5.7, "head"] and condition[2].startswith("Bay chop"):
            bay_head = margins
    return {
        "rows_compared": len(run["values"]),
        "failed_conditions_and_metrics": failures,
        "bow_dip_and_seat_limits_met": not failures,
        "bay_head_5_7kn": bay_head,
        "irregular_points_repaired": run["repaired_points"],
        "source_key": run["source_key"],
        "source_sha256": run["sha256"],
    }


def _legacy_rate_margins(control: dict, *, version: int) -> list[dict]:
    results = []
    for condition, observed, baseline, comparator in control["rows"]:
        if version == 4:
            limit = baseline * 1.015 + 0.1
            if round(limit - observed, 4) != comparator:
                raise ValueError(
                    "v4 reconstructed bow-dip margin disagrees with the recorded margin"
                )
        else:
            # These v5 probe rows cover only head and bow-quarter conditions.
            limit = _floor(condition[1], comparator, baseline)
        results.append(
            {
                "condition": condition,
                "bow_dips_per_min": observed,
                "limit_per_min": round(limit, 6),
                "margin_per_min": round(limit - observed, 6),
            }
        )
    return results


def _freeboard_control(data: dict, repaired: dict) -> dict:
    """Bound the Rice rate ratio for a changed observation threshold on the same response."""
    control = data["above_water_control"]
    reference = data["reference"]
    idx = reference["conditions"].index(control["condition"])
    old_rate = repaired["values"][idx][reference["metric_fields"].index("bow_dips_per_min")]
    limit = _floor(
        control["condition"][1], reference["epic18x_225"][idx][0], reference["k10_9_225"][idx][0]
    )
    old_height = control["bow_fb_3pct_m"]
    new_height = old_height - control["synthetic_freeboard_reduction_m"]
    if not 0 < new_height < old_height:
        raise ValueError("the lowered crossing point must remain above the waterplane")
    # Significant relative motion in cm is 200 * sqrt(m0). The ratio cancels
    # m2 and all factors other than exp(-threshold^2 / (2*m0)).
    rate_radius = control["reported_increment_per_min"] / 2
    height_radius = control["reported_increment_cm"] / 2
    bounds = []
    for rate in (old_rate - rate_radius, old_rate + rate_radius):
        for significant_cm in (
            control["bow_rel_sig_cm"] - height_radius,
            control["bow_rel_sig_cm"] + height_radius,
        ):
            m0 = (significant_cm / 200) ** 2
            bounds.append(rate * math.exp((old_height**2 - new_height**2) / (2 * m0)))
    return {
        "classification": "synthetic_above_water_threshold",
        "candidate_response": control["candidate"],
        "condition": control["condition"],
        "original_freeboard_m": old_height,
        "synthetic_freeboard_m": new_height,
        "original_rate_per_min": old_rate,
        "authorized_limit_per_min": limit,
        "synthetic_rate_rounding_interval_per_min": [min(bounds), max(bounds)],
        "exceeds_limit_throughout_rounding_interval": min(bounds) > limit,
        "scope": "Linear repaired response, same wetted body and inertia. The interval covers rounding of stored rates and amplitudes only.",
    }


def replay_seakeeping(path: str | Path) -> dict:
    """Inspect a portable, byte-pinned numerical extract. This does not launch a solver."""
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != CONTROLS_SHA256:
        raise ValueError("seakeeping control extract SHA-256 mismatch")
    data = json.loads(raw)
    pairs = {}
    for name, pair in data["pairs"].items():
        before, after = pair["raw"], pair["repaired"]
        if (
            (before["hull_file_sha256"], before["mass_kg"], before["lid_panels"])
            != (after["hull_file_sha256"], after["mass_kg"], after["lid_panels"])
            or before["quick"]
            or after["quick"]
        ):
            raise ValueError(f"{name}: hull, load, lid and full calculation must agree")
        pairs[name] = {
            "hull_file_sha256": before["hull_file_sha256"],
            "raw": _replay_rates(data["reference"], before),
            "repaired": _replay_rates(data["reference"], after),
            "values_unchanged": before["values"] == after["values"],
        }
    probe = data["frequency_probe"]

    # At T=1.20 s, compare heave excitation with both recorded neighbors, then
    # inspect the sign of the diagonal added mass with the independent finer lid.
    def frequency_observation(rows: list[list[float]]) -> dict:
        left, point, right = rows
        neighboring_ratio = point[0] / max(left[0], right[0])
        return {
            "heave_excitation_over_larger_neighbor": neighboring_ratio,
            "heave_added_mass_kg": point[2],
            "negative_heave_added_mass": point[2] < 0,
            "exceeds_four_times_neighbors": neighboring_ratio > 4,
        }

    frequency = {
        "candidate": probe["candidate"],
        "speed_kn": probe["speed_kn"],
        "heading": probe["heading"],
        "period_s": probe["periods_s"][1],
        "source_sha256": probe["sha256"],
        "default_lid": frequency_observation(probe["default"]),
        "fine_lid": frequency_observation(probe["fine_r0.02"]),
    }
    legacy = {}
    for label, control in data["legacy_controls"].items():
        version = 4 if label.startswith("v4") else 5
        rows = _legacy_rate_margins(control, version=version)
        legacy[label] = {
            "method": "v4_no_lid" if version == 4 else "v5_lid",
            "source_sha256": control["sha256"],
            "rule_revision": control["rule_revision"],
            "design_hash": control["design_hash"],
            "bow_dip_conditions": rows,
            "failed_conditions": sum(row["margin_per_min"] < 0 for row in rows),
        }
    return {
        "overall_status": "held",
        "extract_sha256": CONTROLS_SHA256,
        "rule_revision": data["reference"]["revision"],
        "controls": {
            "near_twins_and_reference": pairs,
            "frequency_probe": frequency,
            "synthetic_above_water": _freeboard_control(
                data, data["pairs"][data["above_water_control"]["candidate"]]["repaired"]
            ),
            "legacy": legacy,
        },
        "holds": [
            "A confirmed bow-dip violation under the repaired solver and the authorized full-run floor is missing."
        ],
        "scope": "Stored full-run bow-dip and seat-acceleration rows. No physical measurements or new solver runs.",
    }
