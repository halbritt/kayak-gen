"""RFC 0089 stage 9 — bilge fairing across the waterline join and rocker keel."""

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
from kayakgen.eval.form_metrics import evaluate_form_metrics
from kayakgen.eval.hydrostatics import evaluate as evaluate_hydrostatics
from kayakgen.model.hull import Hull
from kayakgen.search.active.runner import run_search
from kayakgen.search.active.spec import (
    ObjectiveSpec,
    SearchAlgorithmSpec,
    SearchBudget,
    SearchSpec,
    UniformVariable,
)
from kayakgen.search.sweep import EvaluatorOptions

FIXTURE = Path(__file__).parent / "fixtures" / "hulls" / "needle18-v2.json"
STATIONS = (-0.75, -0.45, -0.2, 0.0, 0.35, 0.7)


def _chined_forward_hull(bilge_round_m: object = None) -> Hull:
    payload = Hull.model_validate_json(FIXTURE.read_text()).model_dump()
    v2 = payload["distribution_v2"]
    v2["rocker"] = {"schema_version": "1", "kind": "polynomial", "coefficients": [0.0, 0.0, 0.012]}
    v2["section_side_exponent"] = {
        "schema_version": "1",
        "kind": "ramp",
        "forward": 2.0,
        "aft": 1.0,
        "forward_xi": -0.28,
        "aft_xi": 0.15,
    }
    topsides: dict[str, object] = {
        "sheer_beam_ratio": 0.85,
        "sheer_height_frac": 0.75,
        "deck_crown_exponent": 3.5,
        "shoulder_round_m": 0.05,
    }
    if bilge_round_m is not None:
        topsides["bilge_round_m"] = bilge_round_m
    v2["topsides"] = topsides
    return Hull.model_validate(payload)


def _section_curv_profile(lo: np.ndarray, up: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    comb = np.vstack((lo, up[1:]))
    s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(comb, axis=0), axis=1))]
    su = np.linspace(0.0, float(s[-1]), 64)
    yu, zu = np.interp(su, s, comb[:, 0]), np.interp(su, s, comb[:, 1])
    sm = np.r_[-su[:0:-1], su]
    ym, zm = np.r_[-yu[:0:-1], yu], np.r_[zu[:0:-1], zu]
    dy, dz = np.gradient(ym, sm), np.gradient(zm, sm)
    ddy, ddz = np.gradient(dy, sm), np.gradient(dz, sm)
    kap = (dy * ddz - dz * ddy) / np.maximum((dy * dy + dz * dz) ** 1.5, 1e-12)
    return su, kap[len(su) - 1 :]


def test_unset_bilge_round_is_not_serialized_and_bad_values_are_refused() -> None:
    base = Hull.model_validate_json(FIXTURE.read_text())
    plain = _chined_forward_hull()
    assert "bilge_round_m" not in plain.model_dump()["distribution_v2"]["topsides"]
    assert base.hash() == Hull.model_validate_json(FIXTURE.read_text()).hash()
    faired = _chined_forward_hull(bilge_round_m=0.075)
    assert faired.model_dump()["distribution_v2"]["topsides"]["bilge_round_m"] == 0.075
    for bad in (0.0, -0.02, 0.5, float("nan"), float("inf")):
        with pytest.raises(ValidationError):
            _chined_forward_hull(bilge_round_m=bad)


def test_bilge_round_fairs_the_submerged_bilge_cliff_and_keel_dip() -> None:
    unfaired = _chined_forward_hull()
    faired = _chined_forward_hull(bilge_round_m=0.08)
    x = -0.35 * unfaired.length_m
    lo_0, up_0 = unfaired.to_geometry().half_section_outline(x)
    lo_1, up_1 = faired.to_geometry().half_section_outline(x)

    assert float(lo_0[0, 1] - lo_0[:, 1].min()) > 2e-4
    assert float(lo_1[0, 1] - lo_1[:, 1].min()) <= 1e-9

    s0, k0 = _section_curv_profile(lo_0, up_0)
    s1, k1 = _section_curv_profile(lo_1, up_1)
    dk0_cm = float(np.abs(np.gradient(k0[:36], s0[:36])).max() * 0.01)
    dk1_cm = float(np.abs(np.gradient(k1[:36], s1[:36])).max() * 0.01)
    assert dk0_cm > 4.0
    assert dk1_cm < 0.30 * dk0_cm
    assert float(k1[:36].max()) < 0.78 * float(k0[:36].max())

    fm0, fm1 = evaluate_form_metrics(unfaired), evaluate_form_metrics(faired)
    assert abs(fm1.catch_zone_max_upper_beam_m - fm0.catch_zone_max_upper_beam_m) < 0.003
    assert (fm1.upper_hollow_max_deg or 0.0) < 0.5


