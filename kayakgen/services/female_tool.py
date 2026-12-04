"""Generate and section-check a compensated external mold, in the hull's own coordinates."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from stl import Mode, mesh

from kayakgen.eval.reference_registry import Digest
from kayakgen.model.hull import Hull
from kayakgen.services.cavity_segments import _inspect, _tool_triangles
from kayakgen.services.female_tool_assembly import write_assembly
from kayakgen.services.female_tool_sections import (
    arc,
    cavity_z,
    keyed_flange,
    mirrored,
    outline,
    outline_error,
    plane_edges,
    starboard_curves,
    subdivide,
)

Positive = Annotated[float, Field(gt=0)]
Nonnegative = Annotated[float, Field(ge=0)]
Text = Annotated[str, Field(min_length=1)]


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class ProcessCapability(ToolInput):
    source: Text
    revision: Text
    max_cure_temperature_c: float
    dimensional_tolerance_mm: Positive


class Cockpit(ToolInput):
    center_x_m: float
    center_y_m: float
    length_m: Positive
    width_m: Positive


class Insert(ToolInput):
    label: Text
    center_x_m: float
    center_y_m: float
    finished_diameter_m: Positive
    radial_allowance_m: Nonnegative


class FemaleToolProfile(ToolInput):
    schema_version: Literal["female-tool/1"]
    brief_revision: Text
    brief_sha256: Digest
    surface: Literal["finished_exterior", "lower_hull"]
    units: Literal["m"]
    datum: Literal["amidships_design_waterline"]
    layout: Literal["hull_deck_split", "exterior_single", "lower_single"]
    pull_directions: list[Literal["positive_z", "negative_z"]]
    compensation_scale: Positive
    max_draw_relief_m: Nonnegative = 0
    segment_ends_fraction: list[Positive] = Field(min_length=1, max_length=128)
    intervals_per_segment: int = Field(ge=4, le=512)
    inspection_tolerance_m: Positive
    interstation_tolerance_m: Positive
    shop_envelope_m: tuple[Positive, Positive, Positive]
    flange_width_m: Positive
    backing_depth_m: Positive
    registration_height_m: Positive
    seam_trim_allowance_m: Nonnegative
    cockpit_rim_allowance_m: Nonnegative
    cockpit: Cockpit | None
    inserts: list[Insert]
    process_capability: ProcessCapability | None

    @model_validator(mode="after")
    def _check(self):
        ends = self.segment_ends_fraction
        if ends != sorted(set(ends)) or ends[-1] != 1:
            raise ValueError("segment ends must increase to exactly 1")
        if (self.surface == "lower_hull") != (self.layout == "lower_single"):
            raise ValueError("layout and finished surface differ")
        expected = (
            ["positive_z", "negative_z"] if self.layout == "hull_deck_split" else ["positive_z"]
        )
        if self.pull_directions != expected:
            raise ValueError("pull directions do not match the parting layout")
        if self.registration_height_m >= self.backing_depth_m:
            raise ValueError("registration key height must fit the backing")
        if self.seam_trim_allowance_m >= self.flange_width_m / 4:
            raise ValueError("seam trim allowance reaches the locating keys")
        if self.layout == "lower_single" and (self.cockpit or self.inserts):
            raise ValueError("deck trim references need the finished exterior")
        if self.cockpit and 2 * self.cockpit_rim_allowance_m >= min(
            self.cockpit.length_m, self.cockpit.width_m
        ):
            raise ValueError("rim allowance closes the cockpit opening")
        if self.max_draw_relief_m > self.inspection_tolerance_m:
            raise ValueError("draw relief exceeds inspection tolerance")
        return self


def _save(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _stations(profile, start, end, length):
    interior = np.linspace(0, 1, profile.intervals_per_segment + 1)
    f = np.unique(
        np.round(
            np.r_[np.sin(interior * np.pi / 2) ** 2, 0.125, 0.25, 0.375, 0.625, 0.75, 0.875], 15
        )
    )
    positions = start + (end - start) * f
    positions[0], positions[-1] = start, end
    return f, (positions - 0.5) * length


def _draw_arc(section, side, x, profile):
    try:
        return arc(section[side], profile.compensation_scale, profile.max_draw_relief_m)
    except ValueError as exc:
        raise ValueError(f"{side} at finished x={x:.9g} m: {exc}") from exc


def _part_mesh(grid, bed, side):
    # Reflection lets either half use the same manifold grid-to-bed extrusion.
    sign = 1 if side == "hull" else -1
    segment = {
        "cavity_sections": [{"x_m": float(x), "yz_m": points * [1, sign]} for x, points in grid]
    }
    tris = _tool_triangles(segment, 0, bed * sign)
    if sign < 0:
        tris = tris[:, ::-1, :].copy()
        tris[:, :, 2] *= -1
    return tris


def _save_stl(path, triangles):
    solid = mesh.Mesh(np.zeros(len(triangles), dtype=mesh.Mesh.dtype))
    solid.vectors[:] = triangles
    solid.save(str(path), mode=Mode.BINARY)
    with path.open("r+b") as f:
        f.write(b"kayakgen female tool; coordinates in metres".ljust(80, b" "))


def _independent_edges(triangles, x, expected, bed, tolerance):
    seg = plane_edges(triangles, x)
    error = outline_error(outline(expected, bed), seg)
    if not np.isfinite(error) or error > tolerance:
        raise ValueError(
            f"tool section at x={x:g} differs from compensated exterior by {error:g} m"
        )
    return seg, error


def _inspect_part(path, xs, sections, mid_sections, bed, profile):
    expected = {"cavity_sections": [{"x_m": float(x), "yz_m": row} for x, row in zip(xs, sections)]}
    checks = _inspect(path, expected, profile.shop_envelope_m, profile.inspection_tolerance_m)
    triangles = mesh.Mesh.from_file(str(path)).vectors.astype(float)
    projections = np.unique(triangles[:, :, 0])
    cuts = []
    worst_station = worst_mid = 0.0
    for i, x in enumerate(projections):
        edges, err = _independent_edges(
            triangles, x, sections[i], bed, profile.inspection_tolerance_m
        )
        worst_station = max(worst_station, err)
        cuts.append((x, edges))
        if i < len(mid_sections):
            at = 0.5 * (x + projections[i + 1])
            edges, err = _independent_edges(
                triangles, at, mid_sections[i], bed, profile.interstation_tolerance_m
            )
            worst_mid = max(worst_mid, err)
            cuts.append((at, edges))
    checks.update(
        section_planes=len(cuts),
        max_station_outline_error_m=worst_station,
        max_midplane_outline_error_m=worst_mid,
    )
    return checks, cuts


def _check_mating(lower, upper, seams, profile):
    worst_gap = worst_overlap = 0.0
    if len(lower) != len(upper) or len(seams) != len(lower):
        raise ValueError("mating solids have different section planes")
    for (lx, le), (ux, ue), seam in zip(lower, upper, seams):
        if lx != ux:
            raise ValueError("longitudinal tool assembly gap or overlap")
        # Extract the real contacting flange surfaces independently on both
        # exported parts. Interior clearance must be nonnegative everywhere
        # for these piecewise-linear section boundaries.
        outer = min(le[:, :, 0].max(), ue[:, :, 0].max())
        # The triangulated rim at an interstation cut can differ from the
        # continuous source rim; the seam here is the loft interpolant.
        y = np.unique(
            np.r_[
                le[:, :, 0].ravel(),
                ue[:, :, 0].ravel(),
                -seam - profile.flange_width_m * 0.5,
                seam + profile.flange_width_m * 0.5,
            ]
        )
        y = y[(y >= -outer) & (y <= outer)]
        y = np.sort(np.r_[y, (y[:-1] + y[1:]) / 2])
        separation = cavity_z(ue, y, "deck") - cavity_z(le, y, "hull")
        over = max(0.0, -float(separation.min()))
        flange = np.abs(y) > seam + profile.flange_width_m * 0.01
        if not flange.any():
            raise ValueError("no mating flange on assembly section")
        gap = float(np.max(np.abs(separation[flange])))
        worst_gap = max(worst_gap, gap)
        worst_overlap = max(worst_overlap, over)
    if max(worst_gap, worst_overlap) > profile.inspection_tolerance_m:
        raise ValueError("tool assembly flange gap or solid overlap exceeds tolerance")
    return {"max_flange_separation_m": worst_gap, "max_solid_overlap_m": worst_overlap}


def _drawing(path, sections, design_x, scale):
    # A single-scale transverse overlay with dimensions expressed directly in millimetres.
    curves = [curve * 1000 for _, _, curve in sections]
    points = np.vstack(curves)
    lo, hi = points.min(axis=0), points.max(axis=0)
    width, height = np.maximum(hi - lo + 10, 1)
    colors = {
        "design": "#555555",
        "compensated_nominal": "#798349",
        "cavity": "#195f99",
        "tool": "#a44d22",
    }
    body = [
        f"<title>Transverse tool section; design x={design_x:.6f} m, cavity x={design_x * scale:.6f} m</title>",
        "<desc>Millimetres; y starboard, z up. Grey is the finished exterior, green the nominal compensation, blue the cavity with permitted draw relief and orange the tool boundary.</desc>",
    ]
    for (side, kind, _), curve in zip(sections, curves):
        coords = " ".join(f"{y:.6f},{-z:.6f}" for y, z in curve)
        body.append(
            f'<polyline data-side="{side}" data-curve="{kind}" points="{coords}" fill="none" stroke="{colors[kind]}" stroke-width="0.2"/>'
        )
    path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.6f}mm" height="{height:.6f}mm" viewBox="{lo[0] - 5:.6f} {-hi[1] - 5:.6f} {width:.6f} {height:.6f}">\n'
        + "\n".join(body)
        + "\n</svg>\n"
    )


def _closing_plates(out, groups, beds, profile):
    """Planar removable end stops capture the end faces of a closed molded blank."""
    caps = []
    scale = profile.compensation_scale
    for tag, group, idx, direction in (("bow", groups[0], 0, -1), ("stern", groups[-1], -1, 1)):
        station = group[3][idx] * scale
        # Exterior and flange meet this plate on one face; the remaining thickness
        # stays outside the axial extent of every side segment.
        width = group[4][idx]["hull"][-1, 0] * scale + profile.flange_width_m
        yztop = np.array([[-width, beds["deck"]], [width, beds["deck"]]])
        xs = np.sort([station, station + direction * profile.backing_depth_m])
        segment = {"cavity_sections": [{"x_m": float(x), "yz_m": yztop} for x in xs]}
        path = out / f"{tag}-end.stl"
        _save_stl(path, _tool_triangles(segment, 0.0, beds["hull"]))
        checks = _inspect(path, segment, profile.shop_envelope_m, profile.inspection_tolerance_m)
        tris = mesh.Mesh.from_file(str(path)).vectors.astype(float)
        real = np.unique(tris[:, :, 0])
        gap = abs(float(real[-1 if direction < 0 else 0]) - float(np.float32(station)))
        if gap:
            raise ValueError(f"{tag}: end closure is displaced from the end station")
        for cut in [real[0], real.mean(), real[-1]]:
            _independent_edges(tris, cut, yztop, beds["hull"], profile.inspection_tolerance_m)
        caps.append(
            {
                "side": f"{tag}_end",
                "file": path.name,
                "x_limits_m": xs.tolist(),
                "pull_direction": "positive_x" if direction < 0 else "negative_x",
                "end_face_gap_m": gap,
                **checks,
            }
        )
    return caps


def _trim(profile, geometry, hull_length):
    tracks = []
    if profile.cockpit is not None:
        c = profile.cockpit
        for name, allowance in (
            ("cockpit_outer_rim", 0),
            ("cockpit_opening_trim", profile.cockpit_rim_allowance_m),
        ):
            tracks.append(
                (
                    name,
                    c.center_x_m,
                    c.center_y_m,
                    c.length_m / 2 - allowance,
                    c.width_m / 2 - allowance,
                )
            )
    for index, insert in enumerate(profile.inserts, 1):
        radius = insert.finished_diameter_m / 2 + insert.radial_allowance_m
        tracks.append((f"insert_{index:03}", insert.center_x_m, insert.center_y_m, radius, radius))
    rows = []
    for name, cx, cy, rx, ry in tracks:
        points = []
        for t in np.linspace(0, 2 * np.pi, 49):
            x, y = cx + rx * np.cos(t), cy + ry * np.sin(t)
            if abs(x) > hull_length / 2:
                raise ValueError(f"{name}: trim lies beyond a stem")
            upper = starboard_curves(geometry, x, "hull_deck_split")["deck"]
            if np.any(np.diff(upper[:, 0]) < -1e-8) or abs(y) > upper[-1, 0]:
                raise ValueError(f"{name}: trim lies outside the accessible deck")
            points.append([x, y, float(np.interp(abs(y), upper[:, 0], upper[:, 1]))])
        rows.append(
            {
                "feature": name,
                "finished_xyz_m": points,
                "tool_xyz_m": (np.asarray(points) * profile.compensation_scale).tolist(),
            }
        )
    return rows


def _write_tool(hull, profile, profile_digest, out):
    geometry = hull.to_geometry()
    scale = profile.compensation_scale
    start = 0.0
    groups = []
    for end in profile.segment_ends_fraction:
        fractions, design_xs = _stations(profile, start, end, hull.length_m)
        mid = (design_xs[1:] + design_xs[:-1]) / 2
        raw = [starboard_curves(geometry, float(x), profile.layout) for x in design_xs]
        raw_mid = [starboard_curves(geometry, float(x), profile.layout) for x in mid]
        groups.append((start, end, fractions, design_xs, raw, raw_mid))
        start = end
    sides = tuple(groups[0][4][0])
    # Use continuous bed planes throughout the segmented tool, including keyed
    # flange peaks. This also leaves backing behind the upper tool's key sockets.
    beds = {}
    for side in sides:
        sign = 1 if side == "hull" else -1
        exterior = min(
            float((s[side][:, 1] * sign).min()) * scale
            for _, _, _, _, records, mid in groups
            for s in records + mid
        )
        beds[side] = sign * (
            exterior
            - profile.backing_depth_m
            - (profile.registration_height_m if side == "deck" else 0)
        )
    parts = []
    joins = []
    previous_ends = {}
    assembly = []
    trim = []
    with (out / "sections.csv").open("w", newline="") as stream:
        table = csv.writer(stream)
        table.writerow(["segment", "side", "station", "curve", "x_m", "y_m", "z_m"])
        for number, (_, _, fs, xs, raw, mid) in enumerate(groups, 1):
            cuts = {}
            seams = []
            drawings = [[] for _ in xs]
            for side in sides:
                sign = 1 if side == "hull" else -1
                exact = [_draw_arc(c, side, x, profile) for c, x in zip(raw, xs)]
                count = max(map(len, exact))
                sections = [
                    keyed_flange(subdivide(c, count), f, profile) for c, f in zip(exact, fs)
                ]
                # Readback compares against independently selected design arcs.
                nominal = [
                    keyed_flange(mirrored(c[side]) * scale, f, profile) for c, f in zip(raw, fs)
                ]
                nominal_mid = [
                    keyed_flange(mirrored(c[side]) * scale, f, profile)
                    for c, f in zip(mid, (fs[1:] + fs[:-1]) / 2)
                ]
                for c, x in zip(mid, (xs[:-1] + xs[1:]) / 2):
                    _draw_arc(c, side, x, profile)
                path = out / f"{side}-{number:03}.stl"
                _save_stl(path, _part_mesh(zip(xs * scale, sections), beds[side], side))
                checks, observations = _inspect_part(
                    path,
                    xs * scale,
                    nominal,
                    nominal_mid,
                    beds[side],
                    profile,
                )
                checks["max_draw_relief_applied_m"] = max(
                    float(np.abs(surface - mirrored(source[side]) * scale).max())
                    for source, surface in zip(raw, exact)
                )
                cuts[side] = observations
                if side in previous_ends:
                    p_x, p_edges, p_outline = previous_ends[side]
                    x, edges = observations[0]
                    gap = abs(x - p_x)
                    face = outline_error(p_outline, edges)
                    if (
                        gap > 0
                        or face > profile.inspection_tolerance_m
                        or outline_error(outline(nominal[0], beds[side]), p_edges)
                        > profile.inspection_tolerance_m
                    ):
                        raise ValueError(
                            "adjacent axial tool faces have a gap, overlap or section mismatch"
                        )
                    joins.append(
                        {
                            "side": side,
                            "between": [number - 1, number],
                            "x_m": float(x),
                            "axial_gap_m": float(gap),
                            "section_error_m": face,
                        }
                    )
                previous_ends[side] = (*observations[-1], outline(nominal[-1], beds[side]))
                parts.append(
                    {
                        "file": path.name,
                        "side": side,
                        "segment": number,
                        "x_limits_m": [float(xs[0] * scale), float(xs[-1] * scale)],
                        "pull_direction": "positive_z" if sign == 1 else "negative_z",
                        **checks,
                    }
                )
                for i, (x, design, curve) in enumerate(zip(xs, raw, sections)):
                    exterior = mirrored(design[side])
                    surfaces = [
                        (side, "design", exterior),
                        (side, "compensated_nominal", exterior * scale),
                        (side, "cavity", exact[i]),
                        (side, "tool", outline(curve, beds[side])),
                    ]
                    drawings[i].extend(surfaces)
                    for _, kind, points in surfaces:
                        for y, z in points:
                            table.writerow(
                                [
                                    number,
                                    side,
                                    i,
                                    kind,
                                    format(x if kind == "design" else x * scale, ".12g"),
                                    format(y, ".12g"),
                                    format(z, ".12g"),
                                ]
                            )
                    if side == "hull":
                        rim = exterior[-1] * scale
                        trim.append(
                            {
                                "segment": number,
                                "station": i,
                                "x_m": float(x * scale),
                                "parting_yz_m": [[-rim[0], rim[1]], rim.tolist()],
                                "trim_yz_m": [
                                    [-rim[0] - profile.seam_trim_allowance_m, rim[1]],
                                    [rim[0] + profile.seam_trim_allowance_m, rim[1]],
                                ],
                            }
                        )
                if side == "hull":
                    rims = [float(c[-1, 0]) for c in exact]
                    for i, rim in enumerate(rims):
                        seams.append(rim)
                        if i + 1 < len(rims):
                            seams.append((rim + rims[i + 1]) / 2)
            for i, drawing in enumerate(drawings):
                _drawing(out / f"section-{number:03}-{i:03}.svg", drawing, xs[i], scale)
            if "deck" in cuts:
                assembly.append(
                    {"segment": number, **_check_mating(cuts["hull"], cuts["deck"], seams, profile)}
                )

    if "deck" in sides:
        parts.extend(_closing_plates(out, groups, beds, profile))
    write_assembly(out, parts)
    # Auxiliary trim instructions retain the modeled blank; cutting happens after cure.
    _save(
        out / "trim.json",
        {
            "brief_revision": profile.brief_revision,
            "brief_sha256": profile.brief_sha256,
            "seam": trim,
            "deck_postcure_marks": _trim(profile, geometry, hull.length_m),
            "cockpit": profile.cockpit.model_dump() if profile.cockpit else None,
            "cockpit_rim_allowance_m": profile.cockpit_rim_allowance_m,
            "inserts": [i.model_dump() for i in profile.inserts],
        },
    )
    _save(
        out / "assembly.json",
        {
            "datum": profile.datum,
            "units": "m",
            "placement": "All STL vertices share the tool-scaled design coordinate system.",
            "parts": [
                {"file": p["file"], "sha256": p["sha256"], "translation_m": [0, 0, 0]}
                for p in parts
            ],
            "parting": "Maximum starboard half-breadth and its port mirror at each station."
            if len(sides) == 2
            else "Lower hull rim.",
            "pull_convention": "Direction in which the design moves relative to the named tool part. Remove planar end stops before withdrawing the upper and lower tooling.",
            "registration": {
                "method": "Matched tapered integral bosses and recesses on the side flanges.",
                "height_m": profile.registration_height_m,
                "positions_in_each_segment": {"port": 0.25, "starboard": 0.75},
                "longitudinal_joint": "Butt faces registered to the indicated x planes; support and clamping are external.",
            },
            "longitudinal_joins": joins,
            "mating_checks": assembly,
            "bed_planes_z_m": beds,
        },
    )
    manifest = {
        "schema_version": "female-tool/1",
        "status": "go",
        "inspection_status": "passed",
        "units": "m",
        "hull_design_hash": hull.design_hash(),
        "profile_sha256": profile_digest,
        "brief_revision": profile.brief_revision,
        "brief_sha256": profile.brief_sha256,
        "surface": profile.surface,
        "layout": profile.layout,
        "compensation_scale": scale,
        "max_draw_relief_m": profile.max_draw_relief_m,
        "process_capability": profile.process_capability.model_dump()
        if profile.process_capability
        else None,
        "parts": parts,
        "assembly_checks": assembly,
        "longitudinal_joins": joins,
        "inspection_scope": "Serialized transverse contours at every loft station, join, end and interstation midpoint; piecewise-linear mold, nominal digital fit.",
        "physical_trial": "pending",
        "files": {p.name: _sha(p) for p in sorted(out.iterdir())},
    }
    _save(out / "manifest.json", manifest)
    return manifest


def build_female_tool(hull: Hull, profile: Path, out: Path) -> dict:
    """Build a deterministic CAD bundle into a fresh destination after inspecting every solid."""
    if out.exists() or out.is_symlink():
        raise ValueError("tool destination already exists")
    data = profile.read_bytes()
    spec = FemaleToolProfile.model_validate_json(data)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".female-tool-") as directory:
        staging = Path(directory) / "tool"
        staging.mkdir()
        report = _write_tool(hull, spec, hashlib.sha256(data).hexdigest(), staging)
        staging.rename(out)
    return report


def verify_female_tool(hull: Hull, profile: Path, directory: Path) -> dict:
    """Replay from design inputs and compare every staged file to the regenerated bytes."""
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("expected an independent female-tool directory")
    with TemporaryDirectory() as tmp:
        rebuilt = Path(tmp) / "tool"
        report = build_female_tool(hull, profile, rebuilt)
        expected = set(report["files"]) | {"manifest.json"}
        if {p.name for p in directory.iterdir()} != expected:
            raise ValueError("female-tool package membership differs from rebuilt package")
        for name in sorted(expected):
            path = directory / name
            if path.is_symlink() or not path.is_file() or _sha(path) != _sha(rebuilt / name):
                raise ValueError(f"female-tool member differs: {name}")
    return report
