# RFC 0091: Whole-surface hull fairing and longitudinal waterline hollow diagnostics

Status: landed whole-surface cubic B-spline hull fairing + waterline hollow diagnostic
Date: 2026-11-22
Context: RFC 0048 (`distribution_v2`), RFC 0068 (`design_hash`), RFC 0088 (`topsides`), RFC 0089 (stages 1 to 9); D074–D084; `SPEC.md § "What the project does"`, `SPEC.md § "Invariants"`, `kayakgen/model/surface_fairing.py`, `kayakgen/model/distribution_v2.py`, `kayakgen/model/geometry.py`, `kayakgen/eval/form_metrics.py`.

## Problem

`DistributionV2Geometry` synthesizes each transverse station `(y(s), z(s))` independently. Station-local clamps and transitions — such as `min(span_m, 0.44 * s_wl)` in `bilge_round_m`, `min(reach_height, reach_breadth)` in `_topside_frame`, and `RampDistribution` endpoints — keep every transverse section `C^2` fair while introducing `C^1` knuckles or slight curvature reversals along longitudinal waterlines. On Kayak 10.9 (`v0.2.1`), `bilge_round_m` passed all transverse fairness checks yet created a `+0.35°` to `+0.51°` outward reversal across six forward waterlines `0.867 m` aft of the bow where `0.44 * s_wl` met the `0.07 m` span cap. `FormMetrics` only inspected the widest overall silhouette (`plan_hollow_max_deg`), leaving submerged waterlines unobserved, and whole-surface fairing lived outside `kayak-gen` so `evaluate`, `stability`, and `build-export` operated on the unfaired input form.

## Goals

- Provide an opt-in, pure-NumPy whole-surface hull and topsides fairing record (`SurfaceFairingSpec` on `DistributionV2Spec`) that fits `(y, z)` jointly across longitudinal stations and normalized girth while holding stem tips, keel depth and tangent, sheer/shoulder seam, and class waterline beam invariant.
- Expose a longitudinal submerged-waterline reversal diagnostic (`waterline_hollow_max_deg`, `waterline_hollow_x_m`, and `form.waterline_hollow_max_deg`) on `FormMetrics`, sweeps, and active searches.
- Preserve exact geometry, serialized bytes, `record_hash`, and `design_hash` for every existing `Hull` that leaves `surface_fairing` unset.

## Non-Goals

- No 3D end-cap sculpting (stem bullnose, nose round-over, rudder skeg sweep) or cockpit/hatch outfitting inside `kayak-gen`.
- No change to `LoftedHullGeometry` or any scientific `ClaimState` / `SourceUse` literal.

## Proposal

- **`SurfaceFairingSpec` (`kayakgen/model/distribution_v2.py`):** Optional `distribution_v2.surface_fairing` record (`longitudinal_spans=12`, `transverse_spans=22`, `fit_stations=441`, `fit_half_girth_points=129`, `end_preserve_m=0.25`, `end_blend_m=0.35`, `boundary_preserve_frac=0.12`, `beam_control_draft_m=0.1016`, `target_beam_m=None`), omitted from serialized JSON while `None`. `Hull` refuses `2 * (end_preserve_m + end_blend_m) >= length_m`; `SurfaceFairingSpec` refuses `target_beam_m` when `beam_control_draft_m` is `None`.
- **`kayakgen/model/surface_fairing.py` & `DistributionV2Geometry`:** `cosine_station_grid` and `fit_half_surface` solve a separable weighted least-squares clamped cubic B-spline in pure NumPy (Cox-de Boor basis, excluding singular `dy/dx -> inf` stem tips inside `0.88 * end_preserve_m` from the longitudinal fit domain to avoid Runge overshoot near the forebody entry and aft buttocks), blended into the raw keel-to-seam net via `C^2` quintic fades over `end_preserve_m..end_preserve_m + end_blend_m` and the first/last `boundary_preserve_frac` of normalized girth. One symmetric breadth mode locks the beam at `z_keel_min + beam_control_draft_m` to `target_beam_m` (or to the unfaired hull's own beam there when `target_beam_m` is `None`). `DistributionV2Geometry` splits the faired net back at `z = 0` so `section`, `half_section_outline`, `waterplane`, `keel_line`, `sheer_line`, `generated_hull_plus_deck_body`, `evaluate_hydrostatics`, and `write_build_export` read one consistent surface, and exposes `faired_hull_seam_net` for downstream CAD consumers.
- **Waterline hollow diagnostic (`FormMetrics`):** `_waterline_hollow` measures signed chord turn across adjoining `~50 mm` spans on four submerged/class waterlines (`0.60, 0.75, 0.90, 1.00 × class_ratio_draft_m` above lowest keel) within `min(knuckle_span_xi, 0.82)`, reporting `waterline_hollow_max_deg` and `waterline_hollow_x_m` (`0.0` when convex) and registering `form.waterline_hollow_max_deg` (`explicit_exploratory`, `min`).

## Acceptance Criteria

- Unset `surface_fairing`: key omitted from JSON; `record_hash`, `design_hash`, and geometry are unchanged byte for byte.
- Set `surface_fairing`: removes the forward waterline reversal (`waterline_hollow_max_deg < 0.02°` vs. `> 0.20°` unfaired), locks class beam to `2e-4 m`, satisfies `faired_hull_seam_net` coarse-grid subsampling to `1e-12`, keeps `closed_volume` readiness and empty `Hydrostatics.notes`, and exports all seven `build-export` artifacts.
- Tests: `tests/test_rfc0091_surface_fairing.py`.

## Open Questions

- Whether a buttock-turn diagnostic near narrow stern sweeps warrants a separate `FormMetrics` field in a later stage.

## Implementation Path

- Step 1 — Land `kayakgen/model/surface_fairing.py`, `SurfaceFairingSpec`, and `DistributionV2Geometry` wiring.
- Step 2 — Land `FormMetrics.waterline_hollow_max_deg` + sweep/search admission, tests, and docs.

## Domain Modeling

Per `DDD.md § "Adding to the model"`, `SurfaceFairingSpec` is an immutable configuration value object owned by `DistributionV2Spec` inside the `Hull` aggregate, and `waterline_hollow_max_deg` extends the `FormMetrics` read model. Both terms are recorded in `UBIQUITOUS_LANGUAGE.md`.
