"""Whole-surface tensor-product cubic B-spline hull fairing in pure NumPy (RFC 0091)."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np


def cosine_station_grid(length_m: float, count: int = 441, *, linear_mix: float = 0.02) -> np.ndarray:
    """Tip-clustered station coordinates across ``[-length_m/2, +length_m/2]``."""

    if length_m <= 0.0 or not np.isfinite(length_m):
        raise ValueError("length_m must be positive and finite")
    if count < 2:
        raise ValueError("count must be at least 2")
    u = np.linspace(-1.0, 1.0, count)
    xs = 0.5 * float(length_m) * (linear_mix * u + (1.0 - linear_mix) * np.sin(0.5 * np.pi * u))
    xs[0] = -0.5 * float(length_m)
    xs[-1] = 0.5 * float(length_m)
    return xs


def interp_linear_axis(x_src: np.ndarray, values: np.ndarray, x_dst: np.ndarray, *, axis: int = 0) -> np.ndarray:
    """Piecewise-linear interpolation of ``values`` along ``axis`` (0 or 1) in pure NumPy."""

    arr = np.moveaxis(np.asarray(values, dtype=float), axis, 0)
    xd = np.asarray(x_dst, dtype=float)
    pos = np.clip(np.searchsorted(x_src, xd), 1, len(x_src) - 1)
    w = (xd - x_src[pos - 1]) / np.maximum(x_src[pos] - x_src[pos - 1], 1e-15)
    shape = (len(xd),) + (1,) * (arr.ndim - 1)
    out = (1.0 - w.reshape(shape)) * arr[pos - 1] + w.reshape(shape) * arr[pos]
    return np.moveaxis(out, 0, axis)


def _bspline_cubic_basis(t: np.ndarray, knots: np.ndarray) -> np.ndarray:
    """Clamped cubic (degree 3) Cox-de Boor B-spline basis matrix ``B(t)``."""

    n_t = len(t)
    m = len(knots) - 1
    basis = np.zeros((n_t, m), dtype=float)
    right_end = float(knots[-4])
    for j in range(m):
        lo, hi = float(knots[j]), float(knots[j + 1])
        if hi > lo:
            if hi == right_end and float(knots[j + 2]) == right_end:
                basis[:, j] = ((t >= lo) & (t <= hi)).astype(float)
            else:
                basis[:, j] = ((t >= lo) & (t < hi)).astype(float)
    for deg in range(1, 4):
        nxt = np.zeros((n_t, m - deg), dtype=float)
        for j in range(m - deg):
            d1 = float(knots[j + deg] - knots[j])
            if d1 > 0.0:
                nxt[:, j] += ((t - knots[j]) / d1) * basis[:, j]
            d2 = float(knots[j + deg + 1] - knots[j + 1])
            if d2 > 0.0:
                nxt[:, j] += ((knots[j + deg + 1] - t) / d2) * basis[:, j + 1]
        basis = nxt
    return basis


def _cubic_fit(t: np.ndarray, points: np.ndarray, spans: int) -> np.ndarray:
    """Weighted least-squares clamped cubic B-spline fit on a uniform knot grid."""

    spans = min(int(spans), len(t) - 3)
    knots = np.r_[np.repeat(t[0], 3), np.linspace(t[0], t[-1], spans + 1), np.repeat(t[-1], 3)]
    weights = np.sqrt(np.gradient(t))
    basis = _bspline_cubic_basis(t, knots)
    flat = points.reshape(len(t), -1)
    coef, *_ = np.linalg.lstsq(basis * weights[:, None], flat * weights[:, None], rcond=None)
    return (basis @ coef).reshape(points.shape)


def _brent_root(fn: Callable[[float], float], lo: float, hi: float, *, xtol: float = 1e-13) -> float:
    """Bracketed root finder (secant + bisection) matching ``brentq`` to machine precision."""

    flo, fhi = fn(lo), fn(hi)
    if flo == 0.0:
        return lo
    if fhi == 0.0:
        return hi
    for _ in range(80):
        if abs(hi - lo) <= xtol:
            break
        denom = fhi - flo
        sec = lo - flo * (hi - lo) / denom if abs(denom) > 1e-18 else 0.5 * (lo + hi)
        mid = 0.5 * (lo + hi)
        cand = sec if (min(lo, hi) + 0.05 * abs(hi - lo) < sec < max(lo, hi) - 0.05 * abs(hi - lo)) else mid
        fc = fn(cand)
        if fc == 0.0:
            return cand
        if (flo < 0.0) != (fc < 0.0):
            hi, fhi = cand, fc
        else:
            lo, flo = cand, fc
    return 0.5 * (lo + hi)


def _fade(t: np.ndarray) -> np.ndarray:
    c = np.clip(t, 0.0, 1.0)
    return c**3 * (10.0 + c * (-15.0 + 6.0 * c))


def fit_half_surface(
    x: np.ndarray,
    raw: np.ndarray,
    beam_height: float | None = None,
    design_beam: float | None = None,
    *,
    longitudinal_spans: int = 12,
    transverse_spans: int = 22,
    end_preserve_m: float = 0.25,
    end_blend_m: float = 0.35,
    boundary_preserve_frac: float = 0.12,
) -> np.ndarray:
    """Fit ``(y, z)`` half-section rings together on a longitudinal × girth net."""

    x_arr = np.asarray(x, dtype=float)
    raw_arr = np.asarray(raw, dtype=float)
    if raw_arr.ndim != 3 or raw_arr.shape[0] != len(x_arr) or raw_arr.shape[2] != 2:
        raise ValueError("raw must have shape (len(x), n_girth, 2)")
    if len(x_arr) < 4 or raw_arr.shape[1] < 4:
        raise ValueError("fit_half_surface requires at least 4 stations and 4 girth samples")

    girth = np.linspace(0.0, 1.0, raw_arr.shape[1])
    end_distance = np.minimum(x_arr - x_arr[0], x_arr[-1] - x_arr)
    # Exclude singular stem tips (dy/dx -> inf inside end_preserve_m) from the longitudinal
    # B-spline domain so Runge overshoot does not perturb the forebody entry or aft buttocks.
    tip_cut = 0.88 * float(end_preserve_m)
    fit_mask = end_distance >= tip_cut
    if int(np.count_nonzero(fit_mask)) >= max(int(longitudinal_spans) + 4, 8):
        along = raw_arr.copy()
        along[fit_mask] = _cubic_fit(x_arr[fit_mask], raw_arr[fit_mask], longitudinal_spans)
    else:
        along = _cubic_fit(x_arr, raw_arr, longitudinal_spans)
    fitted = _cubic_fit(girth, along.swapaxes(0, 1), transverse_spans).swapaxes(0, 1)

    longitudinal = _fade((end_distance - float(end_preserve_m)) / float(end_blend_m))
    transverse = _fade(girth / float(boundary_preserve_frac)) * _fade(
        (1.0 - girth) / float(boundary_preserve_frac)
    )
    weight = longitudinal[:, None] * transverse[None, :]
    half = raw_arr + weight[:, :, None] * (fitted - raw_arr)

    if beam_height is not None:
        y, z = half[:, :, 0], half[:, :, 1]
        i, j = np.nonzero((z[:, :-1] <= beam_height) & (z[:, 1:] > beam_height))
        if i.size:
            f = (beam_height - z[i, j]) / (z[i, j + 1] - z[i, j])
            beam_y = (1.0 - f) * y[i, j] + f * y[i, j + 1]
            target = design_beam
            if target is None:
                yr, zr = raw_arr[:, :, 0], raw_arr[:, :, 1]
                ir, jr = np.nonzero((zr[:, :-1] <= beam_height) & (zr[:, 1:] > beam_height))
                if ir.size:
                    fr = (beam_height - zr[ir, jr]) / (zr[ir, jr + 1] - zr[ir, jr])
                    target = 2.0 * float(np.max((1.0 - fr) * yr[ir, jr] + fr * yr[ir, jr + 1]))
            mode = y * weight
            lever = (1.0 - f) * mode[i, j] + f * mode[i, j + 1]
            if target is not None and float(np.max(np.abs(lever))) > 1e-9:

                def residual(k: float) -> float:
                    return 2.0 * float(np.max(beam_y + k * lever)) - float(target)

                if residual(-0.15) * residual(0.15) <= 0.0:
                    scale = _brent_root(residual, -0.15, 0.15)
                    half[:, :, 0] += scale * mode
    return half
