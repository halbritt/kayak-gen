"""Sample the canonical closed hull at all declared ply and fit boundaries."""

from __future__ import annotations

from dataclasses import dataclass
import numpy as np

from kayakgen.eval.closed_volume.generated_body import _generated_cross_section_ring
from kayakgen.eval.closed_volume.schemas import ClosedVolumeTolerances
from kayakgen.model.hull import Hull
from kayakgen.services.laminate_profile import Coverage, Fit, Profile


@dataclass
class Shell:
    x: np.ndarray
    perimeter: np.ndarray
    rings: np.ndarray
    cell_x: np.ndarray
    areas: np.ndarray
    moments: np.ndarray
    pretrim_areas: np.ndarray

    def mask(self, coverage: list[Coverage]) -> np.ndarray:
        mids = (self.perimeter[:-1] + self.perimeter[1:]) / 2
        covered = np.zeros(self.areas.shape, dtype=bool)
        for zone in coverage:
            xx = (self.cell_x >= zone.x[0]) & (self.cell_x <= zone.x[1])
            uu = (mids >= zone.perimeter[0]) & (mids <= zone.perimeter[1])
            covered |= xx[:, None] & uu[None, :]
        return covered


def _triangles(a, b, c):
    area = np.linalg.norm(np.cross(b - a, c - a), axis=-1) / 2
    return area, area[..., None] * (a + b + c) / 3


def sample_shell(hull: Hull, profile: Profile) -> Shell:
    geometry = hull.to_geometry()
    zones = [zone for layer in profile.layers for zone in layer.coverage] + profile.cutouts
    openings_x = [
        0.5 + (o.center_x_m + offset) / hull.length_m
        for o in profile.deck_openings
        for offset in (-o.length_m / 2, 0, o.length_m / 2)
    ]
    if any(x <= 0 or x >= 1 for x in openings_x):
        raise ValueError("deck opening must lie between the stems")
    xs = np.unique(
        [
            *np.linspace(0, 1, profile.stations),
            *openings_x,
            *(f.station_fraction for f in profile.fits),
            *(x for zone in zones for x in zone.x),
        ]
    )
    us = np.unique(
        [
            *np.linspace(0, 1, profile.perimeter_intervals + 1),
            *(u for zone in zones for u in zone.perimeter),
        ]
    )
    rings = []
    for fraction in xs:
        x = (fraction - 0.5) * hull.length_m
        if (fraction == 0 and hull.bow_rake != 0) or (fraction == 1 and hull.stern_rake != 0):
            yz = np.zeros((len(us), 2))
        else:
            ring = _generated_cross_section_ring(geometry, x, ClosedVolumeTolerances())
            ring = np.vstack((ring, ring[:1]))
            distance = np.r_[0, np.linalg.norm(np.diff(ring, axis=0), axis=1).cumsum()]
            yz = np.column_stack([np.interp(us * distance[-1], distance, r) for r in ring.T])
        rings.append(np.column_stack([np.full(len(us), x), yz]))
    rings = np.asarray(rings)
    a, b = rings[:-1, :-1], rings[1:, :-1]
    c, d = rings[:-1, 1:], rings[1:, 1:]
    area1, moment1 = _triangles(a, b, c)
    area2, moment2 = _triangles(b, d, c)
    # Plumb ends have a finite closure face. Raked apex fans already occur in the strips.
    ends = []
    for ring in (rings[0], rings[-1]):
        ends.append(_triangles(ring[:-1], ring[1:], ring[:-1].mean(axis=0)))
    shell = Shell(
        xs,
        us,
        rings,
        np.r_[0, (xs[:-1] + xs[1:]) / 2, 1],
        np.vstack((ends[0][0], area1 + area2, ends[1][0])),
        np.concatenate((ends[0][1][None], moment1 + moment2, ends[1][1][None])),
        np.vstack((ends[0][0], area1 + area2, ends[1][0])),
    )
    polygons = [o.polygon() for o in profile.deck_openings]
    for index, polygon in enumerate(polygons):
        if any(not _separate(polygon, other) for other in polygons[:index]):
            raise ValueError("deck trim footprints overlap")
        _trim_footprint(shell, polygon)
    return shell


