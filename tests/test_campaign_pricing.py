"""Constraint pricing and bounded campaign admission, including the retained 10.9 controls."""

import hashlib
import json
from pathlib import Path

import pytest

from kayakgen.search.active.runner import _hull_from_genome, spec_hash
from kayakgen.search.campaign_pricing import _requirement_readings, price_campaign
from kayakgen.search.class_brief import BriefRequirement, ClassBrief, compile_class_brief
from kayakgen.search.method_qualification import QualificationPacket
from kayakgen.services.identity import record_hash


EXAMPLES = Path(__file__).resolve().parents[1] / "docs/examples"
QUAL = EXAMPLES / "method-qualification"


def write(path, payload):
    path.write_text(json.dumps(payload))


class PricingInputs:
    def __init__(self, directory):
        self.path = directory
        self.brief = json.loads((EXAMPLES / "class_brief.json").read_bytes())
        self.packet = json.loads((QUAL / "packet.json").read_bytes())
        self.policy = json.loads((EXAMPLES / "campaign-pricing/proposal.json").read_bytes())
        self.study = json.loads((EXAMPLES / "campaign-pricing/paired-speeds.json").read_bytes())
        self.rehearsal = {
            "schema": "kayakgen.campaign-rehearsal/1",
            "status": "go",
            "profile_sha256": self.policy["profile_sha256"],
            "workload_sha256": self.policy["workload_sha256"],
            "holds": [],
            "profile": {"seeds": [None], "devices": ["cpu"]},
            "runtime": {"source": "pricing test"},
            "chains": [],
            "concurrency": 1,
            "elapsed_seconds": 90,
            "completed_hulls": 3,
            "completed_hulls_per_hour": 120,
        }
        self.bind()

    def bind(self):
        compiled = compile_class_brief(ClassBrief.model_validate(self.brief))
        self.packet["brief_sha256"] = compiled.brief_sha256
        packet_hash = record_hash(
            QualificationPacket.model_validate(self.packet).model_dump(mode="json")
        )
        for record in (self.study, self.policy):
            record.update(brief_sha256=compiled.brief_sha256, qualification_sha256=packet_hash)
        spec = compiled.search_spec
        self.rehearsal["search_spec_sha256"] = spec_hash(spec)
        self.rehearsal["chains"] = [
            dict(
                seed=spec.algorithm.seed,
                executed_package_source_sha256="f" * 64,
                chain_spec_sha256=spec_hash(spec),
                completed_hulls=3,
                failed_hulls=0,
                observed_device="cpu",
            )
        ]
        self.policy["profile_sha256"] = self.rehearsal["profile_sha256"] = record_hash(
            self.rehearsal["profile"]
        )
        self.policy["workload_sha256"] = self.rehearsal["workload_sha256"] = record_hash(
            {
                "spec": spec_hash(spec),
                "profile": self.policy["profile_sha256"],
                "runtime": self.rehearsal["runtime"],
                "worker_sources": ["f" * 64],
            }
        )

    def run(self, measured=True):
        for name, value in [
            ("brief", self.brief),
            ("qualification", self.packet),
            ("paired-speeds", self.study),
            ("rehearsal", self.rehearsal),
        ]:
            write(self.path / f"{name}.json", value)
        evidence = self.path / "paired-speeds.json"
        self.policy["evidence"]["sha256"] = hashlib.sha256(evidence.read_bytes()).hexdigest()
        write(self.path / "proposal.json", self.policy)
        return price_campaign(
            self.path / "brief.json",
            QUAL / "registry.json",
            self.path / "qualification.json",
            self.path / "proposal.json",
            self.path / "rehearsal.json" if measured else None,
        )


@pytest.fixture
def inputs(tmp_path):
    return PricingInputs(tmp_path)


def test_scoped_proposal_and_exact_time_conversions(inputs):
    inputs.policy.update(hourly_price=2.4, max_cost=0.15)
    result = inputs.run()
    assert result["decision"] == "propose"
    assert result["scope"] == "fixture_only"
    assert result["fixed_limits"] == ["overall-beam"]
    assert [r["eligible"] for r in result["opportunities"]] == [True, False, False, False]
    beam, tiny, outside, relaxed = result["opportunities"]
    assert "historical out-of-envelope comparison" in relaxed["reasons"]
    assert any("fixed limit" in r for r in outside["reasons"])
    assert any("below speed resolution" in r for r in tiny["reasons"])
    row = beam["powers"][0]
    assert row["gain_s"] == pytest.approx(5000 / 2.5 - 5000 / 2.525)
    assert row["gain_interval_s"] == pytest.approx(
        [5000 / 2.5002 - 5000 / 2.5248, 5000 / 2.4998 - 5000 / 2.5252]
    )
    cost = result["cost"]
    assert cost["achievable_trials"] == 4
    assert cost["estimated_elapsed_s"] == 180
    assert cost["estimated_total_cost"] == pytest.approx(0.12)
    assert (
        cost["rehearsal_sha256"]
        == hashlib.sha256((inputs.path / "rehearsal.json").read_bytes()).hexdigest()
    )


def test_costed_stop_after_one_failed_power_or_insufficient_trials(inputs):
    trial = inputs.study["trials"][0]
    trial["readings"][1]["speed_m_s"] = 2.95
    inputs.policy.update(hourly_price=3, max_cost=0.08)
    result = inputs.run()
    assert result["decision"] == "stop"
    assert result["holds"] == []
    assert len(result["stop_reasons"]) == 2
    assert result["cost"]["achievable_trials"] == 1
    assert result["opportunities"][0]["powers"][1]["gain_s"] < 0


