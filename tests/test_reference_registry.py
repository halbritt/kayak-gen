"""Reference custody, declared transforms and numerical replay of a null pair."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from kayakgen.eval.reference_registry import compare_references, inspect_reference
from kayakgen.model.hull import Hull

EXAMPLE = Path(__file__).resolve().parents[1] / "docs/examples/reference-registry"
BASE = "synthetic-sections"
TWIN = "scaled-twin"


@pytest.fixture
def registry(tmp_path):
    root = tmp_path / "reference"
    shutil.copytree(EXAMPLE, root)
    return root / "registry.json"


def edit(path, reference_id, mutate):
    record = json.loads(path.read_text())
    entry = next(entry for entry in record["references"] if entry["reference_id"] == reference_id)
    mutate(entry)
    path.write_text(json.dumps(record))


def seal(path, data):
    path.write_bytes(data)
    return {"path": path.name, "sha256": hashlib.sha256(data).hexdigest()}


def pin(path):
    return inspect_reference(path, BASE, use="compare")["binding_sha256"]


def compare(path, baseline, pose="fixed"):
    return compare_references(
        path, BASE, TWIN, expected_baseline_binding=baseline, expected_pose=pose
    )


def test_scaled_reversed_translated_stations_replay_exactly(registry):
    result = compare(registry, pin(registry))
    baseline, twin = result["baseline"], result["candidate"]
    assert baseline["source_sha256"] != twin["source_sha256"]
    assert baseline["transformed_sha256"] == twin["transformed_sha256"]
    assert baseline["binding_sha256"] != twin["binding_sha256"]
    assert [
        (d["station_m"], d["baseline"], d["candidate"], d["delta"]) for d in result["deltas"]
    ] == [
        (-1, 0.625, 0.625, 0),
        (0.25, 0.3125, 0.3125, 0),
    ]
    assert baseline["calibrated_prediction"] is False


def test_source_bytes_and_interpretation_are_both_bound(registry):
    baseline = pin(registry)
    path = registry.parent / "sections.json"
    altered = path.read_bytes() + b"\n"
    path.write_bytes(altered)
    with pytest.raises(ValueError, match="digest mismatch"):
        compare(registry, baseline)
    edit(registry, BASE, lambda e: e.update(source=seal(path, altered)))
    with pytest.raises(ValueError, match="baseline binding differs"):
        compare(registry, baseline)
    renewed = pin(registry)
    edit(registry, BASE, lambda e: e["conditions"].update(trim_deg=0.125))
    with pytest.raises(ValueError, match="baseline binding differs"):
        compare(registry, renewed)


@pytest.mark.parametrize(
    ("mutation", "reason"),
    [
        (lambda e: e.pop("frame"), "declared frame"),
        (lambda e: e["frame"].update(datum="bow tip"), "station datum"),
        (lambda e: e["frame"].update(origin_m=[0, 0, 0]), "unmatched reference station"),
        (lambda e: e["frame"].update(axes=["x", "x", "z"]), "three distinct canonical axes"),
        (lambda e: e["conditions"].update(load={}), "explicitly declare the carried masses"),
        (lambda e: e["conditions"]["load"].update(hull_mass_kg=16), "incompatible reference load"),
        (lambda e: e["conditions"].update(trim_deg=0.25), "incompatible reference load"),
    ],
)
def test_reject_incompatible_or_missing_measurements(registry, mutation, reason):
    baseline = pin(registry)
    edit(registry, TWIN, mutation)
    with pytest.raises(ValueError, match=reason):
        compare(registry, baseline)


def test_unknown_provenance_is_descriptive_only(registry):
    edit(
        registry,
        BASE,
        lambda e: e.update(origin=None, rights=None, limitations=["Unknown mesh origin."]),
    )
    report = inspect_reference(registry, BASE)
    assert report["limitations"] == ["Unknown mesh origin."]
    assert "reference origin is unknown" in report["comparison_holds"]
    assert "source rights are unknown" in report["redistribution_holds"]
    assert "readings" not in report
    for use in ("compare", "redistribute"):
        with pytest.raises(ValueError, match="origin is unknown"):
            inspect_reference(registry, BASE, use=use)


def test_comparison_and_redistribution_have_independent_permissions(registry):
    edit(registry, TWIN, lambda e: e["rights"].update(redistribution_authorized=False))
    assert compare(registry, pin(registry))["candidate"]["redistribution_holds"]
    with pytest.raises(ValueError, match="redistribution is forbidden"):
        inspect_reference(registry, TWIN, use="redistribute")
    edit(registry, BASE, lambda e: e.update(comparison_permitted=False))
    assert inspect_reference(registry, BASE, use="redistribute")["rights"]["attribution_required"]
    with pytest.raises(ValueError, match="comparative use is undeclared or forbidden"):
        inspect_reference(registry, BASE, use="compare")


def test_running_readings_use_source_precision_and_same_operating_conditions(registry):
    for key, trim, sinkage, value in [
        (BASE, -0.1, 0.004, 2.0123451),
        (TWIN, 0.2, -0.001, 2.0123449),
    ]:
        source = seal(
            registry.parent / (key + ".json"),
            json.dumps({"readings": [{"metric": "drag", "unit": "N", "value": value}]}).encode(),
        )

        def set_running(entry):
            entry.update(format="scalar_readings", source=source)
            entry["frame"].update(unit="m", scale=1, axes=["x", "y", "z"], origin_m=[0, 0, 0])
            entry["conditions"].update(
                pose="running",
                speed_knots=5.5,
                sinkage_m=sinkage,
                trim_deg=trim,
                method="solved_v1",
            )

        edit(registry, key, set_running)
    baseline = pin(registry)
    result = compare(registry, baseline, "running")
    row = result["deltas"][0]
    assert round(row["baseline"], 4) == round(row["candidate"], 4)
    assert row["delta"] == 2.0123449 - 2.0123451 < 0
    assert result["candidate"]["conditions"]["trim_deg"] == 0.2
    with pytest.raises(ValueError, match="requested measurement frame"):
        compare(registry, baseline, "fixed")
    edit(registry, TWIN, lambda e: e["conditions"].update(method="different_solver"))
    with pytest.raises(ValueError, match="incompatible reference load"):
        compare(registry, baseline, "running")
    edit(registry, TWIN, lambda e: e["frame"].update(scale=2))
    with pytest.raises(ValueError, match="scalar readings require the same frame"):
        compare(registry, baseline, "running")


def test_optional_native_hull_identity(registry):
    hull = Hull(beam_oa_m=0.75)
    source = seal(registry.parent / "hull.json", hull.model_dump_json().encode())
    edit(registry, BASE, lambda e: e.update(hull=source))
    observed = inspect_reference(registry, BASE, use="compare")
    assert observed["hull_design_hash"] == hull.design_hash()
    assert observed["hull_sha256"] == source["sha256"]
    (registry.parent / "hull.json").write_text("{}")
    with pytest.raises(ValueError, match="digest mismatch: hull.json"):
        inspect_reference(registry, BASE)


def test_opaque_description_never_supplies_numerical_comparison(registry):
    edit(registry, BASE, lambda e: e.update(format="opaque"))
    assert inspect_reference(registry, BASE)["source_sha256"]
    with pytest.raises(ValueError, match="no supported numerical replay"):
        inspect_reference(registry, BASE, use="compare")
