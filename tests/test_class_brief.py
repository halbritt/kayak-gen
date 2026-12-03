"""RFC 0092 class briefs retain intent and constrain only supported search quantities."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from kayakgen.eval.contract import EvaluationResult
from kayakgen.model.classes import CLASSES
from kayakgen.search.active.spec import SearchSpec
from kayakgen.search.class_brief import ClassBrief, compile_class_brief
from kayakgen.search.sweep import SweepSpec, run_sweep

EXAMPLE = Path(__file__).resolve().parents[1] / "docs" / "examples" / "class_brief.json"


def example():
    return json.loads(EXAMPLE.read_text())


def compile_data(data):
    return compile_class_brief(ClassBrief.model_validate(data))


def test_brief_compiles_reproducibly_with_distinct_requirement_roles():
    result = compile_data(example())
    assert result.holds == []
    spec = result.search_spec
    assert [(r.metric, r.direction) for r in spec.objectives] == [("wetted_surface_m2", "min")]
    assert [(r.metric, r.max, r.reason) for r in spec.constraints] == [
        ("form.max_overall_beam_m", 0.618, "overall-beam")
    ]
    assert spec.evaluators.form_metrics
    assert result.requirement_status["pinch"] == "report_only"
    assert result.requirement_status["seat-height"] == "open_proposal"
    assert result.questions == [
        "seat-height: Which seat datum, operating load and threshold should apply?"
    ]
    assert result.brief_sha256 in spec.name
    assert (
        compile_class_brief(ClassBrief.model_validate_json(result.brief.model_dump_json()))
        == result
    )
    assert SearchSpec.model_validate_json(spec.model_dump_json()) == spec


def test_foot_clearance_needs_a_paddler_envelope_and_honors_supported_frame():
    data = example()
    row = data["requirements"][1]
    row.update(metric="form.foot_clear_width_m", frame="fixed_seat", minimum=0.08, maximum=None)
    report = compile_data(data)
    assert report.search_spec is None
    assert any("paddler envelope" in q for q in report.questions)
    data["operating_conditions"]["paddler_envelope"] = {
        "width_m": 0.1,
        "height_m": 0.11,
        "station_forward_m": 0.4,
        "decision_source": "synthetic exterior box",
    }
    assert any("candidate_lcb_proxy" in reason for reason in compile_data(data).holds)
    row.update(frame="candidate_lcb_proxy", stations_m=[0.4])
    search = compile_data(data).search_spec
    assert search.evaluators.form_metrics_foot_box_height_m == 0.11
    assert search.evaluators.form_metrics_foot_station_forward_m == 0.4
    assert search.constraints[0].min == pytest.approx(0.082)


@pytest.mark.parametrize(
    ("patch", "diagnostic"),
    [
        ({"decision_source": ""}, "String should have at least 1 character"),
        ({"metric": "design_fitness"}, "claim_gated_reserved"),
        ({"metric": "max_gz_m"}, "display_only"),
        ({"metric": "unimplemented"}, "implemented search metric"),
        ({"unit": "mm"}, "registered unit"),
        ({"minimum": 0.619}, "feasible interval"),
        ({"acceptance_margin": None}, "acceptance margin"),
        ({"operating_basis": "power_band"}, "power-to-speed evaluator"),
    ],
)
def test_unsupported_or_unapproved_requirement_cannot_create_search(patch, diagnostic):
    data = example()
    data["requirements"][1].update(patch)
    if patch == {"decision_source": ""}:
        with pytest.raises(ValidationError, match=diagnostic):
            compile_data(data)
    else:
        report = compile_data(data)
        assert report.search_spec is None
        assert any(diagnostic in message for message in report.holds)


def test_untraced_constraints_and_incomplete_load_are_held():
    data = example()
    data["search"]["constraints"] = [{"metric": "wetted_surface_m2", "max": 1.5}]
    del data["load_case"]["paddler_mass_kg"]
    report = compile_data(data)
    assert report.search_spec is None
    assert any("traceable" in message for message in report.holds)
    assert any("paddler and hull masses" in message for message in report.questions)


def test_report_only_diagnostic_does_not_require_a_ruling_or_create_a_limit():
    data = example()
    data["requirements"] = [data["requirements"][0], data["requirements"][2]]
    result = compile_data(data)
    assert result.holds == []
    assert result.search_spec.evaluators.form_metrics
    assert result.search_spec.constraints == []
    assert result.requirement_status["pinch"] == "report_only"


def test_power_band_revision_changes_identity_without_reinterpreting_old_report():
    data = example()
    data["operating_conditions"]["power_band_w"] = [80, 120]
    old = compile_data(data)
    old_bytes = old.model_dump_json()
    data["revision"] = "2"
    data["operating_conditions"]["power_band_w"][1] = 160
    current = compile_data(data)
    assert old.brief_sha256 != current.brief_sha256
    assert old.search_spec.name != current.search_spec.name
    assert old.model_dump_json() == old_bytes
    assert old.brief.operating_conditions.power_band_w == (80, 120)


def test_operating_load_reaches_posed_geometry_evaluation_comparison_and_report(tmp_path):
    data = example()
    data["requirements"] = data["requirements"][:1]
    hull = CLASSES["touring"].default_hull()
    poses = []
    for paddler_mass in (70, 85):
        data["load_case"]["paddler_mass_kg"] = paddler_mass
        report = compile_data(data)
        search = report.search_spec
        assert report.brief.load_case.total_mass_kg == paddler_mass + 18
        # Use the ordinary sweep path on the legacy touring preset, including its
        # real geometry solve and persisted evaluation, for both operating loads.
        sweep = SweepSpec.model_validate(
            {
                "base_hull": hull.model_dump(mode="json"),
                "variables": {"Cp": {"kind": "values", "values": [hull.Cp]}},
                "evaluators": search.evaluators.model_dump(mode="json"),
            }
        )
        out = tmp_path / str(paddler_mass)
        run_sweep(sweep, out)
        saved = EvaluationResult.model_validate_json(
            next((out / "candidates").glob("*.eval.json")).read_text()
        )
        assert (
            saved.context.operating_comparison_inputs()["load"]["paddler_mass_kg"] == paddler_mass
        )
        assert abs(saved.hydrostatics.displaced_mass_kg - (paddler_mass + 18)) <= 1
        poses.append(saved.context.sinkage_m)
    assert poses[1] > poses[0]
