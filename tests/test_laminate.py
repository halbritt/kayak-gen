import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
import pytest

from kayakgen.model.hull import Hull
from kayakgen.services.laminate import (
    _evidence,
    _mass_schedule,
    _process,
    build_laminate,
    panel_account,
)
from kayakgen.services.laminate_geometry import interior, sample_shell
from kayakgen.services.laminate_profile import Catalog, Profile, Shop, ToolCapability

EXAMPLE = Path(__file__).resolve().parents[1] / "docs/examples/laminate"


def _profile():
    return Profile.model_validate_json((EXAMPLE / "split-shell.json").read_bytes())


def _catalog():
    return Catalog.model_validate_json((EXAMPLE / "materials.json").read_bytes())


def _hull():
    return Hull(length_m=5.2, beam_oa_m=0.57, draft_m=0.12)


def _evidence_file(root, name, document):
    data = json.dumps(document).encode()
    (root / name).write_bytes(data)
    return {"file": name, "sha256": hashlib.sha256(data).hexdigest()}


def test_known_area_cured_dry_and_core_mass_installation():
    items = _catalog().materials
    panel = panel_account(2, items["prepreg"], 3, 0.2)
    assert panel["installed_mass_kg"] == pytest.approx([1.8, 1.92])
    assert panel["purchased_area_m2"] == pytest.approx(7.2)
    assert panel["offcut_area_m2"] == pytest.approx(1.2)
    assert panel["stack_mm"] == pytest.approx([0.72, 0.78])
    dry = panel_account(2, items["dry-glass"], 1, 0)
    assert dry["installed_mass_kg"] == pytest.approx([2 * 0.19 * 1.5, 2 * 0.21 * 1.6])
    assert dry["purchased_sheet_mass_kg"] == pytest.approx([0.38, 0.42])
    core = panel_account(2, items["foam"], 1, 0)
    assert core["installed_mass_kg"] == pytest.approx([2 * 0.0029 * 59, 2 * 0.0031 * 61])


def test_overlapping_rectangles_make_one_insert_and_change_inner_room_once():
    profile = _profile()
    catalog = _catalog()
    data = profile.model_dump()
    # This insert spans the whole section at the seat; its union is [.40,.60].
    for row in data["layers"][1:4]:
        row["coverage"] = [{"x": [0.4, 0.55]}, {"x": [0.5, 0.6]}]
    profile = Profile.model_validate(data)
    shell = sample_shell(_hull(), profile)
    rows, parts, thick, removed, holds = _mass_schedule(shell, profile, catalog)
    assert holds == []
    new_sections, new_fits, fit_holds = interior(shell, profile, thick, removed)
    assert fit_holds == []
    data["layers"] = [
        row
        for row in data["layers"]
        if row["id"] not in {"core-insert", "seat-doubler", "insert-bond-film"}
    ]
    plain = Profile.model_validate(data)
    _, old_parts, plain_thick, _, _ = _mass_schedule(shell, plain, catalog)
    old_sections, old_fits, _ = interior(shell, plain, plain_thick, removed)
    mask = (shell.cell_x >= 0.4) & (shell.cell_x <= 0.6)
    zone_area = shell.areas[mask].sum()
    for row in rows[1:4]:
        assert row["single_coverage_area_m2"] == pytest.approx(zone_area)
    added = sum(np.array(row["installed_mass_kg"]) for row in rows[1:4])
    assert np.subtract(parts["installed_mass_kg"], old_parts["installed_mass_kg"]) == pytest.approx(
        added
    )
    seat = [s["station_fraction"] for s in new_sections].index(0.5)
    delta = np.subtract(
        new_sections[seat]["thickness_mm_low_high"], old_sections[seat]["thickness_mm_low_high"]
    )
    assert np.allclose(delta, [2.9 + 0.22 + 2 * 0.05, 3.1 + 0.28 + 2 * 0.06])
    old = {f["name"]: f for f in old_fits}
    new = {f["name"]: f for f in new_fits}
    assert new["seat"]["width_margin_m"] < old["seat"]["width_margin_m"]
    assert new["foot rail"]["width_margin_m"] == pytest.approx(old["foot rail"]["width_margin_m"])


def test_incompatible_cure_and_tool_tolerance_hold_separately():
    profile, catalog = _profile(), _catalog()
    shop = Shop.model_validate_json((EXAMPLE / "shop.json").read_bytes())
    assert _process(profile, catalog, shop, shop.tool) == []
    incompatible = ToolCapability(
        source="Synthetic tool",
        revision="1",
        max_cure_temperature_c=50,
        dimensional_tolerance_mm=0.9,
    )
    assert _process(profile, catalog, shop, incompatible) == [
        "cure exceeds tool temperature rating",
        "tool dimensional capability exceeds required tolerance",
    ]
    assert "tool capability evidence missing" in _process(profile, catalog, shop, None)


