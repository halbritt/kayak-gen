import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from kayakgen.cli.main import app
from kayakgen.search.method_qualification import ClassBrief, QualificationPacket, qualify_methods
from kayakgen.search.paired_cfd_controls import replay_paired_cfd


ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "docs/examples"
INPUTS = EX / "method-qualification"


def inputs():
    return ClassBrief.model_validate_json((EX / "class_brief.json").read_bytes()), json.loads(
        (INPUTS / "packet.json").read_bytes()
    )


def qualify(brief, packet):
    return qualify_methods(
        brief, INPUTS / "registry.json", QualificationPacket.model_validate(packet)
    )


@pytest.mark.parametrize(
    "value,expected",
    [
        (0.618, "unresolved_at_limit"),
        (0.62, "fails"),
        (0.6, "passes"),
        (0.9, "outside_control_range"),
    ],
)
def test_hard_limit_uses_bound_and_controls(value, expected):
    brief, packet = inputs()
    packet["studies"][0]["candidate_value"] = value
    result = qualify(brief, packet)
    assert result["terms"]["overall-beam"]["candidate_decision"] == expected
    assert (result["status"] == "comparative_only") == (expected == "passes")


@pytest.mark.parametrize(
    "defect,reason",
    [
        ("missing", "missing method controls"),
        ("control", "supply one null"),
        ("unit", "differs from the brief"),
        ("binding", "binding or method differs"),
        ("error", "observed error exceeds"),
        ("range", "both sides"),
        ("settings", "two or more settings"),
    ],
)
def test_uncertain_or_unbound_method_holds(defect, reason):
    brief, packet = inputs()
    study = packet["studies"][0]
    if defect == "missing":
        packet["studies"].pop(0)
    if defect == "control":
        study["controls"].pop()
    if defect == "unit":
        study["unit"] = "cm"
    if defect == "binding":
        study["binding_sha256"] = "0" * 64
    if defect == "error":
        study["controls"][0]["observed"]["four_decimals"] += 0.01
    if defect == "range":
        study["controls"][-1].update(
            expected=0.61, observed=dict(four_decimals=0.61, five_decimals=0.61)
        )
    if defect == "settings":
        study["controls"][0]["observed"].pop("four_decimals")
    r = qualify(brief, packet)
    assert r["status"] == "held" and any(reason in h for h in r["holds"])


def test_an_old_packet_cannot_qualify_revised_brief():
    brief, packet = inputs()
    with pytest.raises(ValueError, match="different class brief"):
        qualify(brief.model_copy(update={"revision": "2"}), packet)


def test_cli_qualifies_only_eligible_terms():
    result = CliRunner().invoke(
        app,
        [
            "presearch",
            "qualify",
            str(EX / "class_brief.json"),
            str(INPUTS / "registry.json"),
            str(INPUTS / "packet.json"),
        ],
    )
    assert result.exit_code == 0, result.output
    r = json.loads(result.output)
    assert r["status"] == "comparative_only" and not r["calibrated_physical_prediction"]
    assert r["terms"]["pinch"]["status"] == "report_only"
    assert r["terms"]["seat-height"]["status"] == "open_proposal"


def test_cfd_nulls_and_matched_near_twins():
    r = replay_paired_cfd(ROOT / "docs/research/rfc0092/paired-cfd/extract.json")
    assert (r["flagged_null_windows"], r["window_count"]) == (11, 26)
    valid, jumped = [r["near_twins_5p5kn"][k] for k in ("iter036_cand003", "iter038_cand009")]
    assert not valid["flags"]
    assert jumped["drag_delta_N"] == pytest.approx(-0.585336612333, abs=1e-9)
    assert "pitch drift" in jumped["flags"] and r["discrimination_bound_N"] is None


def test_historical_command_delivers_both_finalists_and_the_qualification_hold():
    result = CliRunner().invoke(
        app, ["presearch", "historical", str(ROOT / "docs/research/rfc0092")]
    )
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert report["finalists"]["v18"]["cleared"][0] == "iter036_cand018"
    assert not report["finalists"]["v16"]["candidates"]["r0_s5_iter007_cand015"]["debit_only"][
        "clears_bar"
    ]
    assert report["seakeeping"]["overall_status"] == "held"
    assert report["paired_cfd"]["permitted_use"] == "report_only"
    assert report["fresh_pair"]["fresh"] != report["fresh_pair"]["archived"]
