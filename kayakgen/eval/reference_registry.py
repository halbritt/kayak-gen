"""Source-bound, uncalibrated reference comparisons (RFC 0092).

A registry describes sealed local files. Comparisons replay the numeric inputs from
those files. Station coordinates are converted to physical metres in the declared
common datum before selecting a width. Running-pose inputs retain each hull's own
solved sinkage and trim under the same declared method, load and speed.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

from kayakgen.eval.calibration.rights import RightsChecklist
from kayakgen.eval.contract import LoadCaseSnapshot
from kayakgen.model.hull import Hull
from kayakgen.services.identity import record_hash

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Axis = Literal["x", "-x", "y", "-y", "z", "-z"]
Number = Annotated[float, Field(strict=True, allow_inf_nan=False)]
Point = tuple[Number, Number, Number]
Use = Literal["describe", "compare", "redistribute"]
Pose = Literal["fixed", "running"]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Artifact(_Record):
    path: Text
    sha256: Digest

    def read(self, root: Path) -> bytes:
        path = Path(self.path)
        if path.is_absolute() or not (root / path).resolve().is_relative_to(root):
            raise ValueError("reference artifact must be inside the registry directory")
        data = (root / path).read_bytes()
        if hashlib.sha256(data).hexdigest() != self.sha256:
            raise ValueError(f"reference digest mismatch: {self.path}")
        return data


class ReferenceFrame(_Record):
    """Each source axis maps to a signed canonical axis. Translation is applied last."""

    datum: Text  # physical origin of the common frame, including station zero
    unit: Literal["m", "cm", "mm"]
    axes: tuple[Axis, Axis, Axis]
    scale: Number = Field(gt=0)  # model-to-full-size linear ratio
    origin_m: Point  # position of source (0,0,0) in the common frame

    @model_validator(mode="after")
    def distinct_axes(self) -> ReferenceFrame:
        if {axis.lstrip("-") for axis in self.axes} != set("xyz"):
            raise ValueError("source axes must map to three distinct canonical axes")
        return self

    def to_metres(self, point: Point) -> Point:
        factor = {"m": 1.0, "cm": 0.01, "mm": 0.001}[self.unit] * self.scale
        canonical = list(self.origin_m)
        for value, axis in zip(point, self.axes, strict=True):
            i = "xyz".index(axis[-1])
            canonical[i] += (-value if axis.startswith("-") else value) * factor
        if not all(math.isfinite(v) for v in canonical):
            raise ValueError("coordinate transform produced a non-finite value")
        return canonical[0], canonical[1], canonical[2]


class ReferenceConditions(_Record):
    pose: Pose
    load: LoadCaseSnapshot
    speed_knots: Number = Field(ge=0)
    sinkage_m: Number
    trim_deg: Number
    method: Text  # includes method version and settings controlling the reading

    @model_validator(mode="after")
    def physical_conditions(self) -> ReferenceConditions:
        mass_fields = {"paddler_mass_kg", "hull_mass_kg", "cargo_mass_kg"}
        if not self.load.components and not mass_fields.issubset(self.load.model_fields_set):
            raise ValueError("reference load must explicitly declare the carried masses")
        if not math.isfinite(self.load.total_mass_kg) or self.load.total_mass_kg <= 0:
            raise ValueError("reference load must have positive total mass")
        if self.pose == "running" and self.speed_knots <= 0:
            raise ValueError("running pose needs a positive speed")
        return self

    def comparison_inputs(self) -> dict:
        omit = {"sinkage_m", "trim_deg"} if self.pose == "running" else set()
        return self.model_dump(mode="json", exclude=omit)


class Reference(_Record):
    reference_id: Text
    source_kind: Literal["measured", "modeled", "derived_mesh", "synthetic"]
    origin: Text | None = None
    limitations: tuple[Text, ...] = ()
    source: Artifact
    format: Literal["section_points", "scalar_readings", "opaque"]
    frame: ReferenceFrame | None = None
    conditions: ReferenceConditions | None = None
    rights: RightsChecklist | None = None
    comparison_permitted: StrictBool = False
    hull: Artifact | None = None  # optional native Hull record used by this reading


class ReferenceRegistry(_Record):
    schema_version: Literal["1"]
    references: tuple[Reference, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_ids(self) -> ReferenceRegistry:
        if len({entry.reference_id for entry in self.references}) != len(self.references):
            raise ValueError("duplicate reference ID")
        return self

    def lookup(self, reference_id: str) -> Reference:
        for entry in self.references:
            if entry.reference_id == reference_id:
                return entry
        raise ValueError(f"unknown reference ID: {reference_id}")


class _Sections(_Record):
    points: tuple[Point, ...] = Field(min_length=1)


class _Reading(_Record):
    metric: Text
    unit: Text
    value: Number


class _Scalars(_Record):
    readings: tuple[_Reading, ...] = Field(min_length=1)


def _replay(entry: Reference, raw: bytes) -> tuple[str, list[dict]]:
    if entry.format == "section_points":
        assert entry.frame is not None
        canonical = sorted(
            entry.frame.to_metres(p) for p in _Sections.model_validate_json(raw).points
        )
        ordinates: dict[float, list[float]] = {}
        for x, y, _ in canonical:
            ordinates.setdefault(x, []).append(y)
        if any(len(ys) < 2 for ys in ordinates.values()):
            raise ValueError("each reference station needs at least two section points")
        rows = [
            {"station_m": x, "metric": "section_width", "unit": "m", "value": max(ys) - min(ys)}
            for x, ys in ordinates.items()
        ]
        if any(not math.isfinite(row["value"]) for row in rows):
            raise ValueError("non-finite section width")
        return record_hash({"points_m": canonical}), rows

    readings = sorted(_Scalars.model_validate_json(raw).readings, key=lambda r: r.metric)
    if len({r.metric for r in readings}) != len(readings):
        raise ValueError("duplicate reference metric")
    rows = [r.model_dump(mode="json") for r in readings]
    return record_hash({"readings": rows}), rows


def _inspect(entry: Reference, root: Path, use: Use) -> dict:
    if use not in ("describe", "compare", "redistribute"):
        raise ValueError(f"unsupported reference use: {use}")
    raw = entry.source.read(root)
    hull = Hull.model_validate_json(entry.hull.read(root)) if entry.hull else None
    missing = []
    if entry.origin is None:
        missing.append("reference origin is unknown")
    if entry.rights is None:
        missing.append("source rights are unknown")
    compare_holds = list(missing)
    if not entry.comparison_permitted:
        compare_holds.append("comparative use is undeclared or forbidden")
    if entry.frame is None or entry.conditions is None:
        compare_holds.append("comparison needs a declared frame and operating conditions")
    if entry.format == "opaque":
        compare_holds.append("opaque files have no supported numerical replay")
    release_holds = list(missing)
    if entry.rights and not entry.rights.redistribution_authorized:
        release_holds.append("source redistribution is forbidden")
    holds = {"describe": [], "compare": compare_holds, "redistribute": release_holds}[use]
    if holds:
        raise ValueError("; ".join(holds))
    result = {
        "reference_id": entry.reference_id,
        "source_kind": entry.source_kind,
        "origin": entry.origin,
        "source_sha256": entry.source.sha256,
        "format": entry.format,
        "limitations": list(entry.limitations),
        "calibrated_prediction": False,
        "comparison_holds": compare_holds,
        "redistribution_holds": release_holds,
        "rights": entry.rights.model_dump(mode="json") if entry.rights else None,
        "frame": entry.frame.model_dump(mode="json") if entry.frame else None,
        "conditions": entry.conditions.model_dump(mode="json") if entry.conditions else None,
        "hull_design_hash": hull.design_hash() if hull else None,
        "hull_sha256": entry.hull.sha256 if entry.hull else None,
    }
    if use == "compare":
        transformed, readings = _replay(entry, raw)
        result["transformed_sha256"] = transformed
        result["readings"] = readings
        # The same bytes can support different interpretations of station zero or pose.
        result["binding_sha256"] = record_hash(
            {
                "schema_version": "1",
                "record": entry.model_dump(mode="json"),
                "transformed_sha256": transformed,
            }
        )
    return result


def inspect_reference(registry_path: Path, reference_id: str, *, use: Use = "describe") -> dict:
    """Check a selected source file and, for comparative use, replay its exact readings."""
    path = Path(registry_path).resolve()
    registry = ReferenceRegistry.model_validate_json(path.read_bytes())
    return _inspect(registry.lookup(reference_id), path.parent, use)


def compare_references(
    registry_path: Path,
    baseline_id: str,
    candidate_id: str,
    *,
    expected_baseline_binding: str,
    expected_pose: Pose,
) -> dict:
    """Recompute matched numeric deltas with a caller-pinned reference and pose convention."""
    path = Path(registry_path).resolve()
    registry = ReferenceRegistry.model_validate_json(path.read_bytes())
    base = registry.lookup(baseline_id)
    candidate = registry.lookup(candidate_id)
    baseline = _inspect(base, path.parent, "compare")
    current = _inspect(candidate, path.parent, "compare")
    if baseline["binding_sha256"] != expected_baseline_binding:
        raise ValueError("baseline binding differs from the selected baseline")
    assert base.frame and candidate.frame and base.conditions and candidate.conditions
    if base.format != candidate.format or base.frame.datum != candidate.frame.datum:
        raise ValueError("incompatible measurement format or station datum")
    if base.format == "scalar_readings" and base.frame != candidate.frame:
        raise ValueError("scalar readings require the same frame; no scalar transform is defined")
    if base.conditions.pose != expected_pose or candidate.conditions.pose != expected_pose:
        raise ValueError("reference pose differs from the requested measurement frame")
    if base.conditions.comparison_inputs() != candidate.conditions.comparison_inputs():
        raise ValueError("incompatible reference load, speed, pose or method")
    if len(baseline["readings"]) != len(current["readings"]):
        raise ValueError("reference station or metric coverage differs")
    deltas = []
    for left, right in zip(baseline["readings"], current["readings"], strict=True):
        keys = {k: v for k, v in left.items() if k != "value"}
        if any(right.get(k) != v for k, v in keys.items()):
            raise ValueError("unmatched reference station, metric or unit")
        delta = right["value"] - left["value"]
        if not math.isfinite(delta):
            raise ValueError("non-finite reference delta")
        deltas.append(
            {**keys, "baseline": left["value"], "candidate": right["value"], "delta": delta}
        )
    return {"baseline": baseline, "candidate": current, "deltas": deltas}
