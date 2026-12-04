"""Freeze just the files consumed by a selected finalist and construction profile."""

import hashlib
import json
from pathlib import PurePosixPath
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from kayakgen.eval.reference_registry import Digest, Text
from kayakgen.model.hull import Hull
from kayakgen.search.campaign_finalists import verify_finalists
from kayakgen.search.class_brief import ClassBrief, compile_class_brief


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class File(Input):
    path: Text
    sha256: Digest

    def read(self, base):
        raw = (base / self.path).read_bytes()
        if hashlib.sha256(raw).hexdigest() != self.sha256:
            raise ValueError(f"input digest mismatch: {self.path}")
        return raw


class Verification(Input):
    root: Text
    contract: File
    entrant: Text


class ReleaseSpec(Input):
    schema_version: Literal["hull-release-input/1"]
    edition: Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")]
    profile: Literal["computed_composite"]
    shell_state: Literal["untrimmed_preform", "finished_closed_shell", "finished_trimmed_shell"]
    design: File
    baseline: File
    verification: Verification
    tooling: File
    laminate: File
    license: File
    construction_brief: File | None = None
    drawing_units: Literal["m", "mm"] = "m"
    stations: int = Field(default=32, strict=True, ge=3, le=500)
    private_identifier_sha256: list[Digest] = Field(default_factory=list)


def write_json(path, data):
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )


def member(path):
    if not isinstance(path, str) or not re.fullmatch(r"[A-Za-z0-9_.+/-]+", path):
        raise ValueError(f"invalid release member {path!r}")
    rel = PurePosixPath(path)
    if rel.is_absolute() or ".." in rel.parts or str(rel) != path or path in {"", "."}:
        raise ValueError(f"invalid release member {path!r}")
    return path


def _copy_finalist(verification, spec_dir, destination):
    root = (spec_dir / verification.root).resolve()
    copied = {}

    def take(ref, base):
        if PurePosixPath(ref["path"]).is_absolute():
            raise ValueError("finalist evidence requires portable relative paths")
        source = (base / ref["path"]).resolve()
        if not source.is_relative_to(root):
            raise ValueError("finalist input escapes declared evidence root")
        name = member(source.relative_to(root).as_posix())
        raw = source.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if sha != ref["sha256"]:
            raise ValueError(f"finalist source digest mismatch: {name}")
        if name in copied and copied[name] != sha:
            raise ValueError(f"finalist source changed: {name}")
        if name not in copied:
            out = destination / name
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(raw)
            copied[name] = sha
        return source, raw

    path, raw = take(verification.contract.model_dump(), root)
    contract = json.loads(raw)
    if contract["schema_version"] == "kayakgen.finalist-roster/1":
        path, raw = take(contract["contract"], path.parent)
        contract = json.loads(raw)
    base = path.parent
    if ref := contract.get("v18_observations"):
        take(ref, base)
    if methods := contract.get("method_inputs"):
        take(methods["brief"], base)
        registry, raw = take(methods["registry"], base)
        for reference in json.loads(raw)["references"]:
            take(reference["source"], registry.parent)
            if reference.get("hull"):
                take(reference["hull"], registry.parent)
    for row in contract["candidates"].values():
        for stage in ("stage1", "stage2"):
            if row.get(stage):
                take(row[stage], base)
        if row.get("qualification"):
            take(row["qualification"]["packet"], base)


def material_evidence(profile, source, destination=None):
    names = set()

    def take(ref):
        name = member(ref["file"])
        if name == "profile.json":
            raise ValueError("material evidence collides with profile")
        path = (source / name).resolve()
        if not path.is_relative_to(source.resolve()):
            raise ValueError("material evidence escapes profile directory")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != ref["sha256"]:
            raise ValueError(f"material evidence digest mismatch: {name}")
        names.add(name)
        if destination is not None:
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return data

    for key in ("materials", "shop"):
        take(profile[key])
    if ref := profile.get("structural_record"):
        record = json.loads(take(ref))
        take(record["independent_review"])
        take(record["coupon_joint_or_component"])
        for case in record["cases"]:
            take(case["calculation"])
            take(case["allowables"])
    if ref := profile.get("physical_record"):
        record = json.loads(take(ref))
        for key in ("tool_inspection", "demolding_trial", "coupon_or_component_test", "weigh_in"):
            if record.get(key):
                take(record[key])
    return names


