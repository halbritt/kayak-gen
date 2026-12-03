"""Extract portable force observations; keep the historical decisions out of the inputs."""

import argparse
import ast
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


V18_HULL = "iter036_cand018"
BOAT_REV = "228457c0d13ebdc899b9888b638f128e1c9d2bf9"
BASE_REV = "a028fa34c140c11fef257655382d3c6f1bc2d249"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def extract(root, repo):
    from kayakgen.model.hull import Hull

    sources = {}

    def archived(path):
        data = (root / path).read_bytes()
        sources[str(path)] = digest(data)
        return data

    def tracked(rev, path):
        data = subprocess.check_output(["git", "-C", repo, "show", f"{rev}:{path}"])
        sources[f"kayak-10-9@{rev}/{path}"] = digest(data)
        return data

    base_bytes = tracked(BASE_REV, "hull/kayak-10-9.hull.json")
    base_sha = digest(base_bytes)
    base_hash = Hull.model_validate_json(base_bytes).design_hash()
    output = {}
    v16 = Path("k109_rsi_v16_deep")
    v18 = Path("k109_rsi_v18_wave/verify")
    for version, directory, hull_dir in [
        ("v16", v16 / "finalists_peecee/vf", v16 / "finalists"),
        ("v18", v18 / "finalists_v18", v18 / "best"),
    ]:
        wave = version == "v18"
        rank = json.loads(archived(directory / "panel_finalist_ranking.json"))
        raw_name = "raw_wave_readings_N" if wave else "raw_panel_rw_N"
        friction = "friction_change_N" if wave else "friction_delta_N"
        if rank["baseline"]["design_hash"] != base_hash:
            raise ValueError("baseline hull bytes and comparison identity differ")
        identities = {r["candidate_id"]: r["design_hash"] for r in rank["finalists"]}
        identities["baseline"] = base_hash
        observations = rank[raw_name]
        rows = [
            json.loads(line) for line in archived(directory / "panel_solves.jsonl").splitlines()
        ]
        timings = defaultdict(list)
        seen = set()
        for row in rows:
            label, grid, pose = row["label"].split()
            key_parts = row["key"].split("|")
            if (
                key_parts[0] != rank["versions"]["panel_solver_sha256"][:16]
                or key_parts[1] != identities[label]
            ):
                raise ValueError(f"source, label or design mismatch at {row['label']}")
            if "poses" in row:
                expected = (
                    rank["baseline_running_pose"]
                    if label == "baseline"
                    else next(
                        r["running_pose"] for r in rank["finalists"] if r["candidate_id"] == label
                    )
                )
                if row["poses"] != expected:
                    raise ValueError(f"retained pose source mismatch at {label}")
                timings["own_pose"].append(row["elapsed_s"])
                continue
            values = row["readings" if wave else "rw_N"]
            if values != observations[label][pose][grid]:
                raise ValueError(f"source mismatch at {row['label']}")
            key = label, pose, grid
            if key in seen:
                raise ValueError(f"duplicate solve for {key}")
            seen.add(key)
            timings[pose].append(row["elapsed_s"])
        if len(seen) != sum(
            len(grids) for poses in observations.values() for grids in poses.values()
        ):
            raise ValueError(f"incomplete {version} solve cache")
        candidates = {}
        for candidate in rank["finalists"]:
            name = candidate["candidate_id"]
            hull_path = hull_dir / f"{name}.hull.json"
            if wave and name != V18_HULL:
                relative = Path(candidate["hull_path"]).relative_to(
                    "/root/.cache/kayak-10-9/campaigns/k109_rsi_v18_wave"
                )
                hull_path = v18.parent / "node_runpod-hull-96" / relative
            hull_bytes = archived(hull_path)
            hull_sha = digest(hull_bytes)
            if Hull.model_validate_json(hull_bytes).design_hash() != candidate["design_hash"]:
                raise ValueError(f"{name} hull bytes and solve identities differ")
            candidates[name] = {
                "design_hash": candidate["design_hash"],
                "hull_sha256": hull_sha,
                "input_order": candidate["search_rank"],
                "friction_change_N": candidate[friction],
                "ledger_speed_gain_kn": candidate["ledger_speed_gain_kn"],
            }
            if wave:
                candidates[name]["running_pose"] = candidate["running_pose"]
        output[version] = {
            "load_lb": rank["load_lb"],
            "speeds_kn": rank["speeds_kn"],
            "bar": rank["bar"],
            "baseline_hash": rank["baseline"]["design_hash"],
            "baseline_hull_sha256": base_sha,
            "baseline_running_pose": rank["baseline_running_pose"],
            "grids": rank["grids"],
            "candidates": candidates,
            "observations_N": observations,
            "versions": rank["versions"],
            "backends_by_grid": rank["backends_used_by_grid"],
            "elapsed_solver_seconds": dict(timings),
        }
        if not wave:
            output[version]["families"] = rank["families"]
    sweep = v16 / "panel_sweep/out_B"
    info = json.loads(archived(sweep / "hulls.json"))
    split = json.loads(archived(sweep / "tables/B_friction_split.json"))
    names = ["baseline", "winner", "Wfill100"]
    family = ["n40", "n60", "n65", "n70"]
    twin = {
        name: {k: info[name][k] for k in ["design_hash", "file_sha256", "friction_by_position_N"]}
        for name in names
    }
    sweep_root = v16 / "panel_sweep"
    for name in names:
        original = Path(info[name]["hull_path"])
        hull_path = sweep_root / original.parent.name / original.name
        if digest(archived(hull_path)) != info[name]["file_sha256"]:
            raise ValueError(f"filled-twin control identity mismatch at {name}")
        twin[name]["friction_split_N"] = split[name]["split"]
        twin[name]["pressure_N"] = {}
    for line in archived(sweep / "solves.jsonl").splitlines():
        row = json.loads(line)
        if row["name"] in names and row["grid"] in family and row["pose"] == "level":
            if row["design_hash"] != twin[row["name"]]["design_hash"]:
                raise ValueError("filled-twin solve references different geometry")
            twin[row["name"]]["pressure_N"][row["grid"]] = row["rw_N"]
    output["v16"]["filled_twin"] = {"family": family, "hulls": twin}
    metrics = json.loads(archived(v18 / f"finalists_v18/tier01/{V18_HULL}/tier01_metrics.json"))
    if metrics["design_hash"] != output["v18"]["candidates"][V18_HULL]["design_hash"]:
        raise ValueError("hydrostatics hull mismatch")
    floor = json.loads(tracked(BOAT_REV, "data/rsi-v023-floors.json"))
    gates = ast.parse(tracked(BOAT_REV, "rsi/gates.py"))
    limits = {
        n.targets[0].id: ast.literal_eval(n.value)
        for n in gates.body
        if isinstance(n, ast.Assign)
        and isinstance(n.targets[0], ast.Name)
        and n.targets[0].id in {"GM_TOL_CM", "GZ_TOL_MM"}
    }
    vals = metrics["loads"][str(floor["load_lb"])]
    output["v18"]["hydrostatics"] = {
        "candidate": V18_HULL,
        "load_lb": floor["load_lb"],
        "reference": floor["design_hash"],
        "GM_cm": [vals["gm_cm"], floor["gm_225_cm_exact"], limits["GM_TOL_CM"]],
        "GZ20_mm": [vals["gz_mm"][1], floor["gz_225_mm"][1], limits["GZ_TOL_MM"]],
    }
    return {"schema": 1, "sources_sha256": sources, **output}


