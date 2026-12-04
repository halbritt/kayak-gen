"""Stage the preserved v18 hull against a separately declared construction load."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil

from kayakgen.search.class_brief import ClassBrief, compile_class_brief
from kayakgen.services.hull_release import stage_hull_release, verify_hull_release


def write(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def ref(path):
    with path.open("rb") as source:
        return {
            "path": str(path.resolve()),
            "sha256": hashlib.file_digest(source, "sha256").hexdigest(),
        }


def run(hulls, out):
    docs = Path(__file__).resolve().parents[2]
    example = docs / "examples/hull-release"
    inputs = out / "inputs"
    inputs.mkdir(parents=True)
    load = {
        "name": "v18 Tier 0 compact 225 lb bookkeeping",
        "hull_mass_kg": 13.6,
        "paddler_mass_kg": 225 * 0.45359237 - 13.6,
        "cargo_mass_kg": 0.0,
        "kg_above_keel_m": 0.25,
        "seawater_density_kg_m3": 1025,
    }
    winner = hulls / "iter036_cand018.hull.json"
    baseline = hulls / "baseline.hull.json"
    source = json.loads(winner.read_bytes())
    brief = json.loads((example / "verification/brief.json").read_bytes())
    brief.update(
        name="Kayak 10.9 historical finalist construction control",
        revision="tier0-bookkeeping-1",
        load_case=load,
        requirements=[
            {
                "id": "beam",
                "kind": "report_only",
                "metric": "form.max_overall_beam_m",
                "requested_behavior": "Record the generated native hull beam for this digital construction control.",
            }
        ],
    )
    brief["search"].update(name="historical control with no search executed", base_hull=source)
    brief["search"]["search_space"]["beam_oa_m"].update(
        min=source["beam_oa_m"] - 0.001, max=source["beam_oa_m"] + 0.001
    )
    write(inputs / "brief.json", brief)
    brief_hash = compile_class_brief(ClassBrief.model_validate(brief)).brief_sha256
    for role, relative in (
        ("tool", "female-tool/split.json"),
        ("laminate", "laminate/split-shell.json"),
    ):
        path = docs / "examples" / relative
        profile = json.loads(path.read_bytes())
        profile.update(brief_revision=brief["revision"], brief_sha256=brief_hash)
        if role == "laminate":
            profile["operating_load_case"] = load
            for key in ("materials", "shop"):
                name = profile[key]["file"]
                shutil.copyfile(path.parent / name, inputs / name)
        write(inputs / f"{role}.json", profile)
    spec = json.loads((example / "release.json").read_bytes())
    contract = docs / "examples/campaign-finalists/verify.json"
    spec.update(
        edition="v18-generated-construction-control",
        construction_brief=ref(inputs / "brief.json"),
        design=ref(winner),
        baseline=ref(baseline),
        license=ref(docs.parent / "LICENSE"),
        tooling=ref(inputs / "tool.json"),
        laminate=ref(inputs / "laminate.json"),
        verification={
            "root": str(docs),
            "entrant": "iter036_cand018",
            "contract": {**ref(contract), "path": contract.relative_to(docs).as_posix()},
        },
    )
    write(inputs / "spec.json", spec)
    stage = out / "staged"
    try:
        result = stage_hull_release(inputs / "spec.json", stage)
    except ValueError as exc:
        if (stage / "current.json").exists():
            raise AssertionError("Invalid fresh stage published")
        attempts = list((stage / "failures").iterdir())
        if len(attempts) != 1:
            raise
        folder = attempts[0]
        outcome = {"stage": "held", "reason": str(exc)}
    else:
        verified = verify_hull_release(Path(result["archive"]))
        folder = Path(result["archive"]).parent
        outcome = {
            "stage": "verified",
            "revision": verified["revision"],
            "archive_sha256": result["archive_sha256"],
            "holds": verified["claims"]["outstanding"],
        }
    comparison = json.loads((folder / "comparison.json").read_bytes())
    scope = json.loads((folder / "class-and-load.json").read_bytes())
    if scope["qualification"] != "historical_v18" or scope["historical_comparison_total_lb"] != 225:
        raise ValueError("Control did not establish the expected historical-only finalist gate")
    record = {
        **outcome,
        "entrant": scope["entrant"],
        "design_file_sha256": spec["design"]["sha256"],
        "finalist_contract_sha256": spec["verification"]["contract"]["sha256"],
        "tool_profile_sha256": spec["tooling"]["sha256"],
        "laminate_profile_sha256": spec["laminate"]["sha256"],
        "complete_revision_selected": (stage / "current.json").is_file(),
        "baseline_file_sha256": spec["baseline"]["sha256"],
        "qualified_conditions": scope["conditions"],
        "historical_qualification": scope["qualification"],
        "historical_tier0": scope["historical_tier0"],
        "declared_construction_brief_sha256": brief_hash,
        "historical_total_lb": scope["historical_comparison_total_lb"],
        "historical_finalists": comparison["eligible"],
        "load_basis": scope["load_basis"],
        "geometry_basis": scope["geometry_basis"],
        "sculpted_stems_included": False,
        "transfer_to_new_load": "requires fresh qualification",
    }
    write(out / "v18-control.json", record)
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "hulls",
        type=Path,
        help="Directory containing the original archived finalist and baseline hull files",
    )
    parser.add_argument("out", type=Path, help="New directory for the computed control")
    args = parser.parse_args()
    run(args.hulls, args.out)