def _separate(a, b):
    for poly in (a, b):
        for dx, dy in np.diff(np.vstack((poly, poly[:1])), axis=0):
            left, right = a @ [-dy, dx], b @ [-dy, dx]
            if left.max() <= right.min() or right.max() <= left.min():
                return True
    return False


def _clip_triangle(triangle, polygon):
    """Intersect one lifted triangle with the vertical extrusion of a convex XY polygon."""
    result = list(triangle)
    for p, q in zip(polygon, np.roll(polygon, -1, axis=0)):
        if not result:
            break
        delta = q - p
        signed = [delta[0] * (v[1] - p[1]) - delta[1] * (v[0] - p[0]) for v in result]
        following = []
        for j, current in enumerate(result):
            if (signed[j] >= 0) != (signed[j - 1] >= 0):
                following.append(
                    result[j - 1]
                    + (current - result[j - 1]) * (signed[j - 1] / (signed[j - 1] - signed[j]))
                )
            if signed[j] >= 0:
                following.append(current)
        result = following
    return np.asarray(result)


def _trim_footprint(shell, polygon):
    lo, hi = polygon.min(axis=0), polygon.max(axis=0)
    projected_area = 0.0
    for i, (first, last) in enumerate(zip(shell.rings[:-1], shell.rings[1:]), 1):
        if last[0, 0] < lo[0] or first[0, 0] > hi[0]:
            continue
        for j in range(len(first) - 1):
            for a, b, c in (
                (first[j], last[j], first[j + 1]),
                (last[j], last[j + 1], first[j + 1]),
            ):
                if min(a[1], b[1], c[1]) > hi[1] or max(a[1], b[1], c[1]) < lo[1]:
                    continue
                if np.cross(b - a, c - a)[2] >= 0:  # only the outward-upward deck triangles
                    continue
                face = _clip_triangle((a, b, c), polygon)
                if len(face) < 3:
                    continue
                areas, moments = _triangles(face[0], face[1:-1], face[2:])
                shell.areas[i, j] -= areas.sum()
                shell.moments[i, j] -= moments.sum(axis=0)
                projected_area += (
                    abs(np.cross(face[1:-1] - face[0], face[2:] - face[0])[:, 2]).sum() / 2
                )
    target = (
        abs(
            np.sum(
                polygon[:, 0] * np.roll(polygon[:, 1], -1)
                - polygon[:, 1] * np.roll(polygon[:, 0], -1)
            )
        )
        / 2
    )
    if not np.isclose(target, projected_area, atol=1e-10, rtol=1e-8):
        raise ValueError("trim footprint does not lie on one accessible deck surface")
    shell.areas[:] = np.maximum(shell.areas, 0)


def deck_trim_points(hull, xy):
    """Independently lift the cut line onto the top intersection of each canonical body ring."""
    geom = hull.to_geometry()
    result = []
    for x, y in xy:
        ring = _generated_cross_section_ring(geom, float(x), ClosedVolumeTolerances())
        a, b = ring, np.roll(ring, -1, axis=0)
        valid = ((a[:, 0] - y) * (b[:, 0] - y) <= 0) & (a[:, 0] != b[:, 0])
        a, b = a[valid], b[valid]
        if not len(a):
            raise ValueError("trim coordinate lies outside the deck")
        top = np.max(a[:, 1] + (y - a[:, 0]) * (b[:, 1] - a[:, 1]) / (b[:, 0] - a[:, 0]))
        result.append([x, y, top])
    return np.array(result)


