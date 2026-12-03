"""Survey a sampled lower hull shell before detailed tooling design (RFC 0092 G/H)."""

from __future__ import annotations

import hashlib
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from kayakgen.model.hull import Hull

Positive = Annotated[float, Field(gt=0)]
Text = Annotated[str, Field(min_length=1)]


class SurveyInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Material(SurveyInput):
    source: Text
    revision: Text
    mass_basis: Literal["cured_including_resin", "dry", "unknown"]
    areal_mass_kg_m2: tuple[Positive, Positive] | None = None
    cured_thickness_mm: tuple[Positive, Positive] | None = None

    @model_validator(mode="after")
    def ordered_bounds(self):
        for bounds in (self.areal_mass_kg_m2, self.cured_thickness_mm):
            if bounds and bounds[0] > bounds[1]:
                raise ValueError("material lower bound exceeds upper bound")
        return self


class PlyGroup(SurveyInput):
    material: Text
    plies: int = Field(gt=0)
    orientation_deg: float = Field(ge=-180, le=180)


class ShellSegment(SurveyInput):
    end_fraction: float = Field(gt=0, le=1)
    schedule: list[PlyGroup] = Field(min_length=1)


class ConstructionProfile(SurveyInput):
    schema_version: Literal["lower-shell-survey/1"]
    surface: Literal["lower_hull"]
    compensation_m: Literal[0]
    withdrawal: Literal["positive_z"]
    flange_width_m: float = Field(ge=0)
    backing_depth_m: Positive
    inspection_tolerance_m: Positive
    shop_envelope_m: tuple[Positive, Positive, Positive]
    intervals_per_segment: int = Field(ge=2, le=512)
    materials: dict[str, Material]
    segments: list[ShellSegment] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def continuous_shell(self):
        end = 0.0
        for segment in self.segments:
            if segment.end_fraction <= end:
                raise ValueError("segment ends must increase from bow to stern")
            end = segment.end_fraction
            for group in segment.schedule:
                if group.material not in self.materials:
                    raise ValueError(f"unknown material: {group.material}")
        if end != 1.0:
            raise ValueError("the last segment must terminate at the stern")
        return self


def panel_estimate(
    area_m2: float, schedule: list[PlyGroup], materials: dict[str, Material]
) -> dict:
    """Bound installed plies on a known exterior area, with full-zone coverage."""
    if not np.isfinite(area_m2) or area_m2 < 0:
        raise ValueError("panel area must be finite and nonnegative")
    mass = np.zeros(2)
    thickness = np.zeros(2)
    mass_gaps, thickness_gaps = [], []
    for group in schedule:
        material = materials[group.material]
        if material.mass_basis == "cured_including_resin" and material.areal_mass_kg_m2:
            mass += np.asarray(material.areal_mass_kg_m2) * group.plies * area_m2
        else:
            mass_gaps.append(group.material)
        if material.cured_thickness_mm:
            thickness += np.asarray(material.cured_thickness_mm) * group.plies
        else:
            thickness_gaps.append(group.material)
    return {
        "installed_ply_mass_kg": None if mass_gaps else mass.tolist(),
        "nominal_stack_thickness_mm": None if thickness_gaps else thickness.tolist(),
        "missing_cured_mass": sorted(set(mass_gaps)),
        "missing_cured_thickness": sorted(set(thickness_gaps)),
    }


def _strip_areas(rings: np.ndarray) -> float:
    """Triangulate each open station strip once using a consistent diagonal."""
    a, b = rings[:-1, :-1], rings[1:, :-1]
    c, d = rings[:-1, 1:], rings[1:, 1:]
    twice_area = np.linalg.norm(np.cross(b - a, c - a), axis=-1)
    twice_area += np.linalg.norm(np.cross(d - b, c - b), axis=-1)
    return float(twice_area.sum() / 2)


def construction_survey(hull: Hull, profile: ConstructionProfile) -> dict:
    """Use the same uncompensated section grid for cavity inspection and ply area."""
    geometry = hull.to_geometry()
    start = 0.0
    segments = []
    z_ranges = []
    for segment in profile.segments:
        xs = (
            np.linspace(start, segment.end_fraction, profile.intervals_per_segment + 1) - 0.5
        ) * hull.length_m
        sections = np.asarray([geometry.section_for_closed_body(float(x), "hull") for x in xs])
        if not np.isfinite(sections).all():
            raise ValueError("non-finite lower hull section")
        rings = np.concatenate(
            (np.broadcast_to(xs[:, None, None], (*sections.shape[:2], 1)), sections), axis=2
        )
        area = _strip_areas(rings)
        # Each arc runs from the port rim via the keel to the starboard rim.
        # A vertical line crossing a section twice prevents straight vertical withdrawal.
        undercut = np.any(np.diff(sections[:, :, 0], axis=1) < -1e-10, axis=1)
        extents = np.ptp(rings.reshape(-1, 3), axis=0)
        extents[1] += 2 * profile.flange_width_m
        z_ranges.append((float(sections[:, :, 1].min()), float(sections[:, :, 1].max())))
        segments.append(
            {
                "start_fraction": start,
                "end_fraction": segment.end_fraction,
                "lower_surface_area_m2": area,
                "cavity_sections": [
                    {"x_m": float(x), "yz_m": section.tolist()} for x, section in zip(xs, sections)
                ],
                "tool_extents_m": extents.tolist(),
                "undercut_stations_x_m": xs[undercut].tolist(),
                "schedule": [group.model_dump() for group in segment.schedule],
                **panel_estimate(area, segment.schedule, profile.materials),
            }
        )
        start = segment.end_fraction
    bed = min(z_min for z_min, _ in z_ranges) - profile.backing_depth_m
    for segment, (_, top) in zip(segments, z_ranges):
        extents = segment["tool_extents_m"]
        extents[2] = top - bed
        segment["shop_envelope_exceeded_axes"] = [
            axis
            for axis, size, limit in zip("xyz", extents, profile.shop_envelope_m)
            if size > limit + 1e-12
        ]
    masses = [s["installed_ply_mass_kg"] for s in segments]
    return {
        "schema_version": "lower-shell-survey/1",
        "hull_design_hash": hull.design_hash(),
        "profile_sha256": hashlib.sha256(profile.model_dump_json().encode()).hexdigest(),
        "profile": profile.model_dump(mode="json"),
        "datum": "design frame in metres, amidships x=0, starboard +y, up +z",
        "surface": "lower hull, port to starboard boundary of the geometry hull part",
        "segments": segments,
        "bed_z_m": bed,
        "installed_ply_mass_kg": np.sum(masses, axis=0).tolist()
        if all(m is not None for m in masses)
        else None,
        "exclusions": [
            "end closures",
            "deck and topsides above lower hull",
            "joints and trim",
            "fittings and finish",
            "registration hardware",
            "purchased material waste",
        ],
    }
