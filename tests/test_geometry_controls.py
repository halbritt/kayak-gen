import shutil
from pathlib import Path

import pytest

from kayakgen.search.geometry_controls import replay_geometry_controls


EXTRACT = (
    Path(__file__).resolve().parents[1] / "docs/research/rfc0092/geometry-controls/extract.json"
)


def test_pre_v6_fixed_catch_widening_and_exact_speed_null():
    catch = replay_geometry_controls(EXTRACT)["catch"]
    null = catch["results"]["baseline"]
    assert null["fixed_frame_passes"]
    assert all(v == 0 for v in null["speed_delta_kn_by_watt"].values())
    assert all(s["fixed_delta_mm"] == s["own_pose_delta_mm"] == 0 for s in null["stations"])
    c046 = catch["results"]["iter046_cand006"]
    assert c046["original_gate_passed"] and not c046["fixed_frame_passes"]
    at_metre = next(s for s in c046["stations"] if s["offset_forward_m"] == 1)
    assert at_metre["own_pose_delta_mm"] == pytest.approx(31.27910203508337)
    assert at_metre["fixed_delta_mm"] == pytest.approx(35.67227659641257)
    assert at_metre["margin_mm"] == pytest.approx(-33.67227659641257)
    assert c046["speed_delta_kn_by_watt"]["120"] == 6.188062126623496 - 6.170673653021132


def test_v6_friction_and_wave_are_separate_model_readings():
    control = replay_geometry_controls(EXTRACT)["friction"]
    assert control["candidate"] == "iter129_cand005"
    assert control["load_lb"] == 225 and control["speed_kn"] == 5.5
    assert control["deltas"]["rf_one_coeff_N"] == pytest.approx(0.075, abs=0.0005)
    assert control["deltas"]["rf_by_position_N"] == pytest.approx(0.107, abs=0.0005)
    assert control["deltas"]["rw_N"] == pytest.approx(-0.224, abs=0.0005)
    assert control["deltas"]["first_025m_charge_N"] == pytest.approx(0.07595773421219415)
    assert control["local_friction_plus_wave_delta_N"] == pytest.approx(-0.117, abs=0.0005)
    assert control["friction_saving_credit_N"] == 0


def test_sparse_hollow_pass_dense_violation_and_filled_control():
    control = replay_geometry_controls(EXTRACT)["hollow"]
    base, winner, filled = [control["results"][k] for k in ["baseline", "winner", "Wfill100"]]
    assert base["sampled_passes"] and base["dense_sample_passes"]
    assert winner["sampled_passes"] and not winner["dense_sample_passes"]
    assert winner["ledger_margin_mm"] == winner["sampled_margin_mm"]
    assert winner["dense_sample_margin_mm"] == pytest.approx(-0.3626210988773448)
    assert winner["height_mm"] == pytest.approx(56)
    assert winner["aft_m"] == pytest.approx(0.361)
    assert filled["dense_sample_passes"]
    assert control["filling_reduced_peak_mm"] == pytest.approx(1.0204396459226673)
    assert control["filled_minus_winner_michell_5p5_N"] == pytest.approx(-0.0026642003360111)


def test_changed_extract_and_twin_are_refused(tmp_path):
    path = tmp_path / EXTRACT.name
    shutil.copyfile(EXTRACT, path)
    path.with_name("Wfill100.npz").write_bytes(b"other mesh")
    with pytest.raises(ValueError, match="filled-twin mesh digest mismatch"):
        replay_geometry_controls(path)
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="extract digest mismatch"):
        replay_geometry_controls(path)
