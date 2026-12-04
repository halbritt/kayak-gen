"""Inputs for a sampled two-part shell, its installed mass and its production evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from kayakgen.eval.contract import LoadCase
from kayakgen.services.construction_survey import Positive, SurveyInput, Text

Nonnegative = Annotated[float, Field(ge=0)]
Fraction = Annotated[float, Field(ge=0, le=1)]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Bounds = tuple[Nonnegative, Nonnegative]


class Evidence(SurveyInput):
    file: Text
    sha256: Digest

    def read(self, directory: Path) -> bytes:
        root = directory.resolve()
        file = (root / self.file).resolve()
        if Path(self.file).is_absolute() or not file.is_relative_to(root):
            raise ValueError("evidence must be relative to the profile directory")
        data = file.read_bytes()
        if hashlib.sha256(data).hexdigest() != self.sha256:
            raise ValueError(f"evidence digest mismatch: {self.file}")
        return data


class Material(SurveyInput):
    source: Text
    revision: Text
    kind: Literal["ply", "core", "adhesive", "finish", "seam"]
    mass_basis: Literal["cured_including_resin", "dry_fiber", "cured_density", "unknown"]
    areal_mass_kg_m2: Bounds | None = None
    purchased_areal_mass_kg_m2: Bounds | None = None
    liquid_resin_to_cured_mass_ratio: Bounds | None = None
    cured_resin_to_fiber_mass_ratio: Bounds | None = None
    density_kg_m3: Bounds | None = None
    thickness_mm: Bounds | None = None
    cure_temperature_c: tuple[float, float] | None = None
    cure_minutes: Bounds | None = None
    pressure_kpa: Bounds | None = None

    @model_validator(mode="after")
    def valid_ranges(self):
        for field in (
            "areal_mass_kg_m2",
            "purchased_areal_mass_kg_m2",
            "liquid_resin_to_cured_mass_ratio",
            "cured_resin_to_fiber_mass_ratio",
            "density_kg_m3",
            "thickness_mm",
            "cure_temperature_c",
            "cure_minutes",
            "pressure_kpa",
        ):
            value = getattr(self, field)
            if value and value[0] > value[1]:
                raise ValueError(f"{field} lower bound exceeds upper bound")
        if self.mass_basis != "dry_fiber" and (
            self.cured_resin_to_fiber_mass_ratio is not None
            or self.liquid_resin_to_cured_mass_ratio is not None
        ):
            raise ValueError("an added resin fraction requires dry-fiber areal mass")
        return self

    def installed_areal_mass(self) -> np.ndarray | None:
        if self.mass_basis == "cured_density":
            if self.density_kg_m3 is not None and self.thickness_mm is not None:
                return np.multiply(self.density_kg_m3, self.thickness_mm) / 1000
        elif self.areal_mass_kg_m2 is not None:
            if self.mass_basis == "cured_including_resin":
                return np.array(self.areal_mass_kg_m2)
            if self.mass_basis == "dry_fiber" and self.cured_resin_to_fiber_mass_ratio is not None:
                return np.multiply(
                    self.areal_mass_kg_m2, 1 + np.array(self.cured_resin_to_fiber_mass_ratio)
                )
        return None


class Coverage(SurveyInput):
    x: tuple[Fraction, Fraction]
    perimeter: tuple[Fraction, Fraction] = (0, 1)

    @model_validator(mode="after")
    def ordered(self):
        if self.x[0] >= self.x[1] or self.perimeter[0] >= self.perimeter[1]:
            raise ValueError("coverage must have positive extent")
        return self


class DeckOpening(SurveyInput):
    feature: Text
    center_x_m: float
    center_y_m: float
    length_m: Positive
    width_m: Positive

    def polygon(self):
        angle = np.linspace(0, 2 * np.pi, 49)[:-1]
        return np.column_stack(
            [
                self.center_x_m + self.length_m / 2 * np.cos(angle),
                self.center_y_m + self.width_m / 2 * np.sin(angle),
            ]
        )


class Layer(SurveyInput):
    id: Text
    material: Text
    count: int = Field(gt=0)
    angle_deg: float = Field(ge=-180, le=180)
    cut_waste_fraction: Nonnegative
    coverage: list[Coverage] = Field(min_length=1)


class Part(SurveyInput):
    name: Text
    source: Text
    revision: Text
    installed_mass_kg: Bounds
    cg_xyz_m: tuple[float, float, float]

    @model_validator(mode="after")
    def ordered(self):
        if self.installed_mass_kg[0] > self.installed_mass_kg[1]:
            raise ValueError("part mass range is reversed")
        return self


class Fit(SurveyInput):
    name: Text
    station_fraction: Fraction
    center_y_m: float = 0
    bottom_z_m: float
    width_m: Positive
    height_m: Positive


class Cure(SurveyInput):
    temperature_c: float
    minutes: Positive
    pressure_kpa: Nonnegative
    required_tool_tolerance_mm: Positive


class Profile(SurveyInput):
    schema_version: Literal["laminate/1"]
    brief_sha256: Digest
    brief_revision: Text
    weighing_configuration: Text
    omissions: list[Text]
    outstanding_mass_items: list[Text]
    materials: Evidence
    shop: Evidence
    operating_load_case: LoadCase
    replace_component: Text = "hull"
    layers: list[Layer] = Field(min_length=1)
    cutouts: list[Coverage] = Field(default_factory=list)
    deck_openings: list[DeckOpening] = Field(default_factory=list)
    assembly_parts: list[Part]
    fits: list[Fit]
    cure: Cure
    stations: int = Field(default=25, ge=5, le=257)
    perimeter_intervals: int = Field(default=64, ge=16, le=512)
    structural_claim_required: bool = False
    structural_record: Evidence | None = None
    physical_record: Evidence | None = None

    @model_validator(mode="after")
    def distinct(self):
        for names in (
            [item.id for item in self.layers],
            [item.feature for item in self.deck_openings],
            [item.name for item in self.assembly_parts],
            [item.name for item in self.fits],
        ):
            if len(set(names)) != len(names):
                raise ValueError("layer, assembly part and fit identifiers must each be unique")
        components = self.operating_load_case.components
        if components and sum(c.name == self.replace_component for c in components) != 1:
            raise ValueError(
                "the approved load must identify exactly one hull component to replace"
            )
        if not components and self.replace_component != "hull":
            raise ValueError("compact load cases use the hull component")
        return self


class Catalog(SurveyInput):
    schema_version: Literal["laminate-materials/1"]
    materials: dict[str, Material]


class ToolCapability(SurveyInput):
    source: Text
    revision: Text
    max_cure_temperature_c: float
    dimensional_tolerance_mm: Positive


class Shop(SurveyInput):
    source: Text
    revision: Text
    temperature_c: tuple[float, float]
    max_minutes: Positive
    pressure_kpa: Bounds
    tool: ToolCapability | None = None

    @model_validator(mode="after")
    def ordered(self):
        if (
            self.temperature_c[0] > self.temperature_c[1]
            or self.pressure_kpa[0] > self.pressure_kpa[1]
        ):
            raise ValueError("shop capability range is reversed")
        return self


def bound_evidence(ref: Evidence | None, root: Path, binding: str, design: str) -> dict | None:
    if ref is None:
        return None
    record = json.loads(ref.read(root))
    if record.get("laminate_design_sha256") != binding or record.get("hull_design_hash") != design:
        raise ValueError("evidence belongs to a different laminate or hull")
    return record
