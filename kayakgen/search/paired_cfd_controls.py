"""Historical diagnostic precision for paired, free-surface CFD."""

import hashlib
import json
from pathlib import Path
from statistics import fmean

from pydantic import BaseModel, ConfigDict, Field

from kayakgen.eval.reference_registry import Digest, Number, Text


class _Window(BaseModel):
    model_config = ConfigDict(extra="forbid")
    speed: Text
    case: Text
    end_step: int
    pitch: Number
    drag: Number
    drift: Number
    vert: Number
    jump: Number = Field(ge=0)


class _Blocks(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Successive full-hull 100-step means for steps 4301 through 4900.
    drag_N: list[Number] = Field(min_length=6, max_length=6)
    vertical_N: list[Number] = Field(min_length=6, max_length=6)
    pitch_Nm: list[Number] = Field(min_length=6, max_length=6)


class _Archive(BaseModel):
    model_config = ConfigDict(extra="forbid")
    null_windows: list[_Window] = Field(min_length=1)
    near_twins: dict[str, _Blocks]
    sources: dict[Text, Digest] = Field(min_length=1)


def _flags(drag, drift, vert, pitch, jump):
    return [
        name
        for name, value, limit in (
            ("drag", drag, 0.25),
            ("drag drift", abs(drift), 0.15),
            ("vertical drift", abs(vert), 4.0),
            ("pitch drift", abs(pitch), 2.5),
            ("block jump", jump, 0.30),
        )
        if value > limit
    ]


def replay_paired_cfd(path: Path) -> dict:
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != "bce628ef766841c6c0e9f9860d1f6e36c1036e37d1e34ad4c424e330a365b05a":
        raise ValueError("historical CFD extract digest mismatch")
    data = _Archive.model_validate(json.loads(raw))
    identifiers = {(w.speed, w.case, w.end_step) for w in data.null_windows}
    if len(identifiers) != len(data.null_windows):
        raise ValueError("duplicate null window")
    if set(data.near_twins) != {"baseline", "iter036_cand003", "iter038_cand009"}:
        raise ValueError("historical CFD replay requires both near twins and their reference")
    nulls = [
        {
            "speed": w.speed,
            "case": w.case,
            "end_step": w.end_step,
            "flags": _flags(w.drag, w.drift, w.vert, w.pitch, w.jump),
        }
        for w in data.null_windows
    ]
    base = data.near_twins["baseline"]
    near_twins = {}
    for name, case in data.near_twins.items():
        if name == "baseline":
            continue
        differences = [
            [a - b for a, b in zip(getattr(case, key), getattr(base, key), strict=True)]
            for key in ("drag_N", "vertical_N", "pitch_Nm")
        ]
        drift, vert, pitch = (fmean(v[3:]) - fmean(v[:3]) for v in differences)
        drag = fmean(differences[0])
        jump = max(
            abs(right - left)
            for left, right in zip(differences[0][:-1], differences[0][1:], strict=True)
        )
        near_twins[name] = {
            "drag_delta_N": drag,
            "drag_drift_N": drift,
            "vertical_drift_N": vert,
            "pitch_drift_Nm": pitch,
            "largest_block_jump_N": jump,
            "flags": _flags(drag, drift, vert, pitch, jump),
        }
    return {
        "permitted_use": "report_only",
        "extract_sha256": digest,
        "window_count": len(nulls),
        "flagged_null_windows": sum(bool(w["flags"]) for w in nulls),
        "null_windows": nulls,
        "near_twins_5p5kn": near_twins,
        "overlapping_windows": True,
        "discrimination_bound_N": None,
        "source_sha256": data.sources,
    }
