"""Price a bounded search from qualified constraints, paired observations and a host rehearsal."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from kayakgen.eval.reference_registry import Artifact, Digest, Number, Text
from kayakgen.model.hull import Hull
from kayakgen.search.active.runner import _hull_from_genome, spec_hash
from kayakgen.search.active.spec import UniformVariable
from kayakgen.search.class_brief import ClassBrief, compile_class_brief
from kayakgen.search.method_qualification import QualificationPacket, qualify_methods
from kayakgen.services.identity import record_hash

Positive = Annotated[Number, Field(gt=0)]
Nonnegative = Annotated[Number, Field(ge=0)]
Count = Annotated[int, Field(strict=True, gt=0)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Proposal(Record):
    schema_version: Literal["1"]
    decision_source: Text
    brief_sha256: Digest
    qualification_sha256: Digest
    evidence: Artifact
    profile_sha256: Digest
    workload_sha256: Digest
    powers_w: list[Positive] = Field(min_length=1)
    distance_m: Positive
    minimum_gain_s: Positive
    minimum_trials: Count
    max_elapsed_s: Positive
    verification_seconds: Nonnegative
    currency: Text
    hourly_price: Nonnegative | None
    max_cost: Nonnegative

    @model_validator(mode="after")
    def _unique_powers(self):
        if self.powers_w != sorted(set(self.powers_w)):
            raise ValueError("powers_w must be an increasing grid without duplicates")
        return self


class SpeedControl(Record):
    """Expected speed from an independent control and observations under varied settings."""

    expected_m_s: Positive
    observed_m_s: dict[Text, Positive] = Field(min_length=2)


class SpeedStudy(Record):
    power_w: Positive
    error_m_s: Nonnegative
    resolution_m_s: Positive
    controls: list[SpeedControl] = Field(min_length=2)

    def coverage(self, speeds):
        ordered = sorted(self.controls, key=lambda c: c.expected_m_s)
        settings = ordered[0].observed_m_s.keys()
        if any(row.observed_m_s.keys() != settings for row in ordered):
            return "speed controls use different settings"
        if any(
            abs(v - c.expected_m_s) > self.error_m_s
            for c in ordered
            for v in c.observed_m_s.values()
        ):
            return "speed controls exceed the error bound"
        if any(
            b.observed_m_s[s] <= a.observed_m_s[s]
            for a, b in zip(ordered, ordered[1:])
            for s in settings
        ):
            return "speed method does not resolve ordered controls"
        if 2 * self.error_m_s >= self.resolution_m_s:
            return "speed uncertainty spans the declared resolution"
        if not any(
            0 < b.expected_m_s - a.expected_m_s <= self.resolution_m_s
            for a, b in zip(ordered, ordered[1:])
        ):
            return "no near-twin controls support the declared speed resolution"
        if any(
            v - self.error_m_s < ordered[0].expected_m_s
            or v + self.error_m_s > ordered[-1].expected_m_s
            or v <= self.error_m_s
            for v in speeds
        ):
            return "speed interval outside control range"
        return None


class PowerReading(Record):
    power_w: Positive
    speed_m_s: Positive


class Trial(Record):
    label: Text
    design_hash: Text
    changes: dict[Text, JsonValue] = Field(min_length=1)
    conditions: Literal["matched", "historical_counterfactual"]
    # Requirement IDs select the qualified unit, frame, method and reference.
    requirement_values: dict[Text, Number]
    readings: list[PowerReading]


class Comparison(Record):
    schema_version: Literal["1"]
    brief_sha256: Digest
    qualification_sha256: Digest
    baseline_design_hash: Text
    source: Text
    evidence_class: Literal["synthetic", "modeled_comparative"]
    speed_method: Text
    operating_pose: Text
    speed_studies: list[SpeedStudy]
    baseline: list[PowerReading]
    trials: list[Trial]

    @model_validator(mode="after")
    def _distinct(self):
        if len({t.label for t in self.trials}) != len(self.trials):
            raise ValueError("duplicate trial label")
        if len({t.design_hash for t in self.trials}) != len(self.trials):
            raise ValueError("duplicate trial design")
        return self


def _grid(records, powers):
    grid = {r.power_w: r for r in records}
    if len(grid) != len(records) or grid.keys() != set(powers):
        raise ValueError("power evidence must cover exactly the requested powers once")
    return grid


def _bounded_number(value):
    if not math.isfinite(value):
        raise ValueError("derived result exceeds the finite numerical range")
    return value


def _paired_return(distance, reference, candidate, error):
    # Worst case pairs the fastest reference with the slowest candidate.
    reference_time = _bounded_number(distance / reference)
    candidate_time = _bounded_number(distance / candidate)
    low = _bounded_number(distance / (reference + error) - distance / (candidate - error))
    high = _bounded_number(distance / (reference - error) - distance / (candidate + error))
    return {
        "reference_speed_m_s": reference,
        "candidate_speed_m_s": candidate,
        "difference_m_s": candidate - reference,
        "difference_interval_m_s": [
            candidate - reference - 2 * error,
            candidate - reference + 2 * error,
        ],
        "reference_time_s": reference_time,
        "candidate_time_s": candidate_time,
        "gain_s": reference_time - candidate_time,
        "gain_interval_s": [low, high],
    }


def _requirement_readings(requirements, terms, values):
    rows = []
    for req in requirements:
        if req.kind not in {"hard_limit", "target"}:
            continue
        term = terms[req.id]
        value = values.get(req.id)
        row = {
            "id": req.id,
            "unit": req.unit,
            "frame": req.frame,
            "value": value,
            "error_bound": term.get("declared_error_bound"),
            "interval": None,
            "minimum": req.minimum,
            "maximum": req.maximum,
            "acceptance_margin": req.acceptance_margin,
            "holds": [],
            "rejections": [],
        }
        rows.append(row)
        if value is None:
            row["holds"].append(f"{req.id}: missing candidate measurement")
            continue
        if term["status"] != "comparative_only":
            row["holds"].append(f"{req.id}: method is unqualified")
            continue
        error = term["declared_error_bound"]
        low, high = value - error, value + error
        row["interval"] = [low, high]
        if low < term["control_range"][0] or high > term["control_range"][1]:
            row["holds"].append(f"{req.id}: candidate outside qualified range")
        if req.kind == "hard_limit":
            margin = req.acceptance_margin or 0.0
            if (req.minimum is not None and low < req.minimum + margin) or (
                req.maximum is not None and high > req.maximum - margin
            ):
                row["rejections"].append(f"{req.id}: candidate interval breaches the fixed limit")
    return rows


def _trial(brief, compiled, qualification, proposal, evidence, baseline, studies, trial):
    reasons = []
    if trial.conditions == "historical_counterfactual":
        reasons.append("historical out-of-envelope comparison")
    hull, _ = _hull_from_genome(brief.search, trial.changes)
    if trial.design_hash != hull.design_hash():
        raise ValueError(f"{trial.label}: candidate design hash differs from the submitted changes")
    if trial.design_hash == evidence.baseline_design_hash:
        reasons.append("no physical design change from the baseline")
    for key in trial.changes.keys() - brief.search.search_space.keys():
        reasons.append(f"{key}: fixed outside the approved search variables")
    # An unchanged parameter can also be outside the authorized envelope.
    design = hull.model_dump(mode="json")
    for key, variable in brief.search.search_space.items():
        value = design
        for part in key.split("."):
            if not isinstance(value, dict) or part not in value:
                raise ValueError(
                    f"{key}: search variable does not identify a physical design field"
                )
            value = value[part]
        if isinstance(variable, UniformVariable):
            if type(value) not in (float, int) or not variable.min <= value <= variable.max:
                reasons.append(f"{key}: outside the approved search range")
        elif not any(
            v == value and isinstance(v, bool) == isinstance(value, bool) for v in variable.values
        ):
            reasons.append(f"{key}: outside the approved choices")
    if set(trial.requirement_values) - compiled.requirement_status.keys():
        raise ValueError(f"{trial.label}: unknown requirement ID")
    measurements = _requirement_readings(
        brief.requirements, qualification["terms"], trial.requirement_values
    )
    incomplete = any(m["holds"] for m in measurements)
    for reading in measurements:
        reasons.extend(reading["holds"])
        reasons.extend(reading["rejections"])
    readings = _grid(trial.readings, proposal.powers_w)
    rows = []
    for power in proposal.powers_w:
        study = studies[power]
        base, cand = baseline[power].speed_m_s, readings[power].speed_m_s
        issue = study.coverage([base, cand])
        if issue:
            incomplete = True
            reasons.append(f"{power:g} W: {issue}")
            continue
        row = _paired_return(proposal.distance_m, base, cand, study.error_m_s)
        rows.append(
            {
                "power_w": power,
                "error_per_speed_m_s": study.error_m_s,
                "resolution_m_s": study.resolution_m_s,
                **row,
            }
        )
        if row["difference_interval_m_s"][0] < study.resolution_m_s:
            reasons.append(f"{power:g} W: gain below speed resolution")
        if row["gain_interval_s"][0] < proposal.minimum_gain_s:
            reasons.append(f"{power:g} W: lower return below the worthwhile gain")
    return {
        "label": trial.label,
        "design_hash": trial.design_hash,
        "changes": trial.changes,
        "requirement_readings": measurements,
        "eligible": not reasons,
        "incomplete_evidence": incomplete,
        "reasons": reasons,
        "powers": rows,
    }


class ChainMeasurement(Record):
    model_config = ConfigDict(extra="ignore")
    seed: int
    executed_package_source_sha256: Digest
    chain_spec_sha256: Digest
    completed_hulls: Annotated[int, Field(ge=0)]
    failed_hulls: Annotated[int, Field(ge=0)]
    observed_device: Text


class RehearsalSummary(Record):
    model_config = ConfigDict(extra="ignore")
    schema_id: Literal["kayakgen.campaign-rehearsal/1"] = Field(alias="schema")
    status: Literal["go", "hold"]
    search_spec_sha256: Digest
    profile_sha256: Digest
    workload_sha256: Digest
    elapsed_seconds: Nonnegative
    completed_hulls: Annotated[int, Field(strict=True, ge=0)]
    completed_hulls_per_hour: Nonnegative | None
    profile: dict[str, JsonValue]
    runtime: dict[str, JsonValue]
    chains: list[ChainMeasurement]
    concurrency: Count
    holds: list[str]

    def matches_observations(self, spec):
        from kayakgen.search.campaign_rehearsal import workload_hash

        identity = workload_hash(
            self.search_spec_sha256,
            self.profile_sha256,
            self.runtime,
            [chain.executed_package_source_sha256 for chain in self.chains],
        )
        if record_hash(self.profile) != self.profile_sha256 or identity != self.workload_sha256:
            return False
        seeds = self.profile.get("seeds")
        if (
            not isinstance(seeds, list)
            or len(seeds) != self.concurrency
            or any(seed is not None and type(seed) is not int for seed in seeds)
        ):
            return False
        devices = self.profile.get("devices")
        if not isinstance(devices, list) or not all(isinstance(device, str) for device in devices):
            return False
        expected = [spec.algorithm.seed if seed is None else seed for seed in seeds]
        if (
            sorted(c.seed for c in self.chains) != sorted(expected)
            or len(set(expected)) != self.concurrency
        ):
            return False
        for c in self.chains:
            chain_spec = spec.model_copy(
                update={"algorithm": spec.algorithm.model_copy(update={"seed": c.seed})}
            )
            if c.chain_spec_sha256 != spec_hash(chain_spec) or c.failed_hulls:
                return False
        if {c.observed_device for c in self.chains} != set(devices):
            return False
        return self.completed_hulls == sum(c.completed_hulls for c in self.chains)


def _price(p, spec, rehearsal):
    holds = []
    rate = None
    rehearsal_digest = None
    if rehearsal is None:
        holds.append("measured rehearsal rate missing")
    else:
        data = rehearsal.read_bytes()
        rehearsal_digest = hashlib.sha256(data).hexdigest()
        report = RehearsalSummary.model_validate_json(data)
        if report.status != "go" or report.holds:
            holds.append("execution rehearsal held")
        elif spec is None or (
            report.search_spec_sha256,
            report.profile_sha256,
            report.workload_sha256,
        ) != (spec_hash(spec), p.profile_sha256, p.workload_sha256):
            holds.append("execution rehearsal does not match the spec, profile and workload")
        elif not report.matches_observations(spec):
            holds.append(
                "rehearsal profile, workload or measured chain records differ from their summary"
            )
        elif (
            report.completed_hulls_per_hour is None
            or report.elapsed_seconds <= 0
            or report.completed_hulls <= 0
            or not math.isclose(
                report.completed_hulls_per_hour,
                report.completed_hulls * 3600 / report.elapsed_seconds,
                rel_tol=1e-8,
            )
        ):
            holds.append("rehearsal rate differs from count and elapsed time")
        else:
            rate = report.completed_hulls_per_hour
    if p.hourly_price is None:
        holds.append("hourly compute price missing")
    cost = {
        "rehearsal_sha256": rehearsal_digest,
        "profile_sha256": p.profile_sha256,
        "workload_sha256": p.workload_sha256,
        "minimum_trials": p.minimum_trials,
        "max_cost": p.max_cost,
        "max_elapsed_s": p.max_elapsed_s,
        "currency": p.currency,
        "hourly_price": p.hourly_price,
        "verification_seconds": p.verification_seconds,
        "completed_hulls_per_hour": rate,
        "achievable_trials": None,
        "estimated_total_cost": None,
        "estimated_elapsed_s": None,
    }
    if rate is not None:
        available_s = max(0, p.max_elapsed_s - p.verification_seconds)
        if spec.budget.wall_clock_seconds is not None:
            available_s = min(available_s, spec.budget.wall_clock_seconds)
        if p.hourly_price:
            spend_seconds = _bounded_number(3600 * p.max_cost / p.hourly_price)
            available_s = min(available_s, max(0, spend_seconds - p.verification_seconds))
        trials = math.floor(_bounded_number(rate * available_s / 3600))
        algorithm = spec.algorithm
        planned = (
            algorithm.generations * algorithm.population_size
            if algorithm.kind == "nsga2"
            else algorithm.initial_population_size + algorithm.iteration_budget
        )
        if spec.budget.max_evaluations is not None:
            planned = min(planned, spec.budget.max_evaluations)
        trials = min(trials, report.concurrency * planned)
        elapsed = _bounded_number(trials / rate * 3600 + p.verification_seconds)
        cost.update(achievable_trials=trials, estimated_elapsed_s=elapsed)
        if p.hourly_price is not None:
            cost["estimated_total_cost"] = _bounded_number(p.hourly_price * (elapsed / 3600))
    return cost, holds


def price_campaign(
    brief: Path, registry: Path, qualification: Path, proposal: Path, rehearsal: Path | None = None
) -> dict:
    """Evaluate a proposal without scheduling compute. Monetary and speed returns are assumptions."""
    b = ClassBrief.model_validate_json(brief.read_bytes())
    compiled = compile_class_brief(b)
    packet = QualificationPacket.model_validate_json(qualification.read_bytes())
    receipt = qualify_methods(b, registry, packet)
    p = Proposal.model_validate_json(proposal.read_bytes())
    evidence = Comparison.model_validate_json(p.evidence.read(proposal.parent.resolve()))
    identity = compiled.brief_sha256, receipt["packet_sha256"]
    if (p.brief_sha256, p.qualification_sha256) != identity or (
        evidence.brief_sha256,
        evidence.qualification_sha256,
    ) != identity:
        raise ValueError("brief or qualification identity differs from the proposal or comparison")
    if Hull.model_validate(b.search.base_hull).design_hash() != evidence.baseline_design_hash:
        raise ValueError("comparison baseline differs from the class brief")
    band = b.operating_conditions.power_band_w
    if band and (p.powers_w[0], p.powers_w[-1]) != band:
        raise ValueError("requested powers must cover the declared brief power band")
    baseline = _grid(evidence.baseline, p.powers_w)
    studies = _grid(evidence.speed_studies, p.powers_w)
    rows = [
        _trial(b, compiled, receipt, p, evidence, baseline, studies, trial)
        for trial in evidence.trials
    ]
    cost, holds = _price(p, compiled.search_spec, rehearsal)
    holds.extend(receipt["holds"])
    explanations = []
    if cost["achievable_trials"] is not None and cost["achievable_trials"] < p.minimum_trials:
        explanations.append("insufficient achievable trials within the cost and time caps")
    if not any(row["eligible"] for row in rows):
        if any(row["incomplete_evidence"] for row in rows) or not rows:
            holds.append("incomplete opportunity evidence")
        explanations.append("no permitted trade resolves the requested gain at every power")
    scope = (
        "fixture_only"
        if evidence.evidence_class == "synthetic"
        or any(t.get("evidence_class") == "fixture_only" for t in receipt["terms"].values())
        else "modeled_comparative"
    )
    result = {
        "schema_version": "1",
        "decision": "hold" if holds else "stop" if explanations else "propose",
        "scope": scope,
        "decision_source": p.decision_source,
        "brief_sha256": identity[0],
        "proposal_sha256": record_hash(p.model_dump(mode="json")),
        "qualification_sha256": identity[1],
        "comparison_sha256": p.evidence.sha256,
        "baseline_design_hash": evidence.baseline_design_hash,
        "speed_method": evidence.speed_method,
        "operating_pose": evidence.operating_pose,
        "comparison_source": evidence.source,
        "evidence_basis": {
            "imported": "Per-design requirement readings, speeds at equal power, method controls, and matched operating pose supplied by the comparison source.",
            "replayed": "Brief and reference qualification, candidate design identities, search-variable envelopes, requirement intervals, travel times, and measured rehearsal scope and throughput.",
            "assumptions": "Designer-selected course, worthwhile gain, verification duration, price, and cost and time caps. Extrapolation assumes the rehearsed workload and concurrency.",
        },
        "distance_m": p.distance_m,
        "cost": cost,
        "fixed_limits": [r.id for r in b.requirements if r.kind == "hard_limit"],
        "minimum_gain_s": p.minimum_gain_s,
        "holds": holds,
        "stop_reasons": explanations,
        "opportunities": rows,
    }
    json.dumps(result, allow_nan=False)
    return result
