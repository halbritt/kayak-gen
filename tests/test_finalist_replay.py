import json
from pathlib import Path

import pytest

from kayakgen.search.finalist_replay import compare_fresh_pair, replay_finalists, wave_interval


FIXTURES = Path(__file__).resolve().parents[1] / "docs/research/rfc0092/fixtures"
DATA = FIXTURES / "finalists.json"
V16 = "r0_s5_iter007_cand015"
V18 = "iter036_cand018"


@pytest.fixture(scope="module")
def report():
    return replay_finalists(DATA)


def test_v16_reverses_apparent_gain_and_matches_filled_twin(report):
    old = report["v16"]
    winner = old["candidates"][V16]
    assert old["rankings"]["historical"].index(V16) == 1
    assert winner["historical"]["clears_bar"] and not winner["debit_only"]["clears_bar"]
    obs = winner["families"]["unseen_4grid"]["level"][1]
    assert obs["speed_kn"] == 5.5
    assert obs["wave_N"] == pytest.approx(0.11727572878969472, abs=1e-13)
    assert obs["historical_net_N"] == pytest.approx(-0.05521852550261197, abs=1e-13)
    assert obs["debit_only_net_N"] == obs["wave_N"]
    assert obs["sample_sd_N"] == pytest.approx(0.026193075813813353, abs=1e-13)
    twin = next(
        r
        for r in old["filled_twin"]["comparisons"]
        if r["candidate"] == "Wfill100" and r["reference"] == "winner" and r["speed_kn"] == 5.5
    )
    assert twin["historical_net_N"] == pytest.approx(9.816738566426064e-05, abs=1e-13)
    assert sum(twin["friction_components_N"].values()) == pytest.approx(twin["friction_change_N"])


def test_v18_rank_and_tolerance_disclosures(report):
    current = report["v18"]
    favorite = current["ledger_ranking"][0]
    assert favorite == "iter003_cand018"
    assert current["cleared"] == [V18, "iter021_cand010", "iter032_cand014"]
    assert current["ranking"][3] == favorite
    assert current["candidates"][favorite]["worst_gain_N"] == pytest.approx(
        -0.048462785903045286, abs=1e-13
    )
    winner = current["candidates"][V18]
    assert winner["worst_gain_N"] == pytest.approx(-0.05364356454011975, abs=1e-13)
    assert winner["poses"]["level"][1]["net_N"] > 0
    assert winner["poses"]["running"][1]["credited_friction_N"] == 0
    timing = current["level_diagnostic"]
    assert timing["without_level_ranking"] == current["ranking"]
    assert timing["level_solves"] == 14
    assert timing["recorded_level_solver_seconds"] == pytest.approx(9.62)
    metrics = current["hydrostatics"]["metrics"]
    for key, expected, tolerance in [
        ("GM_cm", -0.000855059890082, 0.01),
        ("GZ20_mm", -0.000041709191322, 0.001),
    ]:
        assert metrics[key]["signed_margin"] == pytest.approx(expected, abs=1e-13)
        assert metrics[key]["tolerance"] == tolerance
        assert metrics[key]["historical_tolerance_met"] and not metrics[key]["strict_floor_met"]
        assert metrics[key]["measurement_uncertainty"] is None


def test_wave_interval_sign_spread_and_grid():
    primary = dict(wide_box_N=1, close_box_N=2, wave_cut_N=3, pressure_N=-10)
    secondary = dict(wide_box_N=2, close_box_N=3, wave_cut_N=4, pressure_N=-20)
    interval = wave_interval(primary, secondary, 0.25)
    assert interval["wave_N"] == 2
    assert interval["net_N"] == 2.25
    assert interval["error_N"] == pytest.approx(2**0.5)
    assert interval["upper_N"] == pytest.approx(2.25 + 2**0.5)


def test_source_mutation_rejected(tmp_path):
    changed = tmp_path / DATA.name
    changed.write_bytes(DATA.read_bytes().replace(b"0.05", b"0.07", 1))
    with pytest.raises(ValueError, match="fixture digest"):
        replay_finalists(changed)


def test_fresh_pair_checks_inputs_and_recomputes_backend_difference(tmp_path):
    fresh = FIXTURES / "fresh_pair.json"
    comparison = compare_fresh_pair(DATA, fresh)
    assert comparison["candidate"] == V18
    assert comparison["fresh"]["upper_N"] < -0.05
    assert comparison["fresh"]["upper_N"] == pytest.approx(-0.053676184884763396, abs=1e-13)
    assert comparison["max_abs_force_difference_N"] == pytest.approx(
        0.0001302315612350391, abs=1e-13
    )
    assert comparison["upper_difference_N"] == pytest.approx(
        comparison["fresh"]["upper_N"] - comparison["archived"]["upper_N"]
    )
    edited = json.loads(fresh.read_bytes())
    edited["rows"][V18]["trim_rad"] += 0.001
    other_pose = tmp_path / "other_pose.json"
    other_pose.write_text(json.dumps(edited))
    with pytest.raises(ValueError, match="running pose"):
        compare_fresh_pair(DATA, other_pose)