def test_missing_material_data_preserve_unknown_and_hold(tmp_path):
    shutil.copytree(EXAMPLE, tmp_path / "input")
    root = tmp_path / "input"
    spec = json.loads((root / "split-shell.json").read_bytes())
    materials = json.loads((root / "materials.json").read_bytes())
    materials["materials"]["dry-glass"]["cured_resin_to_fiber_mass_ratio"] = None
    materials["materials"]["foam"]["thickness_mm"] = None
    spec["materials"] = _evidence_file(root, "materials.json", materials)
    (root / "split-shell.json").write_text(json.dumps(spec))
    result = build_laminate(_hull(), root / "split-shell.json", tmp_path / "bundle")
    assert result["status"] == "hold" and result["installed_mass_kg"] is None
    assert result["load_feedback"]["status"] == "unknown"
    assert any("unresolved installed mass: seat-doubler" in reason for reason in result["holds"])
    assert any("missing cured thickness" in reason for reason in result["holds"])
    assert result["structural"]["status"] == "unknown"


def test_operating_load_and_all_members_follow_selected_hull(tmp_path):
    hull = _hull()
    out = tmp_path / "assembly"
    result = build_laminate(hull, EXAMPLE / "split-shell.json", out)
    assert result["holds"] == [] and result["status"] == "go"
    assert result["physical"]["status"] == "pending"
    assert result["structural"]["status"] == "unknown"
    assert result["hull_design_hash"] == hull.design_hash()
    assert (
        result["profile_sha256"]
        == hashlib.sha256((EXAMPLE / "split-shell.json").read_bytes()).hexdigest()
    )
    for file, digest in result["files"].items():
        assert hashlib.sha256((out / file).read_bytes()).hexdigest() == digest
    load = result["load_feedback"]
    assert load["requires_comparison_reverification"]
    assert load["updated_total_mass_kg"] == pytest.approx(np.mean(result["installed_mass_kg"]) + 78)
    assert load["required_displaced_volume_m3"] == pytest.approx(
        load["updated_total_mass_kg"] / 1000
    )
    assert abs(load["upright_trim_equilibrium"]["displacement_error_kg"]) <= 1
    assert [c["name"] for c in load["updated_load_case"]["components"]].count("hull") == 1
    with pytest.raises(FileExistsError):
        build_laminate(hull, EXAMPLE / "split-shell.json", out)


def test_structural_review_margin_identity_and_authorship(tmp_path):
    profile = _profile()
    allowable = _evidence_file(
        tmp_path,
        "allowable.json",
        {
            "material": "dry-glass",
            "materials_catalog_sha256": profile.materials.sha256,
            "lower_allowable_mpa": 33,
        },
    )
    calc = _evidence_file(
        tmp_path,
        "calculation.json",
        {
            "laminate_design_sha256": "binding",
            "case": "synthetic panel load",
            "part": "seat-doubler",
            "applied_load": "100 N coupon test",
            "supports": "two-edge support",
            "allowables_sha256": allowable["sha256"],
            "demand_mpa": 20,
            "demand_uncertainty_mpa": 2,
        },
    )
    coupon = _evidence_file(
        tmp_path,
        "coupon.json",
        {
            "laminate_design_sha256": "binding",
            "procedure": "synthetic coupon loading",
            "specimen_id": "S1",
            "result": "pass",
            "represented_parts": ["seat-doubler"],
        },
    )
    review = _evidence_file(
        tmp_path,
        "independent.json",
        {
            "laminate_design_sha256": "binding",
            "reviewer": "independent engineer",
            "verdict": "accepted",
            "coupon_sha256": coupon["sha256"],
            "calculation_hashes": [calc["sha256"]],
        },
    )
    defining = {
        "hull_design_hash": "hull",
        "laminate_design_sha256": "binding",
        "author": "analyst",
        "reviewer": "independent engineer",
        "independent_review": review,
        "coupon_joint_or_component": coupon,
        "cases": [
            {
                "name": "synthetic panel load",
                "supports": "two-edge support",
                "applied_load": "100 N coupon test",
                "part": "seat-doubler",
                "material": "dry-glass",
                "demand_mpa": 20,
                "demand_uncertainty_mpa": 2,
                "lower_allowable_mpa": 33,
                "calculation": calc,
                "allowables": allowable,
            }
        ],
    }

    def assess(record):
        spec = Profile.model_validate(
            {
                **profile.model_dump(),
                "structural_claim_required": True,
                "structural_record": _evidence_file(tmp_path, "review.json", record),
            }
        )
        return _evidence(spec, tmp_path, "binding", "hull")

    structural, physical, holds = assess(defining)
    assert structural["cases"][0]["lower_reserve_factor"] == pytest.approx(1.5)
    assert holds == [] and physical["status"] == "pending"
    assert assess({**defining, "reviewer": "analyst"})[2]
    with pytest.raises(ValueError, match="different laminate"):
        assess({**defining, "laminate_design_sha256": "stale"})
    assert assess({**defining, "cases": [{**defining["cases"][0], "demand_mpa": 40}]})[2]


