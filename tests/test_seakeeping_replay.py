from pathlib import Path

import pytest

from kayakgen.search.seakeeping_replay import replay_seakeeping


PACKET = Path(__file__).resolve().parents[1] / "docs/research/rfc0092/seakeeping/controls.json"


def test_irregular_frequency_near_twins_recover_and_unaffected_control_keeps_verdict():
    report = replay_seakeeping(PACKET)
    controls = report["controls"]
    pairs = controls["near_twins_and_reference"]
    for candidate, before, after in [
        ("iter075_cand007", 44.17, 15.69),
        ("iter075_cand008", 22.24, 15.65),
    ]:
        pair = pairs[candidate]
        assert not pair["raw"]["bow_dip_and_seat_limits_met"]
        assert pair["repaired"]["bow_dip_and_seat_limits_met"]
        assert pair["raw"]["bay_head_5_7kn"]["bow_dips_per_min"]["value"] == before
        assert pair["repaired"]["bay_head_5_7kn"]["bow_dips_per_min"]["value"] == after
        assert (
            pair["raw"]["bay_head_5_7kn"]["bow_dips_per_min"]["limit"]
            == pair["repaired"]["bay_head_5_7kn"]["bow_dips_per_min"]["limit"]
        )
        assert pair["repaired"]["rows_compared"] == 16
        assert [point["period_s"] for point in pair["repaired"]["irregular_points_repaired"]] == [
            1.2,
            1.05,
        ]
    positive = pairs["iter063_cand002"]
    assert positive["values_unchanged"]
    assert (
        positive["raw"]["bow_dip_and_seat_limits_met"]
        and positive["repaired"]["bow_dip_and_seat_limits_met"]
    )
    assert positive["repaired"]["irregular_points_repaired"] == []
    probe = controls["frequency_probe"]
    assert probe["default_lid"]["negative_heave_added_mass"]
    assert probe["default_lid"]["heave_excitation_over_larger_neighbor"] > 12
    assert not probe["fine_lid"]["exceeds_four_times_neighbors"]
    assert not probe["fine_lid"]["negative_heave_added_mass"]


def test_legacy_counterexample_does_not_close_repaired_method_hold():
    report = replay_seakeeping(PACKET)
    records = report["controls"]["legacy"]
    lower, old_held, new_held = (records[k] for k in ("v4_lowered", "v4_held", "v5_held"))
    assert lower["failed_conditions"] == 8
    assert lower["bow_dip_conditions"][0]["margin_per_min"] == -0.0621
    assert old_held["design_hash"] == new_held["design_hash"] != lower["design_hash"]
    assert old_held["failed_conditions"] == new_held["failed_conditions"] == 0
    assert report["overall_status"] == "held"
    assert "confirmed bow-dip violation" in report["holds"][0]


def test_extract_tampering_fails_before_replay(tmp_path):
    altered = tmp_path / "controls.json"
    altered.write_bytes(PACKET.read_bytes().replace(b"44.17", b"14.17"))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        replay_seakeeping(altered)


def test_lowering_only_the_crossing_height_fails_the_authorized_floor():
    report = replay_seakeeping(PACKET)
    probe = report["controls"]["synthetic_above_water"]
    low, high = probe["synthetic_rate_rounding_interval_per_min"]
    assert probe["original_freeboard_m"] - probe["synthetic_freeboard_m"] == pytest.approx(0.030)
    assert probe["original_rate_per_min"] < probe["authorized_limit_per_min"] == 18.91
    assert low == pytest.approx(21.15376237)
    assert high == pytest.approx(21.17142441)
    assert low > probe["authorized_limit_per_min"]
    assert probe["exceeds_limit_throughout_rounding_interval"]
    assert report["overall_status"] == "held"