def test_missing_price_or_rehearsal_holds_without_fabricating_cost(inputs):
    inputs.policy["hourly_price"] = None
    result = inputs.run(measured=False)
    assert result["decision"] == "hold"
    assert result["cost"]["estimated_total_cost"] is None
    assert result["cost"]["achievable_trials"] is None
    assert set(result["holds"]) == {
        "measured rehearsal rate missing",
        "hourly compute price missing",
    }


def test_candidate_coupled_trade_and_fixed_variable(inputs):
    trial = inputs.study["trials"][0]
    trial["changes"]["draft_m"] = 0.125
    brief = ClassBrief.model_validate(inputs.brief)
    trial["design_hash"] = _hull_from_genome(brief.search, trial["changes"])[0].design_hash()
    assert (
        "draft_m: fixed outside the approved search variables"
        in inputs.run()["opportunities"][0]["reasons"]
    )
    inputs.brief["search"]["search_space"]["draft_m"] = {
        "kind": "uniform",
        "min": 0.115,
        "max": 0.13,
    }
    inputs.bind()
    assert inputs.run()["decision"] == "propose"
    assert len(inputs.run()["opportunities"][0]["changes"]) == 2


@pytest.mark.parametrize("key", ["search_spec_sha256", "profile_sha256", "workload_sha256"])
def test_changed_host_or_scope_holds(inputs, key):
    inputs.rehearsal[key] = "a" * 64
    result = inputs.run()
    assert result["decision"] == "hold"
    assert "does not match" in result["holds"][0]
    assert result["cost"]["achievable_trials"] is None


@pytest.mark.parametrize("rate", [0, 119])
def test_unsupported_rate_cannot_propose(inputs, rate):
    inputs.rehearsal["completed_hulls_per_hour"] = rate
    assert inputs.run()["decision"] == "hold"


def test_zero_observations_on_held_rehearsal(inputs):
    inputs.rehearsal.update(
        status="hold", elapsed_seconds=0, completed_hulls=0, completed_hulls_per_hour=0
    )
    assert inputs.run()["holds"] == ["execution rehearsal held"]


@pytest.mark.parametrize("field", ["brief_sha256", "qualification_sha256", "baseline_design_hash"])
def test_changed_comparison_identity(inputs, field):
    inputs.study[field] = "f" * 64
    with pytest.raises(ValueError, match="differs"):
        inputs.run()


def test_incomplete_evidence_vs_legitimate_stop(inputs):
    del inputs.study["trials"][0]["requirement_values"]["overall-beam"]
    result = inputs.run()
    assert result["decision"] == "hold"
    assert "missing candidate measurement" in result["opportunities"][0]["reasons"][0]
    inputs.study["trials"] = inputs.study["trials"][1:]
    assert inputs.run()["decision"] == "stop"


def test_m1_unqualified_method_and_speed_error_hold(inputs):
    inputs.packet["studies"][0]["max_error"] = 2.0
    inputs.bind()
    result = inputs.run()
    assert result["decision"] == "hold"
    assert any("overall-beam:" in reason for reason in result["holds"])
    inputs.study["speed_studies"][0]["controls"][1]["observed_m_s"]["fine"] = 5
    result = inputs.run()
    assert "100 W: speed controls exceed the error bound" in result["opportunities"][0]["reasons"]


def test_numerical_and_identity_failures(inputs):
    inputs.study["trials"][0]["readings"][0]["speed_m_s"] = float("nan")
    with pytest.raises(ValueError):
        inputs.run()
    inputs.study["trials"][0]["readings"][0]["speed_m_s"] = 2.6
    inputs.study["trials"][0]["design_hash"] = "a" * 64
    with pytest.raises(ValueError, match="design hash"):
        inputs.run()


def test_10_9_historical_floors_remain_fixed_under_a_new_strict_policy():
    path = EXAMPLES.parent / "research/rfc0092/fixtures/finalists.json"
    control = json.loads(path.read_bytes())["v18"]["hydrostatics"]
    assert control["load_lb"] == 225
    for metric in ("GM_cm", "GZ20_mm"):
        value, floor, historical_tolerance = control[metric]
        assert floor - historical_tolerance <= value < floor
        req = BriefRequirement(
            id=metric,
            kind="hard_limit",
            requested_behavior="Preserve strict floor.",
            minimum=floor,
            acceptance_margin=0,
        )
        # Even granting zero numerical error, neither interval can satisfy the new strict floor.
        terms = {
            metric: {
                "status": "comparative_only",
                "control_range": [0, 2 * floor],
                "declared_error_bound": 0,
            }
        }
        (reading,) = _requirement_readings([req], terms, {metric: value})
        assert reading["interval"] == [value, value]
        assert reading["rejections"] == [f"{metric}: candidate interval breaches the fixed limit"]


def test_unchanged_gene_outside_the_permitted_envelope(inputs):
    inputs.brief["search"]["search_space"]["draft_m"] = {
        "kind": "uniform",
        "min": 0.14,
        "max": 0.15,
    }
    inputs.bind()
    result = inputs.run()
    assert result["decision"] == "stop"
    assert all(
        "draft_m: outside the approved search range" in row["reasons"]
        for row in result["opportunities"]
    )


def test_stale_runtime_and_fabricated_count_hold(inputs):
    inputs.rehearsal["runtime"]["source"] = "another workload"
    assert inputs.run()["decision"] == "hold"
    inputs.bind()
    inputs.rehearsal["chains"][0]["completed_hulls"] = 2
    assert inputs.run()["decision"] == "hold"