def freeze_inputs(spec_path, root):
    spec = ReleaseSpec.model_validate_json(spec_path.read_bytes())
    data = spec.model_dump(mode="json")
    inputs = root / "inputs"
    inputs.mkdir()
    destinations = {
        "design": "design.hull.json",
        "baseline": "baseline.hull.json",
        "tooling": "tool-profile.json",
        "laminate": "laminate/profile.json",
        "license": "LICENSE.txt",
    }
    if spec.construction_brief:
        destinations["construction_brief"] = "construction-brief.json"
    for role, filename in destinations.items():
        raw = getattr(spec, role).read(spec_path.parent)
        if role == "license" and not raw.decode("utf-8").strip():
            raise ValueError("empty design license")
        target = inputs / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        if role == "laminate":
            material_evidence(
                json.loads(raw), (spec_path.parent / spec.laminate.path).parent, target.parent
            )
        data[role]["path"] = f"inputs/{filename}"
    member(spec.verification.contract.path)
    _copy_finalist(spec.verification, spec_path.parent, root / "evidence")
    data["verification"]["root"] = "evidence"
    write_json(root / "release.json", data)
    return ReleaseSpec.model_validate(data)


def selection(root, spec):
    ref = spec.verification
    source_root = root / ref.root
    raw = ref.contract.read(source_root)
    path = source_root / ref.contract.path
    contract = json.loads(raw)
    if contract["schema_version"] == "kayakgen.finalist-roster/1":
        parent = File.model_validate(contract["contract"])
        contract = json.loads(parent.read(path.parent))
        path = path.parent / parent.path
    report = verify_finalists(source_root / ref.contract.path)
    if ref.entrant not in report["eligible"]:
        raise ValueError(f"selected finalist has incomplete or failed gates: {ref.entrant}")
    hull = Hull.model_validate_json(spec.design.read(root))
    baseline = Hull.model_validate_json(spec.baseline.read(root))
    selected = report["candidates"][ref.entrant]
    if selected["design"] != hull.design_hash() or report["baseline"] != baseline.design_hash():
        raise ValueError("finalist or baseline physical design identity mismatch")
    if contract.get("v18_observations"):
        archive = json.loads(File.model_validate(contract["v18_observations"]).read(path.parent))[
            "v18"
        ]
        row = archive["candidates"][ref.entrant]
        if (row["hull_sha256"], archive["baseline_hull_sha256"]) != (
            spec.design.sha256,
            spec.baseline.sha256,
        ):
            raise ValueError(
                "historical selected hull or baseline file differs from retained source"
            )
        if not spec.construction_brief:
            raise ValueError(
                "historical total load requires a separately bound construction class brief"
            )
        brief_record = ClassBrief.model_validate_json(spec.construction_brief.read(root))
        historical_load_lb = archive["load_lb"]
    else:
        if spec.construction_brief:
            raise ValueError("native finalist already binds its construction class brief")
        historical_load_lb = None
        methods = contract["method_inputs"]
        registry_ref = File.model_validate(methods["registry"])
        registry = json.loads(registry_ref.read(path.parent))
        refs = {r["reference_id"]: r for r in registry["references"]}
        selected_inputs = contract["candidates"][ref.entrant]["qualification"]
        packet = json.loads(File.model_validate(selected_inputs["packet"]).read(path.parent))
        for study in packet["studies"]:
            key = study["requirement_id"]
            if key not in selected_inputs["candidate_references"]:
                continue
            candidate_ref = refs[selected_inputs["candidate_references"][key]]
            baseline_ref = refs[study["reference_id"]]
            if (candidate_ref.get("hull") or {}).get("sha256") != spec.design.sha256 or (
                baseline_ref.get("hull") or {}
            ).get("sha256") != spec.baseline.sha256:
                raise ValueError("hull file bytes differ from the qualified registry sources")
        brief_record = ClassBrief.model_validate_json(
            File.model_validate(contract["method_inputs"]["brief"]).read(path.parent)
        )
    if brief_record.load_case is None:
        raise ValueError("class brief lacks a release load")
    brief = brief_record.model_dump(mode="json")
    load, brief_sha = brief_record.load_case, compile_class_brief(brief_record).brief_sha256
    scope = dict(
        brief_name=brief["name"],
        brief_revision=brief["revision"],
        brief_sha256=brief_sha,
        load=load.model_dump(mode="json"),
        qualification=selected["qualification"],
        conditions=report["conditions"],
        entrant=ref.entrant,
        geometry_basis="kayakgen Hull exterior in its design datum",
        historical_boat_sculpting_included=False,
        historical_comparison_total_lb=historical_load_lb,
        historical_tier0=(
            {
                "source": "kayak-10-9@228457c:rsi/evaluator.py",
                "source_git_blob": "fdacf36b7544b57d99ec69f75c2174949b181e56",
                "bare_hull_target_kg": 13.6,
                "kg_above_keel_m": 0.25,
                "seawater_density_kg_m3": 1025,
                "scope": "Tier 0 bookkeeping uses the design total less 13.6 kg as paddler mass. The historical panel operation computes hull-specific longitudinal centres of gravity.",
            }
            if historical_load_lb is not None
            else None
        ),
        load_basis=(
            "Separately declared construction load. Historical finalist observations establish total weight only."
            if historical_load_lb is not None
            else "Operating load from the qualified class brief."
        ),
    )
    return hull, baseline, report, scope