def verify_retained_judgments(root, fixture):
    from kayakgen.search.finalist_replay import replay_finalists

    report = replay_finalists(fixture)
    directories = {
        "v16": "k109_rsi_v16_deep/finalists_peecee/vf",
        "v18": "k109_rsi_v18_wave/verify/finalists_v18",
    }
    fields = {
        "v16": {"mean_dw_N": "wave_N", "std_dw_N": "sample_sd_N", "dnet_N": "historical_net_N"},
        "v18": {
            "dwave_N": "wave_N",
            "dwave_second_grid_N": "second_grid_wave_N",
            "spread_N": "method_half_range_N",
            "grid_N": "grid_change_N",
            "error_N": "error_N",
            "dnet_N": "net_N",
            "dnet_plus_error_N": "upper_N",
        },
    }
    for version, directory in directories.items():
        original = json.loads((root / directory / "panel_finalist_ranking.json").read_bytes())
        replay = report[version]
        measured_order = [h["candidate_id"] for h in original["finalists"]]
        order = replay["ranking"] if version == "v18" else replay["rankings"]["historical"]
        if order != measured_order:
            raise ValueError(f"{version} historical ranking mismatch")
        errors = []
        for hull in original["finalists"]:
            candidate = replay["candidates"][hull["candidate_id"]]
            verdict = candidate if version == "v18" else candidate["historical"]
            if verdict["clears_bar"] != hull["clears_bar"]:
                raise ValueError(f"{version} historical bar judgment mismatch")
            for pose, retained in hull["poses"].items():
                if version == "v16":
                    pairs = [
                        (data, candidate["families"][family][pose])
                        for family, data in retained["families"].items()
                    ]
                else:
                    pairs = [(retained, candidate["poses"][pose])]
                for values, rows in pairs:
                    for old, new in fields[version].items():
                        errors.extend(
                            abs(v - row[new]) for v, row in zip(values[old], rows, strict=True)
                        )
        if max(errors) > 1e-12:
            raise ValueError(f"{version} arithmetic differs by {max(errors)} N")
        print(
            f"{version}: {len(errors)} force components checked; max difference {max(errors):.3g} N"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign_root", type=Path)
    parser.add_argument("boat_repo", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = extract(args.campaign_root, args.boat_repo)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as scratch:
        staged = Path(scratch) / "finalists.json"
        staged.write_text(json.dumps(data, sort_keys=True, indent=1, allow_nan=False) + "\n")
        verify_retained_judgments(args.campaign_root, staged)
        staged.replace(args.output)
