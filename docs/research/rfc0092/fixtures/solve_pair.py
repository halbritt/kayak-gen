"""Fresh v18 running-pose solves at 5.5 kn. Run with the pinned boat checkout's Python."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("boat_repo", type=Path)
    parser.add_argument("campaign_root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    repo = args.boat_repo.resolve()
    sys.path.insert(0, str(repo))
    from rsi import finalists as f
    from rsi.evaluator import LB_TO_KG, RHO_SEAWATER
    import numpy as np

    root = args.campaign_root / "k109_rsi_v18_wave/verify"
    ranking = json.loads((root / "finalists_v18/panel_finalist_ranking.json").read_bytes())
    solver_hash = digest((repo / "rsi/panel_solver.py").read_bytes())
    if solver_hash != ranking["versions"]["panel_solver_sha256"]:
        raise ValueError("archived and local panel-solver sources differ")
    git = ["git", "-C", str(repo)]
    commit = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    source = "a028fa3:hull/kayak-10-9.hull.json"
    baseline = subprocess.check_output([*git, "show", source])
    candidate = "iter036_cand018"
    winner = next(r for r in ranking["finalists"] if r["candidate_id"] == candidate)
    speed = 5.5
    idx = ranking["speeds_kn"].index(speed)
    results = {}
    with tempfile.TemporaryDirectory(dir=args.output.parent) as scratch:
        hull = Path(scratch) / "baseline.hull.json"
        hull.write_bytes(baseline)
        for name, path, poses in [
            ("baseline", hull, ranking["baseline_running_pose"]),
            (candidate, root / f"best/{candidate}.hull.json", winner["running_pose"]),
        ]:
            vertices, faces = f._mesh(str(path))
            volume = ranking["load_lb"] * LB_TO_KG / RHO_SEAWATER
            h0 = float(f.ps.static_pose(vertices, faces, volume, 0.0))
            height = h0 + poses[idx]["sinkage_m"]
            trim = poses[idx]["trim_rad"]
            results[name] = {
                "hull_sha256": digest(path.read_bytes()),
                "static_draft_offset_m": h0,
                "sinkage_m": poses[idx]["sinkage_m"],
                "trim_rad": trim,
                "grids": {},
            }
            for grid in ("wf60", "wf80"):
                case = f.ps.solve_wave_field(
                    f.ps.pose_triangles(vertices, faces, height, trim),
                    [speed * f.ps.KN],
                    f.grid_config(grid),
                    rho=RHO_SEAWATER,
                    backend="numpy",
                    h=height,
                    trim=trim,
                )
                drag = f.ps.wave_drag(case)[0]
                results[name]["grids"][grid] = {k: float(getattr(drag, k)) for k in f.READING_KEYS}
                del case
                print(f"{name} {grid} complete", flush=True)
    output = {
        "boat_commit": commit,
        "solver_sha256": solver_hash,
        "numpy": np.__version__,
        "backend": "numpy",
        "speed_kn": speed,
        "load_lb": ranking["load_lb"],
        "pose": "retained running sinkage/trim; fresh static flotation",
        "rows": results,
    }
    args.output.write_text(json.dumps(output, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
