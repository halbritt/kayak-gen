import csv
import hashlib
import json
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from pathlib import Path

import numpy as np
import pytest
from stl import mesh

from kayakgen.model.hull import Hull
from kayakgen.services import female_tool as tooling
from kayakgen.services.female_tool_sections import arc, plane_edges

EXAMPLES = Path(__file__).resolve().parents[1] / "docs/examples"
PROFILE = EXAMPLES / "female-tool/split.json"


def _profile(root, **changes):
    p = json.loads(PROFILE.read_bytes())
    p.update(changes)
    path = root / "profile.json"
    path.write_text(json.dumps(p))
    return path


@pytest.fixture(scope="module")
def assembled(tmp_path_factory):
    root = tmp_path_factory.mktemp("female-tool")
    out = root / "tool"
    return out, tooling.build_female_tool(Hull(), PROFILE, out)


def test_compensated_split_registration_and_design_identity(assembled):
    out, m = assembled
    assert m["status"] == "go" and m["inspection_status"] == "passed"
    assert m["brief_sha256"] == json.loads(PROFILE.read_bytes())["brief_sha256"]
    assert m["physical_trial"] == "pending"
    assert m["profile_sha256"] == hashlib.sha256(PROFILE.read_bytes()).hexdigest()
    assert m["hull_design_hash"] == Hull().design_hash()
    assert {p["side"] for p in m["parts"]} == {"hull", "deck", "bow_end", "stern_end"}
    assert len(m["parts"]) == 6
    with ZipFile(out / "assembly.3mf") as package:
        model = ET.fromstring(package.read("3D/3dmodel.model"))
    assert model.attrib["unit"] == "millimeter"
    assert [o.attrib["name"] for o in model.findall(".//{*}object")] == [
        p["file"] for p in m["parts"]
    ]
    assert all(p["signed_volume_m3"] > 0 and p["triangles"] >= 12 for p in m["parts"])
    assert len(m["longitudinal_joins"]) == 2
    assert all(join["axial_gap_m"] == 0 for join in m["longitudinal_joins"])
    assert all(
        check["max_flange_separation_m"] < 2e-5 and check["max_solid_overlap_m"] < 2e-5
        for check in m["assembly_checks"]
    )
    halves = [p for p in m["parts"] if p["side"] in {"hull", "deck"}]
    assert all(
        p["section_planes"] > 30 and p["max_midplane_outline_error_m"] < 0.018 for p in halves
    )
    assert set(m["files"]) == {p.name for p in out.iterdir()} - {"manifest.json"}
    assert any(path.suffix == ".svg" for path in out.iterdir())
    assert all(
        hashlib.sha256((out / name).read_bytes()).hexdigest() == sha
        for name, sha in m["files"].items()
    )
    with (out / "sections.csv").open() as f:
        mid = [r for r in csv.DictReader(f) if abs(float(r["x_m"])) < 1e-10 and r["side"] == "hull"]
    maxima = {
        c: max(float(r["y_m"]) for r in mid if r["curve"] == c)
        for c in ("design", "cavity", "tool")
    }
    assert maxima["design"] == pytest.approx(Hull().beam_oa_m / 2)
    assert maxima["cavity"] == pytest.approx(maxima["design"] * 1.002)
    assert maxima["tool"] == pytest.approx(maxima["cavity"] + 0.042)
    assembly = json.loads((out / "assembly.json").read_text())
    assert assembly["registration"]["height_m"] == 0.003
    trim = json.loads((out / "trim.json").read_text())
    assert {v["feature"] for v in trim["deck_postcure_marks"]} == {
        "cockpit_outer_rim",
        "cockpit_opening_trim",
    }
    for feature in trim["deck_postcure_marks"]:
        assert np.allclose(np.array(feature["finished_xyz_m"]) * 1.002, feature["tool_xyz_m"])


def test_same_exterior_is_captive_in_single_vertical_tool(tmp_path, assembled):
    out = tmp_path / "refused"
    with pytest.raises(ValueError, match="withdrawal undercut"):
        tooling.build_female_tool(
            Hull(),
            _profile(tmp_path, layout="exterior_single", pull_directions=["positive_z"]),
            out,
        )
    assert not out.exists() and assembled[1]["inspection_status"] == "passed"


def test_refused_output_and_bad_envelope(tmp_path, assembled):
    with pytest.raises(ValueError, match="already exists"):
        tooling.build_female_tool(Hull(), PROFILE, assembled[0])
    p = _profile(tmp_path, shop_envelope_m=[2.7, 0.56, 0.45])
    with pytest.raises(ValueError, match="exceeds the shop envelope"):
        tooling.build_female_tool(Hull(), p, tmp_path / "rejected")
    assert not (tmp_path / "rejected").exists()


