"""Compile a versioned designer's brief into exploratory active-search inputs (RFC 0092)."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_serializer,
    model_validator,
)

from kayakgen.eval.contract import LoadCase
from kayakgen.search.active.spec import ObjectiveSpec, SearchConstraint, SearchSpec
from kayakgen.search.objectives import OBJECTIVE_METADATA, is_objective_metric_admissible
from kayakgen.search.sweep import EvaluatorOptions

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Distance = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class BriefRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class PaddlerEnvelope(BriefRecord):
    """A centred box on the design exterior, measured forward of the candidate LCB proxy."""

    width_m: Positive
    height_m: Positive
    station_forward_m: Distance
    decision_source: Text


class OperatingConditions(BriefRecord):
    speeds_knots: tuple[Positive, ...] | None = None
    power_band_w: tuple[Positive, Positive] | None = None
    paddler_envelope: PaddlerEnvelope | None = None

    @model_validator(mode="after")
    def _ordered(self):
        speeds = self.speeds_knots
        if speeds is not None and (not speeds or list(speeds) != sorted(set(speeds))):
            raise ValueError("speeds_knots requires an increasing nonempty speed grid")
        if self.power_band_w and self.power_band_w[0] >= self.power_band_w[1]:
            raise ValueError("power_band_w requires a lower and a higher power")
        return self


class BriefRequirement(BriefRecord):
    id: Text
    kind: Literal["hard_limit", "target", "report_only", "proposal"]
    requested_behavior: Text
    metric: Text | None = None
    unit: Text | None = None
    decision_source: Text | None = None
    frame: Text | None = None
    stations_m: tuple[Distance, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    direction: Literal["min", "max"] | None = None
    acceptance_margin: Distance | None = None
    tradeability: Text | None = None
    evidence_required: Text | None = None
    operating_basis: Literal["geometry", "load_equilibrium", "speed_grid", "power_band"] | None = (
        None
    )
    measurement_scope: Literal[
        "evaluator_quantity", "finished_interior_fit", "physical_performance"
    ] = "evaluator_quantity"
    question: Text | None = None


class ClassBrief(BriefRecord):
    schema_version: Literal["1"] = "1"
    name: Text
    revision: Text
    search: SearchSpec
    load_case: LoadCase | None = None
    operating_conditions: OperatingConditions = Field(default_factory=OperatingConditions)
    requirements: list[BriefRequirement]

    @field_serializer("load_case")
    def _supplied_load(self, value: LoadCase | None):
        # EvaluationContext records which inputs came from the designer.
        return value.model_dump(mode="json", exclude_unset=True) if value is not None else None

    @model_validator(mode="after")
    def _unique_requirements(self):
        ids = [row.id for row in self.requirements]
        if len(ids) != len(set(ids)):
            raise ValueError("requirement IDs must be unique within the brief")
        return self


class BriefCompilation(BriefRecord):
    schema_version: Literal["1"] = "1"
    brief: ClassBrief
    brief_sha256: str
    questions: list[str]
    holds: list[str]
    requirement_status: dict[str, str]
    search_spec: SearchSpec | None


def _frame(metric: str, basis: str | None) -> str:
    if metric.startswith(("form.foot_", "form.catch_", "form.beam_at_reference")):
        return "candidate_lcb_proxy"
    if metric.startswith("form.") or metric == "mesh_problem_count":
        return "design_exterior"
    return (
        "operating_waterplane"
        if basis in ("load_equilibrium", "speed_grid")
        else "design_waterplane"
    )


def _requirement_issues(row: BriefRequirement, brief: ClassBrief) -> list[str]:
    issues = []
    metric = row.metric or ""
    entry = OBJECTIVE_METADATA.get(metric)
    if not row.decision_source:
        issues.append("Which rule edition or designer decision authorizes this requirement?")
    if not row.evidence_required:
        issues.append("What evidence is required?")
    if not row.tradeability:
        issues.append("Which trade-offs are permitted?")
    if row.measurement_scope != "evaluator_quantity":
        issues.append(f"Search evaluator output does not establish {row.measurement_scope}.")
    if row.operating_basis == "power_band":
        issues.append("Power-band performance requires a power-to-speed evaluator.")
    if (
        metric.startswith("form.foot_") or row.measurement_scope == "finished_interior_fit"
    ) and brief.operating_conditions.paddler_envelope is None:
        issues.append("What paddler envelope (box width, height and foot station) applies?")
    if entry is None:
        issues.append(
            f"Which implemented search metric and unit measure {metric or 'this behavior'}?"
        )
        return issues
    if entry.role in {"claim_gated_reserved", "display_only", "unsupported"}:
        issues.append(f"{metric} is {entry.role} and cannot enforce or rank this requirement.")
    if row.unit != entry.unit:
        issues.append(f"Which bound or target is expressed in the registered unit {entry.unit!r}?")
    if row.kind == "target":
        allowed, _ = is_objective_metric_admissible(
            metric, explicit_exploratory=brief.search.objectives_explicit_exploratory
        )
        if not allowed:
            issues.append(f"The objective policy does not admit {metric} with these settings.")
        if not row.direction or any(
            v is not None for v in (row.minimum, row.maximum, row.acceptance_margin)
        ):
            issues.append(
                "Which optimization direction applies? A bounded target needs a distance-to-target metric."
            )
    else:
        if row.minimum is None and row.maximum is None:
            issues.append("What minimum or maximum applies?")
        if row.direction or row.acceptance_margin is None:
            issues.append(
                "A hard limit needs bounds and an explicit nonnegative acceptance margin."
            )
        if row.acceptance_margin is not None and (
            (row.minimum is not None and not math.isfinite(row.minimum + row.acceptance_margin))
            or (row.maximum is not None and not math.isfinite(row.maximum - row.acceptance_margin))
        ):
            issues.append("The margin-adjusted bound exceeds the numerical range.")
        if (
            row.minimum is not None
            and row.maximum is not None
            and row.acceptance_margin is not None
        ):
            if row.minimum + row.acceptance_margin > row.maximum - row.acceptance_margin:
                issues.append("The bounds leave no feasible interval after applying the margin.")
        if entry.numerical_evidence_required:
            issues.append(
                "A raw search constraint cannot establish the required numerical evidence."
            )
    if row.operating_basis is None:
        issues.append("Which geometry or operating condition applies?")
    elif (
        entry.source_evaluator in {"form", "mesh_diagnostics"} and row.operating_basis != "geometry"
    ):
        issues.append("This metric measures design geometry only.")
    elif entry.source_evaluator == "resistance":
        if row.operating_basis != "speed_grid" or not brief.operating_conditions.speeds_knots:
            issues.append("This resistance metric requires an explicit speed grid.")
    elif entry.source_evaluator in {"stability", "hydrostatics"}:
        if row.operating_basis != "load_equilibrium":
            issues.append(
                "This brief compiler evaluates hydrostatics and stability at supplied load equilibrium."
            )
    expected_frame = _frame(metric, row.operating_basis)
    if row.frame != expected_frame:
        issues.append(f"This evaluator requires the {expected_frame} frame.")
    if metric.startswith("form.foot_"):
        envelope = brief.operating_conditions.paddler_envelope
        if envelope and row.stations_m and row.stations_m != (envelope.station_forward_m,):
            issues.append("The specified foot station differs from the paddler envelope.")
    elif metric.startswith("form.catch_"):
        if len(row.stations_m) != 2 or row.stations_m[0] >= row.stations_m[1]:
            issues.append(
                "Which two ordered offsets forward of the reference define the catch zone?"
            )
    elif row.stations_m:
        issues.append("This search metric does not evaluate at specified stations.")
    return issues


def compile_class_brief(brief: ClassBrief) -> BriefCompilation:
    """Return a snapshot and diagnostic questions. A held brief emits no runnable spec."""
    brief = brief.model_copy(deep=True)
    canonical = json.dumps(
        brief.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    holds: list[str] = []
    questions: list[str] = []
    status: dict[str, str] = {}
    objectives: list[ObjectiveSpec] = []
    constraints: list[SearchConstraint] = []
    template = brief.search
    options = template.evaluators.model_dump(mode="json")
    conditions = brief.operating_conditions
    if template.constraints or template.objectives is not None:
        holds.append("Express search constraints and objectives as traceable brief requirements.")
    if (
        template.evaluators.stability_load_case
        or template.evaluators.water_density_kg_m3 is not None
    ):
        holds.append("Supply the operating load and water density in the brief load_case.")
    if brief.load_case is not None:
        fields = brief.load_case.model_fields_set
        if brief.load_case.components:
            if fields.intersection({"paddler_mass_kg", "hull_mass_kg", "cargo_mass_kg"}):
                holds.append("Use either longitudinal load components or compact load masses.")
        elif not {"paddler_mass_kg", "hull_mass_kg"}.issubset(fields):
            question = "What paddler and hull masses apply to the compact load case?"
            questions.append(question)
            holds.append(question)
        if brief.load_case.total_mass_kg <= 0:
            holds.append("Operating load must have positive total mass.")
        options.update(
            stability=True,
            stability_equilibrium=True,
            stability_load_case=brief.load_case.model_dump(mode="json", exclude_unset=True),
        )
    if conditions.speeds_knots and "speeds_knots" in template.evaluators.model_fields_set:
        if tuple(template.evaluators.speeds_knots) != conditions.speeds_knots:
            holds.append(
                "The search template and operating conditions specify different speed grids."
            )
    if conditions.speeds_knots:
        options["speeds_knots"] = conditions.speeds_knots
    if conditions.paddler_envelope:
        envelope = conditions.paddler_envelope
        options.update(
            form_metrics_foot_station_forward_m=envelope.station_forward_m,
            form_metrics_foot_box_width_m=envelope.width_m,
            form_metrics_foot_box_height_m=envelope.height_m,
        )
    catch_zone = None
    for row in brief.requirements:
        metric = row.metric or ""
        entry = OBJECTIVE_METADATA.get(metric)
        if row.question:
            questions.append(f"{row.id}: {row.question}")
        if row.kind == "proposal":
            status[row.id] = "open_proposal"
            continue
        # Registered diagnostics request their evaluator even when no ruling exists.
        if entry:
            evaluator = {"form": "form_metrics", "turning": "turning_metrics"}.get(
                entry.source_evaluator, entry.source_evaluator
            )
            if evaluator in EvaluatorOptions.model_fields:
                options[evaluator] = True
        if row.kind == "report_only":
            status[row.id] = "report_only" if entry else "diagnostic_unavailable"
            continue
        issues = _requirement_issues(row, brief)
        if row.operating_basis in {"speed_grid", "load_equilibrium"} and brief.load_case is None:
            issues.append("Which operating load case applies?")
        if row.question:
            issues.append("Resolve the outstanding question before using this requirement.")
        if row.kind == "target" and any(obj.metric == metric for obj in objectives):
            issues.append("This metric already has a target.")
        if metric.startswith("form.catch_") and not issues:
            if catch_zone and catch_zone != row.stations_m:
                issues.append("One search can evaluate only one catch zone.")
            else:
                catch_zone = row.stations_m
                options["form_metrics_catch_zone_forward_m"] = catch_zone
        if issues:
            holds.extend(f"{row.id}: {issue}" for issue in issues)
            questions.extend(f"{row.id}: {issue}" for issue in issues if issue.endswith("?"))
            status[row.id] = "held"
        elif row.kind == "target":
            objectives.append(ObjectiveSpec(metric=metric, direction=row.direction))
            status[row.id] = "objective"
        else:
            margin = row.acceptance_margin
            constraints.append(
                SearchConstraint(
                    metric=metric,
                    reason=row.id,
                    min=None if row.minimum is None else row.minimum + margin,
                    max=None if row.maximum is None else row.maximum - margin,
                )
            )
            status[row.id] = "constraint"
    if not objectives:
        holds.append("Which target should rank candidates in the active search?")
        questions.append(holds[-1])
    search = None
    if not holds:
        payload = template.model_dump(mode="json")
        payload.update(
            name=f"{brief.name}@{brief.revision}:{digest}",
            objectives=objectives,
            constraints=constraints,
            evaluators=options,
        )
        search = SearchSpec.model_validate(payload)
    return BriefCompilation(
        brief=brief,
        brief_sha256=digest,
        questions=questions,
        holds=holds,
        requirement_status=status,
        search_spec=search,
    )