def test_bilge_round_keeps_ring_contract_closed_body_and_hydrostatics() -> None:
    plain_geom = _chined_forward_hull().to_geometry()
    hull = _chined_forward_hull(bilge_round_m=0.075)
    geom = hull.to_geometry()

    for xi in STATIONS:
        x = xi * hull.length_m / 2.0
        h_ring = geom.section(x, "hull")
        d_ring = geom.section(x, "deck")
        ref_h = plain_geom.section(x, "hull")
        ref_d = plain_geom.section(x, "deck")
        assert h_ring.shape == ref_h.shape
        assert d_ring.shape == ref_d.shape
        np.testing.assert_allclose(h_ring[:, 0], -h_ring[::-1, 0], atol=1e-12)
        np.testing.assert_allclose(d_ring[:, 0], -d_ring[::-1, 0], atol=1e-12)
        assert abs(h_ring[h_ring.shape[0] // 2, 0]) < 1e-12
        assert abs(d_ring[d_ring.shape[0] // 2, 0]) < 1e-12
        np.testing.assert_allclose(h_ring[0], d_ring[0], atol=1e-12)
        np.testing.assert_allclose(h_ring[-1], d_ring[-1], atol=1e-12)
        assert abs(h_ring[-1, 1]) < 1e-12
        lower, upper = geom.half_section_outline(x)
        np.testing.assert_allclose(lower[-1], upper[0], atol=1e-12)
        np.testing.assert_allclose(lower[-1], h_ring[-1], atol=1e-12)
        for pt in h_ring[h_ring.shape[0] // 2 :]:
            assert np.linalg.norm(lower - pt, axis=1).min() < 2e-3
        for pt in d_ring[d_ring.shape[0] // 2 :]:
            assert np.linalg.norm(upper - pt, axis=1).min() < 2e-3

    body = generated_hull_plus_deck_body(hull, stations=31, section_points=12)
    readiness = diagnose_closed_volume_body(body).readiness
    assert readiness.level == "closed_volume", readiness
    hydro = evaluate_hydrostatics(hull)
    assert hydro.notes == []
    wp = geom.waterplane(11)
    kl = geom.keel_line(11)
    assert wp[5, 1] == pytest.approx(geom.section(0.0, "hull")[-1, 0], abs=1e-9)
    assert kl[5, 1] == pytest.approx(geom.section(0.0, "hull")[geom.num_points - 1, 1], abs=1e-9)


def test_bilge_round_preserves_unrounded_sheer_corner_and_supports_active_search(
    tmp_path: Path,
) -> None:
    payload = json.loads(FIXTURE.read_text())
    payload["distribution_v2"]["topsides"] = {
        "sheer_beam_ratio": 1.05,
        "sheer_height_frac": 0.65,
        "bilge_round_m": 0.06,
    }
    cornered = Hull.model_validate(payload)
    geom = cornered.to_geometry()
    sheer = geom.sheer_line(11)
    assert geom.sheer_z_at(0.0) == pytest.approx(sheer[5, 2], abs=1e-9)
    assert evaluate_form_metrics(cornered).upper_knuckle_max_deg > 25.0

    key = "distribution_v2.topsides.bilge_round_m"
    spec = SearchSpec(
        name="bilge-round-search",
        base_hull=payload,
        search_space={key: UniformVariable(min=0.04, max=0.10)},
        algorithm=SearchAlgorithmSpec(population_size=3, generations=1, seed=7),
        objectives=[
            ObjectiveSpec(metric="form.catch_zone_max_upper_beam_m", direction="min"),
            ObjectiveSpec(metric="form.waterline_knuckle_max_deg", direction="min"),
        ],
        evaluators=EvaluatorOptions(hydrostatics=True, form_metrics=True),
        budget=SearchBudget(max_evaluations=3),
        objectives_explicit_exploratory=True,
    )
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(spec.model_dump_json())
    run_search(spec_path, tmp_path / "run")
    run_payload = json.loads((tmp_path / "run" / "run.json").read_text())
    complete = [c for c in run_payload["candidates"] if c["status"] == "complete"]
    assert len(complete) == 3
    assert len({c["parameters"][key] for c in complete}) > 1


def test_bilge_round_pins_keel_rocker_and_accepts_longitudinal_ramp() -> None:
    unfaired = _chined_forward_hull()
    scalar_faired = _chined_forward_hull(bilge_round_m=0.075)
    ramped = _chined_forward_hull(
        bilge_round_m={
            "schema_version": "1",
            "kind": "ramp",
            "forward": 0.075,
            "aft": 0.0,
            "forward_xi": -0.35,
            "aft_xi": 0.10,
        }
    )
    g0 = unfaired.to_geometry()
    gs = scalar_faired.to_geometry()
    gr = ramped.to_geometry()

    np.testing.assert_allclose(gs.keel_line(41)[:, 1], g0.keel_line(41)[:, 1], atol=1e-12)
    np.testing.assert_allclose(gr.keel_line(41)[:, 1], g0.keel_line(41)[:, 1], atol=1e-12)
    for frac in (-0.45, -0.35, 0.0, 0.35, 0.45):
        x = frac * unfaired.length_m
        assert gs.half_section_outline(x)[0][0, 1] == pytest.approx(
            g0.half_section_outline(x)[0][0, 1], abs=1e-12
        )

    x_aft = 0.35 * unfaired.length_m
    lo0, up0 = g0.half_section_outline(x_aft)
    lor, upr = gr.half_section_outline(x_aft)
    np.testing.assert_allclose(lor, lo0, atol=1e-12)
    np.testing.assert_allclose(upr, up0, atol=1e-12)
    for bad_ramp in (
        {"schema_version": "1", "kind": "ramp", "forward": 0.0, "aft": 0.0},
        {"schema_version": "1", "kind": "ramp", "forward": -0.02, "aft": 0.05},
    ):
        with pytest.raises(ValidationError):
            _chined_forward_hull(bilge_round_m=bad_ramp)