def test_stale_material_source_and_missing_fit_measurement(tmp_path):
    shutil.copytree(EXAMPLE, tmp_path / "input")
    p = tmp_path / "input/split-shell.json"
    (p.parent / "materials.json").write_text("{}")
    with pytest.raises(ValueError, match="digest mismatch"):
        build_laminate(_hull(), p, tmp_path / "output")
    assert not (tmp_path / "output").exists()
    profile = _profile()
    shell = sample_shell(_hull(), profile)
    _, _, thickness, cutout, _ = _mass_schedule(shell, profile, _catalog())
    spec = Profile.model_validate(
        {
            **profile.model_dump(),
            "fits": [
                dict(
                    name="too wide",
                    width_m=1,
                    height_m=0.03,
                    bottom_z_m=-0.04,
                    station_fraction=0.5,
                )
            ],
        }
    )
    _, fits, holds = interior(shell, spec, thickness, cutout)
    assert fits[0]["width_margin_m"] < 0 and holds


def test_archived_plate8_chart_has_no_installed_mass_basis():
    catalog = Catalog.model_validate_json((EXAMPLE / "plate8-materials.json").read_bytes())
    for material in catalog.materials.values():
        row = panel_account(2.0, material, 1, 0.1)
        assert row["installed_mass_kg"] is None
        assert row["stack_mm"] is None
        assert row["purchased_area_m2"] == pytest.approx(2.2)


def test_postcure_opening_changes_installed_mass_and_preserves_preform_consumption():
    profile, catalog = _profile(), _catalog()
    shell = sample_shell(_hull(), profile)
    rows, parts, _, _, _ = _mass_schedule(shell, profile, catalog)
    area = parts["postcure_opening_area_m2"]
    # A curved deck has an opening area at least as large as the XY trim polygon.
    opening = profile.deck_openings[0].polygon()
    projected = (
        abs(
            np.sum(
                opening[:, 0] * np.roll(opening[:, 1], -1)
                - opening[:, 1] * np.roll(opening[:, 0], -1)
            )
        )
        / 2
    )
    assert projected <= area <= projected * 1.2
    count = profile.layers[0].count
    assert rows[0]["postcure_trim_area_m2"] == pytest.approx(area * count)
    assert rows[0]["installed_ply_area_m2"] + area * count == pytest.approx(
        parts["pretrim_area_m2"] * count
    )
    assert rows[0]["purchased_area_m2"] == pytest.approx(parts["pretrim_area_m2"] * count * 1.15)


def test_tool_trim_evidence_controls_post_cure_mass_eligibility(tmp_path):
    hull = _hull()
    profile = _profile()
    polygon = profile.deck_openings[0].polygon()
    xy = np.vstack((polygon, polygon[:1]))
    geometry = hull.to_geometry()
    points = []
    for x, y in xy:
        upper = geometry.section_for_closed_body(x, "deck")
        points.append([x, y, np.interp(y, upper[:, 0], upper[:, 1])])
    trim = {
        "brief_revision": "1",
        "deck_postcure_marks": [{"feature": "cockpit_opening_trim", "finished_xyz_m": points}],
    }
    shop = Shop.model_validate_json((EXAMPLE / "shop.json").read_bytes())
    g = {
        "schema_version": "female-tool/1",
        "brief_sha256": profile.brief_sha256,
        "brief_revision": profile.brief_revision,
        "hull_design_hash": hull.design_hash(),
        "status": "go",
        "process_capability": shop.tool.model_dump(),
        "files": {"trim.json": _evidence_file(tmp_path, "trim.json", trim)["sha256"]},
    }
    tool = tmp_path / "tool.json"
    tool.write_text(json.dumps(g))
    report = build_laminate(
        hull, EXAMPLE / "split-shell.json", tmp_path / "trimmed", tool_manifest=tool
    )
    assert report["status"] == "go"
    assert report["tool_trim_sha256"] == g["files"]["trim.json"]
    assert report["postcure_opening_area_m2"] > 0
    surface = json.loads((tmp_path / "trimmed/inner-sections.json").read_bytes())
    middle = next(row for row in surface["sections"] if row["station_fraction"] == 0.5)
    assert middle["cutout_perimeter_intervals"] and middle["installed_inner_arcs_yz_m"]
    g["brief_sha256"] = "0" * 64
    tool.write_text(json.dumps(g))
    other_brief = build_laminate(
        hull, EXAMPLE / "split-shell.json", tmp_path / "other-brief", tool_manifest=tool
    )
    assert other_brief["holds"] == ["tool brief identity differs from laminate brief"]
    g["brief_sha256"] = profile.brief_sha256
    points[1][1] += 0.015
    g["files"]["trim.json"] = _evidence_file(tmp_path, "trim.json", trim)["sha256"]
    g["process_capability"]["max_cure_temperature_c"] = 50
    tool.write_text(json.dumps(g))
    held = build_laminate(
        hull, EXAMPLE / "split-shell.json", tmp_path / "mismatch", tool_manifest=tool
    )
    assert held["status"] == "hold"
    assert "cure exceeds tool temperature rating" in held["holds"]
    assert "cockpit_opening_trim: laminate opening differs from tool mark" in held["holds"]