def _trim_section(ring, perimeter, openings):
    removed = []
    x = ring[0, 0]
    for opening in openings:
        poly = opening.polygon()
        before, after = poly, np.roll(poly, -1, axis=0)
        ids = (before[:, 0] > x) != (after[:, 0] > x)
        a, b = before[ids], after[ids]
        if len(a) != 2:
            continue
        ymin, ymax = sorted(a[:, 1] + (b[:, 1] - a[:, 1]) * (x - a[:, 0]) / (b[:, 0] - a[:, 0]))
        for j, (p, q) in enumerate(zip(ring[:-1], ring[1:])):
            if p[1] <= q[1] or q[1] >= ymax or p[1] <= ymin:
                continue
            u0, u1 = perimeter[j : j + 2]
            span = (u1 - u0) / (p[1] - q[1])
            removed.append(
                [
                    float(u0 + span * (p[1] - min(p[1], ymax))),
                    float(u0 + span * (p[1] - max(q[1], ymin))),
                ]
            )
    return removed


def _inner_ring(ring, slope, thickness):
    """Offset each sectional edge by its 3D normal thickness at fixed station x."""
    steps = np.diff(ring, axis=0)
    lengths = np.linalg.norm(steps, axis=1)
    if np.any(lengths < 1e-12):
        return None, []
    normals = np.column_stack((-steps[:, 1], steps[:, 0])) / lengths[:, None]
    # Local longitudinal slope increases the sectional offset required to achieve
    # a given through-thickness in the surface normal direction.
    distance = thickness * np.sqrt(1 + np.sum(normals * (slope[1:] + slope[:-1]) / 2, axis=1) ** 2)
    coords, indices = [], []
    for i, point in enumerate(ring[:-1]):
        n0, n1 = normals[i - 1], normals[i]
        d0, d1 = distance[i - 1], distance[i]
        # The discontinuity at a pad edge has two faces joined by a ply termination.
        if abs(d1 - d0) > 1e-10 and abs(thickness[i] - thickness[i - 1]) > 1e-10:
            coords.extend([point + d0 * n0, point + d1 * n1])
            indices.extend([i, i])
        else:
            bisector = n0 + n1
            den = np.dot(bisector, n1)
            if den < 1e-8:
                raise ValueError("section has an unresolved inner offset at a reversed edge")
            coords.append(point + (d0 + d1) / 2 * bisector / den)
            indices.append(i)
    return np.array(coords), indices


def _installed_arcs(ring, fractions, removed):
    """Clip nominal inner edges at actual openings, retaining the ply drop-off faces."""
    boundaries = sorted({v for interval in removed for v in interval})
    points = np.vstack((ring, ring[:1]))
    us = np.r_[fractions, 1.0]
    arcs, current = [], []
    for a, b, u, v in zip(points[:-1], points[1:], us[:-1], us[1:]):
        cuts = [u, *(z for z in boundaries if u < z < v), v]
        for start, end in zip(cuts[:-1], cuts[1:]):
            if any(lo < (start + end) / 2 < hi for lo, hi in removed):
                if current:
                    arcs.append(current)
                    current = []
                continue
            first = a if u == v else a + (b - a) * (start - u) / (v - u)
            last = b if u == v else a + (b - a) * (end - u) / (v - u)
            if not current:
                current.append(first.tolist())
            current.append(last.tolist())
    if current:
        arcs.append(current)
    return arcs


def _valid_offset(inner, outer):
    """Require a smaller positive polygon with no crossing non-neighboring edges."""

    def cross(a, b):
        return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]

    a, b = inner, np.roll(inner, -1, axis=0)
    inner_area = cross(a, b).sum()
    outer_area = cross(outer, np.roll(outer, -1, axis=0)).sum()
    if not 0 < inner_area <= outer_area + 1e-12:
        return False
    edge = b - a
    for i in range(len(a) - 2):
        end = len(a) - 1 if i == 0 else len(a)
        j = slice(i + 2, end)
        first = cross(edge[i], a[j] - a[i]) * cross(edge[i], b[j] - a[i])
        second = cross(edge[j], a[i] - a[j]) * cross(edge[j], b[i] - a[j])
        if np.any((first < -1.0e-20) & (second < -1.0e-20)):
            return False
    return True