def test_interstation_inspection_catches_reversed_geometry_and_overlap(assembled):
    out, m = assembled

    def sidefile(side):
        return next(out / p["file"] for p in m["parts"] if p["side"] == side)

    lower = mesh.Mesh.from_file(str(sidefile("hull"))).vectors.astype(float)
    upper = mesh.Mesh.from_file(str(sidefile("deck"))).vectors.astype(float)
    xs = np.unique(lower[:, :, 0])
    x = (xs[-2] + xs[-1]) / 2
    le, ue = plane_edges(lower, x), plane_edges(upper, x)
    seam = min(le[:, :, 0].max(), ue[:, :, 0].max()) - 0.042
    p = tooling.FemaleToolProfile.model_validate_json(PROFILE.read_bytes())
    good = tooling._check_mating([(x, le)], [(x, ue)], [seam], p)
    assert good["max_solid_overlap_m"] < 2e-5
    with pytest.raises(ValueError, match="overlap"):
        tooling._check_mating([(x, le)], [(x, ue - [0, 0.01])], [seam], p)
    # Compare the actual serialized cut to a prescribed, oppositely compensated station.
    g = Hull().to_geometry()
    raw = tooling.starboard_curves(g, 0, "hull_deck_split")["hull"]
    reversed_cavity = tooling.keyed_flange(tooling.mirrored(raw) / 1.002, 1.0, p)
    with pytest.raises(ValueError, match="differs from compensated exterior"):
        tooling._independent_edges(
            lower, 0, reversed_cavity, float(lower[:, :, 2].min()), p.inspection_tolerance_m
        )


def test_permitted_draw_relief_and_controls():
    quarter = np.array([[0.0, -0.1], [0.2, 0.0], [0.19999, 0.01], [0.21, 0.02]])
    with pytest.raises(ValueError, match="undercut"):
        arc(quarter, 1.002, 1.0e-6)
    relieved = arc(quarter, 1.002, 2e-5)
    assert np.all(np.diff(relieved[:, 0]) >= 0)
    assert np.max(abs(relieved[len(relieved) // 2 :, 0] - 1.002 * quarter[:, 0])) <= 2e-5


def test_lower_vertical_tool_and_distribution_fixture(tmp_path):
    spec = json.loads((EXAMPLES / "search_distribution_v2_section_family.json").read_text())
    b = Hull.model_validate(spec["base_hull"])
    p = _profile(
        tmp_path,
        layout="lower_single",
        surface="lower_hull",
        pull_directions=["positive_z"],
        cockpit=None,
        cockpit_rim_allowance_m=0,
        segment_ends_fraction=[1],
        intervals_per_segment=4,
        shop_envelope_m=[6, 0.85, 0.45],
    )
    result = tooling.build_female_tool(b, p, tmp_path / "tool")
    assert result["hull_design_hash"] == b.design_hash()
    assert [part["side"] for part in result["parts"]] == ["hull"]
    assert result["assembly_checks"] == []
    longer = b.model_copy(update={"length_m": b.length_m + 0.1})
    changed = tooling.build_female_tool(longer, p, tmp_path / "longer")
    assert changed["profile_sha256"] == result["profile_sha256"]
    assert changed["hull_design_hash"] != result["hull_design_hash"]
    assert changed["files"]["hull-001.stl"] != result["files"]["hull-001.stl"]
    assert changed["parts"][0]["extents_m"][0] == pytest.approx((b.length_m + 0.1) * 1.002)


def test_rebuild_verifies_bytes_and_inventory(tmp_path):
    spec = json.loads((EXAMPLES / "search_distribution_v2_section_family.json").read_text())
    hull = Hull.model_validate(spec["base_hull"])
    profile = _profile(
        tmp_path,
        layout="lower_single",
        surface="lower_hull",
        pull_directions=["positive_z"],
        cockpit=None,
        segment_ends_fraction=[1],
        intervals_per_segment=4,
        shop_envelope_m=[6, 0.85, 0.45],
    )
    out = tmp_path / "tool"
    first = tooling.build_female_tool(hull, profile, out)
    assert tooling.verify_female_tool(hull, profile, out) == first
    f = out / "trim.json"
    f.write_bytes(b"stale")
    with pytest.raises(ValueError, match="member differs: trim.json"):
        tooling.verify_female_tool(hull, profile, out)
    f.unlink()
    with pytest.raises(ValueError, match="membership"):
        tooling.verify_female_tool(hull, profile, out)
