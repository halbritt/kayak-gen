"""HullGeometry interface and the lofted parametric implementation.

The lofted implementation here is a port of the original ``KayakGenerator``
(``generator.py``) onto the ``Hull`` aggregate. The math is unchanged — the
golden tests pin its behavior — but the parameters are owned by ``Hull``
and a small set of public accessors (``waterplane``, ``keel_line``,
``deck_centreline``, ``section_area``) replace the underscore-prefixed
calls the GUI used to reach for.

The :class:`DistributionV2Geometry` class implements the RFC 0048
distribution-model successor: it consumes an explicit
``DistributionV2Spec`` (half-breadth, draft, deck-freeboard, rocker,
section-area distributions plus a cross-section family literal) and
produces both the canonical closed-body section ring and the derived
open inspection sections via the same public API.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

import numpy as np
from stl import mesh as numpy_stl_mesh

from kayakgen.model.distribution_v2 import (
    CrossSectionFamily,
    DistributionV2Spec,
    LongitudinalDistribution,
)
from kayakgen.model.hull import Hull
from kayakgen.model.surface_fairing import cosine_station_grid, fit_half_surface, interp_linear_axis

PartType = Literal["hull", "deck"]


class HullGeometry(ABC):
    """Read-only geometry derived from a :class:`Hull`."""

    hull: Hull

    @abstractmethod
    def section(self, x: float, part: PartType) -> np.ndarray:
        """Return the (y, z) cross-section points of the given part at station ``x``."""

    @abstractmethod
    def mesh(self, part: PartType, stations: int | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Return ``(vertices, faces)`` arrays for the given part."""

    @abstractmethod
    def waterplane(self, n: int = 200) -> np.ndarray:
        """Return ``(x, half_beam)`` samples of the design waterline."""

    @abstractmethod
    def keel_line(self, n: int = 200) -> np.ndarray:
        """Return ``(x, z)`` samples of the keel along the centerline."""

    @abstractmethod
    def deck_centreline(self, n: int = 200) -> np.ndarray:
        """Return ``(x, z)`` samples of the deck along the centerline."""

    @abstractmethod
    def section_area(self, x: float) -> float:
        """Return the cross-sectional submerged area at station ``x``."""

    @abstractmethod
    def half_breadth_grid(
        self, n_stations: int, n_depths: int
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Return ``(xs, depths, half_breadths)`` for resistance integration."""


class LoftedHullGeometry(HullGeometry):
    """Lofted, parametric hull geometry — the original kayak-gen math."""

    NUM_STATIONS = 150
    NUM_POINTS = 40

    def __init__(self, hull: Hull) -> None:
        self.hull = hull
        self.num_stations = self.NUM_STATIONS
        self.num_points = self.NUM_POINTS

    # Convenience aliases used by the legacy GUI; kept private to the
    # implementation so callers can't reach across the abstraction.
    @property
    def L(self) -> float:
        return self.hull.length_m

    @property
    def B(self) -> float:
        return self.hull.beam_oa_m

    @property
    def B_wl(self) -> float:
        """Beam at the design waterline; falls back to overall beam if unset."""
        return self.hull.beam_wl_m if self.hull.beam_wl_m is not None else self.hull.beam_oa_m

    def _half_beam_for_part(self, part: PartType) -> float:
        """Half-beam to use at midship for ``part``.

        The hull (wetted surface) tapers from the keel up to the waterline
        at ``beam_wl``; the deck (topside surface) carries the overall beam
        ``beam_oa``. When ``beam_wl_m`` is None on the Hull, both fall back
        to the overall beam, preserving legacy behaviour.
        """
        return (self.B_wl if part == "hull" else self.B) / 2.0

    @property
    def T(self) -> float:
        return self.hull.draft_m

    @property
    def H(self) -> float:
        return self.hull.deck_height_m

    @property
    def Cp(self) -> float:
        return self.hull.Cp

    @property
    def Cm(self) -> float:
        return self.hull.Cm

    @property
    def deck_power(self) -> float:
        return self.hull.deck_flatness

    @property
    def center_ratio(self) -> float:
        return self.hull.center_box_ratio

    # ----- shape helpers (ported verbatim from KayakGenerator) -----

    def _get_area_fraction(self, x: float) -> float:
        x_norm = (2 * x) / self.L
        if abs(x_norm) >= 0.9999:
            return 0.0
        exponent = self.Cp / (1.0 - self.Cp)
        return 1 - abs(x_norm) ** exponent

    PLUMB_TRANSITION_FRAC = 0.05  # RFC 0004 §"Modified decay function"

    def _plumb_transition_decay(self, x: float) -> float:
        """Full-size until the final plumb transition near either end."""
        x_norm = abs((2 * x) / self.L)
        if x_norm <= 1.0 - self.PLUMB_TRANSITION_FRAC:
            return 1.0
        phase = (1.0 - x_norm) / self.PLUMB_TRANSITION_FRAC
        return float(max(0.0, min(1.0, phase)))

    def _rake_for_x(self, x: float) -> float:
        """Return the side-specific stem rake under the RFC 0028 X convention."""
        return self.hull.bow_rake if x <= 0.0 else self.hull.stern_rake

    def _is_exact_plumb_endpoint(self, x: float) -> bool:
        if np.isclose(x, -self.L / 2, rtol=0.0, atol=1e-12):
            return self.hull.bow_rake == 0.0
        if np.isclose(x, self.L / 2, rtol=0.0, atol=1e-12):
            return self.hull.stern_rake == 0.0
        return False

    def _end_decay(self, x: float) -> float:
        """Blended decay between fully raked (sqrt area) and fully plumb.

        ``hull.bow_rake`` and ``hull.stern_rake`` interpolate independently:
        1.0 reproduces the original raked loft (``sqrt(area_fraction)``),
        0.0 produces a near-vertical stem with the keel held at full draft
        until the last ``PLUMB_TRANSITION_FRAC`` of that half-length.
        Intermediate values blend linearly.
        """
        frac = self._get_area_fraction(x)
        if frac <= 0.0:
            return 0.0
        raked = np.sqrt(frac)
        plumb = self._plumb_transition_decay(x)
        rake = self._rake_for_x(x)
        return float(rake * raked + (1.0 - rake) * plumb)

    def _get_deck_height_scaling(self, x: float) -> float:
        x_norm = abs((2 * x) / self.L)
        if x_norm <= self.center_ratio:
            raked = 1.0
        else:
            decay_phase = (x_norm - self.center_ratio) / (1.0 - self.center_ratio)
            raked = 1 - decay_phase**2
        plumb = self._plumb_transition_decay(x)
        rake = self._rake_for_x(x)
        return float(rake * raked + (1.0 - rake) * plumb)

    def _get_slice_points(
        self,
        x: float,
        part_type: PartType,
        *,
        closed_body_endpoint: bool = False,
    ) -> np.ndarray:
        # _end_decay blends raked (sqrt-of-area-fraction, the legacy form)
        # with plumb (full-draft until the last PLUMB_TRANSITION_FRAC of the
        # half-length). With bow_rake/stern_rake=1.0 (default) it reproduces
        # the original loft bit-for-bit; the golden tests pin this.
        force_plumb_endpoint = closed_body_endpoint and self._is_exact_plumb_endpoint(x)
        hull_decay = 1.0 if force_plumb_endpoint else self._end_decay(x)

        local_B = self._half_beam_for_part(part_type) * hull_decay
        local_T = self.T * hull_decay
        deck_scale = 1.0 if force_plumb_endpoint else self._get_deck_height_scaling(x)
        local_Deck = (self.H - self.T) * deck_scale

        if local_B < 0.0001:
            local_B = 0.0001

        starboard_pts: list[list[float]] = []

        if part_type == "hull":
            angles = np.linspace(-np.pi / 2, 0, self.num_points)
            m = 2.0 + (self.Cm - 0.78) * 5
            for theta in angles:
                t_norm = (theta + np.pi / 2) / (np.pi / 2)
                y = local_B * (t_norm ** (1 / m))
                z = -local_T + (local_T * t_norm)
                starboard_pts.append([y, z])
        elif part_type == "deck":
            ys = np.linspace(0, local_B, self.num_points)
            for y in ys:
                y_norm = y / local_B
                z = local_Deck * (1 - y_norm**self.deck_power)
                starboard_pts.append([y, z])
        else:
            raise ValueError(f"unknown part_type: {part_type!r}")

        points: list[list[float]] = []
        for i in range(len(starboard_pts) - 1, -1, -1):
            p = starboard_pts[i]
            points.append([-p[0], p[1]])
        for i in range(1, len(starboard_pts)):
            p = starboard_pts[i]
            points.append([p[0], p[1]])

        return np.array(points)

    # ----- HullGeometry interface -----

    def section(self, x: float, part: PartType) -> np.ndarray:
        """Cross-section ring at ``x`` using the open-loft end-decay.

        This is the loft used by the open hull/deck STL surfaces. The result
        is *not* watertight at the ends — exact plumb-stem endpoint closure
        is handled separately by :meth:`section_for_closed_body`.
        """

        return self._get_slice_points(x, part)

    def section_for_closed_body(self, x: float, part: PartType) -> np.ndarray:
        """Cross-section ring at ``x`` honoring exact plumb-stem closure.

        ``kayakgen.eval.closed_volume`` uses this ring to assemble a closed
        body. At endpoints where ``bow_rake==0`` or
        ``stern_rake==0`` the section snaps to the exact plumb-stem ring
        instead of decaying to zero; elsewhere the behaviour is identical
        to :meth:`section`.
        """

        return self._get_slice_points(x, part, closed_body_endpoint=True)

    def mesh(
        self, part: PartType, stations: int | None = None
    ) -> tuple[np.ndarray, np.ndarray]:
        n = stations if stations is not None else self.num_stations
        x_positions = np.linspace(-self.L / 2, self.L / 2, n)

        all_slices: list[np.ndarray] = []
        for x in x_positions:
            slice_pts = self._get_slice_points(x, part)
            full_pts = np.column_stack(
                (np.full(len(slice_pts), x), slice_pts[:, 0], slice_pts[:, 1])
            )
            all_slices.append(full_pts)

        vertices = np.vstack(all_slices)
        pts_per_slice = len(all_slices[0])
        num_slices = len(all_slices)

        faces: list[list[int]] = []
        for i in range(num_slices - 1):
            s = i * pts_per_slice
            t = (i + 1) * pts_per_slice
            for j in range(pts_per_slice - 1):
                c1, c2, n1, n2 = s + j, s + j + 1, t + j, t + j + 1
                if part == "hull":
                    faces.extend([[c1, n1, c2], [c2, n1, n2]])
                else:
                    faces.extend([[c1, n2, c2], [c2, n2, n1]])

        return vertices, np.array(faces)

    def waterplane(self, n: int = 200) -> np.ndarray:
        xs = np.linspace(-self.L / 2, self.L / 2, n)
        half = np.array([(self.B_wl / 2.0) * self._end_decay(x) for x in xs])
        return np.column_stack((xs, half))

    def keel_line(self, n: int = 200) -> np.ndarray:
        xs = np.linspace(-self.L / 2, self.L / 2, n)
        zs = np.array([-self.T * self._end_decay(x) for x in xs])
        return np.column_stack((xs, zs))

    def deck_centreline(self, n: int = 200) -> np.ndarray:
        xs = np.linspace(-self.L / 2, self.L / 2, n)
        zs = np.array([(self.H - self.T) * self._get_deck_height_scaling(x) for x in xs])
        return np.column_stack((xs, zs))

    def section_area(self, x: float) -> float:
        pts = self._get_slice_points(x, "hull")
        if len(pts) < 3:
            return 0.0
        ys = pts[:, 0]
        zs = pts[:, 1]
        return float(0.5 * abs(np.sum(ys * np.roll(zs, -1) - np.roll(ys, -1) * zs)))

    def half_breadth_grid(
        self, n_stations: int, n_depths: int
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Sample submerged half-breadth on a regular ``x``/depth grid."""
        xs = np.linspace(-self.L / 2, self.L / 2, n_stations)
        depths = np.linspace(0.0, self.T, n_depths)
        m = 2.0 + (self.Cm - 0.78) * 5
        f_grid = np.zeros((n_stations, n_depths))

        for i, x in enumerate(xs):
            decay = self._end_decay(x)
            local_T = self.T * decay
            local_half_B = (self.B_wl / 2.0) * decay
            if local_T <= 0 or local_half_B <= 0:
                continue
            for j, depth in enumerate(depths):
                if depth >= local_T:
                    continue
                t_norm = 1.0 - depth / local_T
                f_grid[i, j] = local_half_B * (t_norm ** (1.0 / m))

        return xs, depths, f_grid

    # ----- legacy API kept for the GUI shim and tests -----

    def get_mesh_arrays(
        self, part_type: PartType, stations: int | None = None
    ) -> tuple[np.ndarray, np.ndarray]:
        return self.mesh(part_type, stations)

    def generate_stl(self, part_type: PartType, filename: str) -> None:
        vertices, faces = self.mesh(part_type)
        data = np.zeros(len(faces), dtype=numpy_stl_mesh.Mesh.dtype)
        mesh_obj = numpy_stl_mesh.Mesh(data)
        for i, f in enumerate(faces):
            for j in range(3):
                mesh_obj.vectors[i][j] = vertices[f[j], :]
        mesh_obj.save(filename)
        print(f"Saved {filename}")


# ---------------------------------------------------------------------------
# RFC 0048 — Geometry V2 distribution-model strategy
# ---------------------------------------------------------------------------


def _sample_scalar_or_distribution(
    value: float | LongitudinalDistribution,
    xi: float,
) -> float:
    """Sample a scalar-or-:class:`LongitudinalDistribution` at one ``xi``."""

    if isinstance(value, (int, float)):
        return float(value)
    return float(value.sample(xi)[0])


def _section_round(
    half_breadth: float,
    draft: float,
    n: int,
    *,
    deadrise_rad: float,
    exponent: float = 2.0,
    side_exponent: float | None = None,
) -> np.ndarray:
    """Round (sinh-shaped) family: today's default loft sampled by angle.

    Parametrization mirrors the lofted family's m=2 fall-back (rounded
    bottom) and lets ``deadrise_rad`` tilt the keel tangent upward,
    matching the "deeper-V" notion at small deadrise.

    ``exponent`` (RFC 0089) sets the fullness: without deadrise the arc
    is ``z = -draft * (1 - (y / half_breadth) ** exponent)``. Stations
    keep the breadth spacing of the exponent-2 arc for every exponent,
    so a full section does not crowd its points into the bilge.

    ``side_exponent`` (RFC 0089 stage 6) turns the side up to the
    waterline. At 2 and above ``z = -draft * (1 - (y / half_breadth) **
    exponent) ** (1 / side_exponent)``, so the arc meets the waterline
    vertically with finite curvature; between 1 and 2 the quadratic
    blend ``(2 - side_exponent) * (-z / draft) + (side_exponent - 1) *
    (-z / draft) ** 2 = 1 - (y / half_breadth) ** exponent`` eases the
    waterline flare from the stage 1 curve at 1 down to vertical at 2
    without the infinite waterline curvature of a fractional root.
    """

    if side_exponent is not None:
        theta = np.linspace(0.0, np.pi / 2.0, n)
        if side_exponent < 2.0:
            zeta = np.cos(theta)
            u = (2.0 - side_exponent) * zeta + (side_exponent - 1.0) * (zeta**2)
            rel = np.clip(1.0 - u, 0.0, 1.0) ** (1.0 / exponent)
        else:
            zeta = np.cos(theta) ** (2.0 / side_exponent)
            rel = np.sin(theta) ** (2.0 / exponent)
        y = half_breadth * rel
        z = -draft * zeta
        z = z + np.tan(deadrise_rad) * y * (1.0 - rel**2)
        z = np.minimum(z, 0.0)
        z[-1] = 0.0
        y[0] = 0.0
        y[-1] = half_breadth
        return np.column_stack((y, z))

    angles = np.linspace(-np.pi / 2.0, 0.0, n)
    t_norm = (angles + np.pi / 2.0) / (np.pi / 2.0)
    y = half_breadth * (t_norm ** (1.0 / 2.0))
    # base z runs from -draft to 0 as t_norm sweeps 0->1
    if exponent == 2.0:
        z_base = -draft + draft * t_norm
    else:
        z_base = -draft + draft * t_norm ** (exponent / 2.0)
    # deadrise raises the keel above -draft by tan(angle)*y_local
    z = z_base + np.tan(deadrise_rad) * y * (1.0 - t_norm)
    z = np.minimum(z, 0.0)
    z[-1] = 0.0
    y[-1] = half_breadth
    return np.column_stack((y, z))


def _section_shallow_arch(
    half_breadth: float,
    draft: float,
    n: int,
    *,
    deadrise_rad: float,
) -> np.ndarray:
    """Shallow-arch family: a flat-floored arc clipped from a wide circle.

    Models classic touring-kayak shallow-arch sections by sampling the
    upper quadrant of an ellipse with vertical-to-horizontal ratio
    ``draft / half_breadth`` and a small deadrise lift.

    The parametrization walks ``t`` from 0 (keel) to 1 (waterline)
    with ``y = half_breadth * sqrt(1 - (1-t)^2)`` (ellipse quadrant)
    and ``z = -draft * (1 - t)^1.5`` (slightly flat-bottomed lift).
    """

    t = np.linspace(0.0, 1.0, n)
    y = half_breadth * np.sqrt(np.clip(1.0 - (1.0 - t) ** 2.0, 0.0, None))
    z = -draft * (1.0 - t) ** 1.5
    z = z + np.tan(deadrise_rad) * y * (1.0 - t)
    # Clamp to the waterline; deadrise lift can push interior points
    # above z=0 otherwise.
    z = np.minimum(z, 0.0)
    z[-1] = 0.0
    y[-1] = half_breadth
    return np.column_stack((y, z))


def _section_shallow_v(
    half_breadth: float,
    draft: float,
    n: int,
    *,
    deadrise_rad: float,
    chine_radius: float,
) -> np.ndarray:
    """Shallow-V family: low deadrise filleted into a near-flat run.

    The section is two segments: a straight V from the keel up to a
    chine-radius transition, then a near-flat run out to the
    waterline. ``deadrise_rad`` (typically <= 15°) controls the slope.
    """

    base_deadrise = max(deadrise_rad, np.radians(5.0))
    return _section_v_with_fillet(
        half_breadth,
        draft,
        n,
        deadrise_rad=base_deadrise,
        chine_radius=chine_radius,
        slope_cap=np.tan(np.radians(20.0)),
    )


def _section_deep_v(
    half_breadth: float,
    draft: float,
    n: int,
    *,
    deadrise_rad: float,
    chine_radius: float,
) -> np.ndarray:
    """Deep-V family: high deadrise into a soft chine."""

    base_deadrise = max(deadrise_rad, np.radians(15.0))
    return _section_v_with_fillet(
        half_breadth,
        draft,
        n,
        deadrise_rad=base_deadrise,
        chine_radius=chine_radius,
        slope_cap=np.tan(np.radians(60.0)),
    )


def _section_v_with_fillet(
    half_breadth: float,
    draft: float,
    n: int,
    *,
    deadrise_rad: float,
    chine_radius: float,
    slope_cap: float,
) -> np.ndarray:
    """Shared V+fillet sampler used by shallow-V and deep-V families."""

    # If the V slope at the keel times the half-beam already meets the
    # full draft, the section is pure V; otherwise blend with a fillet.
    slope = min(np.tan(deadrise_rad), slope_cap)
    n_v = max(n // 2, 4)
    n_top = n - n_v
    # Bottom segment: straight V from keel to the chine point.
    chine_y = half_breadth * 0.6
    chine_z = -draft + slope * chine_y
    y_v = np.linspace(0.0, chine_y, n_v)
    z_v = -draft + slope * y_v
    # Optional radius transition is folded into the chine point itself
    # by softening the topside section with a quadratic.
    softness = max(chine_radius, 1e-4)
    y_top = np.linspace(chine_y, half_breadth, n_top + 1)[1:]
    rel = (y_top - chine_y) / max(half_breadth - chine_y, 1e-9)
    z_top = chine_z + (0.0 - chine_z) * (rel ** (1.0 + softness * 4.0))
    y = np.concatenate([y_v, y_top])
    z = np.concatenate([z_v, z_top])
    # Ensure last point is exactly at waterline.
    z[-1] = 0.0
    y[-1] = half_breadth
    return np.column_stack((y, z))


def _section_hard_chine(
    half_breadth: float,
    draft: float,
    n: int,
    *,
    deadrise_rad: float,
    chine_radius: float,
) -> np.ndarray:
    """Hard-chine family: single sharp bilge at ~60% of the half-beam.

    The section is two straight segments joined at the chine. ``chine_radius``
    rounds the corner by sampling additional points along an arc.
    """

    chine_y = half_breadth * 0.6
    slope = np.tan(max(deadrise_rad, np.radians(8.0)))
    chine_z = -draft + slope * chine_y
    radius = min(chine_radius, half_breadth * 0.4, draft * 0.4)
    n_v = max(n // 2 - 2, 3)
    n_arc = 5 if radius > 1e-4 else 0
    n_top = n - n_v - n_arc
    y_v = np.linspace(0.0, chine_y - radius, n_v)
    z_v = -draft + slope * y_v
    if n_arc > 0:
        thetas = np.linspace(np.pi, np.pi / 2.0, n_arc)
        cy = chine_y - radius
        cz = chine_z + radius * (1.0 - 0.0)  # center above the V slope by radius
        y_arc = cy - radius * np.cos(thetas)
        z_arc = cz + radius * np.sin(thetas) - radius
    else:
        y_arc = np.array([])
        z_arc = np.array([])
    # Topside: straight slab to the gunwale at z=0.
    y_top_start = chine_y if n_arc == 0 else float(y_arc[-1])
    z_top_start = chine_z if n_arc == 0 else float(z_arc[-1])
    y_top = np.linspace(y_top_start, half_breadth, n_top + 1)[1:]
    rel = (y_top - y_top_start) / max(half_breadth - y_top_start, 1e-9)
    z_top = z_top_start + (0.0 - z_top_start) * rel
    y = np.concatenate([y_v, y_arc, y_top])
    z = np.concatenate([z_v, z_arc, z_top])
    z[-1] = 0.0
    y[-1] = half_breadth
    return np.column_stack((y, z))


def _section_multi_chine(
    half_breadth: float,
    draft: float,
    n: int,
    *,
    deadrise_rad: float,
    chine_radius: float,
    chine_count: int,
) -> np.ndarray:
    """Multi-chine family: 2-4 polygonal facets between keel and gunwale.

    Builds an angle-stepped polygonal profile in the (y, z) plane,
    softened at each vertex by ``chine_radius``. ``chine_count`` is
    clamped to ``[2, 4]`` (the multi-chine literal value).
    """

    chine_count = max(2, min(int(chine_count), 4))
    base_deadrise = max(deadrise_rad, np.radians(5.0))
    # Define chine vertices at evenly-spaced fractions of the (y, z)
    # diagonal between the keel point (0, -draft) and gunwale
    # (half_breadth, 0). The first segment honors the deadrise slope.
    fractions = np.linspace(0.0, 1.0, chine_count + 2)  # includes keel + gunwale
    vertices_y: list[float] = []
    vertices_z: list[float] = []
    # Keel
    vertices_y.append(0.0)
    vertices_z.append(-draft)
    slope = np.tan(base_deadrise)
    for f in fractions[1:-1]:
        y_v = half_breadth * f
        z_v = -draft + slope * y_v * (1.0 - 0.5 * f) + (0.0 - (-draft)) * (f ** 2.2) * 0.7
        # Clamp z below or at waterline.
        z_v = min(z_v, -0.01 * draft)
        vertices_y.append(y_v)
        vertices_z.append(z_v)
    # Gunwale
    vertices_y.append(half_breadth)
    vertices_z.append(0.0)

    # Allocate sample budget per segment.
    n_segments = len(vertices_y) - 1
    per_seg = max(n // n_segments, 3)
    ys: list[float] = []
    zs: list[float] = []
    for i in range(n_segments):
        seg_n = per_seg + (1 if i == n_segments - 1 else 0)
        y_seg = np.linspace(vertices_y[i], vertices_y[i + 1], seg_n + 1)
        z_seg = np.linspace(vertices_z[i], vertices_z[i + 1], seg_n + 1)
        if i == 0:
            ys.extend(y_seg)
            zs.extend(z_seg)
        else:
            ys.extend(y_seg[1:])
            zs.extend(z_seg[1:])

    ys_arr = np.array(ys, dtype=float)
    zs_arr = np.array(zs, dtype=float)
    if len(ys_arr) != n:
        # Resample to exactly n points along the running arc length so
        # ring counts stay stable across stations.
        dy = np.diff(ys_arr)
        dz = np.diff(zs_arr)
        d = np.concatenate([[0.0], np.cumsum(np.hypot(dy, dz))])
        if d[-1] <= 0:
            d = np.linspace(0.0, 1.0, len(ys_arr))
        target = np.linspace(0.0, d[-1], n)
        ys_arr = np.interp(target, d, ys_arr)
        zs_arr = np.interp(target, d, zs_arr)
    # Smoothing of chine vertices is implicit in the resampling; the
    # ``chine_radius_m`` parameter modulates a final small averaging
    # pass for visual smoothness on the section ring.
    if chine_radius > 0.0 and len(ys_arr) >= 5:
        window = max(3, int(round(chine_radius * 1000.0)))
        window = min(window, 5)
        kernel = np.ones(window) / window
        # Extend each end by point reflection before averaging. A plain
        # ``mode="same"`` pads with zeros, which dragged the points next
        # to the keel and the waterline edge toward the origin and left
        # a notch in the section at both ends.
        half = window // 2

        def _smooth(values: np.ndarray) -> np.ndarray:
            head = 2.0 * values[0] - values[half:0:-1]
            tail = 2.0 * values[-1] - values[-2 : -half - 2 : -1]
            return np.convolve(np.concatenate((head, values, tail)), kernel, mode="valid")

        ys_smooth = _smooth(ys_arr)
        zs_smooth = _smooth(zs_arr)
        # Preserve endpoints exactly.
        ys_smooth[0] = ys_arr[0]
        ys_smooth[-1] = ys_arr[-1]
        zs_smooth[0] = zs_arr[0]
        zs_smooth[-1] = zs_arr[-1]
        ys_arr, zs_arr = ys_smooth, zs_smooth
    return np.column_stack((ys_arr, zs_arr))


_CROSS_SECTION_FAMILIES = {
    "round": _section_round,
    "shallow_arch": _section_shallow_arch,
    "shallow_v": _section_shallow_v,
    "deep_v": _section_deep_v,
    "hard_chine": _section_hard_chine,
    "multi_chine": _section_multi_chine,
}


@dataclass(frozen=True)
class _TopsideFrame:
    half_b: float
    freeboard: float
    sheer_half_b: float
    sheer_z: float
    exponent: float
    control_y: float
    control_z: float


def _arc_length(points: np.ndarray) -> np.ndarray:
    return np.concatenate(([0.0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))))


def _solve_d3_banded(fid: np.ndarray, lw: np.ndarray, rhs: np.ndarray) -> np.ndarray:
    """Solve (diag(fid) + D3.T @ diag(lw) @ D3) X = rhs in O(m) via 7-diagonal LDL^T."""

    m = len(fid)
    d0 = fid.copy()
    d0[:-3] += lw
    d0[1:-2] += 9.0 * lw
    d0[2:-1] += 9.0 * lw
    d0[3:] += lw
    d1 = np.zeros(m - 1)
    d1[:-2] -= 3.0 * lw
    d1[1:-1] -= 9.0 * lw
    d1[2:] -= 3.0 * lw
    d2 = np.zeros(m - 2)
    d2[:-1] += 3.0 * lw
    d2[1:] += 3.0 * lw
    d3 = -lw.copy()

    l1, l2, l3 = np.zeros(m - 1), np.zeros(m - 2), np.zeros(m - 3)
    for j in range(m):
        dj = d0[j]
        if j + 1 < m:
            v1 = d1[j]
            l1[j] = v1 / dj
            d0[j + 1] -= l1[j] * v1
        if j + 2 < m:
            v2 = d2[j]
            l2[j] = v2 / dj
            d0[j + 2] -= l2[j] * v2
            d1[j + 1] -= l1[j] * v2
        if j + 3 < m:
            v3 = d3[j]
            l3[j] = v3 / dj
            d0[j + 3] -= l3[j] * v3
            d1[j + 2] -= l2[j] * v3
            d2[j + 1] -= l1[j] * v3

    out = rhs.copy()
    for j in range(m):
        if j + 1 < m:
            out[j + 1] -= l1[j] * out[j]
        if j + 2 < m:
            out[j + 2] -= l2[j] * out[j]
        if j + 3 < m:
            out[j + 3] -= l3[j] * out[j]
    out /= d0[:, None]
    for j in range(m - 1, -1, -1):
        if j + 1 < m:
            out[j] -= l1[j] * out[j + 1]
        if j + 2 < m:
            out[j] -= l2[j] * out[j + 2]
        if j + 3 < m:
            out[j] -= l3[j] * out[j + 3]
    return out


_SURFACE_FAIRING_NET_CACHE: dict[
    str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]
] = {}


def _resample_outline_by_turning(points: np.ndarray, n: int) -> np.ndarray:
    steps = np.diff(points, axis=0)
    length = np.concatenate(([0.0], np.cumsum(np.linalg.norm(steps, axis=1))))
    heading = np.unwrap(np.arctan2(steps[:, 1], steps[:, 0]))
    turning = np.concatenate(([0.0, 0.0], np.cumsum(np.abs(np.diff(heading)))))
    weight = length / max(float(length[-1]), 1e-15)
    if turning[-1] > 1e-12:
        weight = 0.5 * weight + 0.5 * turning / float(turning[-1])
    at = np.linspace(0.0, 1.0, n)
    ring = np.column_stack(
        (np.interp(at, weight, points[:, 0]), np.interp(at, weight, points[:, 1]))
    )
    ring[0] = points[0]
    ring[-1] = points[-1]
    return ring


class DistributionV2Geometry(HullGeometry):
    """Distribution-model strategy implementing RFC 0048.

    The canonical body is the source of truth. Every public accessor
    consumes the same per-station ring derived from the spec's
    longitudinal distributions and the chosen cross-section family.

    * :meth:`section_for_closed_body` returns the canonical ring (port
      ↔ starboard ↔ deck, walking counterclockwise in the (y, z) plane)
      that the RFC 0022 generated-closed-body builder consumes.
    * :meth:`section` returns the *derived* open inspection section for
      ``part``: the lower hull arc for ``hull`` and the upper deck arc
      for ``deck``. Both are sliced out of the canonical ring.

    The two halves agree by construction: the open inspection STL is
    derived from the canonical body, so the closed-body diagnostics
    chain (RFC 0021 + RFC 0023 + RFC 0040 + RFC 0045) needs no separate
    code path.
    """

    NUM_STATIONS = 150
    NUM_POINTS = 40

    def __init__(self, hull: Hull) -> None:
        if hull.distribution_v2 is None:
            raise ValueError("DistributionV2Geometry requires hull.distribution_v2 to be set")
        self.hull = hull
        self.spec: DistributionV2Spec = hull.distribution_v2
        self.num_stations = self.NUM_STATIONS
        self.num_points = self.NUM_POINTS
        self._faired_cache: dict[float, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
        self._surface_fairing_cache: (
            tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None
        ) = None

    # ----- coordinate helpers -----

    @property
    def L(self) -> float:
        return float(self.hull.length_m)

    def _xi_for_x(self, x: float) -> float:
        """Convert physical station ``x`` (m) to normalized ``xi`` ∈ [-1, 1]."""

        return float((2.0 * x) / self.L)

    def _half_breadth_at(self, x: float) -> float:
        xi = self._xi_for_x(x)
        return max(0.0, float(self.spec.waterline_half_breadth.sample(xi)[0]))

    def _draft_at(self, x: float) -> float:
        xi = self._xi_for_x(x)
        return max(0.0, float(self.spec.draft_profile.sample(xi)[0]))

    def _deck_height_at(self, x: float) -> float:
        xi = self._xi_for_x(x)
        return max(0.0, float(self.spec.deck_freeboard.sample(xi)[0]))

    def _rocker_at(self, x: float) -> float:
        xi = self._xi_for_x(x)
        return float(self.spec.rocker.sample(xi)[0])

    def _deadrise_rad_at(self, x: float) -> float:
        xi = self._xi_for_x(x)
        deg = _sample_scalar_or_distribution(self.spec.deadrise_deg, xi)
        return float(np.radians(deg))

    def _chine_radius_at(self, x: float) -> float:
        xi = self._xi_for_x(x)
        value = _sample_scalar_or_distribution(self.spec.chine_radius_m, xi)
        return float(max(value, 0.0))

    def _bilge_round_at(self, x: float) -> float:
        topsides = self.spec.topsides
        if topsides is None or topsides.bilge_round_m is None:
            return 0.0
        return topsides.sample_bilge_round_m(self._xi_for_x(x))

    def _bilge_rocker_weight(self, x: float) -> float:
        topsides = self.spec.topsides
        if topsides is None or topsides.bilge_round_m is None:
            return 0.0
        if isinstance(topsides.bilge_round_m, (int, float)):
            return 1.0
        peak = topsides.max_bilge_round_m()
        return float(np.clip(self._bilge_round_at(x) / max(peak, 1e-9), 0.0, 1.0))

    # ----- canonical body construction -----

    def _hull_quarter_section(self, x: float, num_points: int | None = None) -> np.ndarray:
        """Sample the starboard-quarter hull arc at ``x`` (Nx2 y/z)."""

        n_points = self.num_points if num_points is None else num_points
        if self.spec.surface_fairing is not None:
            return _resample_outline_by_turning(self._surface_faired_half_section(x)[0], n_points)
        if self._bilge_round_at(x) > 1e-4:
            return _resample_outline_by_turning(self._faired_half_section(x)[0], n_points)
        return self._raw_hull_quarter_section(x, n_points, rocker_smooth_weight=self._bilge_rocker_weight(x))

    def _raw_hull_quarter_section(
        self, x: float, num_points: int | None = None, *, rocker_smooth_weight: float = 0.0
    ) -> np.ndarray:
        n_points = self.num_points if num_points is None else num_points

        family: CrossSectionFamily = self.spec.cross_section_family
        half_b = self._half_breadth_at(x)
        draft = self._draft_at(x)
        deadrise_rad = self._deadrise_rad_at(x)
        chine_radius = self._chine_radius_at(x)
        # Shift the entire arc by the rocker contribution so the keel
        # tracks the explicit rocker distribution.
        rocker = self._rocker_at(x)

        # Endpoints can have zero half_breadth or zero draft. Pin a
        # near-zero arc so the section ring count is stable across
        # stations (the closed-body builder and the meshing helpers
        # require an Nx2 array of the same width at every station).
        half_b_safe = max(half_b, 1e-4)
        draft_safe = max(draft, 1e-4)

        sampler = _CROSS_SECTION_FAMILIES[family]
        if family == "round":
            arc = sampler(
                half_b_safe,
                draft_safe,
                n_points,
                deadrise_rad=deadrise_rad,
                exponent=self.spec.sample_section_exponent(self._xi_for_x(x)),
                side_exponent=self.spec.sample_section_side_exponent(self._xi_for_x(x)),
            )
        elif family == "shallow_arch":
            arc = sampler(half_b_safe, draft_safe, n_points, deadrise_rad=deadrise_rad)
        elif family in ("shallow_v", "deep_v", "hard_chine"):
            arc = sampler(
                half_b_safe,
                draft_safe,
                n_points,
                deadrise_rad=deadrise_rad,
                chine_radius=chine_radius,
            )
        else:
            arc = sampler(
                half_b_safe,
                draft_safe,
                n_points,
                deadrise_rad=deadrise_rad,
                chine_radius=chine_radius,
                chine_count=self.spec.multi_chine_count,
            )
        if rocker != 0.0:
            arc = arc.copy()
            ys = arc[:, 0]
            y_max = float(max(ys.max(), 1e-9))
            z_lin = np.minimum(arc[:, 1] + rocker * (1.0 - ys / y_max), 0.0)
            if rocker_smooth_weight > 0.0:
                scale = max(draft_safe - rocker, 1e-4) / draft_safe
                z_sm = np.minimum(arc[:, 1] * scale, 0.0)
                z_sm[-1] = 0.0
                arc[:, 1] = (1.0 - rocker_smooth_weight) * z_lin + rocker_smooth_weight * z_sm
            else:
                arc[:, 1] = z_lin
        return arc

    def _deck_quarter_section(self, x: float) -> np.ndarray:
        """Sample the starboard-quarter deck arc at ``x`` (Nx2 y/z)."""

        half_b = self._half_breadth_at(x)
        freeboard = self._deck_height_at(x)
        half_b_safe = max(half_b, 1e-4)
        freeboard_safe = max(freeboard, 1e-4)
        # Use bow_flare to bias deck arch on the forward half.
        flare = float(np.radians(self.spec.bow_flare_deg)) if x < 0.0 else 0.0
        exponent = 4.0 + 6.0 * flare
        topsides = self.spec.topsides
        if self.spec.surface_fairing is not None:
            if topsides is None:
                _, up_f, _ = self._surface_faired_half_section(x)
                return _resample_outline_by_turning(up_f[::-1], self.num_points)
            return self._rounded_upper_quarter(x)
        if topsides is None:
            ys = np.linspace(0.0, half_b_safe, self.num_points)
            rel = ys / half_b_safe
            z = freeboard_safe * (1.0 - rel**exponent)
            return np.column_stack((ys, z))

        if topsides.shoulder_round_m is not None or self._bilge_round_at(x) > 1e-4:
            return self._rounded_upper_quarter(x)

        # RFC 0088: the upper arc runs centreline -> sheer over the deck,
        # then sheer -> waterline edge down the topside strip. The total
        # point count and both endpoints match the no-topsides arc.
        frame = self._topside_frame(x)
        sheer_half_b, sheer_z = frame.sheer_half_b, frame.sheer_z
        n_topside = max(2, self.num_points // 4)
        n_deck = self.num_points - n_topside
        deck_y = np.linspace(0.0, sheer_half_b, n_deck)
        deck_z = sheer_z + (freeboard_safe - sheer_z) * (
            1.0 - (deck_y / sheer_half_b) ** frame.exponent
        )
        control_y, control_z = frame.control_y, frame.control_z
        s = np.linspace(1.0, 0.0, n_topside + 1)[1:]
        side_y = (
            (1.0 - s) ** 2 * half_b_safe + 2.0 * s * (1.0 - s) * control_y + s**2 * sheer_half_b
        )
        side_z = 2.0 * s * (1.0 - s) * control_z + s**2 * sheer_z
        side_y[-1] = half_b_safe
        side_z[-1] = 0.0
        return np.column_stack(
            (np.concatenate((deck_y, side_y)), np.concatenate((deck_z, side_z)))
        )

    def _topside_frame(self, x: float) -> "_TopsideFrame":
        """Sheer, deck exponent and strip control point at ``x`` (topsides only)."""

        topsides = self.spec.topsides
        assert topsides is not None
        half_b_safe = max(self._half_breadth_at(x), 1e-4)
        freeboard_safe = max(self._deck_height_at(x), 1e-4)
        flare_rad = float(np.radians(self.spec.bow_flare_deg)) if x < 0.0 else 0.0
        exponent = 4.0 + 6.0 * flare_rad
        xi = self._xi_for_x(x)
        sheer_half_b = max(topsides.sheer_half_breadth(xi, half_b_safe), 1e-6)
        sheer_z = freeboard_safe * topsides.sample_sheer_height_frac(xi)
        crown_exponent = topsides.sample_deck_crown_exponent(xi)
        if crown_exponent is not None:
            exponent = crown_exponent
        # The strip is a quadratic Bezier that leaves the waterline edge
        # along the hull arc's own tangent there, so the join is fair for
        # every section family instead of a knuckle on the waterline. The
        # control point runs along that tangent until it reaches the
        # sheer breadth or half the sheer height, whichever comes first;
        # the curve then stays inside both, so the sheer is the widest
        # point and height rises monotonically.
        tangent_y, tangent_z = self._hull_waterline_tangent(x)
        flare = sheer_half_b - half_b_safe
        reach_height = 0.5 * sheer_z / tangent_z if tangent_z > 1e-9 else np.inf
        if topsides.shoulder_round_m is not None:
            # Rounded shoulder (RFC 0089 stage 5): the strip always takes
            # half the sheer height to turn, so the bend at the waterline
            # is never tighter than the sheer height allows. The strip may
            # then stand wider than the sheer on the way up. A hull arc
            # that reaches the waterline flat has no height to follow, so
            # the reach stops at the sheer height.
            reach_breadth = sheer_z
        elif flare >= 0.0:
            reach_breadth = flare / tangent_y if tangent_y > 1e-9 else np.inf
        else:
            # Tumblehome (RFC 0089): the strip must turn inward from an
            # outward tangent. A short reach makes that turn tight, so
            # the strip bulges past the waterline edge by at most about
            # 1% of the half-breadth instead of widening the section it
            # was asked to narrow.
            bulge = 0.01 * half_b_safe
            reach_breadth = (
                float(np.sqrt(bulge * -flare)) / tangent_y if tangent_y > 1e-9 else np.inf
            )
        reach = min(reach_height, reach_breadth)
        return _TopsideFrame(
            half_b=half_b_safe,
            freeboard=freeboard_safe,
            sheer_half_b=sheer_half_b,
            sheer_z=sheer_z,
            exponent=exponent,
            control_y=half_b_safe + reach * tangent_y,
            control_z=reach * tangent_z,
        )

    _FINE_STRIP_SAMPLES = 200
    _FINE_DECK_SAMPLES = 400
    _BLEND_SAMPLES = 48

    def _upper_outline(self, x: float) -> tuple[np.ndarray, np.ndarray]:
        """Fine upper half outline at ``x``, waterline edge to centreline.

        Returns ``(points, sheer_point)``. The points follow the true
        curves closely enough to measure a bend on, which the mesh ring
        does not. ``sheer_point`` is the corner between side and deck,
        or with a rounded shoulder the middle of the blend.
        """

        if self.spec.surface_fairing is not None:
            _, up_fair, middle = self._surface_faired_half_section(x)
            return up_fair, middle
        if self._bilge_round_at(x) > 1e-4:
            _, up_fair, middle = self._faired_half_section(x)
            return up_fair, middle
        return self._raw_upper_outline(x)

    def _raw_upper_outline(self, x: float) -> tuple[np.ndarray, np.ndarray]:
        topsides = self.spec.topsides
        v = np.linspace(0.0, 1.0, self._FINE_DECK_SAMPLES)
        rel = np.cos(0.5 * np.pi * v)
        rel[-1] = 0.0
        if topsides is None:
            half_b = max(self._half_breadth_at(x), 1e-4)
            freeboard = max(self._deck_height_at(x), 1e-4)
            flare = float(np.radians(self.spec.bow_flare_deg)) if x < 0.0 else 0.0
            deck = np.column_stack((half_b * rel, freeboard * (1.0 - rel ** (4.0 + 6.0 * flare))))
            return deck, deck[0].copy()

        frame = self._topside_frame(x)
        edge = np.array([frame.half_b, 0.0])
        control = np.array([frame.control_y, frame.control_z])
        sheer = np.array([frame.sheer_half_b, frame.sheer_z])
        rise = frame.freeboard - frame.sheer_z

        def strip_at(s: np.ndarray) -> np.ndarray:
            s = np.atleast_1d(s)[:, None]
            return (1.0 - s) ** 2 * edge + 2.0 * s * (1.0 - s) * control + s**2 * sheer

        def deck_at(r: np.ndarray) -> np.ndarray:
            r = np.atleast_1d(r)
            return np.column_stack(
                (frame.sheer_half_b * r, frame.sheer_z + rise * (1.0 - r**frame.exponent))
            )

        s = np.linspace(0.0, 1.0, self._FINE_STRIP_SAMPLES)
        strip = strip_at(s)
        deck = deck_at(rel)
        if topsides.shoulder_round_m is None:
            return np.vstack((strip, deck[1:])), sheer

        strip_arc = _arc_length(strip)
        deck_arc = _arc_length(deck)
        strip_len, deck_len = float(strip_arc[-1]), float(deck_arc[-1])
        # The cut-back tends to the asked distance where there is room
        # and shrinks smoothly with the section toward the ends.
        room = 0.9 * strip_len * deck_len / max(strip_len + deck_len, 1e-12)
        cut = room * float(np.tanh(topsides.shoulder_round_m / max(room, 1e-12)))
        s_a = float(np.interp(strip_len - cut, strip_arc, s))
        r_b = float(np.interp(cut, deck_arc, rel))
        start = strip_at(np.array([s_a]))[0]
        stop = deck_at(np.array([r_b]))[0]
        leave = 2.0 * (1.0 - s_a) * (control - edge) + 2.0 * s_a * (sheer - control)
        arrive = np.array(
            [-frame.sheer_half_b, rise * frame.exponent * r_b ** (frame.exponent - 1.0)]
        )
        leave = leave / max(float(np.linalg.norm(leave)), 1e-15)
        arrive = arrive / max(float(np.linalg.norm(arrive)), 1e-15)
        turn = float(np.arccos(np.clip(float(leave @ arrive), -1.0, 1.0)))
        # Handle length of the cubic that best follows a circular arc
        # through this turn; a third of the chord as the turn vanishes.
        factor = (
            (4.0 / 3.0) * np.tan(turn / 4.0) / (2.0 * np.sin(turn / 2.0)) if turn > 1e-6 else 1.0 / 3.0
        )
        handle = float(np.linalg.norm(stop - start)) * float(factor)
        t = np.linspace(0.0, 1.0, self._BLEND_SAMPLES)[:, None]
        blend = (
            (1.0 - t) ** 3 * start
            + 3.0 * t * (1.0 - t) ** 2 * (start + handle * leave)
            + 3.0 * t**2 * (1.0 - t) * (stop - handle * arrive)
            + t**3 * stop
        )
        points = np.vstack((strip[s < s_a], blend, deck[rel < r_b]))
        return points, blend[self._BLEND_SAMPLES // 2].copy()

    def _faired_half_section(self, x: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Two-sided C2-clamped D3 bilge fairing with invariant keel depth."""

        key = float(x)
        cached = self._faired_cache.get(key)
        if cached is not None:
            return cached
        span_m = self._bilge_round_at(key)
        w_rk = self._bilge_rocker_weight(key)
        lo = self._raw_hull_quarter_section(key, self._TANGENT_SAMPLES, rocker_smooth_weight=w_rk)
        up, middle = self._raw_upper_outline(key)
        if span_m <= 1e-4:
            res = (lo, up, middle)
            self._faired_cache[key] = res
            return res
        comb = np.vstack((lo, up[1:]))
        s_all = _arc_length(comb)
        s_wl = float(_arc_length(lo)[-1])
        s_sheer = s_wl + float(np.linalg.norm(middle - up[0]))
        reach_up = min(
            1.5 * span_m,
            0.68 * max(s_sheer - s_wl, 0.0),
            0.085,
            float(s_all[-1] - s_wl) - 1e-4,
        )
        if s_wl < 0.003 or reach_up < 0.003:
            res = (lo, up, middle)
            self._faired_cache[key] = res
            return res

        s_end = s_wl + reach_up
        i_hi = int(np.searchsorted(s_all, s_end))
        n = 193
        sg = np.linspace(0.0, s_end, n)
        ds = sg[1] - sg[0]
        y0 = np.interp(sg, s_all, comb[:, 0])
        z0 = np.interp(sg, s_all, comb[:, 1])
        ym = np.r_[-y0[:0:-1], y0]
        zm = np.r_[z0[:0:-1], z0]
        sm = np.r_[-sg[:0:-1], sg]
        m = len(ym)
        eff_span = min(span_m, 0.44 * s_wl)
        lam = ((eff_span / ds) ** 6) * 0.015
        u_up = np.clip((np.abs(sm) - (s_wl + 0.30 * reach_up)) / max(0.70 * reach_up, 1e-6), 0.0, 1.0)
        s_floor = max(s_wl - 1.5 * span_m, 0.0)
        u_dn = np.clip((s_floor - np.abs(sm)) / max(s_floor, 1e-6), 0.0, 1.0) if s_floor > 0.01 else 0.0
        fid = 1.0 + 400.0 * (u_up**5) + 25.0 * (u_dn**4)
        fid[:3] = fid[-3:] = 1e8
        fid[n - 1] = 1e8
        sol = _solve_d3_banded(fid, np.full(m - 3, lam), np.column_stack((fid * ym, fid * zm)))[n - 1 :]
        yf, zf = sol[:, 0].copy(), sol[:, 1].copy()
        yf[0], zf[0] = 0.0, z0[0]
        yf[-3:], zf[-3:] = y0[-3:], z0[-3:]
        faired = np.vstack((np.column_stack((yf, zf)), comb[i_hi + 1 :]))

        k_wl = int(np.clip(np.searchsorted(faired[:, 1], 0.0), 1, len(faired) - 2))
        dz_w = float(faired[k_wl, 1] - faired[k_wl - 1, 1])
        a_w = -float(faired[k_wl - 1, 1]) / dz_w if abs(dz_w) > 1e-12 else 0.0
        pt_wl = np.array([float(faired[k_wl - 1, 0] + a_w * (faired[k_wl, 0] - faired[k_wl - 1, 0])), 0.0])
        res = (np.vstack((faired[:k_wl], [pt_wl])), np.vstack(([pt_wl], faired[k_wl:])), middle)
        self._faired_cache[key] = res
        return res

    def _pre_surface_faired_section(self, x: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        if self._bilge_round_at(x) > 1e-4:
            return self._faired_half_section(x)
        lo = self._raw_hull_quarter_section(
            x, self._TANGENT_SAMPLES, rocker_smooth_weight=self._bilge_rocker_weight(x)
        )
        up, mid = self._raw_upper_outline(x)
        return lo, up, mid

    def _ensure_surface_fairing_net(
        self,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        if self._surface_fairing_cache is not None:
            return self._surface_fairing_cache
        cache_key = self.hull.design_hash()
        cached = _SURFACE_FAIRING_NET_CACHE.get(cache_key)
        if cached is not None:
            self._surface_fairing_cache = cached
            return cached
        sf = self.spec.surface_fairing
        assert sf is not None
        n_st, n_g = sf.fit_stations, sf.fit_half_girth_points
        xs_net = cosine_station_grid(self.L, n_st)
        seam_y = np.zeros(n_st)
        seam_z = np.zeros(n_st)
        keel_z = np.zeros(n_st)
        half_rings: list[np.ndarray] = []
        for i, x in enumerate(xs_net):
            xc = float(np.clip(x, -0.5 * self.L + 1e-5, 0.5 * self.L - 1e-5))
            lo, up, mid = self._pre_surface_faired_section(xc)
            if self.spec.topsides is not None:
                idx_mid = int(np.argmin(np.linalg.norm(up - mid, axis=1)))
                stbd_low = np.vstack((lo, up[1 : idx_mid + 1]))
            else:
                stbd_low = lo
            seg = np.concatenate(([0.0], np.cumsum(np.linalg.norm(np.diff(stbd_low, axis=0), axis=1))))
            s_u = np.linspace(0.0, float(seg[-1]), n_g)
            yh = np.interp(s_u, seg, stbd_low[:, 0])
            zh = np.interp(s_u, seg, stbd_low[:, 1])
            if i == 0 or i == n_st - 1:
                yh[:] = 0.0
            else:
                yh[0] = 0.0
            seam_y[i], seam_z[i], keel_z[i] = float(yh[-1]), float(zh[-1]), float(zh[0])
            half_rings.append(np.column_stack((yh, zh)))
        raw_net = np.asarray(half_rings, dtype=float)
        beam_h = (float(keel_z.min()) + sf.beam_control_draft_m) if sf.beam_control_draft_m is not None else None
        faired = fit_half_surface(
            xs_net,
            raw_net,
            beam_h,
            sf.target_beam_m,
            longitudinal_spans=sf.longitudinal_spans,
            transverse_spans=sf.transverse_spans,
            end_preserve_m=sf.end_preserve_m,
            end_blend_m=sf.end_blend_m,
            boundary_preserve_frac=sf.boundary_preserve_frac,
        )
        if len(_SURFACE_FAIRING_NET_CACHE) >= 32:
            _SURFACE_FAIRING_NET_CACHE.pop(next(iter(_SURFACE_FAIRING_NET_CACHE)))
        _SURFACE_FAIRING_NET_CACHE[cache_key] = (xs_net, faired, seam_y, seam_z, keel_z)
        self._surface_fairing_cache = _SURFACE_FAIRING_NET_CACHE[cache_key]
        return self._surface_fairing_cache

    def faired_hull_seam_net(
        self, n_stations: int | None = None, n_half_girth: int | None = None
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Return ``(xs, half_rings, seam_y, seam_z, keel_z)`` on the whole-surface design net."""
        if self.spec.surface_fairing is None:
            raise ValueError("faired_hull_seam_net requires distribution_v2.surface_fairing to be set")
        xs_net, half, seam_y, seam_z, keel_z = self._ensure_surface_fairing_net()
        out_xs, out_half = xs_net.copy(), half.copy()
        out_sy, out_sz, out_kz = seam_y.copy(), seam_z.copy(), keel_z.copy()
        if n_stations is not None and n_stations != len(xs_net):
            target = cosine_station_grid(self.L, n_stations)
            out_sy, out_sz, out_kz = (np.interp(target, xs_net, v) for v in (seam_y, seam_z, keel_z))
            out_half = interp_linear_axis(xs_net, out_half, target, axis=0)
            out_xs = target
        if n_half_girth is not None and n_half_girth != out_half.shape[1]:
            g_src = np.linspace(0.0, 1.0, out_half.shape[1])
            out_half = interp_linear_axis(g_src, out_half, np.linspace(0.0, 1.0, n_half_girth), axis=1)
        return out_xs, out_half, out_sy, out_sz, out_kz
    def _surface_faired_half_section(self, x: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        sf = self.spec.surface_fairing
        assert sf is not None
        if self._half_breadth_at(x) <= 1e-4 or (
            sf.end_preserve_m > 1e-3 and abs(x) >= 0.5 * self.L - 1e-5
        ):
            return self._pre_surface_faired_section(x)
        xs_net, faired_half, _, _, _ = self._ensure_surface_fairing_net()
        pos = int(np.clip(np.searchsorted(xs_net, x), 1, len(xs_net) - 1))
        w = float((x - xs_net[pos - 1]) / max(xs_net[pos] - xs_net[pos - 1], 1e-12))
        stbd = (1.0 - w) * faired_half[pos - 1] + w * faired_half[pos]
        stbd[0, 0] = 0.0
        _, up_pre, mid_pre = self._pre_surface_faired_section(x)
        if self.spec.topsides is None:
            stbd[-1, 1] = 0.0
            scale_y = float(stbd[-1, 0]) / max(float(up_pre[0, 0]), 1e-9)
            up_out = np.column_stack((up_pre[:, 0] * scale_y, up_pre[:, 1]))
            up_out[0] = stbd[-1]
            up_out[-1, 0] = 0.0
            return stbd, up_out, up_out[0].copy()
        idx_mid = int(np.argmin(np.linalg.norm(up_pre - mid_pre, axis=1)))
        comb = np.vstack((stbd, up_pre[idx_mid + 1 :]))
        k_wl = int(np.clip(np.searchsorted(comb[:, 1], 0.0), 1, len(comb) - 2))
        dz_w = float(comb[k_wl, 1] - comb[k_wl - 1, 1])
        a_w = -float(comb[k_wl - 1, 1]) / dz_w if abs(dz_w) > 1e-12 else 0.0
        pt_wl = np.array([float(comb[k_wl - 1, 0] + a_w * (comb[k_wl, 0] - comb[k_wl - 1, 0])), 0.0])
        return np.vstack((comb[:k_wl], [pt_wl])), np.vstack(([pt_wl], comb[k_wl:])), stbd[-1].copy()

    def _rounded_upper_quarter(self, x: float) -> np.ndarray:
        """Mesh ring of the rounded upper outline, centreline to waterline edge.

        Half the points follow length along the outline and half follow
        its turning, so a tight shoulder gets the points it needs.
        """

        return _resample_outline_by_turning(self._upper_outline(x)[0][::-1], self.num_points)

    def half_section_outline(self, x: float) -> tuple[np.ndarray, np.ndarray]:
        """Fine starboard half outline at ``x`` as ``(lower, upper)``.

        ``lower`` runs keel to waterline edge and ``upper`` runs from
        there to the deck centreline. Both follow the true curves much
        more closely than the mesh ring, for measures of local shape.
        """

        if self.spec.surface_fairing is not None:
            lo_fair, up_fair, _ = self._surface_faired_half_section(x)
            return lo_fair, up_fair
        if self.spec.topsides is not None and self.spec.topsides.bilge_round_m is not None:
            lo_fair, up_fair, _ = self._faired_half_section(x)
            return lo_fair, up_fair
        return self._raw_hull_quarter_section(x, self._TANGENT_SAMPLES), self._raw_upper_outline(x)[0]

    def _sheer_point(self, x: float) -> tuple[float, float]:
        """Sheer ``(half_breadth, z)`` at ``x`` for a hull with topsides.

        With a rounded shoulder the sheer is where the upper outline is
        widest, or the middle of the blend when nothing above the
        waterline is wider than the waterline.
        """

        topsides = self.spec.topsides
        assert topsides is not None
        if topsides.shoulder_round_m is None:
            frame = self._topside_frame(x)
            return frame.sheer_half_b, frame.sheer_z
        points, middle = self._upper_outline(x)
        widest = int(np.argmax(points[:, 0]))
        if points[widest, 0] > points[0, 0] + 1e-9:
            return float(points[widest, 0]), float(points[widest, 1])
        return float(middle[0]), float(middle[1])

    _TANGENT_SAMPLES = 400

    def _hull_waterline_tangent(self, x: float) -> tuple[float, float]:
        """Unit (y, z) direction of the hull arc as it reaches the waterline edge.

        Sampled at a fixed fine resolution so the result does not depend
        on the mesh's section point count. Clamped to the outward-upward
        quadrant; a degenerate arc reads as vertical.
        """

        arc = self._raw_hull_quarter_section(
            x, self._TANGENT_SAMPLES, rocker_smooth_weight=self._bilge_rocker_weight(x)
        )
        edge = arc[-1]
        span = float(max(np.ptp(arc[:, 0]), np.ptp(arc[:, 1]), 1e-12))
        for point in arc[-2::-1]:
            step_y = max(float(edge[0] - point[0]), 0.0)
            step_z = max(float(edge[1] - point[1]), 0.0)
            norm = float(np.hypot(step_y, step_z))
            if norm > 1e-6 * span:
                return step_y / norm, step_z / norm
        return 0.0, 1.0

    def _mirror_for_part(self, quarter: np.ndarray, part: PartType) -> np.ndarray:
        """Mirror a quarter section (port → starboard, like LoftedHullGeometry)."""

        points: list[list[float]] = []
        for i in range(len(quarter) - 1, -1, -1):
            p = quarter[i]
            points.append([-float(p[0]), float(p[1])])
        for i in range(1, len(quarter)):
            p = quarter[i]
            points.append([float(p[0]), float(p[1])])
        return np.asarray(points, dtype=float)

    # ----- HullGeometry interface -----

    def section(self, x: float, part: PartType) -> np.ndarray:
        """Open inspection section derived from the canonical body ring.

        For ``hull`` this is the lower arc (z <= 0); for ``deck`` this
        is the upper arc (z >= 0). Both are mirrored port → starboard,
        matching :class:`LoftedHullGeometry.section` shape conventions.
        """

        if part == "hull":
            arc = self._hull_quarter_section(x)
        elif part == "deck":
            arc = self._deck_quarter_section(x)
        else:
            raise ValueError(f"unknown part_type: {part!r}")
        return self._mirror_for_part(arc, part)

    def section_for_closed_body(self, x: float, part: PartType) -> np.ndarray:
        """Canonical closed-body section ring for ``part`` at ``x``.

        The closed-body builder takes hull and deck sections and joins
        them into a single counterclockwise ring; for the V2 geometry
        the two halves are derived from the same per-station spec values
        so they meet at the gunwale by construction.
        """

        return self.section(x, part)

    def mesh(
        self, part: PartType, stations: int | None = None
    ) -> tuple[np.ndarray, np.ndarray]:
        n = stations if stations is not None else self.num_stations
        x_positions = np.linspace(-self.L / 2.0, self.L / 2.0, n)

        all_slices: list[np.ndarray] = []
        for x in x_positions:
            slice_pts = self.section(float(x), part)
            full_pts = np.column_stack(
                (np.full(len(slice_pts), x), slice_pts[:, 0], slice_pts[:, 1])
            )
            all_slices.append(full_pts)

        vertices = np.vstack(all_slices)
        pts_per_slice = len(all_slices[0])
        num_slices = len(all_slices)

        faces: list[list[int]] = []
        for i in range(num_slices - 1):
            s = i * pts_per_slice
            t = (i + 1) * pts_per_slice
            for j in range(pts_per_slice - 1):
                c1, c2, n1, n2 = s + j, s + j + 1, t + j, t + j + 1
                if part == "hull":
                    faces.extend([[c1, n1, c2], [c2, n1, n2]])
                else:
                    faces.extend([[c1, n2, c2], [c2, n2, n1]])

        return vertices, np.array(faces)

    def waterplane(self, n: int = 200) -> np.ndarray:
        xs = np.linspace(-self.L / 2.0, self.L / 2.0, n)
        if self.spec.surface_fairing is not None:
            half = np.array(
                [
                    0.0
                    if self._half_breadth_at(float(x)) <= 1e-4
                    else float(self._surface_faired_half_section(float(x))[0][-1, 0])
                    for x in xs
                ]
            )
            return np.column_stack((xs, half))
        if self.spec.topsides is not None and self.spec.topsides.bilge_round_m is not None:
            half = np.array(
                [
                    0.0
                    if self._half_breadth_at(float(x)) <= 1e-4
                    else float(self._faired_half_section(float(x))[0][-1, 0])
                    for x in xs
                ]
            )
            return np.column_stack((xs, half))
        half = np.array([self._half_breadth_at(float(x)) for x in xs])
        return np.column_stack((xs, half))

    def keel_line(self, n: int = 200) -> np.ndarray:
        xs = np.linspace(-self.L / 2.0, self.L / 2.0, n)
        if self.spec.surface_fairing is not None:
            zs = np.array([float(self._surface_faired_half_section(float(x))[0][0, 1]) for x in xs])
            return np.column_stack((xs, np.minimum(zs, 0.0)))
        if self.spec.topsides is not None and self.spec.topsides.bilge_round_m is not None:
            zs = np.array([float(self._faired_half_section(float(x))[0][0, 1]) for x in xs])
            return np.column_stack((xs, np.minimum(zs, 0.0)))
        zs = np.array(
            [-self._draft_at(float(x)) + self._rocker_at(float(x)) for x in xs]
        )
        zs = np.minimum(zs, 0.0)
        return np.column_stack((xs, zs))

    def deck_centreline(self, n: int = 200) -> np.ndarray:
        xs = np.linspace(-self.L / 2.0, self.L / 2.0, n)
        zs = np.array([self._deck_height_at(float(x)) for x in xs])
        return np.column_stack((xs, zs))

    def sheer_line(self, n: int = 200) -> np.ndarray:
        """Sheer line as ``(x, half_breadth, z)`` rows (RFC 0088).

        Without topsides the sheer is the design-waterline edge.
        """

        xs = np.linspace(-self.L / 2.0, self.L / 2.0, n)
        rows = []
        topsides = self.spec.topsides
        for x in xs:
            half_b = self._half_breadth_at(float(x))
            if topsides is None:
                if self.spec.surface_fairing is not None and half_b > 1e-4:
                    half_b = float(self._surface_faired_half_section(float(x))[0][-1, 0])
                rows.append((float(x), half_b, 0.0))
                continue
            if topsides.shoulder_round_m is not None:
                rows.append((float(x), *self._sheer_point(float(x))))
                continue
            xi = self._xi_for_x(float(x))
            rows.append(
                (
                    float(x),
                    topsides.sheer_half_breadth(xi, half_b),
                    self._deck_height_at(float(x)) * topsides.sample_sheer_height_frac(xi),
                )
            )
        return np.asarray(rows, dtype=float)

    def sheer_z_at(self, x: float) -> float | None:
        """Sheer height at ``x``, or ``None`` when the hull has no topsides."""

        topsides = self.spec.topsides
        if topsides is None:
            return None
        if topsides.shoulder_round_m is not None:
            return self._sheer_point(x)[1]
        return float(
            max(self._deck_height_at(x), 1e-4) * topsides.sample_sheer_height_frac(self._xi_for_x(x))
        )

    def is_tumblehome_at(self, x: float) -> bool:
        """Whether the sheer at ``x`` is narrower than the waterline."""

        topsides = self.spec.topsides
        if topsides is None:
            return False
        half_b = self._half_breadth_at(x)
        if (
            topsides.shoulder_round_m is not None
            or topsides.bilge_round_m is not None
            or self.spec.surface_fairing is not None
        ):
            # A rounded side is tumblehome only where nothing above the
            # waterline stands wider than the waterline.
            upper = self._upper_outline(x)[0]
            return bool(float(upper[:, 0].max()) <= float(upper[0, 0]) + 1e-9)
        return bool(topsides.sheer_half_breadth(self._xi_for_x(x), half_b) < half_b)

    def section_area(self, x: float) -> float:
        pts = self.section(x, "hull")
        if len(pts) < 3:
            return 0.0
        ys = pts[:, 0]
        zs = pts[:, 1]
        return float(0.5 * abs(np.sum(ys * np.roll(zs, -1) - np.roll(ys, -1) * zs)))

    def half_breadth_grid(
        self, n_stations: int, n_depths: int
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        xs = np.linspace(-self.L / 2.0, self.L / 2.0, n_stations)
        max_draft = float(max(self._draft_at(float(x)) for x in xs))
        depths = np.linspace(0.0, max(max_draft, 1e-9), n_depths)
        f_grid = np.zeros((n_stations, n_depths))
        for i, x in enumerate(xs):
            section = self.section(float(x), "hull")
            half_b = self._half_breadth_at(float(x))
            local_draft = self._draft_at(float(x))
            if half_b <= 0 or local_draft <= 0:
                continue
            # Sample the starboard arc only.
            arc = section[section[:, 0] >= 0]
            arc = arc[np.argsort(arc[:, 1])]  # by z, deep first
            for j, depth in enumerate(depths):
                if depth >= local_draft:
                    continue
                z_query = -depth
                # interpolate y at z_query along arc.
                zs_arc = arc[:, 1]
                ys_arc = arc[:, 0]
                if z_query <= zs_arc[0]:
                    f_grid[i, j] = float(ys_arc[0])
                elif z_query >= zs_arc[-1]:
                    f_grid[i, j] = float(ys_arc[-1])
                else:
                    f_grid[i, j] = float(np.interp(z_query, zs_arc, ys_arc))
        return xs, depths, f_grid
