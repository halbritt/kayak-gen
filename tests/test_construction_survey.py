import json
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from kayakgen.cli.main import app
from kayakgen.model.hull import Hull
from kayakgen.services.construction_survey import (
    ConstructionProfile,
    construction_survey,
    panel_estimate,
)

PROFILE = Path(__file__).resolve().parents[1] / "docs/examples/construction/lower-shell.json"


def test_panel_and_additional_plies():
    profile = ConstructionProfile.model_validate_json(PROFILE.read_bytes())
    stack = profile.segments[0].schedule
    panel = panel_estimate(2, stack, profile.materials)
    np.testing.assert_allclose(panel["installed_ply_mass_kg"], [1.16, 1.24])
    np.testing.assert_allclose(panel["nominal_stack_thickness_mm"], [0.48, 0.52])
    doubled = panel_estimate(2, stack * 2, profile.materials)
    np.testing.assert_allclose(doubled["installed_ply_mass_kg"], [2.32, 2.48])


def test_geometry_drives_join_sections_area_and_mass():
    profile = ConstructionProfile.model_validate_json(PROFILE.read_bytes())
    hull = Hull(stern_rake=0, bow_rake=0)
    report = construction_survey(hull, profile)
    first, second = report["segments"]
    assert first["cavity_sections"][-1] == second["cavity_sections"][0]
    assert not first["undercut_stations_x_m"]
    np.testing.assert_allclose(
        first["cavity_sections"][0]["yz_m"],
        hull.to_geometry().section_for_closed_body(-hull.length_m / 2, "hull"),
    )
    wider = construction_survey(hull.model_copy(update={"beam_oa_m": 0.8}), profile)
    assert wider["hull_design_hash"] != report["hull_design_hash"]
    assert wider["segments"][0]["shop_envelope_exceeded_axes"] == ["y"]
    assert wider["installed_ply_mass_kg"][0] > report["installed_ply_mass_kg"][0]


def test_unknown_resin_and_thickness_preserve_unknowns():
    data = json.loads(PROFILE.read_bytes())
    material = data["materials"]["demonstration-ply"]
    material.update(mass_basis="dry", cured_thickness_mm=None)
    report = construction_survey(Hull(), ConstructionProfile.model_validate(data))
    assert report["installed_ply_mass_kg"] is None
    assert report["segments"][1]["missing_cured_mass"] == ["demonstration-ply"]
    assert report["segments"][0]["nominal_stack_thickness_mm"] is None


def test_cli_round_trip_and_incomplete_shell(tmp_path):
    hull = tmp_path / "hull.json"
    runner = CliRunner()
    runner.invoke(app, ["init", str(hull)], catch_exceptions=False)
    result = runner.invoke(
        app, ["construction-survey", str(hull), str(PROFILE)], catch_exceptions=False
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["installed_ply_mass_kg"][0] > 0
    data = json.loads(PROFILE.read_bytes())
    data["segments"][-1]["end_fraction"] = 0.8
    with pytest.raises(ValueError, match="terminate at the stern"):
        ConstructionProfile.model_validate(data)


def test_inspect_serialized_cavities_and_hold_prior_bundle(tmp_path):
    from kayakgen.services.cavity_segments import write_cavity_segments

    profile = ConstructionProfile.model_validate_json(PROFILE.read_bytes())
    survey = construction_survey(Hull(), profile)
    bundle = tmp_path / "tool"
    manifest = write_cavity_segments(survey, bundle)
    left, right = manifest["parts"]
    assert left["x_limits_m"][1] == right["x_limits_m"][0]
    assert left["signed_volume_m3"] > 0 and right["triangles"] > 0
    assert right["max_section_vertex_error_m"] < profile.inspection_tolerance_m
    assert (bundle / left["file"]).is_file()
    with pytest.raises(ValueError, match="already exists"):
        write_cavity_segments(survey, bundle)
    narrow = profile.model_copy(update={"shop_envelope_m": (3, 0.5, 0.4)})
    with pytest.raises(ValueError, match="envelope"):
        write_cavity_segments(construction_survey(Hull(), narrow), tmp_path / "rejected")
    assert not (tmp_path / "rejected").exists()


def test_readback_rejects_wrong_section_and_backing_outside_shop(tmp_path):
    from kayakgen.services.cavity_segments import _inspect, write_cavity_segments

    profile = ConstructionProfile.model_validate_json(PROFILE.read_bytes())
    hull = Hull()
    survey = construction_survey(hull, profile)
    bundle = tmp_path / "tool"
    manifest = write_cavity_segments(survey, bundle)
    section = survey["segments"][0]
    section["cavity_sections"][1]["yz_m"][10][1] += 0.02
    with pytest.raises(ValueError, match="section coordinates"):
        _inspect(bundle / manifest["parts"][0]["file"], section, profile.shop_envelope_m, 1e-6)
    shallow = profile.model_copy(
        update={"shop_envelope_m": (3, 1, 0.13), "inspection_tolerance_m": 0.02}
    )
    with pytest.raises(ValueError, match="shop envelope"):
        write_cavity_segments(construction_survey(hull, shallow), tmp_path / "shallow")
    assert not (tmp_path / "shallow").exists()


def test_serialized_cavity_rejects_disconnected_inclusion(tmp_path):
    from stl import Mode, mesh

    from kayakgen.services.cavity_segments import _inspect, write_cavity_segments

    profile = ConstructionProfile.model_validate_json(PROFILE.read_bytes())
    survey = construction_survey(Hull(), profile)
    bundle = tmp_path / "tool"
    manifest = write_cavity_segments(survey, bundle)
    path = bundle / manifest["parts"][0]["file"]
    data = mesh.Mesh.from_file(str(path)).data
    tetra = mesh.Mesh(np.zeros(4, dtype=mesh.Mesh.dtype))
    points = np.array(
        [[-0.375, 0, -0.06], [-0.1875, 0.015, -0.06], [-0.1875, -0.015, -0.06], [-0.1875, 0, -0.03]]
    )
    tetra.vectors[:] = points[[[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]]]
    mesh.Mesh(np.concatenate((data, tetra.data))).save(str(path), mode=Mode.BINARY)
    with pytest.raises(ValueError, match="disconnected"):
        _inspect(
            path, survey["segments"][0], profile.shop_envelope_m, profile.inspection_tolerance_m
        )
