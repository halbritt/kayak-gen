"""Rebuild the portable v18 controls from the retained campaign and pre-promotion source."""

import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

BOAT = "57bd4ae22d9a9c7a4b332e9a9193966b9cf1f88c"
FIXTURES = Path(__file__).resolve().parents[2] / "research/rfc0092/fixtures"
SCOPE = "v18 gates 18, historical load and running-pose contract"
STAGE2 = "v18 exact unguided tier01 and full Capytaine, gates 18"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write(folder, name, data):
    contents = (json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()
    (folder / name).write_bytes(contents)
    return {"path": name, "sha256": digest(contents)}


def stop_inputs(campaign, output, origins):
    policy = dict(
        schema_version="1",
        campaign="v18",
        metric="speed_gain",
        unit="kn",
        direction="max",
        resolution=0.0002,
        window=3,
        minimum_stages=4,
        evaluation_budget=1_000_000,
        at_budget="hold_missing",
        chains={},
    )
    for i in range(6):
        name = "arm_strict" if not i else f"arm_strict_r{i}"
        member = {"owner": "final", "copies": []}
        for label, directory in (("original", "node_peecee-wsl"), ("final", "node_runpod-hull-96")):
            progress = campaign / directory / name / "progress.json"
            if not progress.is_file():
                continue
            raw = progress.read_bytes()
            origins[f"{label}/{name}/progress.json"] = digest(raw)
            stages = [
                dict(
                    index=s["stage"],
                    best=s["stage_best_gain_kn"],
                    evaluated=s["evaluated"],
                    feasible=s["feasible"],
                    complete=s["rc"] == 0,
                )
                for s in json.loads(raw)["stages"]
            ]
            packet = {k: policy[k] for k in ("campaign", "metric", "unit", "direction")}
            record = write(output, f"{label}-{name}.json", dict(packet, chain=name, stages=stages))
            member["copies"].append(dict(owner=label, record=record))
        policy["chains"][name] = member
    write(output, "stop.json", policy)
    write(
        output,
        "plateau.json",
        dict(policy, chains={"arm_strict_r3": policy["chains"]["arm_strict_r3"]}),
    )


def stage2_inputs(campaign, checkout, output, origins):
    from kayakgen.model.hull import Hull
    from kayakgen.search.finalist_replay import HISTORICAL_FIXTURE_SHA256, replay_finalists
    from rsi import SeakeepingMetrics, evaluate_gates, load_baseline_reference
    from rsi.evaluator import wave_term_not_full
    from rsi.loop import _metrics_from_dict

    data = replay_finalists(FIXTURES / "finalists.json")["v18"]
    baseline = load_baseline_reference(checkout)
    if baseline.design_hash != data["baseline_hash"]:
        raise ValueError("reference is not the campaign baseline")
    root = campaign / "verify/finalists_v18"
    checked = json.loads((root / "finalist_verification.json").read_bytes())
    origins["verification_summary"] = digest((root / "finalist_verification.json").read_bytes())
    contract = dict(
        schema_version="1",
        campaign="v18",
        conditions=SCOPE,
        baseline=baseline.design_hash,
        stage1_method="v18 paired wave-field, wf60/wf80",
        stage2_method=STAGE2,
        stage1_gates={
            "gain": dict(comparison="lt", limit=-0.05, unit="N"),
            "no_loss": dict(comparison="le", limit=0, unit="N"),
        },
        v18_observations=dict(
            path="../../research/rfc0092/fixtures/finalists.json", sha256=HISTORICAL_FIXTURE_SHA256
        ),
        candidates={},
        stage2_gates={},
    )
    historical_checks = {r["candidate_id"]: r for r in checked["stage2"]["checked"]}
    if set(historical_checks) != set(data["cleared"]):
        raise ValueError("stage-two archive disagrees with force replay")
    for name, row in data["candidates"].items():
        entry = {"design": row["design_hash"]}
        contract["candidates"][name] = entry
        if name not in historical_checks:
            continue
        metrics_dir, sea_dir = (root / part / name for part in ("tier01", "seakeeping"))
        for p in (metrics_dir, sea_dir):
            hull = (p / "candidate.hull.json").read_bytes()
            if Hull.model_validate_json(hull).design_hash() != entry["design"]:
                raise ValueError("wrong finalist hull")
            origins[str((p / "candidate.hull.json").relative_to(root))] = digest(hull)

        def read_record(path):
            raw = path.read_bytes()
            origins[str(path.relative_to(root))] = digest(raw)
            return json.loads(raw)

        metrics = _metrics_from_dict(read_record(metrics_dir / "tier01_metrics.json"))
        sea = read_record(sea_dir / "capytaine_seakeeping.json")
        if (
            metrics.design_hash != entry["design"]
            or wave_term_not_full(metrics)
            or not metrics.valid
            or metrics.rejected_stage
            or metrics.skip_resistance
            or sea["quick"]
            or not sea["rows"]
            or not sea["baja_265"]["rows"]
        ):
            raise ValueError("incomplete unguided/full finalist evidence")
        full = SeakeepingMetrics(valid=True, error=None, elapsed_s=0, **sea)
        gates = evaluate_gates(metrics, baseline, seakeeping=full)
        if not gates.passed or not historical_checks[name]["passed"]:
            raise ValueError("recomputed and archived verification disagree")
        strict = {
            "transition_monotonic",
            "kayakgen_waterline_hollow",
            "entry_hollow_depth_mm",
            "entry_pinch_deg",
            "buttock_0075_peak_deg",
            "forebody_keel_groove_mm",
            "forebody_k_min",
            "forebody_dk_ds_max",
        }
        requirements = {
            k: dict(comparison="gt" if k in strict else "ge", limit=0, unit="native gate margin")
            for k in gates.margins
        }
        if contract["stage2_gates"] and requirements != contract["stage2_gates"]:
            raise ValueError("finalists did not exercise the same stage-two conditions")
        contract["stage2_gates"] = requirements
        packet = dict(
            baseline=baseline.design_hash,
            design=entry["design"],
            conditions=SCOPE,
            method=STAGE2,
            readings={
                k: dict(unit="native gate margin", lower=v, upper=v)
                for k, v in gates.margins.items()
            },
        )
        entry["stage2"] = write(output, f"{name}-exact.json", packet)
    frozen = write(output, "verify.json", contract)
    entrant = data["ledger_ranking"][0]
    write(
        output,
        "r3-frontier.json",
        dict(
            schema_version="kayakgen.finalist-roster/1",
            contract=frozen,
            entrants=[entrant],
            basis="Single-chain replay of arm_strict_r3: best recorded ledger gain.",
        ),
    )


def proposals(campaign, checkout, output, origins):
    import numpy as np
    from pydantic import ValidationError
    from rsi import AdaptationHints, DesignSpace, load_baseline_reference, vector_to_hull
    from rsi.evaluator import check_fast_waterline_hollow
    from rsi.loop import (
        _propose_candidate_vectors,
        _propose_surrogate_lp_vectors,
        _update_pareto_frontier,
    )

    stage = campaign / "node_runpod-hull-96/arm_strict_r5/stage05"
    checkpoint = (stage / "state.json").read_bytes()
    ledger = (stage / "ledger.jsonl").read_bytes()
    origins["r5/stage05/state.json"] = digest(checkpoint)
    origins["r5/stage05/ledger.jsonl"] = digest(ledger)
    state = json.loads(checkpoint)
    rows = [json.loads(line) for line in ledger.splitlines()]
    baseline, space = load_baseline_reference(checkout), DesignSpace.default()
    params_hash = digest(json.dumps(space.to_dict(), sort_keys=True).encode())[:16]
    if (
        state["provenance"]["baseline_design_hash"] != baseline.design_hash
        or params_hash != state["provenance"]["design_space_hash"]
        or max(r["iteration"] for r in rows) != state["completed_iterations"]
    ):
        raise ValueError("checkpoint and proposal inputs differ")
    front = _update_pareto_frontier(rows)
    front = [r["vector"] for r in front if r["design_hash"] != baseline.design_hash]
    rejected = [r for r in rows if r["status"] == "evaluated" and not r["gate_report"]["passed"]]
    near = min(rejected, key=lambda r: r["violation_deficit"])["vector"] if rejected else None
    rng = np.random.default_rng()
    rng.bit_generator.state = state["rng_state"]
    frozen = state["provenance"]["frozen_groups"]
    draws = _propose_candidate_vectors(
        rng,
        state["population"],
        space,
        state["mu"],
        state["sigma"],
        AdaptationHints(**state["adaptation_hints"]),
        front,
        near,
        frozen_groups=frozen,
    )
    lp = _propose_surrogate_lp_vectors(
        space, baseline, rows, front[0] if front else near or state["mu"], frozen_groups=frozen
    )
    # Select a fixed small prefix for the bounded screen. No panel solve is required.
    result = []
    for vector, strategy in (lp + draws)[:8]:
        record = dict(vector=list(vector), strategy=strategy)
        try:
            hull = vector_to_hull(vector, baseline.hull, space, clamp=True)
        except (ValueError, ValidationError) as exc:
            record.update(status="rejected", reason=str(exc))
        else:
            passed, values = check_fast_waterline_hollow(hull)
            record.update(
                design=hull.design_hash(),
                status="passes_waterline_screen" if passed else "rejected",
                screen=values,
                reason=None if passed else "kayakgen_waterline_hollow",
            )
        result.append(record)
    write(
        output,
        "proposal-replay.json",
        dict(
            baseline=baseline.design_hash,
            boat_commit=BOAT,
            completed_iterations=state["completed_iterations"],
            proposed_iteration=state["completed_iterations"] + 1,
            search_backend=state["provenance"]["panel_grid_name"],
            recorded_boat_commit=state["provenance"]["kayak_10_9_sha"],
            ledger_sha256=digest(ledger),
            checkpoint_sha256=digest(checkpoint),
            proposals=result,
        ),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("boat", "campaign", "out"):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    paths = ["rsi", "cad", "data", "hull/kayak-10-9.hull.json", "docs/surface-fairing"]
    with tempfile.TemporaryDirectory() as td:
        checkout = Path(td)
        archive = subprocess.check_output(["git", "-C", args.boat, "archive", BOAT, *paths])
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(checkout, filter="data")
        sys.path.insert(0, td)
        origins = {}
        stage2_inputs(args.campaign, checkout, args.out, origins)
        stop_inputs(args.campaign, args.out, origins)
        proposals(args.campaign, checkout, args.out, origins)
        write(args.out, "source-digests.json", dict(boat_commit=BOAT, sources=origins))


if __name__ == "__main__":
    main()