def _span(poly, position, center):
    a, b = poly, np.roll(poly, -1, axis=0)
    crossing = (a[:, 1] > position) != (b[:, 1] > position)
    a, b = a[crossing], b[crossing]
    crossings = np.sort(a[:, 0] + (position - a[:, 1]) * (b[:, 0] - a[:, 0]) / (b[:, 1] - a[:, 1]))
    for lo, hi in zip(crossings[::2], crossings[1::2]):
        if lo <= center <= hi:
            return float(min(center - lo, hi - center) * 2)
    return 0.0


def _clearance(poly, fit: Fit) -> dict:
    bottom, top = fit.bottom_z_m, fit.bottom_z_m + fit.height_m
    z = np.unique([bottom, top, *(v for v in poly[:, 1] if bottom < v < top)])
    # On a linear-edged contour the span varies linearly between successive vertex levels.
    probes = np.r_[np.nextafter(z[:-1], z[1:]), np.nextafter(z[1:], z[:-1])]
    width = min(_span(poly, level, fit.center_y_m) for level in probes)
    return {
        "available_width_over_required_height_m": width,
        "width_margin_m": width - fit.width_m,
        "status": "pass" if width >= fit.width_m else "hold",
    }


def interior(shell: Shell, profile: Profile, thickness, cutout) -> tuple[list, list, list]:
    sections, fits, holds = [], [], []
    xyz = shell.rings
    slopes = np.gradient(xyz[:, :, 1:], xyz[:, 0, 0], axis=0)
    for i, (fraction, ring) in enumerate(zip(shell.x, xyz)):
        adjacent = thickness[max(1, i) : min(len(xyz), i + 2)]
        # Width and height use the larger stack on either side of a layer boundary.
        thick = np.max(adjacent, axis=0)
        row = {
            "x_m": float(ring[0, 0]),
            "station_fraction": float(fraction),
            "outer_yz_m": ring[:-1, 1:].tolist(),
            "thickness_mm_low_high": [
                pair.tolist() if np.isfinite(pair).all() else None for pair in thick
            ],
        }
        nominal = worst = None
        indices = []
        if np.isfinite(thick).all():
            nominal, indices = _inner_ring(ring[:, 1:], slopes[i], thick.mean(axis=1) / 1000)
            worst, _ = _inner_ring(ring[:, 1:], slopes[i], thick[:, 1] / 1000)
        if worst is not None and not _valid_offset(worst, ring[:-1, 1:]):
            holds.append(f"invalid inner offset at station fraction {fraction:g}")
            nominal = worst = None
        removed = np.any(cutout[max(1, i) : min(len(xyz), i + 2)], axis=0)
        row["cutout_perimeter_intervals"] = [
            [float(shell.perimeter[j]), float(shell.perimeter[j + 1])]
            for j in np.flatnonzero(removed)
        ]
        row["cutout_perimeter_intervals"].extend(
            _trim_section(ring, shell.perimeter, profile.deck_openings)
        )
        row["nominal_inner_yz_m"] = nominal.tolist() if nominal is not None else None
        row["installed_inner_arcs_yz_m"] = (
            None
            if nominal is None
            else _installed_arcs(
                nominal, shell.perimeter[indices], row["cutout_perimeter_intervals"]
            )
        )
        sections.append(row)
        for fit in profile.fits:
            if fit.station_fraction != fraction:
                continue
            if worst is None:
                result = {
                    "status": "hold",
                    "reason": "station has an unresolved inner contour",
                }
            else:
                result = _clearance(worst, fit)
                if row["cutout_perimeter_intervals"]:
                    result["cutout_basis"] = (
                        "conservative clearance inside the continued shell envelope"
                    )
                    if result["status"] == "hold":
                        result["reason"] = "fit extends beyond the continued section at a cutout"
            if result["status"] == "hold":
                holds.append(
                    f"{fit.name}: fit unresolved or envelope interferes with inner surface"
                )
            fits.append({**fit.model_dump(), **result})
    return sections, fits, holds
