"""Offline replay of the RFC 0092 historical catch, drag and hollow controls."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

EXTRACT_SHA256 = "d34dcee35bcc9bff4b8f990c2ac32000e05bb89b319799c95b429f9f55d95d81"


def _catch(record: dict) -> dict:
    baseline = record["readings"]["baseline"]
    results = {}
    for name, hull in record["readings"].items():
        stations = []
        for i, offset in enumerate(record["offsets_forward_m"]):
            fixed = (
                hull["catch_widths_fixed_frame_mm"][i] - baseline["catch_widths_fixed_frame_mm"][i]
            )
            own = hull["catch_widths_own_mm"][i] - baseline["catch_widths_own_mm"][i]
            stations.append(
                {
                    "offset_forward_m": offset,
                    "fixed_delta_mm": fixed,
                    "own_pose_delta_mm": own,
                    "frame_difference_mm": fixed - own,
                    "margin_mm": record["limit_widening_mm"] - fixed,
                }
            )
        results[name] = {
            "design_hash": hull["design_hash"],
            "original_gate_passed": hull["original_gate_passed"],
            "fixed_frame_passes": all(s["margin_mm"] >= 0 for s in stations),
            "stations": stations,
            "speed_delta_kn_by_watt": {
                w: speed - baseline["exact_225lb_speed_kn"][w]
                for w, speed in hull["exact_225lb_speed_kn"].items()
            },
        }
    return {**{k: v for k, v in record.items() if k != "readings"}, "results": results}


def _friction(record: dict) -> dict:
    baseline = record["readings"]["baseline"]
    hull = record["readings"][record["candidate"]]
    delta = {k: value - baseline[k] for k, value in hull.items()}
    return {
        **{k: v for k, v in record.items() if k != "readings"},
        "baseline": baseline,
        "candidate_readings": hull,
        "deltas": delta,
        "position_correction_N": delta["rf_by_position_N"] - delta["rf_one_coeff_N"],
        "local_friction_plus_wave_delta_N": delta["rf_by_position_N"] + delta["rw_N"],
        "claim": "model decomposition only",
        "friction_saving_credit_N": 0.0,
    }


def _hollow(record: dict) -> dict:
    results = {}
    limit = record["limit_mm"]
    for name, hull in record["readings"].items():
        sparse = hull["sampled_mm"]
        dense = hull["peak_mm"]
        results[name] = {
            **hull,
            "sampled_margin_mm": limit - sparse,
            "dense_sample_margin_mm": limit - dense,
            "missed_depth_mm": dense - sparse,
            "sampled_passes": sparse < limit,
            "dense_sample_passes": dense < limit,
        }
    winner = results["winner"]
    filled = results["Wfill100"]
    return {
        **{k: v for k, v in record.items() if k != "readings"},
        "results": results,
        "filling_reduced_peak_mm": winner["peak_mm"] - filled["peak_mm"],
        "filled_minus_winner_michell_5p5_N": filled["michell_5p5_N"] - winner["michell_5p5_N"],
        "claim": "dense sampled maximum; continuous maximum has no verified upper bound",
    }


def replay_geometry_controls(extract_path: Path) -> dict:
    """Verify the archived extract and filled mesh, then recompute the three comparisons."""
    path = Path(extract_path)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != EXTRACT_SHA256:
        raise ValueError("historical geometry-control extract digest mismatch")
    source = json.loads(data)
    twin = path.with_name("Wfill100.npz").read_bytes()
    if hashlib.sha256(twin).hexdigest() != source["hollow"]["readings"]["Wfill100"]["file_sha256"]:
        raise ValueError("historical filled-twin mesh digest mismatch")
    return {
        "extract_sha256": EXTRACT_SHA256,
        "sources_sha256": source["sources_sha256"],
        "catch": _catch(source["catch"]),
        "friction": _friction(source["friction"]),
        "hollow": _hollow(source["hollow"]),
    }
