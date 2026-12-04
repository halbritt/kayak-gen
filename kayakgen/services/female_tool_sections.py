"""Transverse parting curves, sections through serialized triangles and section comparison."""

from __future__ import annotations

import numpy as np


def starboard_curves(geometry, x, layout):
    lower = geometry.section_for_closed_body(x, "hull")
    deck = geometry.section_for_closed_body(x, "deck")
    lower = lower[len(lower) // 2 :]
    upper = deck[len(deck) // 2 :]
    if layout == "lower_single":
        return {"hull": lower}
    # The generated closed body joins the two waterline edges even when the
    # underlying loft declares distinct deck and hull beams.
    line = np.concatenate((lower, upper[::-1]))
    line = line[np.r_[True, np.any(np.diff(line, axis=0) != 0, axis=1)]]
    if layout == "exterior_single":
        if np.any(np.diff(line[:, 0]) < -1e-10):
            raise ValueError(f"positive-z withdrawal undercut at finished station x={x:g} m")
        raise ValueError("closed exterior cannot define a positive-width single opening")
    split = int(np.argmax(line[:, 0]))
    return {"hull": line[: split + 1], "deck": line[split:][::-1]}


def mirrored(half):
    return np.vstack((half[:0:-1] * [-1, 1], half))


def arc(half, scale, relief=0.0):
    if len(half) < 2 or not np.isfinite(half).all():
        raise ValueError("insufficient finite points for a parting section")
    if np.any(np.diff(half[:, 0]) < 0):
        half = half.copy()
        breadth = half[-1, 0]
        ymax = np.maximum.accumulate(half[:, 0])
        # A very small positive draft keeps the relieved strip distinguishable in STL.
        blend = min(1e-4, relief / (4 * max(breadth, 1e-20)))
        corrected = ymax * (1 - blend) + np.linspace(0, breadth, len(half)) * blend
        if np.max(np.abs(corrected - half[:, 0])) * scale > relief or np.any(
            np.diff(corrected) < 0
        ):
            raise ValueError(
                f"withdrawal undercut needs {float(np.max(abs(corrected - half[:, 0])) * scale):.9g} m draw relief; allowance is {relief:.9g} m"
            )
        half[:, 0] = corrected
    return mirrored(half) * scale


def subdivide(points, count):
    """Keep every section corner when adjacent stations have different vertex counts."""
    n = len(points)
    if n == count:
        return points
    lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
    subdivisions = np.ones(n - 1, dtype=int)
    for _ in range(count - n):
        subdivisions[np.argmax(lengths / subdivisions)] += 1
    pieces = [
        np.linspace(a, b, k, endpoint=False) for a, b, k in zip(points, points[1:], subdivisions)
    ]
    pieces.append(points[-1])
    return np.vstack(pieces)


def keyed_flange(curve, fraction, profile):
    """Two outboard locating bosses have different longitudinal positions."""
    wing = profile.flange_width_m
    features = []
    for side, center, point in ((-1, 0.25, curve[0]), (1, 0.75, curve[-1])):
        key = profile.registration_height_m * max(0.0, 1 - abs(fraction - center) / 0.125)
        features.append(
            point
            + np.array(
                [
                    [side * wing * 0.25, 0],
                    [side * wing * 0.5, key],
                    [side * wing * 0.75, 0],
                    [side * wing, 0],
                ]
            )
        )
    return np.vstack((features[0][::-1], curve, features[1]))


def plane_edges(triangles, x):
    """Intersect noncoplanar STL facets with a transverse plane, including end-cap boundaries."""
    tri = triangles[(triangles[:, :, 0].min(axis=1) <= x) & (triangles[:, :, 0].max(axis=1) >= x)]
    tri = tri[~np.all(tri[:, :, 0] == x, axis=1)]
    if not len(tri):
        raise ValueError(f"missing STL section plane at x={x:g}")
    # On a station ring the adjacent facets give exact edges. Interior cuts
    # generally meet two edges inside their spans; vertices use a half-open rule.
    hits = []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        va, vb = tri[:, a], tri[:, b]
        on = (va[:, 0] == x) & (vb[:, 0] == x)
        if np.any(on):
            hits.append(np.stack((va[on, 1:], vb[on, 1:]), axis=1))
    # Facets with both signs cross the plane irrespective of any on-plane edges elsewhere.
    crosses = tri[(tri[:, :, 0].min(axis=1) < x) & (tri[:, :, 0].max(axis=1) > x)]
    if len(crosses):
        cut = np.empty((len(crosses), 2, 2))
        used = np.zeros(len(crosses), dtype=int)
        for a, b in ((0, 1), (1, 2), (2, 0)):
            a, b = crosses[:, a], crosses[:, b]
            mask = (a[:, 0] <= x) != (b[:, 0] <= x)
            va, vb = a[mask], b[mask]
            t = ((x - va[:, 0]) / (vb[:, 0] - va[:, 0]))[:, None]
            cut[mask, used[mask]] = va[:, 1:] + t * (vb[:, 1:] - va[:, 1:])
            used[mask] += 1
        if np.any(used != 2):
            raise ValueError("invalid STL plane intersection")
        hits.append(cut)
    if not hits:
        raise ValueError(f"empty STL section at x={x:g}")
    return np.concatenate(hits)


def outline(curve, bed):
    return np.vstack((curve, [curve[-1, 0], bed], [curve[0, 0], bed], curve[0]))


def _point_distance(samples, edges):
    a, b = edges[:, 0], edges[:, 1]
    delta = b - a
    length2 = np.einsum("ij,ij->i", delta, delta)
    length2[length2 == 0] = 1
    worst = 0.0
    for batch in np.array_split(samples, max(1, (len(samples) + 95) // 96)):
        offset = batch[:, None, :] - a
        t = np.clip(np.einsum("pij,ij->pi", offset, delta) / length2, 0, 1)
        dist = np.linalg.norm(offset - t[:, :, None] * delta, axis=-1)
        worst = max(worst, float(dist.min(axis=1).max()))
    return worst


def outline_error(expected, observed):
    edges = np.stack((expected[:-1], expected[1:]), axis=1)

    def probes(lines):
        return np.unique(np.concatenate((lines[:, 0], lines[:, 1], lines.mean(axis=1))), axis=0)

    return max(_point_distance(probes(edges), observed), _point_distance(probes(observed), edges))


def cavity_z(edges, y_samples, side):
    """Height of the tool surface facing the other part, from actual section intersections."""
    a, b = edges[:, 0], edges[:, 1]
    low = np.minimum(a[:, 0], b[:, 0])
    high = np.maximum(a[:, 0], b[:, 0])
    result = []
    for y in y_samples:
        mask = (low <= y) & (y <= high) & (high > low)
        if not np.any(mask):
            raise ValueError("tool part stops short of its mating flange")
        t = (y - a[mask, 0]) / (b[mask, 0] - a[mask, 0])
        z = a[mask, 1] + t * (b[mask, 1] - a[mask, 1])
        result.append(np.max(z) if side == "hull" else np.min(z))
    return np.asarray(result)
