"""Budget and selection decisions on a frozen search roster and paired verification records."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from kayakgen.eval.reference_registry import Digest, Number, Text
from kayakgen.search.finalist_replay import replay_finalists

Positive = Annotated[int, Field(strict=True, gt=0)]
Count = Annotated[int, Field(strict=True, ge=0)]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class _Source(_Record):
    path: Text
    sha256: Digest

    def read(self, root: Path) -> bytes:
        data = (root / self.path).read_bytes()
        if hashlib.sha256(data).hexdigest() != self.sha256:
            raise ValueError(f"source digest mismatch: {self.path}")
        return data


class _NativeStages(_Record):
    pull_dir: Text
    run_id: Text
    spec_sha256: Digest
    snapshot_sha256: Digest


class _Copy(_Record):
    owner: Text
    record: _Source | _NativeStages


class _RosterEntry(_Record):
    # Old copies are allowed only as prefixes of the declared owner's checkpoint.
    owner: Text
    copies: list[_Copy]


class _StopPolicy(_Record):
    schema_version: Literal["1"]
    campaign: Text
    metric: Text
    unit: Text
    direction: Literal["min", "max"]
    resolution: Annotated[Number, Field(gt=0)]
    window: Positive
    minimum_stages: Positive
    evaluation_budget: Positive
    at_budget: Literal["hold_missing", "finish_partial"]
    chains: Annotated[dict[Text, _RosterEntry], Field(min_length=1)]


class _Stage(_Record):
    index: Positive
    evaluated: Count
    feasible: Count
    best: Number | None
    complete: bool = Field(strict=True)
    finalized: dict[Text, Digest] | None = None

    @model_validator(mode="after")
    def _consistent(self):
        if self.feasible > self.evaluated or (self.best is None) != (self.feasible == 0):
            raise ValueError("stage best and counts disagree")
        return self


class _Progress(_Record):
    campaign: Text
    chain: Text
    metric: Text
    unit: Text
    direction: Literal["min", "max"]
    stages: list[_Stage]
    pending_keys: list[str] = []


def _native_progress(root, ref, name, policy):
    import math

    from kayakgen.search.active.nsga2 import nsga2_iterations
    from kayakgen.search.active.runner import (
        SearchRunRecord,
        _candidate_key,
        _objective_value,
        _record_has_numerical_evidence,
        _signed_objective,
        resolve_objectives,
    )
    from kayakgen.search.active.spec import load_search_spec
    from kayakgen.search.campaign_rehearsal_checkpoint import verified_snapshot
    from kayakgen.search.objectives import OBJECTIVE_METADATA
    from kayakgen.services.identity import record_hash

    metadata = OBJECTIVE_METADATA.get(policy.metric)
    if metadata is None or metadata.unit != policy.unit or metadata.numerical_evidence_required:
        raise ValueError("native stop adapter requires a registered scalar objective in its units")
    folder, receipt = verified_snapshot(root / ref.pull_dir, ref.snapshot_sha256)
    if (receipt["run_id"], receipt["spec_sha256"]) != (ref.run_id, ref.spec_sha256):
        raise ValueError("checkpoint belongs to a different run or search spec")
    spec = load_search_spec(folder / "spec.json")
    data = SearchRunRecord.model_validate_json((folder / "run.json").read_bytes())
    objectives = resolve_objectives(spec)
    if (policy.metric, policy.direction) not in {(x.metric, x.direction) for x in objectives}:
        raise ValueError("native checkpoint objective differs from stop policy")
    if (
        spec.algorithm.kind != "nsga2"
        or data.spec_hash != ref.spec_sha256
        or objectives != data.search_metadata.objectives
    ):
        raise ValueError("native stop adapter needs the original NSGA-II search spec")
    records = {r.candidate_key: r for r in data.candidates if r.status != "pending"}
    seen, pending, stages = set(), [], []
    evaluated, values = [], []

    def score(individual):
        key = _candidate_key(data.spec_hash, individual.genome)
        row = records.get(key)
        if row is None:
            pending.append(key)
            return individual.model_copy(
                update={"feasible": False, "objectives": tuple(math.inf for _ in objectives)}
            )
        if row.parameters != individual.genome:
            raise ValueError("native ledger key disagrees with generated parameters")
        feasible = row.status == "complete" and _record_has_numerical_evidence(row, objectives)
        if key not in seen:
            seen.add(key)
            evaluated.append(key)
            if feasible:
                value = _objective_value(row, policy.metric)
                if value is None:
                    raise ValueError("complete native candidate lacks the stop objective")
                values.append(value)
        return individual.model_copy(
            update={"feasible": feasible, "objectives": _signed_objective(row, objectives)}
        )

    # Replay RNG and selection from finalized records without evaluating a hull. The
    # first absent proposal marks an incomplete generation; a placeholder must never
    # breed another generation. Cached candidates receive credit only on first use.
    for generation in nsga2_iterations(spec.algorithm, spec.search_space, score):
        stages.append(
            _Stage(
                index=generation.index + 1,
                evaluated=len(evaluated),
                feasible=len(values),
                best=(min if policy.direction == "min" else max)(values) if values else None,
                complete=not pending,
                finalized={k: record_hash(records[k].model_dump(mode="json")) for k in evaluated},
            )
        )
        if pending:
            break
        evaluated.clear()
        values.clear()
    if seen != records.keys():
        raise ValueError(
            "native ledger contains candidates outside the checkpoint proposal sequence"
        )
    return _Progress(
        campaign=policy.campaign,
        chain=name,
        metric=policy.metric,
        unit=policy.unit,
        direction=policy.direction,
        stages=stages,
        pending_keys=list(dict.fromkeys(pending)),
    )


def _chain_status(root, name, member, policy):
    history = {}
    pending_by_owner = {}
    for copy in member.copies:
        if copy.owner in history:
            raise ValueError(f"duplicate checkpoint owner for {name}")
        try:
            if isinstance(copy.record, _NativeStages):
                data = _native_progress(root, copy.record, name, policy)
            else:
                data = _Progress.model_validate_json(copy.record.read(root))
        except FileNotFoundError:
            continue
        if (data.campaign, data.chain, data.metric, data.unit, data.direction) != (
            policy.campaign,
            name,
            policy.metric,
            policy.unit,
            policy.direction,
        ):
            raise ValueError(f"checkpoint scope mismatch for {name}")
        for i, s in enumerate(data.stages, 1):
            if s.index != i or (not s.complete and i != len(data.stages)):
                raise ValueError(f"discontinuous checkpoint for {name}")
        history[copy.owner] = data.stages
        pending_by_owner[copy.owner] = data.pending_keys
    active = history.get(member.owner)
    if active is None:
        return {"status": "missing_owner", "evaluated": 0}
    for owner, stages in history.items():
        if stages == active[: len(stages)]:
            continue
        # An interrupted generation can grow after migration. The old native
        # records must match the corresponding records on the receiving owner.
        if (
            stages
            and len(stages) <= len(active)
            and not stages[-1].complete
            and stages[:-1] == active[: len(stages) - 1]
            and stages[-1].finalized is not None
        ):
            resumed = active[len(stages) - 1].finalized
            if resumed is not None and stages[-1].finalized.items() <= resumed.items():
                continue
        return {"status": "conflicting_history", "owner": owner, "evaluated": 0}
    observations = []
    best = None
    choose = max if policy.direction == "max" else min
    for s in active:
        if s.best is not None:
            best = s.best if best is None else choose(best, s.best)
        observations.append(best)
    result = {
        "evaluated": sum(s.evaluated for s in active),
        "stages": len(active),
        "owner": member.owner,
        "copies": len(history),
        "best": best,
        "pending_keys": pending_by_owner[member.owner],
    }
    if not active or active[0].best is None:
        return {**result, "status": "missing_first_stage"}
    if not active[-1].complete:
        return {**result, "status": "interrupted_stage"}
    if len(active) < max(policy.minimum_stages, policy.window + 1) or any(
        s.best is None for s in active[-policy.window - 1 :]
    ):
        return {**result, "status": "insufficient_coverage"}
    movement = abs(observations[-1] - observations[-1 - policy.window])
    return {
        **result,
        "movement": movement,
        "status": "plateau" if movement < policy.resolution else "improving",
    }


def stop_campaign(policy: Path) -> dict:
    """Read the authoritative checkpoint for each expected chain and reconcile older copies."""
    policy = Path(policy)
    raw = policy.read_bytes()
    spec = _StopPolicy.model_validate_json(raw)
    runs = {}
    for chain_name, member in spec.chains.items():
        for copy in member.copies:
            if isinstance(copy.record, _NativeStages):
                if runs.setdefault(copy.record.run_id, chain_name) != chain_name:
                    raise ValueError("same native run occurs under two chain identities")
    chains = {
        name: _chain_status(policy.parent, name, member, spec)
        for name, member in spec.chains.items()
    }
    used = sum(v["evaluated"] for v in chains.values())
    states = {v["status"] for v in chains.values()}
    missing = states & {"missing_first_stage", "missing_owner"}
    if "conflicting_history" in states:
        verdict = "hold_ownership"
    elif used >= spec.evaluation_budget:
        verdict = "hold_missing" if missing and spec.at_budget == "hold_missing" else "stop_budget"
        if verdict == "stop_budget" and (missing or "interrupted_stage" in states):
            verdict = "stop_budget_partial"
    elif missing:
        verdict = "hold_missing"
    elif "interrupted_stage" in states:
        verdict = "resume_or_reconcile"
    else:
        verdict = "stop_plateau" if states == {"plateau"} else "continue"
    return {
        "campaign": spec.campaign,
        "policy_sha256": hashlib.sha256(raw).hexdigest(),
        "decision": verdict,
        "metric": spec.metric,
        "unit": spec.unit,
        "direction": spec.direction,
        "resolution": spec.resolution,
        "window": spec.window,
        "evaluation_budget": spec.evaluation_budget,
        "evaluated": used,
        "chains": chains,
    }


class _Gate(_Record):
    unit: Text
    comparison: Literal["gt", "ge", "lt", "le"]
    limit: Number


class _Reading(_Record):
    unit: Text
    lower: Number
    upper: Number

    @model_validator(mode="after")
    def _ordered(self):
        if self.lower > self.upper:
            raise ValueError("reversed interval")
        return self


class _Evidence(_Record):
    baseline: Text
    design: Text
    method: Text
    conditions: Text
    readings: dict[Text, _Reading]


class _MethodInputs(_Record):
    brief: _Source
    registry: _Source


class _CandidateStudy(_Record):
    packet: _Source
    candidate_references: dict[Text, Text]


class _Candidate(_Record):
    design: Text
    stage1: _Source | None = None
    stage2: _Source | None = None
    qualification: _CandidateStudy | None = None


# Pin the gate roster, inequalities, candidate identities and exact extractor outputs.
V18_CONTRACT_SHA256 = "08a6c06769ac099120f7fa48759d02950674b062a7b87ab47150b592639697ec"


class _Verification(_Record):
    schema_version: Literal["1"]
    campaign: Text
    baseline: Text
    conditions: Text
    stage1_method: Text
    stage2_method: Text
    stage1_gates: Annotated[dict[Text, _Gate], Field(min_length=1)]
    stage2_gates: Annotated[dict[Text, _Gate], Field(min_length=1)]
    candidates: Annotated[dict[Text, _Candidate], Field(min_length=1)]
    # The archive adapter recalculates both drag gates directly from the raw paired forces.
    v18_observations: _Source | None = None
    method_inputs: _MethodInputs | None = None


class _FinalistRoster(_Record):
    """Select a bounded finalist pool under the same frozen verification contract."""

    schema_version: Literal["kayakgen.finalist-roster/1"]
    contract: _Source
    entrants: Annotated[list[Text], Field(min_length=1)]
    basis: Text


def _verify_stage(evidence, spec, design, method, gates):
    if (evidence.baseline, evidence.design, evidence.method, evidence.conditions) != (
        spec.baseline,
        design,
        method,
        spec.conditions,
    ):
        raise ValueError("finalist evidence refers to another baseline, design, method or scope")
    if evidence.readings.keys() - gates.keys():
        raise ValueError("undeclared finalist gate in evidence")
    failures = []
    for name, gate in gates.items():
        reading = evidence.readings.get(name)
        if reading is None:
            failures.append(f"{name}: missing reading")
            continue
        if reading.unit != gate.unit:
            raise ValueError(f"{name}: unit mismatch")
        passed = {
            "gt": reading.lower > gate.limit,
            "ge": reading.lower >= gate.limit,
            "lt": reading.upper < gate.limit,
            "le": reading.upper <= gate.limit,
        }
        if not passed[gate.comparison]:
            failures.append(f"{name}: interval misses limit")
    return failures


def _v18_stage_one(spec, root):
    source = spec.v18_observations
    if source is None:
        return {}
    source.read(root)
    data = replay_finalists(root / source.path)["v18"]
    if data["baseline_hash"] != spec.baseline or {
        k: row["design_hash"] for k, row in data["candidates"].items()
    } != {k: row.design for k, row in spec.candidates.items()}:
        raise ValueError("historical roster or baseline mismatch")
    if (
        spec.stage1_method != "v18 paired wave-field, wf60/wf80"
        or spec.conditions != "v18 gates 18, historical load and running-pose contract"
    ):
        raise ValueError("historical method or conditions mismatch")
    bar = data["bar"]
    expected = {
        "gain": _Gate(unit="N", comparison="lt", limit=-bar["drag_bar_N"]),
        "no_loss": _Gate(unit="N", comparison="le", limit=0),
    }
    if spec.stage1_gates != expected or any(c.stage1 for c in spec.candidates.values()):
        raise ValueError("historical stage one conflicts with the retained contract")
    result = {}
    for name, row in data["candidates"].items():
        readings = {}
        for key in expected:
            speed = bar[f"{key}_speed_kn"]
            at_speed = next(r for r in row["poses"]["running"] if r["speed_kn"] == speed)
            readings[key] = _Reading(unit="N", lower=at_speed["lower_N"], upper=at_speed["upper_N"])
        result[name] = _Evidence(
            baseline=spec.baseline,
            design=row["design_hash"],
            method=spec.stage1_method,
            conditions=spec.conditions,
            readings=readings,
        )
    return result


def _qualified_comparison(spec, candidate, outcomes, root):
    from kayakgen.eval.reference_registry import compare_references, inspect_reference
    from kayakgen.search.class_brief import ClassBrief
    from kayakgen.search.method_qualification import QualificationPacket, qualify_methods

    inputs, study = spec.method_inputs, candidate.qualification
    if inputs is None or study is None:
        return "gate_screen_only", ["missing hull-bound qualification"]
    brief = ClassBrief.model_validate_json(inputs.brief.read(root))
    packet = QualificationPacket.model_validate_json(study.packet.read(root))
    inputs.registry.read(root)
    registry = root / inputs.registry.path
    receipt = qualify_methods(brief, registry, packet)
    if receipt["holds"]:
        return "held", receipt["holds"]
    binding = {r.id: r for r in brief.requirements if r.kind in {"hard_limit", "target"}}
    if set(binding) != (spec.stage1_gates.keys() | spec.stage2_gates.keys()):
        raise ValueError("gate roster differs from the qualified brief")
    if set(binding) != study.candidate_references.keys():
        raise ValueError("missing or extra finalist reference for the qualified brief")
    holds = []
    if not any(req.kind == "target" for req in binding.values()):
        holds.append("brief has no qualified improvement target")
    fixture = False
    for row in packet.studies:
        if row.requirement_id not in binding:
            continue
        req = binding[row.requirement_id]
        baseline = inspect_reference(registry, row.reference_id, use="compare")
        comparison = compare_references(
            registry,
            row.reference_id,
            study.candidate_references[req.id],
            expected_baseline_binding=row.binding_sha256,
            expected_pose=baseline["conditions"]["pose"],
        )
        if (baseline["hull_design_hash"], comparison["candidate"]["hull_design_hash"]) != (
            spec.baseline,
            candidate.design,
        ):
            raise ValueError(
                "qualified references must bind the selected baseline and finalist hulls"
            )
        fixture |= "synthetic" in {baseline["source_kind"], comparison["candidate"]["source_kind"]}
        values = [
            d for d in comparison["deltas"] if (d["metric"], d["unit"]) == (req.metric, req.unit)
        ]
        if len(values) != 1 or values[0]["candidate"] != row.candidate_value:
            raise ValueError("finalist measurement differs from the qualified candidate value")
        for stage, gates, method in zip(
            outcomes,
            (spec.stage1_gates, spec.stage2_gates),
            (spec.stage1_method, spec.stage2_method),
            strict=True,
        ):
            if req.id not in gates:
                continue
            measurement = stage["readings"][req.id]
            if (
                method != row.method
                or spec.conditions != row.conditions
                or measurement["unit"] != row.unit
                or measurement["lower"] > row.candidate_value - row.max_error
                or measurement["upper"] < row.candidate_value + row.max_error
            ):
                raise ValueError(
                    "finalist interval, units, method or envelope differs from qualification"
                )
            if req.kind == "hard_limit":
                margin = req.acceptance_margin or 0.0
                if (req.minimum is not None and measurement["lower"] < req.minimum + margin) or (
                    req.maximum is not None and measurement["upper"] > req.maximum - margin
                ):
                    holds.append(f"{req.id}: finalist interval crosses binding margin")
            else:
                baseline_value = values[0]["baseline"]
                gain_bound = (
                    measurement["lower"] - baseline_value
                    if req.direction == "max"
                    else baseline_value - measurement["upper"]
                )
                if gain_bound <= row.max_error:
                    holds.append(f"{req.id}: intervals cannot resolve an improvement")
        if req.kind == "target":
            gain = values[0]["delta"] * (1 if req.direction == "max" else -1)
            if gain < row.detectable_change or gain <= 2 * row.max_error:
                holds.append(f"{req.id}: improvement unresolved at qualified resolution")
    return ("fixture_only" if fixture else "uncalibrated_comparative"), holds


def verify_finalists(contract: Path, *, stage: int = 2) -> dict:
    """Check both stages against every declared gate, retaining losses and skipped reasons."""
    if type(stage) is not int or stage not in (1, 2):
        raise ValueError("stage must be 1 or 2")
    contract = Path(contract)
    raw = contract.read_bytes()
    selection = TypeAdapter(_Verification | _FinalistRoster).validate_json(raw)
    roster = None
    if isinstance(selection, _FinalistRoster):
        roster = selection
        raw = roster.contract.read(contract.parent)
        contract = contract.parent / roster.contract.path
        spec = _Verification.model_validate_json(raw)
        if (
            len(set(roster.entrants)) != len(roster.entrants)
            or set(roster.entrants) - spec.candidates.keys()
        ):
            raise ValueError("finalist roster contains duplicate or unknown entrants")
    else:
        spec = selection
    designs = {r.design for r in spec.candidates.values()}
    if spec.baseline in designs or len(designs) != len(spec.candidates):
        raise ValueError("finalist design duplicated or identical to baseline")
    if spec.v18_observations and hashlib.sha256(raw).hexdigest() != V18_CONTRACT_SHA256:
        raise ValueError("changed historical verification contract or stage-two source pins")
    historical = _v18_stage_one(spec, contract.parent)
    rows = {}
    for name, candidate in spec.candidates.items():
        if roster and name not in roster.entrants:
            continue
        outcomes = []
        for index in (1, 2):
            source = candidate.stage1 if index == 1 else candidate.stage2
            evidence = historical.get(name) if index == 1 else None
            if index > stage:
                outcomes.append({"status": "skipped", "reason": "stage not requested"})
            elif outcomes and outcomes[0]["status"] != "passed":
                outcomes.append({"status": "skipped", "reason": "first stage did not pass"})
            elif evidence is None and source is None:
                outcomes.append({"status": "held", "reason": "missing verification evidence"})
            else:
                if evidence is None:
                    evidence = _Evidence.model_validate_json(source.read(contract.parent))
                method = spec.stage1_method if index == 1 else spec.stage2_method
                gates = spec.stage1_gates if index == 1 else spec.stage2_gates
                failures = _verify_stage(evidence, spec, candidate.design, method, gates)
                outcomes.append(
                    {
                        "status": "held" if failures else "passed",
                        "reasons": failures,
                        "source_sha256": (source or spec.v18_observations).sha256,
                        "readings": evidence.model_dump()["readings"],
                    }
                )
        passed = all(outcome["status"] == "passed" for outcome in outcomes)
        qualification, holds = "incomplete_gates", []
        if passed:
            if name in historical:
                qualification = "historical_v18"
            else:
                qualification, holds = _qualified_comparison(
                    spec, candidate, outcomes, contract.parent
                )
        rows[name] = {
            "design": candidate.design,
            "stages": outcomes,
            "qualification": qualification,
            "holds": holds,
            "eligible": passed and not holds,
        }
    return {
        "campaign": spec.campaign,
        "baseline": spec.baseline,
        "conditions": spec.conditions,
        "contract_sha256": hashlib.sha256(raw).hexdigest(),
        "selection": roster.model_dump() if roster else None,
        "candidates": rows,
        "eligible": [name for name, row in rows.items() if row["eligible"]],
    }
