"""Time the RFC 0092 public CLI exercises on a local CPU. Run from the source checkout."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time


def write(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def main(destination):
    destination.mkdir(parents=True, exist_ok=False)
    examples = Path("docs/examples").resolve()
    timings = {}

    def run(name, *args):
        path = destination / f"{name}.json"
        start = time.perf_counter()
        with path.open("wb") as stream:
            subprocess.run(
                [sys.executable, "-m", "kayakgen.cli.main", "presearch", *map(str, args)],
                stdout=stream,
                check=True,
            )
        timings[name] = time.perf_counter() - start
        return json.loads(path.read_bytes())

    brief = examples / "class_brief.json"
    qual = examples / "method-qualification"
    compilation = run("brief", "brief", brief)
    specification = destination / "spec.json"
    write(specification, compilation["search_spec"])
    rehearsal = run(
        "rehearsal",
        "rehearse",
        specification,
        examples / "campaign-rehearsal/local-cpu.json",
        destination / "run",
    )
    if rehearsal["status"] != "go":
        raise ValueError(f"rehearsal held: {rehearsal['holds']}")
    proposal = json.loads((examples / "campaign-pricing/proposal.json").read_bytes())
    # The synthetic cost and opportunity assumptions stay fixed across repeats. Select
    # the measured execution for this fixture only after its status and scope are known.
    for pin in ("profile_sha256", "workload_sha256"):
        proposal[pin] = rehearsal[pin]
    shutil.copy(examples / "campaign-pricing/paired-speeds.json", destination)
    write(destination / "proposal.json", proposal)
    price = run(
        "price",
        "price",
        brief,
        qual / "registry.json",
        qual / "packet.json",
        destination / "proposal.json",
        "--rehearsal",
        destination / "rehearsal.json",
    )
    restored = run(
        "restore", "restore", destination / "run/chain-0/pull", destination / "recovered"
    )
    native_input = {k: restored[k] for k in ("snapshot_sha256", "run_id", "spec_sha256")}
    native_input["pull_dir"] = "run/chain-0/pull"
    native_policy = {
        "schema_version": "1",
        "campaign": "touring example",
        "metric": "wetted_surface_m2",
        "unit": "m^2",
        "direction": "min",
        "resolution": 0.001,
        "window": 1,
        "minimum_stages": 2,
        "at_budget": "hold_missing",
        "evaluation_budget": compilation["search_spec"]["budget"]["max_evaluations"],
        "chains": {
            "chain-0": {"owner": "local", "copies": [{"owner": "local", "record": native_input}]}
        },
    }
    write(destination / "stop-policy.json", native_policy)
    native_stop = run("native-stop", "stop", destination / "stop-policy.json")
    records = examples / "campaign-finalists"
    stop = run("roster", "stop", records / "stop.json")
    plateau = run("plateau", "stop", records / "plateau.json")
    first = run("stage-one", "verify-finalists", records / "verify.json", "--stage", "1")
    both = run("both-stages", "verify-finalists", records / "verify.json", "--stage", "2")
    eligible = both["eligible"]
    # The historical candidates are independent of the four touring evaluations.
    marginal_rate = proposal["hourly_price"]
    report = {
        "cli_elapsed_seconds": timings,
        "touring": {
            "workload_sha256": rehearsal["workload_sha256"],
            "search_spec_sha256": rehearsal["search_spec_sha256"],
            "host_rehearsal_seconds": rehearsal["elapsed_seconds"],
            "feasible": rehearsal["feasible_hulls"],
            "completed": rehearsal["completed_hulls"],
            "hulls_per_hour": rehearsal["completed_hulls_per_hour"],
            "budget_stop": native_stop["decision"],
            "admission": price["decision"],
            "scope": price["scope"],
            "estimated_cost": price["cost"]["estimated_total_cost"],
            "eligible_trades": [row["label"] for row in price["opportunities"] if row["eligible"]],
            "time_to_admission_s": sum(timings[k] for k in ("brief", "rehearsal", "price")),
            "restored_snapshot_sha256": restored["snapshot_sha256"],
        },
        "v18": {
            "single_chain_plateau_control": plateau["decision"],
            "roster_decision": stop["decision"],
            "evaluations": stop["evaluated"],
            "verification_contract_sha256": both["contract_sha256"],
            "eligible_stage_one": first["eligible"],
            "eligible_complete": eligible,
            "time_to_finalist_verdict_s": timings["both-stages"],
            "seconds_per_eligible_finalist_replay": timings["both-stages"] / len(eligible)
            if eligible
            else None,
            "currency": proposal["currency"],
            "assumed_local_incremental_hourly_price": marginal_rate,
            "incremental_replay_cost_per_eligible_finalist": marginal_rate
            * timings["both-stages"]
            / 3600
            / len(eligible)
            if eligible and marginal_rate is not None
            else None,
        },
    }
    write(destination / "measurements.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory", type=Path)
    main(parser.parse_args().new_directory.resolve())
