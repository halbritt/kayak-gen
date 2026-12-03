"""Recreate extract.json from the original 10.9 archive. Write only to stdout."""

import hashlib
import json
import sys
from pathlib import Path


def extract(root):
    sources = {}

    def read(path):
        data = (root / path).read_bytes()
        sources[str(path)] = hashlib.sha256(data).hexdigest()
        return data

    def fields(record, names):
        return {key: record[key] for key in names}

    verify = Path("verify-agent3129")
    campaign = Path("campaigns/k109_rsi_v16_deep")
    panel = campaign / "panel_sweep"
    tier1 = json.loads(read(verify / "tier1_clean_results.json"))
    by_label = {r["label"]: r for r in tier1["results"]}
    catch = {
        "offsets_forward_m": [0, 0.8, 0.9, 1, 1.1, 1.2],
        "limit_widening_mm": 2.0,
        "height_above_waterline_m": 0.1,
        "reference_lcg_x_m": tier1["ref_lcg"],
        "reference_waterline_m": tier1["ref_h"],
        "readings": {},
    }
    for label, name in [
        ("baseline", "baseline"),
        ("c021", "iter021_cand002"),
        ("c046", "iter046_cand006"),
    ]:
        ex = by_label["extras_" + label]["extras"]
        repro = by_label["repro_" + label]
        catch["readings"][name] = {
            **fields(ex, ["catch_widths_own_mm", "catch_widths_fixed_frame_mm"]),
            "own_lcb_x_m": ex["loads"]["225"]["lcb_x_m"],
            "own_waterline_m": ex["loads"]["225"]["h"],
            "design_hash": repro["design_hash"],
            "original_gate_passed": repro["gate"]["passed"],
            "exact_225lb_speed_kn": repro["metrics"]["kn_225_exact"],
            "published_225lb_speed_kn": repro["metrics"]["kn_225"],
        }

    split = json.loads(read(verify / "v7/split/split_iter013_cand002.json"))
    friction = {"candidate": "iter129_cand005", "load_lb": 225, "speed_kn": 5.5, "readings": {}}
    for name in ["baseline", friction["candidate"]]:
        load = split[name]["loads"]["225"]
        index = load["speeds_kn"].index(friction["speed_kn"])
        friction["readings"][name] = {
            key: load[key][index] for key in ["rf_one_coeff_N", "rf_by_position_N", "rw_N"]
        }
        friction["readings"][name]["wet_m2"] = load["wet_m2"]
        friction["readings"][name]["first_025m_charge_N"] = load["charge_bin_N"]["5.5"][0]

    peak = json.loads(read(panel / "out/peak_hollow.json"))
    hulls = json.loads(read(panel / "out/hulls.json"))
    fills = json.loads(read(panel / "out/fill_twins.json"))
    hollow = {
        "limit_mm": 0.75,
        "ledger_heights_mm": [50, 60, 70, 80, 90, 101.6],
        "dense_height_range_mm": [40, 90],
        "dense_height_step_mm": 1,
        "dense_longitudinal_step_m": 0.002,
        "readings": {},
    }
    ledger = read(campaign / "node_peecee-wsl/arm_strict/stage05/ledger.jsonl")
    for name, candidate_id in [("baseline", "baseline"), ("winner", "iter007_cand015")]:
        row = next(
            r
            for line in ledger.splitlines()
            if (r := json.loads(line))["candidate_id"] == candidate_id
        )
        if row["design_hash"] != hulls[name]["design_hash"]:
            raise ValueError(f"mismatched hull for {candidate_id}")
        hollow["readings"][name] = {
            "candidate_id": candidate_id,
            **fields(hulls[name], ["file_sha256", "design_hash"]),
            "sampled_mm": row["metrics"]["entry_hollow_depth_mm"],
            "ledger_margin_mm": row["gate_report"]["margins"]["entry_hollow_depth_mm"],
        }

    twin_path = panel / "meshes/Wfill100.npz"
    read(twin_path)
    hollow["readings"]["Wfill100"] = {
        "sampled_mm": fills["Wfill100"]["measure"]["hollow_mm"],
        "file_sha256": sources[str(twin_path)],
        **fills["Wfill100"]["info"],
    }
    for name, entry in hollow["readings"].items():
        entry.update(peak[name])
        entry["michell_5p5_N"] = fills[name]["measure"]["michell_N"][1]

    for path in [
        verify / "scripts/verify_tier1.py",
        verify / "scripts/drag_split.py",
        panel / "make_fill.py",
        panel / "peak_hollow.py",
        panel / "fill_tools.py",
    ]:
        read(path)
    return {"sources_sha256": sources, "catch": catch, "friction": friction, "hollow": hollow}


if __name__ == "__main__":
    print(json.dumps(extract(Path(sys.argv[1])), indent=2, ensure_ascii=False))
