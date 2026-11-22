"""RFC 0091 — whole-surface hull fairing and longitudinal waterline hollow diagnostics."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from kayakgen.eval.closed_volume import (
    diagnose_closed_volume_body,
    generated_hull_plus_deck_body,
)
from kayakgen.eval.form_metrics import FormMetrics, evaluate_form_metrics
from kayakgen.eval.hydrostatics import evaluate as evaluate_hydrostatics
from kayakgen.model import Hull, SurfaceFairingSpec
from kayakgen.model.surface_fairing import cosine_station_grid, fit_half_surface
from kayakgen.search.active.runner import run_search
from kayakgen.search.active.spec import (
    ObjectiveSpec,
    SearchAlgorithmSpec,
    SearchBudget,
    SearchConstraint,
    SearchSpec,
    UniformVariable,
)
from kayakgen.search.objectives import OBJECTIVE_METADATA
from kayakgen.search.sweep import EvaluatorOptions, SweepSpec, run_sweep
from kayakgen.services.build_export import write_build_export

FIXTURE = Path(__file__).parent / "fixtures" / "hulls" / "needle18-v2.json"
STATIONS = (-0.75, -0.45, -0.2, 0.0, 0.35, 0.7)


def _knuckled_forebody_hull(surface_fairing: dict[str, object] | None = None) -> Hull:
    """Hull whose ramped bilge_round_m creates a longitudinal waterline knuckle at ~0.87 m aft of bow."""
    payload = {
        "schema_version": "1",
        "name": "Surface fairing study",
        "length_m": 5.47,
        "beam_oa_m": 0.498,
        "beam_wl_m": 0.498,
        "draft_m": 0.103,
        "deck_height_m": 0.19,
        "Cp": 0.58,
        "Cm": 2.0 / 3.0,
        "deck_flatness": 8.0,
        "center_box_ratio": 0.0,
        "bow_rake": 1.0,
        "stern_rake": 1.0,
        "LCB_frac": 0.5,
        "rocker_bow_m": 0.0,
        "rocker_stern_m": 0.0,
        "geometry_kind": "distribution_v2",
        "distribution_v2": {
            "schema_version": "1",
            "waterline_half_breadth": {
                "kind": "polynomial",
                "coefficients": [0.249, 0.04482, -0.21912, -0.0394416, -0.02988, -0.0053784],
            },
            "draft_profile": {"kind": "polynomial", "coefficients": [0.103, 0.0, -0.04532]},
            "section_area_curve": {"kind": "polynomial", "coefficients": [0.0]},
            "deck_freeboard": {
                "kind": "key_points",
                "knots": [[-1.0, 0.234], [-0.45, 0.226], [0.08, 0.152], [0.55, 0.132], [1.0, 0.115]],
            },
            "rocker": {"kind": "polynomial", "coefficients": [0.0, 0.0, 0.008, -0.004]},
            "cross_section_family": "round",
            "bow_flare_deg": 8.0,
            "section_side_exponent": {
                "kind": "ramp",
                "forward": 2.0,
                "aft": 1.2,
                "forward_xi": -0.459,
                "aft_xi": 0.429,
            },
            "topsides": {
                "sheer_beam_ratio": 1.0,
                "sheer_height_frac": 0.78,
                "sheer_plan": {
                    "max_half_breadth_m": 0.285,
                    "max_position_xi": 0.396,
                    "forward_exponent": 1.49,
                    "aft_exponent": 1.99,
                },
                "deck_crown_exponent": {"kind": "ramp", "forward": 2.7, "aft": 9.7, "forward_xi": -0.35, "aft_xi": 0.2},
                "shoulder_round_m": 0.068,
                "bilge_round_m": {"kind": "ramp", "forward": 0.07, "aft": 0.0, "forward_xi": -0.38, "aft_xi": 0.05},
            },
        },
    }
    if surface_fairing is not None:
        payload["distribution_v2"]["surface_fairing"] = surface_fairing
    return Hull.model_validate(payload)


def test_unset_surface_fairing_is_omitted_and_invalid_configs_refused() -> None:
    raw_text = FIXTURE.read_text()
    base = Hull.model_validate_json(raw_text)
    assert "surface_fairing" not in base.model_dump()["distribution_v2"]
    assert base.record_hash() == Hull.model_validate_json(raw_text).record_hash()
    assert base.design_hash() == Hull.model_validate_json(raw_text).design_hash()

    faired = _knuckled_forebody_hull(surface_fairing={})
    assert faired.design_hash() != _knuckled_forebody_hull().design_hash()
    assert isinstance(faired.distribution_v2.surface_fairing, SurfaceFairingSpec)

    with pytest.raises(ValidationError, match="target_beam_m requires beam_control_draft_m"):
        _knuckled_forebody_hull(surface_fairing={"beam_control_draft_m": None, "target_beam_m": 0.50})
    with pytest.raises(ValidationError, match="end_preserve_m \\+ end_blend_m"):
        _knuckled_forebody_hull(surface_fairing={"end_preserve_m": 1.5, "end_blend_m": 1.5})
    with pytest.raises(ValueError, match="at least 2"):
        cosine_station_grid(5.0, 1)
    with pytest.raises(ValueError, match="shape"):
        fit_half_surface(np.linspace(-1.0, 1.0, 8), np.zeros((7, 8, 2)))


def test_whole_surface_fairing_removes_forward_waterline_knuckle_and_locks_class_beam() -> None:
    unfaired = _knuckled_forebody_hull()
    auto_faired = _knuckled_forebody_hull(surface_fairing={})
    pinned = _knuckled_forebody_hull(surface_fairing={"target_beam_m": 0.500456})

    fm_raw = evaluate_form_metrics(unfaired)
    fm_auto = evaluate_form_metrics(auto_faired)
    fm_pin = evaluate_form_metrics(pinned)

    assert (fm_raw.waterline_hollow_max_deg or 0.0) > 0.20
    assert -2.10 < (fm_raw.waterline_hollow_x_m or 0.0) < -1.65
    assert (fm_auto.waterline_hollow_max_deg or 0.0) < 0.02
    assert (fm_pin.waterline_hollow_max_deg or 0.0) < 0.02
    assert fm_auto.class_waterline_beam_m == pytest.approx(fm_raw.class_waterline_beam_m, abs=2e-4)
    assert fm_pin.class_waterline_beam_m == pytest.approx(0.500456, abs=2e-4)

    geom = pinned.to_geometry()
    xs_full, half_full, sy, sz, kz = geom.faired_hull_seam_net()
    _, half_coarse, _, _, _ = geom.faired_hull_seam_net(n_stations=221, n_half_girth=65)
    np.testing.assert_allclose(half_coarse, half_full[::2, ::2], atol=1e-12)
    np.testing.assert_allclose(half_full[:, -1, 0], sy, atol=1e-12)
    np.testing.assert_allclose(half_full[:, -1, 1], sz, atol=1e-12)
    np.testing.assert_allclose(half_full[:, 0, 1], kz, atol=1e-12)


def test_surface_fairing_preserves_ring_closed_volume_hydro_and_build_export(tmp_path: Path) -> None:
    for topsides_on in (True, False):
        hull = _knuckled_forebody_hull(surface_fairing={"target_beam_m": 0.500456} if topsides_on else {})
        if not topsides_on:
            d = hull.model_dump()
            d["distribution_v2"].pop("topsides", None)
            hull = Hull.model_validate(d)
        geom = hull.to_geometry()
        for xi in STATIONS:
            x = xi * hull.length_m / 2.0
            hr, dr = geom.section(x, "hull"), geom.section(x, "deck")
            np.testing.assert_allclose(hr[:, 0], -hr[::-1, 0], atol=1e-12)
            np.testing.assert_allclose(dr[:, 0], -dr[::-1, 0], atol=1e-12)
            np.testing.assert_allclose(hr[-1], dr[-1], atol=1e-12)
            assert abs(hr[-1, 1]) < 1e-12
            lo, up = geom.half_section_outline(x)
            np.testing.assert_allclose(lo[-1], up[0], atol=1e-12)
        body = generated_hull_plus_deck_body(hull, stations=31, section_points=12)
        assert diagnose_closed_volume_body(body).readiness.level == "closed_volume"
        assert evaluate_hydrostatics(hull).notes == []

    manifest_path = write_build_export(
        _knuckled_forebody_hull(surface_fairing={"target_beam_m": 0.500456}), tmp_path / "export"
    )
    assert (tmp_path / "export" / "offsets.csv").is_file()
    assert len(json.loads(manifest_path.read_text())["artifacts"]) == 7


def test_waterline_hollow_backward_compat_sweep_and_search(tmp_path: Path) -> None:
    hull = _knuckled_forebody_hull(surface_fairing={})
    dumped = evaluate_form_metrics(hull).model_dump()
    legacy = {k: v for k, v in dumped.items() if not k.startswith("waterline_hollow")}
    restored = FormMetrics.model_validate(legacy)
    assert restored.waterline_hollow_max_deg is None
    assert OBJECTIVE_METADATA["form.waterline_hollow_max_deg"].role == "explicit_exploratory"

    sweep = SweepSpec(
        name="wl-hollow-sweep",
        base_hull=json.loads(hull.model_dump_json()),
        variables={"length_m": {"kind": "values", "values": [hull.length_m]}},
        evaluators={"hydrostatics": True, "form_metrics": True},
    )
    cand = run_sweep(sweep, tmp_path / "sweep").candidates[0]
    assert cand.summary["form.waterline_hollow_max_deg"] == pytest.approx(dumped["waterline_hollow_max_deg"])

    search_spec = SearchSpec(
        name="wl-hollow-search",
        base_hull=json.loads(hull.model_dump_json()),
        search_space={"distribution_v2.surface_fairing.end_blend_m": UniformVariable(min=0.25, max=0.40)},
        algorithm=SearchAlgorithmSpec(population_size=4, generations=1, seed=7),
        objectives=[
            ObjectiveSpec(metric="form.catch_zone_max_upper_beam_m", direction="min"),
            ObjectiveSpec(metric="form.waterline_hollow_max_deg", direction="min"),
        ],
        evaluators=EvaluatorOptions(hydrostatics=True, form_metrics=True),
        constraints=[SearchConstraint(metric="form.waterline_hollow_max_deg", max=0.05)],
        budget=SearchBudget(max_evaluations=4),
        objectives_explicit_exploratory=True,
    )
    sp = tmp_path / "search_spec.json"
    sp.write_text(search_spec.model_dump_json())
    run_search(sp, tmp_path / "search")
    out = json.loads((tmp_path / "search" / "run.json").read_text())
    assert any(c["status"] == "complete" and c["summary"]["form.waterline_hollow_max_deg"] <= 0.05 for c in out["candidates"])
