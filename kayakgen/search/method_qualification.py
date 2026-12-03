"""Empirical resolution of scalar methods for a specific brief and reference."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from kayakgen.eval.reference_registry import Digest, Number, Text, inspect_reference
from kayakgen.search.class_brief import BriefRequirement, ClassBrief, compile_class_brief
from kayakgen.services.identity import record_hash


class Control(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["null", "near_twin", "lower", "upper"]
    expected: Number
    # One measurement at each declared setting (grid, window, spacing etc.).
    observed: dict[Text, Number]


class MethodStudy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirement_id: Text
    metric: Text
    unit: Text
    frame: Text
    reference_id: Text
    binding_sha256: Digest
    method: Text
    conditions: Text  # scope of the controls, including the varied settings
    max_error: Annotated[Number, Field(ge=0)]
    detectable_change: Annotated[Number, Field(gt=0)]
    controls: list[Control]
    candidate_value: Number | None = None


class QualificationPacket(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1"]
    brief_sha256: Digest
    studies: list[MethodStudy]


def _study_result(req: BriefRequirement, study: MethodStudy, ref: dict, brief: ClassBrief) -> dict:
    holds = []
    if (study.metric, study.unit, study.frame) != (req.metric, req.unit, req.frame):
        holds.append("metric, unit or frame differs from the brief")
    if study.binding_sha256 != ref["binding_sha256"] or study.method != ref["conditions"]["method"]:
        holds.append("reference binding or method differs from the replayed reference")
    if req.frame != ref["frame"]["datum"]:
        holds.append("reference measurement datum differs from the brief")
    if req.operating_basis in {"geometry", "load_equilibrium"} and (
        ref["conditions"]["pose"] != "fixed" or ref["conditions"]["speed_knots"] != 0
    ):
        holds.append("static measurement needs a fixed reference at zero speed")
    if req.stations_m:
        holds.append("station-specific qualification needs a station-resolved control packet")
    if req.operating_basis == "power_band":
        holds.append("scalar reference does not cover a power band")
    if req.operating_basis == "speed_grid" and tuple(
        brief.operating_conditions.speeds_knots or ()
    ) != (ref["conditions"]["speed_knots"],):
        holds.append("reference does not cover the complete speed grid")
    if brief.load_case is not None and req.operating_basis != "geometry":
        load = brief.load_case.model_dump(mode="json")
        recorded = ref["conditions"]["load"]
        if any(recorded.get(k) != v for k, v in load.items() if k not in {"name", "notes"}):
            holds.append("reference load differs from the brief")
    baseline = [
        r["value"] for r in ref["readings"] if (r["metric"], r["unit"]) == (req.metric, req.unit)
    ]
    controls = {c.kind: c for c in study.controls}
    errors = [abs(v - c.expected) for c in study.controls for v in c.observed.values()]
    worst = max(errors, default=None)
    if len(controls) != len(study.controls) or set(controls) != {
        "null",
        "near_twin",
        "lower",
        "upper",
    }:
        holds.append("supply one null, near-twin, lower and upper control")
    else:
        null, twin = controls["null"], controls["near_twin"]
        if len(baseline) != 1 or baseline[0] != null.expected:
            holds.append("null control does not reproduce a unique baseline metric")
        settings = set(null.observed)
        if len(settings) < 2 or any(set(c.observed) != settings for c in study.controls):
            holds.append("repeat every control under the same two or more settings")
        difference = abs(null.expected - twin.expected)
        if difference == 0 or difference > study.detectable_change:
            holds.append(
                "near-twin known change must be positive and within the declared resolution"
            )
        if settings and settings == set(twin.observed):
            sign = 1 if twin.expected > null.expected else -1
            if any(sign * (twin.observed[k] - null.observed[k]) <= 0 for k in settings):
                holds.append(
                    "near twin is indistinguishable or reverses direction at a tested setting"
                )
        lower, upper = controls["lower"].expected, controls["upper"].expected
        if not lower < upper or not all(lower <= c.expected <= upper for c in study.controls):
            holds.append("controls do not bound the qualified range")
        margin = req.acceptance_margin or 0.0
        limits = []
        if req.minimum is not None:
            limits.append(req.minimum + margin)
        if req.maximum is not None:
            limits.append(req.maximum - margin)
        for limit in limits:
            if not (
                any(c.expected + study.max_error < limit for c in study.controls)
                and any(c.expected - study.max_error > limit for c in study.controls)
            ):
                holds.append(f"controls do not resolve both sides of the effective limit {limit:g}")
        if len(limits) == 2 and not any(
            limits[0] < c.expected - study.max_error and c.expected + study.max_error < limits[1]
            for c in study.controls
        ):
            holds.append("two-sided gate lacks a resolvable in-range control")
    if worst is None or worst > study.max_error:
        holds.append("observed error exceeds the declared error budget or lacks readings")
    if 2 * study.max_error >= study.detectable_change:
        holds.append("paired uncertainty spans the declared detectable change")
    decision = None
    value = study.candidate_value
    if value is not None and not holds:
        lo, hi = value - study.max_error, value + study.max_error
        if lo < lower or hi > upper:
            decision = "outside_control_range"
        elif req.kind == "hard_limit":
            minimum = req.minimum + margin if req.minimum is not None else -math.inf
            maximum = req.maximum - margin if req.maximum is not None else math.inf
            if lo > maximum or hi < minimum:
                decision = "fails"
            elif lo >= minimum and hi <= maximum:
                decision = "passes"
            else:
                decision = "unresolved_at_limit"
        else:
            decision = "within_control_range"
    return {
        "status": "held" if holds else "comparative_only",
        "holds": holds,
        "worst_observed_error": worst if worst is not None and math.isfinite(worst) else None,
        "evidence_class": "fixture_only"
        if ref["source_kind"] == "synthetic"
        else "uncalibrated_comparative",
        "candidate_decision": decision,
        "candidate_value": value,
        "method": study.method,
        "unit": study.unit,
        "envelope": study.conditions,
        "detectable_change": study.detectable_change,
        "declared_error_bound": study.max_error,
        "control_range": [
            min(c.expected for c in controls.values()),
            max(c.expected for c in controls.values()),
        ]
        if controls
        else None,
        "reference_binding": ref["binding_sha256"],
    }


def qualify_methods(brief: ClassBrief, registry: Path, packet: QualificationPacket) -> dict:
    """A receipt is limited to the submitted controls. Missing binding evidence holds the term."""
    compiled = compile_class_brief(brief)
    if compiled.brief_sha256 != packet.brief_sha256:
        raise ValueError("qualification packet is for a different class brief")
    by_id = {s.requirement_id: s for s in packet.studies}
    if len(by_id) != len(packet.studies) or by_id.keys() - compiled.requirement_status.keys():
        raise ValueError("duplicate or unknown qualification requirement")
    terms = {}
    holds = list(compiled.holds)
    for req in brief.requirements:
        status = compiled.requirement_status[req.id]
        if status not in {"objective", "constraint"}:
            terms[req.id] = {"status": status}
            continue
        if req.id not in by_id:
            terms[req.id] = {"status": "held", "holds": ["missing method controls"]}
        else:
            study = by_id[req.id]
            try:
                ref = inspect_reference(registry, study.reference_id, use="compare")
            except (OSError, ValueError) as exc:
                terms[req.id] = {"status": "held", "holds": [f"cannot replay reference: {exc}"]}
            else:
                terms[req.id] = _study_result(req, study, ref, brief)
                decision = terms[req.id]["candidate_decision"]
                if decision in {"outside_control_range", "fails", "unresolved_at_limit"}:
                    holds.append(f"{req.id}: candidate {decision}")
        holds.extend(f"{req.id}: {reason}" for reason in terms[req.id].get("holds", []))
    return {
        "brief_sha256": compiled.brief_sha256,
        "packet_sha256": record_hash(packet.model_dump(mode="json")),
        "status": "held" if holds else "comparative_only",
        "terms": terms,
        "questions": compiled.questions,
        "holds": holds,
        "calibrated_physical_prediction": False,
    }
