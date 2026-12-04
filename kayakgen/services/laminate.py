"""Reconcile the construction schedule, shell geometry, operating load and process evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from pydantic import Field

from kayakgen.eval.contract import LoadCase, LongitudinalLoadComponent
from kayakgen.eval.stability.operating_equilibrium import (
    OperatingEquilibriumOptions,
    evaluate_fixed_body_equilibrium,
)
from kayakgen.model.hull import Hull
from kayakgen.services.construction_survey import Positive, SurveyInput, Text
from kayakgen.services.laminate_geometry import deck_trim_points, interior, sample_shell
from kayakgen.services.laminate_profile import (
    Catalog,
    Evidence,
    Material,
    Profile,
    Shop,
    ToolCapability,
    bound_evidence,
)


def panel_account(
    area_m2: float,
    material: Material,
    count: int,
    waste_fraction: float,
    *,
    pretrim_area_m2: float | None = None,
) -> dict:
    """One ply group on a known area. Dry feedstock and cured installed mass use separate bases."""
    if (
        not np.isfinite([area_m2, waste_fraction]).all()
        or min(area_m2, waste_fraction) < 0
        or count < 1
    ):
        raise ValueError("invalid panel area, count or waste allowance")
    area = area_m2 * count
    blank = area if pretrim_area_m2 is None else pretrim_area_m2 * count
    if not np.isfinite(blank) or blank < area - 1e-10:
        raise ValueError("pretrim area must cover the installed area")
    order_area = blank * (1 + waste_fraction)
    installed = material.installed_areal_mass()
    purchased = material.purchased_areal_mass_kg_m2
    retained_resin = liquid_resin = None
    if material.mass_basis == "dry_fiber" and material.areal_mass_kg_m2 is not None:
        purchased = purchased or material.areal_mass_kg_m2
        if material.cured_resin_to_fiber_mass_ratio is not None:
            retained_resin = area * np.multiply(
                material.areal_mass_kg_m2, material.cured_resin_to_fiber_mass_ratio
            )
            if material.liquid_resin_to_cured_mass_ratio is not None:
                liquid_resin = (
                    blank
                    * np.multiply(
                        material.areal_mass_kg_m2, material.cured_resin_to_fiber_mass_ratio
                    )
                    * material.liquid_resin_to_cured_mass_ratio
                )
    return {
        "single_coverage_area_m2": area_m2,
        "installed_ply_area_m2": area,
        "purchased_area_m2": order_area,
        "offcut_area_m2": order_area - blank,
        "postcure_trim_area_m2": blank - area,
        "purchased_sheet_mass_kg": None
        if purchased is None
        else np.multiply(purchased, order_area).tolist(),
        "installed_resin_mass_kg": None if retained_resin is None else retained_resin.tolist(),
        "purchased_liquid_resin_mass_kg": None if liquid_resin is None else liquid_resin.tolist(),
        "installed_mass_kg": None if installed is None else (installed * area).tolist(),
        "stack_mm": None
        if material.thickness_mm is None
        else np.multiply(material.thickness_mm, count).tolist(),
    }


def _mass_schedule(shell, profile, catalog):
    cutout = shell.mask(profile.cutouts)
    included = np.zeros_like(cutout)
    thickness = np.zeros((*shell.areas.shape, 2))
    schedule, masses, holds = [], [], []
    missing_mass = list(profile.outstanding_mass_items)
    for layer in profile.layers:
        material = catalog.materials.get(layer.material)
        if material is None:
            raise ValueError(f"no material record for layer {layer.id}: {layer.material}")
        mask = shell.mask(layer.coverage) & ~cutout
        included |= mask
        area = float(shell.areas[mask].sum())
        row = panel_account(
            area,
            material,
            layer.count,
            layer.cut_waste_fraction,
            pretrim_area_m2=float(shell.pretrim_areas[mask].sum()),
        )
        if area <= 0:
            holds.append(f"{layer.id}: placement covers no exterior area after cutting")
            cg = None
        else:
            cg = shell.moments[mask].sum(axis=0) / area
        if row["installed_mass_kg"] is None:
            missing_mass.append(layer.id)
        elif cg is not None:
            masses.append((np.array(row["installed_mass_kg"]), cg))
        if row["stack_mm"] is None:
            thickness[mask] = np.nan
            holds.append(f"{layer.id}: missing cured thickness")
        else:
            thickness[mask] += row["stack_mm"]
        schedule.append(
            {
                **layer.model_dump(),
                **row,
                "material_kind": material.kind,
                "cg_xyz_m": None if cg is None else cg.tolist(),
            }
        )
    uncovered = float(shell.areas[~included & ~cutout].sum())
    if uncovered > 1e-12:
        missing_mass.append("uncovered shell outside declared openings")
    parts = [part.model_dump() for part in profile.assembly_parts]
    for part in profile.assembly_parts:
        masses.append((np.array(part.installed_mass_kg), np.array(part.cg_xyz_m)))
    known_mass = np.sum([m for m, _ in masses], axis=0) if masses else np.zeros(2)
    total = None if missing_mass else known_mass.tolist()
    cg = None
    if total and np.mean(total) > 0:
        cg = np.sum([mass.mean() * center for mass, center in masses], axis=0) / np.mean(total)
    holds.extend(f"unresolved installed mass: {name}" for name in missing_mass)
    accounting = {
        "installed_mass_kg": total,
        "known_installed_mass_kg": known_mass.tolist(),
        "nominal_cg_xyz_m": None if cg is None else cg.tolist(),
        "cg_method": "thin-shell area centroids on the finished exterior; nominal material properties",
        "weighing_configuration": profile.weighing_configuration,
        "omissions": profile.omissions,
        "outstanding_mass_items": missing_mass,
        "pretrim_area_m2": float(shell.pretrim_areas.sum()),
        "postcure_opening_area_m2": float((shell.pretrim_areas - shell.areas).sum()),
        "modeled_area_m2": float(shell.areas.sum()),
        "opening_area_m2": float(shell.areas[cutout].sum()),
        "uncovered_area_m2": uncovered,
        "assembly_parts": parts,
    }
    return schedule, accounting, thickness, cutout, holds


def _process(profile, catalog, shop, capability):
    cure = profile.cure
    holds = []
    if not shop.temperature_c[0] <= cure.temperature_c <= shop.temperature_c[1]:
        holds.append("cure temperature outside shop range")
    if (
        cure.minutes > shop.max_minutes
        or not shop.pressure_kpa[0] <= cure.pressure_kpa <= shop.pressure_kpa[1]
    ):
        holds.append("required cure dwell or pressure outside shop capability")
    if capability is None:
        holds.append("tool capability evidence missing")
    else:
        if capability.max_cure_temperature_c < cure.temperature_c:
            holds.append("cure exceeds tool temperature rating")
        if capability.dimensional_tolerance_mm > cure.required_tool_tolerance_mm:
            holds.append("tool dimensional capability exceeds required tolerance")
    for key in sorted({layer.material for layer in profile.layers}):
        material = catalog.materials[key]
        for attr, setting in (
            ("cure_temperature_c", cure.temperature_c),
            ("cure_minutes", cure.minutes),
            ("pressure_kpa", cure.pressure_kpa),
        ):
            window = getattr(material, attr)
            if window is None or not window[0] <= setting <= window[1]:
                holds.append(f"{key}: cure condition {attr} missing or outside material window")
    return holds


def _load_feedback(hull, profile, parts, shell):
    old = profile.operating_load_case
    if parts["installed_mass_kg"] is None or parts["nominal_cg_xyz_m"] is None:
        return {
            "status": "unknown",
            "reason": "incomplete installed mass or center of gravity",
            "requires_comparison_reverification": True,
        }
    center = parts["nominal_cg_xyz_m"]
    mass = float(np.mean(parts["installed_mass_kg"]))
    keel = float(shell.rings[:, :, 2].min())
    replacement = LongitudinalLoadComponent(
        name=profile.replace_component,
        mass_kg=mass,
        x_m=center[0],
        kg_above_keel_m=center[2] - keel,
    )
    components = [
        replacement if c.name == profile.replace_component else c
        for c in old.normalized_components(hull.draft_m)
    ]
    new = LoadCase.model_validate(
        {
            **old.model_dump(),
            "hull_mass_kg": mass,
            "components": [c.model_dump() for c in components],
        }
    )
    stability = evaluate_fixed_body_equilibrium(
        hull, new, solve_trim=True, options=OperatingEquilibriumOptions(stations=profile.stations)
    )
    old_cg = [
        old.load_lcg_m_for_draft(hull.draft_m),
        old.load_kg_above_keel_m_for_draft(hull.draft_m),
    ]
    new_cg = [
        new.load_lcg_m_for_draft(hull.draft_m),
        new.load_kg_above_keel_m_for_draft(hull.draft_m),
    ]
    changed = not np.allclose(
        [old.total_mass_kg, *old_cg], [new.total_mass_kg, *new_cg], rtol=0, atol=1e-10
    )
    return {
        "status": stability.status,
        "approved_load_case": old.model_dump(),
        "updated_load_case": new.model_dump(),
        "approved_total_mass_kg": old.total_mass_kg,
        "updated_total_mass_kg": new.total_mass_kg,
        "installed_mass_bounds_kg": parts["installed_mass_kg"],
        "required_displaced_volume_m3": new.total_mass_kg / new.seawater_density_kg_m3,
        "approved_lcg_m": old_cg[0],
        "updated_lcg_m": new_cg[0],
        "approved_vertical_cg_above_keel_m": old_cg[1],
        "updated_vertical_cg_above_keel_m": new_cg[1],
        "requires_comparison_reverification": changed
        or parts["installed_mass_kg"][0] != parts["installed_mass_kg"][1],
        "upright_trim_equilibrium": stability.model_dump(),
    }


class StressCase(SurveyInput):
    name: Text
    supports: Text
    applied_load: Text
    part: Text
    material: Text
    demand_mpa: Positive
    demand_uncertainty_mpa: float = Field(ge=0)
    lower_allowable_mpa: Positive
    calculation: Evidence
    allowables: Evidence


class Structural(SurveyInput):
    hull_design_hash: Text
    laminate_design_sha256: Text
    author: Text
    reviewer: Text
    independent_review: Evidence
    coupon_joint_or_component: Evidence
    cases: list[StressCase] = Field(min_length=1)


class Physical(SurveyInput):
    tool_manifest_sha256: str | None = None
    hull_design_hash: Text
    laminate_design_sha256: Text
    tool_inspection: Evidence | None = None
    demolding_trial: Evidence | None = None
    coupon_or_component_test: Evidence | None = None
    weigh_in: Evidence | None = None
    weighed_configuration: Text | None = None
    measured_mass_kg: Positive | None = None


def _evidence(profile, root, binding, design, tool_id=None):
    holds = []
    structural = {
        "status": "unknown",
        "reason": "no independent strength review or test record supplied",
    }
    physical = {"status": "pending", "recorded": []}
    ref = bound_evidence(profile.structural_record, root, binding, design)
    if ref is not None:
        record = Structural.model_validate(ref)
        names = {row.id: row.material for row in profile.layers}
        review = json.loads(record.independent_review.read(root))
        coupon = json.loads(record.coupon_joint_or_component.read(root))
        valid = (
            record.author.casefold() != record.reviewer.casefold()
            and review.get("reviewer") == record.reviewer
            and review.get("verdict") == "accepted"
            and review.get("laminate_design_sha256") == binding
            and review.get("coupon_sha256") == record.coupon_joint_or_component.sha256
            and sorted(review.get("calculation_hashes", []))
            == sorted(c.calculation.sha256 for c in record.cases)
            and coupon.get("laminate_design_sha256") == binding
            and coupon.get("result") == "pass"
            and bool(coupon.get("procedure"))
            and bool(coupon.get("specimen_id"))
        )
        cases = []
        for case in record.cases:
            calculation = json.loads(case.calculation.read(root))
            allowables = json.loads(case.allowables.read(root))
            valid &= (
                calculation.get("laminate_design_sha256") == binding
                and calculation.get("case") == case.name
                and calculation.get("part") == case.part
                and calculation.get("applied_load") == case.applied_load
                and calculation.get("supports") == case.supports
                and calculation.get("allowables_sha256") == case.allowables.sha256
                and calculation.get("demand_mpa") == case.demand_mpa
                and calculation.get("demand_uncertainty_mpa") == case.demand_uncertainty_mpa
                and allowables.get("material") == case.material
                and allowables.get("materials_catalog_sha256") == profile.materials.sha256
                and allowables.get("lower_allowable_mpa") == case.lower_allowable_mpa
                and case.part in coupon.get("represented_parts", [])
            )
            ratio = case.lower_allowable_mpa / (case.demand_mpa + case.demand_uncertainty_mpa)
            valid &= ratio >= 1 and names.get(case.part) == case.material
            cases.append({**case.model_dump(), "lower_reserve_factor": ratio})
        structural = {
            "status": "reviewed_cases_pass" if valid else "hold",
            "cases": cases,
            "author": record.author,
            "reviewer": record.reviewer,
            "source": profile.structural_record.model_dump(),
        }
    if profile.structural_claim_required and structural["status"] != "reviewed_cases_pass":
        holds.append("required structural load-case evidence is missing or failed")
    ref = bound_evidence(profile.physical_record, root, binding, design)
    if ref is not None:
        record = Physical.model_validate(ref)
        if (record.tool_inspection or record.demolding_trial) and (
            tool_id is None or record.tool_manifest_sha256 != tool_id
        ):
            raise ValueError("tool inspection or demolding evidence belongs to an unverified tool")
        recorded = []
        for key in ("tool_inspection", "demolding_trial", "coupon_or_component_test", "weigh_in"):
            source = getattr(record, key)
            if source is not None:
                source.read(root)
                recorded.append(key)
        if record.weigh_in is not None and (
            record.weighed_configuration != profile.weighing_configuration
            or record.measured_mass_kg is None
        ):
            raise ValueError("weigh-in lacks a measurement for the specified configuration")
        physical = {
            "status": "records_supplied" if recorded else "pending",
            "recorded": recorded,
            "measured_mass_kg": record.measured_mass_kg if record.weigh_in else None,
            "source": profile.physical_record.model_dump(),
        }
    return structural, physical, holds


def build_laminate(
    hull: Hull, profile: Path, out: Path, *, tool_manifest: Path | None = None
) -> dict:
    """Stage the shell, placements and process assessment for this hull in a fresh directory."""
    out = Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"laminate requires a fresh output directory: {out}")
    root = profile.parent
    raw = profile.read_bytes()
    spec = Profile.model_validate_json(raw)
    catalog = Catalog.model_validate_json(spec.materials.read(root))
    shop = Shop.model_validate_json(spec.shop.read(root))
    shell = sample_shell(hull, spec)
    schedule, parts, thickness, cutout, holds = _mass_schedule(shell, spec, catalog)
    sections, fits, fit_holds = interior(shell, spec, thickness, cutout)
    holds.extend(fit_holds)
    design = hull.design_hash()
    tool_id = trim_id = None
    capability = shop.tool
    if tool_manifest is not None:
        tool = tool_manifest.read_bytes()
        tool_id = hashlib.sha256(tool).hexdigest()
        record = json.loads(tool)
        if (
            record.get("schema_version") != "female-tool/1"
            or record.get("hull_design_hash") != design
            or record.get("status") != "go"
        ):
            holds.append("tool manifest does not pass for the selected hull")
        if (
            record.get("brief_sha256") != spec.brief_sha256
            or record.get("brief_revision") != spec.brief_revision
        ):
            holds.append("tool brief identity differs from laminate brief")
        trim_id = record.get("files", {}).get("trim.json")
        if trim_id is None:
            holds.append("tool trim evidence missing")
        else:
            trim = json.loads(Evidence(file="trim.json", sha256=trim_id).read(tool_manifest.parent))
            marks = {
                m["feature"]: np.asarray(m["finished_xyz_m"])
                for m in trim["deck_postcure_marks"]
                if m["feature"] != "cockpit_outer_rim"
            }
            if set(marks) != {opening.feature for opening in spec.deck_openings}:
                holds.append("declared laminate deck trim differs from tool trim marks")
            else:
                for opening in spec.deck_openings:
                    xy = opening.polygon()
                    points = marks[opening.feature]
                    if points.shape != (len(xy) + 1, 3) or not np.allclose(
                        points, deck_trim_points(hull, np.vstack((xy, xy[:1]))), atol=1e-9, rtol=0
                    ):
                        holds.append(f"{opening.feature}: laminate opening differs from tool mark")
            if trim.get("brief_revision") != spec.brief_revision:
                holds.append("tool trim revision differs from laminate brief revision")
        value = record.get("process_capability")
        capability = ToolCapability.model_validate(value) if value else None
    process_holds = _process(spec, catalog, shop, capability)
    holds.extend(process_holds)
    load = _load_feedback(hull, spec, parts, shell)
    if load["status"] != "converged":
        holds.append("updated operating equilibrium unresolved")
    # The immutable geometry, schedule, selected material bytes, trim and hardware
    # identify the part assessed by a review or physical record, independent of the review itself.
    design_inputs = {
        "hull": design,
        **spec.model_dump(
            exclude={"structural_record", "physical_record", "structural_claim_required"}
        ),
    }
    binding = hashlib.sha256(
        json.dumps(design_inputs, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    structural, physical, evidence_holds = _evidence(spec, root, binding, design, tool_id)
    holds.extend(evidence_holds)
    payloads = {
        "inner-sections.json": {
            "hull_design_hash": design,
            "laminate_design_sha256": binding,
            "datum": "amidships x=0, +x aft, +y starboard, +z up, metres",
            "perimeter_fractions": shell.perimeter.tolist(),
            "sections": sections,
        },
        "placement.json": {
            "hull_design_hash": design,
            "laminate_design_sha256": binding,
            "x_fractions_bow_to_stern": shell.x.tolist(),
            "perimeter_origin": "port lower-shell rim; around hull then deck",
            "cutouts": [z.model_dump() for z in spec.cutouts],
            "deck_postcure_openings": [o.model_dump() for o in spec.deck_openings],
            "layers": schedule,
            "materials": catalog.model_dump()["materials"],
        },
        "parts.json": {"hull_design_hash": design, "laminate_design_sha256": binding, **parts},
    }
    report = {
        "schema_version": "laminate/1",
        "hull_design_hash": design,
        "laminate_design_sha256": binding,
        "profile_sha256": hashlib.sha256(raw).hexdigest(),
        "brief_sha256": spec.brief_sha256,
        "brief_revision": spec.brief_revision,
        "materials_source": spec.materials.model_dump(),
        "shop_source": spec.shop.model_dump(),
        "tool_manifest_sha256": tool_id,
        "tool_trim_sha256": trim_id,
        "postcure_opening_area_m2": parts["postcure_opening_area_m2"],
        "status": "hold" if holds else "go",
        "holds": holds,
        "fits": fits,
        "load_feedback": load,
        "installed_mass_kg": parts["installed_mass_kg"],
        "process": {
            "cure": spec.cure.model_dump(),
            "tool_capability": capability.model_dump() if capability else None,
            "shop": shop.model_dump(exclude={"tool"}),
            "holds": process_holds,
        },
        "structural": structural,
        "physical": physical,
        "files": {},
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".laminate-") as temporary:
        stage = Path(temporary)
        for filename, payload in payloads.items():
            data = (json.dumps(payload, sort_keys=True, allow_nan=False) + "\n").encode()
            (stage / filename).write_bytes(data)
            report["files"][filename] = hashlib.sha256(data).hexdigest()
        (stage / "manifest.json").write_text(
            json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        )
        stage.rename(out)
    return report
