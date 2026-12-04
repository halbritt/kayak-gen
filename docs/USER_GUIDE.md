# Kayakgen User Guide

Kayakgen is a parametric kayak hull generator with scriptable evaluation
tools. Current output is useful for geometry iteration, hydrostatic checks,
exploratory sweeps, mesh diagnostics, and local CFD job-record plumbing. It is
not yet a validated performance-prediction or production CFD system.

## Install From This Repo

Run these commands from the repository root with Python 3.11 or newer.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -U pip
python -m pip install -e .
```

Optional extras:

```bash
python -m pip install -e '.[desktop]'      # PyQt/PyVista desktop GUI
python -m pip install -e '.[web]'          # Trame web frontend
python -m pip install -e '.[browser]'      # Playwright (browser acceptance)
python -m pip install -e '.[builder]'      # ezdxf (kayakgen build-export)
python -m pip install -e '.[calibration]'  # openpyxl (calibration ingest)
python -m pip install -e '.[report]'       # jinja2 + weasyprint (design-report)
python -m pip install -e '.[dev]'          # tests, linting, type checking
```

After install, `kayakgen --help` should show the command list.

For release candidates, the release check is `scripts/full-gate.sh`: complete
pytest, its documented skip pin, then Ruff. On hosts with the shared mise test tasks,
`mise run test:full` runs the same gate and `mise run test -- <paths>`
runs focused tests; `mise tasks ls` lists the tasks. A worktree can use
`KAYAKGEN_PY=/path/to/supported/venv/bin/python`. To retain an outcome, add
`--receipt /outside/source/full-gate.json` (a new path), or set
`KAYAKGEN_GATE_RECEIPT`. Keep the source frozen while it runs. The receipt
identifies staged/dirty content as well as HEAD and distinguishes passed,
failed and interrupted runs. Inherited `PYTEST_ADDOPTS` is cleared for this
full check. See [release discipline](RELEASE_DISCIPLINE.md) and
[the receipt contract](rfcs/0084-source-bound-full-gate.md).

## Selecting a release-gate renderer (RFC 0082)

`scripts/full-gate.sh --renderer software --receipt /outside/source/full.json`
uses verified Mesa rendering by default. `scripts/fast-gate.sh` accepts the same
renderer/receipt options for its fixed fast subset. Receipt destinations must
be new and outside source or inside an ignored directory. `KAYAKGEN_PY` selects
the supported external interpreter, and `KAYAKGEN_GATE_RENDERER` selects the
profile without changing a hook command.

Software mode fixes `LIBGL_ALWAYS_SOFTWARE=1`, the installed Mesa EGL vendor
file and `VTK_DEFAULT_OPENGL_WINDOW=vtkEGLRenderWindow` in both the actual probe
and test commands. The receipt separates the original declarations from the
actual OpenGL/window/library observations. A failed probe or an unexpected
NVIDIA selection refuses the gate before any check commands run.

For the supported NVIDIA hardware profile, supply the intended hardware
environment and select `--renderer hardware`. Its probe and checks hold the
shared host lock; if that environment selects Mesa software, the gate refuses
with `hardware profile selected a software renderer`. Correct the environment
or explicitly choose software mode. The lock does not stop other GPU workloads
or ensure VRAM availability. See [release discipline](RELEASE_DISCIPLINE.md) for
profiles, platform limits and the distinction between full and fast receipts.

## Quick Start

Create a default hull, generate STL surfaces, evaluate hydrostatics plus raw
analytical resistance, and inspect mesh quality:

```bash
kayakgen init hull.json
mkdir -p build
kayakgen generate hull.json --stl-out build/default
kayakgen evaluate hull.json --out build/default.eval.json
kayakgen stability hull.json --out build/default.stability.json
kayakgen mesh-check hull.json --out build/default.mesh.json
```

The generated STL command writes `build/default_hull.stl` and
`build/default_deck.stl`. JSON inputs and outputs use SI units; hull parameters
use names such as `length_m`, `beam_oa_m`, `beam_wl_m`, and `draft_m`.

## Editing Hull Inputs

`kayakgen init` writes a Pydantic `Hull` JSON record. Edit that file directly
for repeatable command-line work. Important fields include:

- `length_m`, `beam_oa_m`, `beam_wl_m`, `draft_m`, `deck_height_m`
- `Cp`, `Cm`, `deck_flatness`, `center_box_ratio`
- `bow_rake` and `stern_rake`, where `0.0` is exact plumb and `1.0` is the
  legacy raked taper
- `rocker_bow_m` and `rocker_stern_m`

Coordinate convention: X increases from bow to stern. The bow endpoint is
`x = -length_m / 2`; the stern endpoint is `x = +length_m / 2`. Z increases
upward from the design waterline, and Y spans half-beam in generated sections
before being mirrored port/starboard.

`bow_rake` is retained as the legacy compatibility field. Older hull JSON that
only supplies `bow_rake` uses that value symmetrically for bow and stern,
matching historical behavior. New hull JSON may supply `stern_rake` to make the
stern independent. Rake fields are dimensionless fullness controls, not angles;
reverse rake and values outside `[0, 1]` are invalid.

The current loft honors only the implemented parameter set. Some fields exist
for RFC compatibility and are not complete shape controls yet; for example,
`LCB_frac` is reserved and not yet honored by the loft.

Hull JSON may set `geometry_kind`. The default `"lofted"` runs the
existing implicit loft and is byte-stable for every existing hull.
`"distribution_v2"` (RFC 0048) opts into an explicit distribution
model: the hull's `distribution_v2` block carries five
`LongitudinalDistribution` records (waterline half-breadth, draft
profile, section-area, deck-freeboard, rocker), a
`cross_section_family` choice from `round` / `shallow_arch` /
`shallow_v` / `deep_v` / `hard_chine` / `multi_chine` (2-4 chines),
plus deadrise / chine-radius / bow-flare controls and a target
LCB fraction. The canonical closed body is the source of truth in
v2; open hull/deck STLs are derived from it. Hydrostatics is
cross-checked by both section-integration and triangle-integration
methods (advisory-only on >1% displaced volume / Aw / LCB drift, or
>0.5% GM0). `bow_rake` / `stern_rake` are refused at non-default
values on a v2 hull. Use `kayakgen migrate-geometry` to produce a
v2 sibling from an existing lofted hull.

A v2 hull may add `distribution_v2.topsides` (RFC 0088) to carry hull
sides above the waterline:

```json
"topsides": {"sheer_beam_ratio": 1.1, "sheer_height_frac": 0.6}
```

`sheer_beam_ratio` is the sheer half-breadth divided by the local
waterline half-breadth (1 to 1.5; 1 is wall-sided). `sheer_height_frac`
is the sheer height divided by the local deck freeboard (0.05 to 0.95).
Either may be a longitudinal distribution. Without the record the deck
meets the hull on the design waterline, so the hull cannot gain breadth
as it heels. Topsides change heeled and sunk results (equilibrium,
high-angle GZ) and the closed body; they do not change upright
hydrostatics or resistance at the design waterline. Omitting the record
leaves an existing hull's identity unchanged; adding it changes the
identity.

A `round` v2 hull may set `distribution_v2.section_exponent` (RFC 0089)
to change how full the section is below the waterline:

```json
"section_exponent": 3.5
```

The section follows `z = -draft * (1 - (y / half_breadth) ** exponent)`.
2 is the default parabola; larger values give a flatter floor and a
firmer bilge (1.5 to 8; a longitudinal distribution is accepted). The
waterline breadth does not change, but displacement does, so re-solve
the draft for your load after changing it. The field is refused for
other section families.

The same hull may set `distribution_v2.section_side_exponent` (1 to 6)
to turn the side up so that it meets the waterline vertically, as on a
U-shaped section:

```json
"section_side_exponent": 2.0
```

At 2 and above the section follows `z = -draft * (1 - (y / half_breadth) **
exponent) ** (1 / side_exponent)` and meets the waterline vertically;
with both exponents at 2 the section is an ellipse. Unset or 1 keeps the
flared side, and values between 1 and 2 ease the flare smoothly down to
vertical without a waterline crease. An upright side lets a rounded
topside stay narrow above the waterline. The section is fuller, so
reduce the draft to keep the displacement.

`kayakgen evaluate HULL --form-metrics` adds a `form_metrics` block with
the race-class length-to-beam ratio at a stated draft
(`--class-ratio-draft-m`, default 0.1016 m) and the overall beam in the
paddle catch zone, 0.6 to 1.2 m forward of the reference station. In a
sweep, set `evaluators.form_metrics`. To compare righting arms at
several loads, give a sweep `evaluators.high_angle_gz_load_cases`, a
list of named load cases; each candidate writes `load_case_gz.json`.
These values are geometric and hydrostatic comparisons, not validated
measurements; a race organiser's tape measure can differ from the
computed class ratio by several percent.

Topsides can also narrow the hull above the waterline (RFC 0089 stage
2):

```json
"topsides": {
  "sheer_height_frac": 0.5,
  "sheer_plan": {
    "max_half_breadth_m": 0.29,
    "max_position_xi": 0.3,
    "forward_exponent": 1.8,
    "aft_exponent": 2.0
  },
  "deck_crown_exponent": 8
}
```

`sheer_beam_ratio` may be as low as 0.6; below 1 the sheer is narrower
than the waterline (tumblehome). `sheer_plan` replaces the ratio with
the sheer drawn as its own smooth outline: widest at `max_position_xi`
(positive is toward the stern), falling to nothing at each end, with a
lower exponent giving a finer, straighter end. Put the widest point aft
and lower the forward exponent to narrow the deck where the paddle
enters; the outline stays fair, with no pinch. The plan must stay
between 0.6 and 1.5 times the waterline half-breadth along the hull,
and cannot be combined with a ratio other than 1.
`deck_crown_exponent` (2 to 12) makes the deck squarer as it rises.
To keep an arched foredeck (for example 2.3) while carrying a flatter,
fuller rear deck (for example 8.5), use a `"ramp"` longitudinal
distribution (`forward`, `aft`, `forward_xi`, `aft_xi`); it blends
monotonically with zero slope at both transition stations, and active
search can vary `.forward` and `.aft` independently via dotted keys.
Narrowing the sheer lowers the righting arm at heel; check it with the
load-case table.

The `form_metrics` block reports `catch_zone_max_upper_beam_m`, the
beam a paddle shaft has to clear (the body 0.10 m or more above the
waterline), and `class_beam_length_fraction` for the USCA rule (Sea
Kayak: 0.085 or more with at most 18 ft overall).

The block also reports foot room at the station
`--foot-station-forward-m` (default 1.0 m) forward of the reference
station: `foot_clear_height_m` is the tallest centred box
`--foot-box-width-m` wide (default 0.30 m) that fits between hull and
deck, and `foot_clear_width_m` the widest centred box
`--foot-box-height-m` tall (default 0.30 m). Set these from your leg
length and shoe size, or measure a boat that fits you. The measure is on
the outer surface; allow for the shell and the pedals. In a sweep the
options are `evaluators.form_metrics_foot_station_forward_m`,
`form_metrics_foot_box_width_m` and `form_metrics_foot_box_height_m`.
When you search for a narrower deck, constrain `form.foot_clear_height_m`
or `form.foot_clear_width_m` so the result still has room for feet.

The block also reports knuckles, the corners in the sections:
`waterline_knuckle_max_deg` where the hull meets the topside, and
`upper_knuckle_max_deg` for the sharpest corner above that, at the
topside and deck edge, each with the station where it occurs. A fair
section reads a few degrees; a hard corner reads its full angle. A
search for a narrow deck with a righting-arm floor tends to lower the
deck edge onto a flared topside, which makes a hard corner there.
Constrain `form.upper_knuckle_max_deg` to prevent it.

To round the deck edge by construction, set `topsides.shoulder_round_m`
(for example 0.03). The side then leaves the waterline on the hull's own
line, rounds over a shoulder and runs into the deck with no corner. The
shoulder may stand wider than the sheer you asked for, and with a sheer
much narrower than the waterline the side waists inward below the deck
edge. `upper_hollow_max_deg` reports that in degrees (0 for a convex
side and deck); constrain `form.upper_hollow_max_deg` when you want none.
When the rounded shoulder bulges aft of a narrow foredeck it can also put
a concave waist or flare step in plan view and widen the hull past
`sheer_plan`; `plan_hollow_max_deg` (`form.plan_hollow_max_deg`) reports
the degrees the overall plan silhouette turns outboard from bow to stern,
and `form.max_overall_beam_m` bounds the true maximum beam.
When an upright forward `round` section (`section_side_exponent >= 2`)
meets the topside strip vertically, the curvature jump at `z = 0` can
still shade as a submerged bilge ridge even when `waterline_knuckle_max_deg`
is near zero; set `topsides.bilge_round_m` (for example `0.07`, or a
`ramp` distribution with `forward: 0.07, aft: 0.0`) to fair the bilge
across the waterline join and scale explicit `rocker` smoothly across the
draft without shifting keel rocker or adding a forward keel groove.
Where per-station section transitions still leave a longitudinal ripple or
reversal along submerged waterlines (`waterline_hollow_max_deg` /
`form.waterline_hollow_max_deg`), set `distribution_v2.surface_fairing`
(for example `{"target_beam_m": 0.5005}`, or `{}` to hold the hull's own
`0.1016 m` class waterline beam) to fit the keel-to-seam net jointly as one
tensor-product cubic B-spline surface while preserving the stem tips, keel,
and sheer seam (RFC 0091).

In an active search, `form.*` metrics may be objectives when the spec
sets `objectives_explicit_exploratory`. Per-load righting arms
(`load_case_gz.<name>.gz_m_at_<angle>deg`) may be constraints but not
objectives. Nested fields are reached with dotted keys, for example
`distribution_v2.topsides.sheer_plan.forward_exponent`; the base hull must already
carry the record.

## CLI Commands

### `presearch`

Compile a class brief, inspect the exact reference, and check whether each proposed measurement resolves its decision. Run these examples from the repository root.

```sh
kayakgen presearch brief docs/examples/class_brief.json
kayakgen presearch reference docs/examples/reference-registry/registry.json synthetic-sections --use compare
kayakgen presearch qualify docs/examples/class_brief.json docs/examples/method-qualification/registry.json docs/examples/method-qualification/packet.json
kayakgen presearch historical docs/research/rfc0092
```

The brief output includes the exact revision digest, questions, and a generated exploratory search specification when the decisions are complete. The reference command emits a baseline binding. Pass that digest to `kayakgen presearch compare REGISTRY BASELINE CANDIDATE BINDING fixed` to compare matched sections. A running-pose comparison uses `running` and the corresponding per-hull sinkage and trim.

The qualification packet names each active requirement, its source-bound method, two or more numerical settings, accepted error, detectable change and four controls with known values. The null reproduces the reference. The near twin tests direction at small separation. The lower and upper controls bracket the domain. An optional `candidate_value` tests the candidate interval against its hard limit, including the brief’s margin. The example inputs are analytic fixtures. A missing control, unresolved limit or mismatched frame gives a hold. Inspect the returned `status` and `holds` fields even when the command successfully writes a report. The scalar packet supports one measurement frame per term. Station-dependent and multi-speed qualifications require further evidence.

The [Milestone 1 evidence](research/rfc0092/README.md) explains the two finalist decisions. Use `presearch replay docs/research/rfc0092/fixtures/finalists.json` for just the finalist arithmetic. The historical command also checks the archived geometry, CFD and seakeeping controls.

For a campaign proposal, start with the [local rehearsal](examples/campaign-rehearsal/README.md) and pass its measured rate and execution identity into the [pricing example](examples/campaign-pricing/README.md). `presearch restore` verifies a pull before rebuilding a ledger in a fresh directory. The [finalist example](examples/campaign-finalists/README.md) shows how to apply `presearch stop` to an expected roster and `presearch verify-finalists` to a pinned two-stage comparison. The [Milestone 2 measurement](research/rfc0092/milestone2/README.md) runs the commands together.

### `construction-survey`

Use a hull and a construction profile to generate lower-shell sections and bounded installed ply mass. With `--tool-dir DIRECTORY`, the command stages split cavity STLs and a manifest after checking the serialized solids. The [worked split-shell example](examples/construction/README.md) gives the command, units, geometric limits and material assumptions.

### Digital tooling, laminate and hull release

Stage the worked composite design in a fresh directory, then verify it independently.

```sh
kayakgen hull-release stage docs/examples/hull-release/release.json local-release
kayakgen hull-release verify local-release
```

The selected revision is in `local-release/current.json`. Its manifest names the design, frozen baseline, qualified finalist, construction profiles and payload hashes. Read the comparison and claims before interpreting the plates. The example contains a synthetic material system. Fit, construction load feedback and outstanding physical evidence are reported with the design.

To inspect components separately, run `kayakgen female-tool HULL PROFILE OUT` and `kayakgen laminate HULL PROFILE OUT --tool-manifest TOOL/manifest.json`. Use the [tooling](examples/female-tool/README.md), [laminate](examples/laminate/README.md) and [release](examples/hull-release/README.md) profiles for input units, evidentiary scope and worked controls.

`kayakgen hull-release compare REFERENCE CANDIDATE` compares a directory, ZIP or tar against an independent build. Each member has its own status and digest. The comparator recognizes volatile writer fields in ASCII DXFs and retains geometry, drawing text and units. See the [Milestone 3 evidence](research/rfc0092/milestone3/README.md) for the pinned 10.9 releases.

### `init`

Write a default hull JSON:

```bash
kayakgen init hull.json
```

### `generate`

Write open hull and deck STL inspection surfaces from a hull JSON:

```bash
kayakgen generate hull.json --stl-out build/example
```

Without `--stl-out`, the prefix is the hull path without `.json`. Both
`lofted` and `distribution_v2` geometry are supported, including every admitted
v2 section family. STL coordinates are metres; the hull and deck remain
separate open inspection surfaces. The binary STL header records the full
Hull record SHA-256, `m` units and `hull`/`deck` part name. A serialization failure preserves any
previous file at that part's destination (RFC 0069).

### `evaluate`

Write hydrostatics and, by default, a raw ITTC plus Michell resistance curve:

```bash
kayakgen evaluate hull.json --out build/eval.json
kayakgen evaluate hull.json --skip-resistance --out build/hydro-only.json
```

Resistance output is an analytical screening estimate. It is explicitly
uncalibrated, has no accepted final-prediction validity envelope, and is meant
for comparative filtering across nearby candidates.

The evaluation JSON also includes additive `design_validity` metadata for
valid hulls. These records separate non-blocking design advisories, such as
`L/B_wl`, `Cp`, and displacement guidance, from unsupported reserved controls
such as non-neutral `LCB_frac`, `rocker_bow_m`, or `rocker_stern_m`. Advisory
and unsupported records do not make the hull invalid, do not change sweep or
comparison ranking, and are not proof of seaworthiness or final design fitness.

The result also gains a `convergence: list[ConvergenceFlag]` block
(RFC 0052) summarising each evaluator's convergence: `(stage, status
∈ {converged, not_converged, iteration_cap}, residual)`. Default
hulls evaluate to a fully-converged block; values are populated
automatically by an additive model validator on `EvaluationResult`.

Pass `--turning` (RFC 0053) to emit a `turning_metrics` block
(`heel_deg`, `edged_waterline_length_m`, `upright_waterline_length_m`,
`lateral_plane_shift_m`, `rocker_weighted_maneuverability_signal`,
`method="geometric_proxy_v1"`). Default heel is 8 deg; override via
`--turning-heel-deg <float>`. The metrics are a geometric proxy, not
a turning prediction. All four are registered as `display_only` in
the metric registry and refused as Pareto/search objectives.

### `stability`

> The bare-form `kayakgen stability <hull>` invocation is preserved via a
> hidden `legacy` subcommand and a Typer parse shim (D040). Running
> `kayakgen stability --help` intentionally hides the legacy form so the
> new RFC 0058 sub-app commands (`ingest-rig-run`, `promote-fixture`,
> `accept-fit`, `residual-plot`) surface; the bare-form invocation
> documented below continues to work unchanged.

Write initial-stability results for a load case:

```bash
kayakgen stability hull.json --out build/stability.json
```

Use `--load-case` to pass a JSON load case. A compact example:

```json
{
  "name": "day-trip",
  "paddler_mass_kg": 85,
  "hull_mass_kg": 18,
  "cargo_mass_kg": 8,
  "kg_above_keel_m": 0.28
}
```

Use `--equilibrium` to solve upright sinkage, and for explicit longitudinal
components the command attempts the current bounded fixed-body trim slice:

```bash
kayakgen stability hull.json --load-case load.json --equilibrium --out build/equilibrium.json
```

High-angle `GZ` curves and secondary-stability peak metrics are unavailable as
real kayak claims. They require real heeled integration over the generated
closed-body evidence; the current handoff records unavailable results or
explicitly labeled fixture-only synthetic math instead of real kayak stability
claims. Fixture records now carry grid-bounded summary semantics and
`unvalidated_hydrostatic_comparison` result semantics so they stay readable
without being mistaken for a real kayak stability claim.

Pass `--high-angle-gz` to emit an opt-in `high_angle_gz` block alongside the
default stability JSON. Without the flag, the JSON output is byte-identical to
the existing behavior. With the flag, the block records a fixed-trim
generated-body v1 heel sweep (default `0..90` deg by `5` deg; override with
`--heel-grid-deg "0,5,15,30,45,60,75,90"`) under
`body_profile=generated_hull_plus_deck_closed_body_v1` and
`result_semantics=unvalidated_hydrostatic_comparison`. Surface warnings
(`deck_immersion_assumption`, `flooding_not_modeled`,
`not_safety_or_seaworthiness_claim`, `active_paddler_not_modeled`,
`sealed_body_assumption`) are always included. Synthetic bodies record
`available: false` with `unavailable_reason.code = synthetic_body_not_allowed_for_real_gz`.
Defaults, sweep ranking, and frontier behavior remain unchanged.

#### Stability fixtures (RFC 0058)

The `kayakgen stability` group exposes four RFC 0058 stage-3 subcommands
that validate and persist measured-stability fixture/fit artifacts. The
repo still ships no physical rig data or promoted measured fixture, so
defaults remain empty; Stage 4 first real promotion remains gated on
D007 / D014 physical rig data.

```bash
# 1. Ingest a candidate MeasuredStabilityFixture manifest.
kayakgen stability ingest-rig-run \
  path/to/measured_fixture.json \
  --out data/stability/fixtures/alpha-2026-05

# 2. Persist a StabilityFixturePromotionPacket. The five review
#    verdicts (rights, hull-identity, calibration-drift, hysteresis,
#    free-equilibrium) plus rig_design_match are required for the
#    measured_stability_fixture promotion target.
kayakgen stability promote-fixture \
  alpha-2026-05 \
  --packet path/to/promotion_packet.json

# 3. Accept a StabilityFitRecord against the promoted fixture. Default strict thresholds
#    (rmse_m <= 0.005, mape_fraction <= 0.05, max_error_m <= 0.01,
#    coverage_fraction >= 0.9) refuse out-of-band fits unless
#    `strict=false` is set (which adds the `strict_check_skipped`
#    warning).
kayakgen stability accept-fit \
  --fit-record path/to/fit_record.json \
  --fixture-id alpha-2026-05 \
  --out data/stability/fits/<fit_id>.json

# 4. Placeholder SVG residual plot for an accepted fit; the renderer is a
#    stub today and is replaced when stage 4 lands.
kayakgen stability residual-plot \
  data/stability/fits/<fit_id>.json \
  --out data/stability/fits/<fit_id>.svg
```

The four subcommands write canonical fixture/fit manifests; the validators
refuse missing review verdicts, ill-ordered heel ranges, non-hex SHA-256
strings, empty design-hash envelopes, missing fixture manifests, and
tampered fixture hashes. A fit upgrades RFC 0043's
`unvalidated_hydrostatic_comparison` label only when it is a strict
accepted record bound to an accepted measured fixture and the hull is
inside the fit's `hull_family_scope`; the repo default registry is empty,
so no bundled hull flips the label.

#### Stage 4 — accepted-fit registry and label flip

A `StabilityFitRecord` written under `data/stability/fits/` and
bound to an accepted `MeasuredStabilityFixture` flips the analytical
high-angle GZ claim label from `unvalidated_hydrostatic_comparison` to
`validated_hydrostatic_comparison` for hulls inside the fit's
`hull_family_scope`. The flip propagates to the high-angle GZ JSON
output, the web Generate frontier colour token, and the Generate panel
`cfd_in_loop_evaluator_status` admonition.

Acceptance produces three on-disk artifacts:

1. `data/stability/fixtures/<fixture_id>/manifest.json` — the
   immutable `MeasuredStabilityFixture` JSON. After `ingest-rig-run`
   writes it, no later command (including `promote-fixture`) mutates
   its bytes.
2. `data/stability/fixtures/<fixture_id>/promotion.json` — the
   `AcceptedStabilityFixtureRecord` (the persisted
   `StabilityFixturePromotionPacket` whose `fixture_ref.fixture_sha256`
   hash-binds it to the manifest). **The manifest's `intended_use`
   field is a hint only; the canonical acceptance signal is
   `promotion.json` with `promotion_target =
   "measured_stability_fixture"`.**
3. `data/stability/fits/<fit_id>.json` — the `StabilityFitRecord`
   whose `fixtures[].fixture_sha256` re-binds to the same manifest
   bytes. Per D049 the record carries a `kind` discriminator
   (`"analytical"` — the default — or `"cfd_in_loop"`); existing fit
   JSONs without the field parse unchanged. CFD-in-loop graduates from
   `opt_in_only` to `first_class` only when accepted fits of *both*
   kinds cover the hull's family scope.

The stage-4 CLI signature for `accept-fit` requires `--fit-record`,
`--fixture-id`, and `--out` (the prior `--packet` flag is REMOVED;
acceptance is anchored on the fixture directory's `promotion.json`):

```bash
kayakgen stability accept-fit \
  --fit-record path/to/fit_record.json \
  --fixture-id alpha-2026-05 \
  --out data/stability/fits/<fit_id>.json
```

Inspect the resolved claim label for a hull without running the
evaluator:

```bash
kayakgen stability claim-status hull.json --fits-root data/stability/fits
```

`claim-status` prints a single JSON line carrying `hull_class`,
`design_hash`, `claim_label`, `covering_fit_id`, `fits_root`,
`fits_loaded`, and `dropped_fit_count`. Add `--debug` to receive a
`diagnostics` list naming each dropped fit and the gate it failed.

Override the registry root with `KAYAKGEN_STABILITY_FITS_ROOT`
(explicit `--fits-root` wins over the env, env wins over the default
`data/stability/fits`). Fits failing any §B gate (sha256 mismatch,
below threshold, `strict=false`, tampered, evaluator-version mismatch,
rights not authorized, …) are dropped at load time and do not flip the
label.

Every CLI refusal emits one structured JSON line with the shape:

```json
{
  "ok": false,
  "code": "fixture_sha256_mismatch",
  "fixture_id": "msf-2026-001",
  "details": {"expected_sha256": "abcdef…", "actual_sha256": "012345…"},
  "next_action": "re-ingest if the manifest changed intentionally, else re-sign the packet against the new bytes."
}
```

The `next_action` text comes from
`kayakgen.eval.stability.registry.REASON_NEXT_ACTION` — that mapping is
the single source of truth for operator-facing remediation copy. The
high-angle GZ claim-state flip only happens when the full provenance
chain holds: an immutable fixture manifest, a strict-accepted
`promotion.json`, and a `StabilityFitRecord` whose
`analytical_evaluator_version` matches the runtime and whose
`hull_family_scope` covers the hull. The hull itself must carry a
`hull_class` value (e.g. `sea_kayak`); a `hull_class=null` hull stays
`unvalidated_hydrostatic_comparison` regardless of registry contents.

### `sweep`

Run a deterministic JSON sweep and write candidate records:

```bash
kayakgen sweep sweep.json --out runs/demo
kayakgen sweep sweep.json --out runs/demo --resume
```

Minimal sweep spec:

```json
{
  "schema_version": "1",
  "name": "beam-scan",
  "base_hull": {"length_m": 5.2, "beam_oa_m": 0.55, "draft_m": 0.12},
  "variables": {
    "beam_wl_m": {"kind": "values", "values": [0.45, 0.50, 0.55]},
    "Cp": {"kind": "linspace", "min": 0.50, "max": 0.58, "count": 3}
  },
  "evaluators": {
    "hydrostatics": true,
    "resistance": true,
    "stability": true,
    "mesh_diagnostics": true,
    "stl": false
  },
  "limits": {"max_candidates": 100}
}
```

The run directory contains `run.json`, `summary.csv`, `failures.jsonl`, the
copied `spec.json`, and per-candidate artifacts under `candidates/`.
Current sweep outcomes are `complete`, `failed`, and `pending`. Reuse leaves
completed outcomes and their comparison eligibility intact. `reused_count` and
`reused_candidate_keys` describe reuse actions; the legacy `skipped_count` field
is an alias for that count. Old candidate records marked `skipped` remain
readable and frontier-ineligible; they are not automatically promoted.

`run.json` reports `execution_state` (`running`, `complete`, `cancelled`, or
`incomplete`), requested/processed candidate counts and `execution_errors`.
The CLI displays state, scope and reuse count. A cancelled partial run retains
its full requested count. Pending outcomes remain visible and make execution
incomplete. Legacy absent execution fields mean unknown completion scope.
Managed incomplete sweeps remain `resumable` with an explicit scope error;
returning from the sweep function does not by itself make a job `succeeded`.
Sweep job progress resets before replay so reused outcomes are counted once.

Resume verifies candidate and required artifact bytes against recorded
manifest/content hashes. Missing canonical files can be restored from matching
content; missing all copies or corrupt bytes fail the invocation. Comparison
also verifies the recorded content when an evaluation's canonical file is
missing. Unknown legacy bindings cannot be inferred from current files: keep
those runs for inspection and start in a new output directory. Run only one
writer per directory, and do not invoke the CLI against an active managed job.

Set `evaluators.stl: true` in a sweep spec to emit per-candidate open inspection
surfaces. Each `complete` candidate gets `candidates/<key>/hull.stl` and
`candidates/<key>/deck.stl`, with the candidate record's `stl_artifacts` block
recording `{path, bytes, sha256}` for each file. Failed and pending candidates
skip artifact emission; resume preserves existing STL files byte-for-byte
without regeneration. Sweep STLs are open hull/deck inspection surfaces and do
not prepare mesh packages or promote any candidate to watertight readiness;
run `kayakgen mesh-package` separately when a package is needed.

Set `evaluators.high_angle_gz: true` (and optionally
`evaluators.high_angle_gz_heel_grid_deg: [0, 5, 15, ...]`) to emit a per-candidate
opt-in `candidates/<key>/high_angle_gz.json` artifact alongside the standard
record. Each `complete` candidate's record gains a `high_angle_gz_artifact`
block with `{path, bytes, sha256}`. Failed and pending candidates skip emission;
resume preserves existing artifacts byte-for-byte. The block content is the same
shape that `kayakgen stability --high-angle-gz` emits and remains
`unvalidated_hydrostatic_comparison`. High-angle GZ metrics do NOT enter
`summary.csv` columns and are NOT selectable as Pareto objectives — they are
display-only.

Set `evaluators.turning_metrics: true` (RFC 0053; optionally
`evaluators.turning_metrics_heel_deg: 8.0`) to emit four numeric
`turning.*` metrics on each candidate's `summary`. They appear as
columns in `summary.csv`. All four are registered as `display_only`
and refused as Pareto/search objectives, matching the CLI `--turning`
flag's contract.

### `compare`

Build a Pareto-style comparison report from a sweep run:

```bash
kayakgen compare runs/demo --out runs/demo/compare.json
kayakgen compare runs/demo --out runs/demo/compare.json \
  -o GM0_m:max -o displacement_error_kg:min -o mesh_problem_count:min
```

Claim-inadmissible objectives — metrics whose claim state is
`raw_unvalidated` or `uncalibrated_comparative`, e.g. `Rt_N_last` or
`design_fitness` — are **refused** with the
`RFC_0044_SEARCH_OBJECTIVE_CLAIM_ADMISSIBILITY` token unless you pass
`--explicit-exploratory` (D048; same contract as `kayakgen search`).
With the flag, the report is built as a labeled `exploratory_frontier`
with the accepted-use provenance warnings attached to every row:

```bash
kayakgen compare runs/demo --out runs/demo/compare.json \
  --explicit-exploratory -o Rt_N_last:min
```

The default objective set is built only from conservative metrics that are
present in the current records: `GM0_m`, `displacement_error_kg`, and
`mesh_problem_count`; defaults need no flag and are unchanged. Comparison
reports are for candidate review; pending candidates remain visible in the
report but are not eligible for the Pareto frontier. Objective metadata for
optimizer/search workflows remains roadmap work.

When per-candidate `high_angle_gz.json` artifacts are present (see the sweep
`high_angle_gz` evaluator above), the comparison report adds a top-level
`high_angle_gz_columns: true` flag and attaches a `high_angle_gz_display` block
to each row with body/load/trim provenance, the summary metrics (`max_gz_m`,
`heel_at_max_gz_deg`, `range_positive_stability_deg` — null unless every
heeled point converged), warnings, assumptions, and any `unavailable_reason`.
This is display-only: high-angle GZ metrics are refused as Pareto objectives
(token `RFC_0043_HIGH_ANGLE_GZ_DISPLAY_ONLY`), so passing `-o max_gz_m:max`
errors. Frontier eligibility is unchanged.

### `search`

Run an active multi-objective hull-design search (RFC 0044 v1, NSGA-II):

```bash
kayakgen search search.json --out runs/touring-pareto
kayakgen search search.json --out runs/touring-pareto --resume
```

Minimal search spec:

```json
{
  "schema_version": "1",
  "name": "touring-sea-kayak-pareto",
  "base_hull": {"length_m": 5.2, "beam_oa_m": 0.55, "draft_m": 0.12},
  "search_space": {
    "length_m":  {"kind": "uniform", "min": 4.4, "max": 5.6},
    "beam_wl_m": {"kind": "uniform", "min": 0.46, "max": 0.58},
    "Cp":        {"kind": "uniform", "min": 0.50, "max": 0.62}
  },
  "algorithm": {
    "kind": "nsga2",
    "population_size": 24,
    "generations": 8,
    "seed": 1234
  },
  "evaluators": {"hydrostatics": true, "mesh_diagnostics": true, "stability": true},
  "budget": {"max_evaluations": 192, "wall_clock_seconds": 600}
}
```

When the spec omits `objectives`, the conservative defaults
(`GM0_m:max`, `displacement_error_kg:min`, `mesh_problem_count:min`)
are resolved automatically. Optional `constraints` (each with a `metric`
plus `min` and/or `max`) hard-reject candidates that fail any bound;
those rows are recorded with `status="constraint_failed"` and stay
frontier-ineligible.

Active search is additive on top of `kayakgen sweep` and reuses the
same run directory layout: `run.json`, `summary.csv`,
`failures.jsonl`, the copied `spec.json`, and per-candidate artifacts
under `candidates/`. The `run.json` adds a `search_metadata` block with
the resolved algorithm, seed, objectives, constraints, realized budget,
termination reason, and a per-generation history trail (population
size, frontier size, best/median/worst on each objective).

Determinism is seed-preserving. A spec with a fixed `algorithm.seed`
produces byte-identical `candidates/<key>/record.json` across
independent invocations and across resume.

Objective admissibility is strictly gated. Active search refuses any
metric whose claim state is `raw_unvalidated` (raw OpenFOAM forces) or
`uncalibrated_comparative` (the analytical resistance filter) unless the
spec sets `"objectives_explicit_exploratory": true`. Even then the
high-angle-GZ display-only token from RFC 0043 still refuses
`max_gz_m`, `heel_at_max_gz_deg`, and `range_positive_stability_deg`
as objectives. The registry's `display_only` role also refuses all four
`turning.*` metrics in both search and comparison, including explicit
exploratory mode. Runs that previously admitted these turning objectives
must remove them from the objective list; their values remain available
for display. Generative search jobs report this refusal as
`objective_claim_state_inadmissible` without evaluating candidates.
Exploratory runs tag the run record with
`search_class: "exploratory"` and print a banner; the resulting
frontier is still frontier-ineligible under the conservative
comparison view.

`kayakgen search` does not run real CFD by itself. To use the
OpenCFD OpenFOAM succeeded path inside the loop, set the env knobs
documented under `cfd run` above.

### `target-draft`

Solve upright sinkage for a load case (RFC 0050), or report the
mismatch between a given draft and that load:

```bash
kayakgen target-draft hull.json --load day-trip.json --out target-draft.json
kayakgen target-draft hull.json --load day-trip.json --draft 0.12 --report-only \
    --out target-draft-mismatch.json
```

The default mode writes the equilibrium `StabilityResult`. With
`--report-only` and `--draft`, the command writes a
`TargetDraftMismatchReport` (`hull_record_hash`, `assumed_draft_m`,
`expected_displaced_mass_kg`, `actual_displaced_mass_kg`, `mismatch_kg`,
`mismatch_percent`, `notes`). Loads that exceed 2× the hull's max
displaced mass are refused with a structured `load_unphysical` error.

For `distribution_v2`, equilibrium uses the fixed canonical hull-plus-deck
body (RFC 0074). It changes the operating waterplane and trim, preserving the
physical Hull record and using actual midship keel depth. `sinkage_m` is the
body-frame waterplane intercept; positive trim is stern-down. The new fixed-body
result's load and buoyancy centroids use common world X. Infeasible loads retain
`not_converged`; dry/fully submerged pose diagnostics have no initial GM.
Explicit evaluation contexts use the same realized pose for hydrostatics,
wetted resistance and saved reporting. Legacy no-pose lofted evaluations retain
their original behavior. Numerical and physical validation remain separate gates.

### `target-trim`

Solve draft + trim for a load case with a non-zero longitudinal CG
(RFC 0050):

```bash
kayakgen target-trim hull.json --load offset-paddler.json --out target-trim.json
```

Wraps the existing bounded fixed-body trim solver via
`kayakgen.services.evaluation.solve_target_trim`. Same load-physics
guard as `target-draft`.

### `migrate-geometry`

Convert a v1 lofted `Hull` JSON to a best-effort v2 distribution
record (RFC 0048):

```bash
kayakgen migrate-geometry hull.json --out hull.v2.json --tolerance-percent 1.0
```

Without `--out`, the migration writes a sibling `<name>.v2.json`. If
the round-trip discrepancy exceeds the configured tolerance, the
command writes the v2 file but exits with a non-zero status and a
structured warning. The v1 `geometry_kind="lofted"` hull and STL
output remain byte-stable; v2 is additive, not a replacement.

### `build-export`

Write builder-oriented artifacts (RFC 0051; requires
`kayakgen[builder]` extras for the DXF writer):

```bash
kayakgen build-export hull.json --out build/builder
kayakgen build-export hull.json --out build/builder-48 --n-stations 48
```

Produces seven artifacts under `--out`: `offsets.csv`, `sections.dxf`,
`sheer.svg`, `keel.svg`, `waterline.svg`, `deck_centreline.svg`,
`station_molds.dxf`, plus a `manifest.json` enumerating each with
`sha256` and `bytes`. Each artifact carries a header comment with the
hull SHA-256 and the kayakgen version pin. Output is deterministic
modulo CAD-library save timestamps (the DXF determinism check
compares parsed entities, not raw bytes).

Both geometry kinds and all admitted v2 section families are supported
(RFC 0069). Mold spacing and scale bars account for the sampled section
width and depth, including v2 shapes wider or deeper than legacy scalars. CSV uses metres; DXF and SVG use millimetres. The destination
must be new or empty and separate from the current working directory.
An existing nonempty directory is refused unchanged.
Select a new destination for another export. The complete seven-file set
and manifest are staged together before publication; a failed write leaves
no partially published bundle. These artifacts do not establish structural
or manufacturing fitness.

### `sensitivity`

Local finite-difference Jacobian over hull parameters (RFC 0052):

```bash
kayakgen sensitivity hull.json \
    --metric GM0_m --metric displaced_mass_kg \
    --param length_m --param beam_oa_m \
    --out hull.sensitivity.json
kayakgen sensitivity hull.json --metric GM0_m --param beam_oa_m --step 0.005
```

Auto-step is `1e-4 * baseline_value` per parameter, clamped to
`[1e-9, 1e-2]`. The output JSON is a `SensitivityResult` with the hull
record hash, the chosen step per parameter, the metric baselines, the
`metric → param` partial-derivative table, and any `(metric, param,
reason)` triples that produced non-finite partials. The result is
explicitly local-sensitivity, not a calibrated reliability claim.

The comparison report (`kayakgen compare`) also gains a
`pairwise_notes` block flagging Pareto-front pairs whose default-
objective metrics differ by less than the registry's per-metric
`within_evaluator_noise_threshold` (defaults: `GM0_m=0.001 m`,
`displacement_error_kg=0.5 kg`, `mesh_problem_count=1`). The advisory
does not change frontier eligibility; it tells the operator that two
"different" candidates are within evaluator noise.

### `design-report`

Render a self-contained HTML (and optionally PDF) design report
(RFC 0055; requires `kayakgen[report]` extras):

```bash
kayakgen design-report hull.json --out report.html
kayakgen design-report hull.json --out report.html --pdf
kayakgen design-report hull.json --out report.html --from-run runs/demo
```

The report assembles ten sections: header, parameters, rendered
views (embedded base64 PNG preview), hydrostatics, stability
(including opt-in high-angle GZ when present), resistance, mesh /
readiness, optional comparison position (when `--from-run` is set),
artifact refs + SHA-256, and claim-state explanations. The
renderer scans the assembled text against
`FORBIDDEN_COPY_TOKENS` after scrubbing the explicit negated forms;
forbidden copy raises `ReportForbiddenCopyError` instead of writing
the file. The optional PDF path uses weasyprint; without weasyprint
the command emits a structured error pointing at the `report` extras.

### `runs`

Cross-run inspection over the RFC 0049 artifact store:

```bash
kayakgen runs list [--kind sweep|search|cfd|comparison] [--limit N] [--header]
kayakgen runs query <run_id> [--metric NAME ...] [--filter key:value ...]
kayakgen runs reindex <run_dir> [--run-id ID]
kayakgen runs jobs [--state queued|running|succeeded|failed|cancelled|resumable] \
    [--kind sweep|search] [--limit N] [--header]
```

`runs list` and `runs jobs` default to `--no-header` for back-compat
with existing scripts that parse the tab-separated output. Pass
`--header` to prefix the rows with a `#`-prefixed header line naming
the columns. `runs query --filter key:value` honors two keys today —
`status` (e.g. `accepted`, `rejected`) and `hull_design_hash` (full
identity, including the scheme prefix for v2). Unknown keys parse cleanly but match no rows, silently
dropping the candidate; the filter is applied client-side after the
SQLite query. Example:

```bash
kayakgen runs list --header --limit 5
kayakgen runs query <run_id> --filter status:accepted --metric GM0_m
kayakgen runs jobs --header --state succeeded
```

Physical design identity is separate from full record identity. `Hull.design_hash()`
keeps the existing 64-hex value for lofted hulls and returns
`distribution_v2_v2:<sha256>` for v2 hulls (RFC 0068). Pass the entire value,
including its prefix, to hash filters and evidence envelopes. V2 identity binds
length and the complete nested distribution spec; changing a legacy reporting
scalar such as `draft_m` does not redesign a v2 hull. A load/pose change belongs
to the evaluation context instead.

`Hull.legacy_design_hash()` reproduces the former scalar-only value for
historical inspection. That value cannot establish v2 shape equivalence or
upgrade an old fit scope. Existing records and expected content hashes are
never rewritten. Explicit reindex can rebuild derived identity rows from verified
full hull inputs; fit acceptance must be reviewed separately. New calibration
campaign ingestion binds the current design identity, while old record-hash
placeholders remain historical data.

The SQLite index lives at `~/.local/share/kayakgen/index.sqlite` by
default; override via `KAYAKGEN_INDEX_DB`. Modern sweep/search/CFD runs
publish `_store/manifest.json` with an opaque run-instance ID, original
semantic `run_hash`, creation metadata, and current expected artifact hashes.
Canonical hull, candidate and run JSON remain compatible. Separate runs with
the same directory basename have distinct IDs; reopening/resuming a run keeps
its identity and checks the supplied kind/spec/hash against known metadata.

`kayakgen runs reindex <run_dir>` verifies manifest-backed artifacts and restores
that run's identity, candidate metrics and artifact occurrences after SQLite
loss. It reports `provenance=complete` or `provenance=incomplete`; this describes
hash coverage, not job completion. Legacy imports with lost metadata warn that
historical hashes remain unknown, and leave unavailable run_hash as null. They
are not silently certified by hashing today's files. `--run-id` may name an
unindexed legacy import or match its established identity; conflicting overrides
fail. Missing modern bindings, malformed manifests and corrupted expected bytes
fail rather than downgrading to legacy reads. Reindex does not reconstruct the
separate jobs or events tables.

Move a run only after its old directory is absent, or after that path clearly
belongs to a different manifest instance. Copying a run while its original
location remains live is refused; an existing old directory without a manifest
is ambiguous and also refused. Same resolved physical path aliases are allowed.
Keep a backup of both the index and run directories before migration or rollback.
Do not roll back to code that ignores manifests while expecting the new recovery
guarantees; a restored old index also excludes later writes.

RFC 0066's SQLite v1 upgrade creates an adjacent `.v1.bak` backup and preserves
surviving hashes transactionally. RFC 0067 does not recreate previously lost
associations. Store publication errors propagate: retry or reindex from the
last published manifest. In manifest-backed CFD directories, external run.json
edits do not replace the published record: reads serve the prior trusted bytes
or refuse when those bytes are unavailable or corrupt. Legacy index-backed CFD
records retain their prior mutable-record behavior.

RFC 0057 generative jobs also register in the index. `kayakgen runs jobs`
lists durable sweep/search job records created by the web Generate tab or the
service layer, including their kind, state, output directory, counters, and
timestamps. The job artifacts live under
`~/.local/share/kayakgen/generative_jobs/` by default; override that root for
the web app with `KAYAKGEN_GENERATIVE_JOBS_ROOT`.

### Managed subprocess job ownership (RFC 0075)

The local subprocess backend requires Linux process identity and POSIX locks.
A runner holds `ownership.lock` throughout its execution, including final writes.
`owner.json` records its attempt, host, boot, PID and process start identity;
`attempts/<id>/` retains admission/worker metadata and final/reconciled job state.
The current `job.json` carries `attempt_id`. A fresh manager observes/cancels the
worker without having its original process handle. Cooperative cancellation is
acknowledged through the durable flag; the worker persists the timestamp.

A successor requires a free lock and proven dead owner. Missing, malformed,
foreign-host or legacy evidence gives an ownership-unknown diagnostic and blocks
automatic resume. Switching to the in-process manager cannot take over a managed
subprocess job or an unknown prior thread. In-process resume stays with its
original manager after that manager has observed its old thread terminate. A changed `spec.json` is refused before another attempt starts.
Keep job directories on a local same-host filesystem. Other platforms can use
in-process operation, whose lifecycle guarantees remain separate.

Drain legacy workers before upgrading. Old namespaces remain inspectable but
are not automatically adopted. Retain uncertain jobs and reconcile their old
owner before explicitly creating new work. Never delete an active lock, write
raw CLI outputs into an active managed job, strip attempt metadata, or run old
and new managers against the same active namespace. After new writes, rollback
requires draining owned work and a compatible reader or forward repair while
preserving attempt history. Cancellation is checked between candidates; an
individual evaluator has no newly promised fixed cancellation latency.

### `calibration`

Calibration-campaign ingest, acceptance, and artifact tooling
(RFC 0054). The campaign itself is operator action; this surface is
the on-disk plumbing that makes a future campaign reproducible.

```bash
kayakgen calibration ingest-tank-test <csv> \
    --hull hull.json --rights rights.json --out fixtures/tank-test/<source>/ \
    --source-id <source> [--uncertainty-method documented_caveat]
kayakgen calibration ingest-inclining-test <csv> \
    --hull hull.json --out fixtures/inclining/<source>/ --source-id <source>
kayakgen calibration accept-fit <fixture-id> \
    --fit fit.json --rmse-threshold 5.0 --out fixtures/calibration/<fixture>/
kayakgen calibration residual-plot accepted_fit.json --out residuals.svg
```

`accept-fit` refuses below-threshold fits with structured tokens
(`fit_above_rmse_threshold`, `fit_above_mape_threshold`,
`fit_below_r2_threshold`). The validator on
`ResistanceSourceReviewPacket` resolves `accepted_fit_ref` on disk
when it points at a `.json` file and refuses promotion to
`calibration_fixture` if the fit is missing, unparseable, or
below threshold (`accepted_fit_unresolved`,
`accepted_fit_unparseable`). Edinburgh stays at `validation_fixture`
per D013; no current source resolves the calibration gate.

### `mesh-check`

Diagnose the generated surface mesh for one part:

```bash
kayakgen mesh-check hull.json --part hull --out build/hull.mesh.json
kayakgen mesh-check hull.json --part deck --out build/deck.mesh.json
```

Diagnostics report boundary edges, non-manifold edges, degenerate faces,
readiness level, and warnings. This command does not promote a mesh to CFD
readiness.

### `mesh-package`

Write a deterministic mesh package with manifest, hull JSON, quality reports,
and STL surfaces:

```bash
kayakgen mesh-package hull.json --out build/mesh-package
kayakgen mesh-package hull.json --out build/watertight-package --solver-profile watertight-solid
```

The default `open-wetted-surface` profile currently produces an open-surface
candidate with readiness `cfd_surface_candidate`, not `cfd_ready`. The
`watertight-solid` profile can report `cfd_ready` only for matching
generated-body fixture volume-mesh evidence with bound diagnostics, hashes, and
paths. Ordinary generated packages still emit separate open surfaces and remain
below solver-ready status.

Changing `bow_rake` or `stern_rake` to `0.0` does not by itself make those
inspection STLs watertight; closed-body readiness must come from the explicit
generated closed-body path and diagnostics.

### `mesh-evidence` (RFC 0045)

`kayakgen mesh-evidence <hull>` runs the snappyHexMesh-evidence harness
against an installed OpenCFD OpenFOAM toolchain and writes the resulting
`SnappyHexMeshEvidence` (case-template version, dictionary hashes,
patch metadata, `CheckMeshSummary`, polyMesh artifact checksums,
`OpenFoamProvenanceProbe`) into the package directory. The default
output binds back into `mesh-package --bind-evidence` to promote an
ordinary generated package to `cfd_ready` without copying fixture
artifacts.

```bash
export KAYAKGEN_OPENFOAM_LOCAL_RUN=1
export KAYAKGEN_OPENFOAM_BASHRC=/usr/lib/openfoam/openfoam2606/etc/bashrc
kayakgen mesh-evidence hull.json --out build/mesh-evidence
kayakgen mesh-package hull.json --out build/watertight-package \
  --solver-profile watertight-solid \
  --bind-evidence build/mesh-evidence/evidence.json
```

Both commands use 12 stations for the closed body by default. If you supply
`mesh-evidence --stations N`, pass the same `--stations N` to `mesh-package`
so its reconstructed body matches the evidence hash. The package contains
the five verified `polyMesh` files. The local profile uses them to initialize
the water field and run `interFoam` at the speed and fluid properties supplied
to `cfd prepare`.

The command refuses to run without `KAYAKGEN_OPENFOAM_LOCAL_RUN=1` and an
OpenCFD OpenFOAM toolchain reachable via `KAYAKGEN_OPENFOAM_BASHRC`. The
refusal emits a structured `binding_code` token
(`openfoam_local_run_env_required` or
`openfoam_toolchain_unavailable`). See the env-knob list under
`### cfd run` for the three RFC 0046 opt-in mechanisms; `mesh-evidence`
currently honors only the env-knob mechanism.

## Synthetic Closed-Volume Diagnostics

Workflow 0027 introduced a narrow diagnostic contract for explicit synthetic
triangle meshes. Workflow 0032 adds self-intersection evidence for the
RFC 0021 synthetic profile. These diagnostics are serializable and can
distinguish valid closed synthetic bodies from open, nonmanifold, or
self-intersecting synthetic fixtures.

The contract requires zero body-level boundary edges, zero body-level
nonmanifold edges, and positive signed volume with outward normals before a
synthetic body can report `closed_volume`. The compatibility profile
`explicit_synthetic_closed_volume_v1` records
`self_intersection_status: not_checked`; the RFC 0021 profile
`explicit_synthetic_closed_volume_self_intersection_v1` requires
`self_intersection_status: passed`.

Self-intersection diagnostics are body-level checks on the assembled explicit
body, not per-part readiness claims. The serialized result records
`self_intersection_status`, `self_intersection_algorithm`,
`self_intersection_tolerance_m`, `self_intersection_pair_count`, and up to
eight example triangle pairs. Status values are `not_checked`, `passed`,
`failed`, and `inconclusive`. Both `failed` and `inconclusive` block the
RFC 0021 closed-volume diagnostic profile.

The first algorithm,
`assembled_welded_aabb_triangle_pairs_v1`, uses deterministic expanded
axis-aligned bounding boxes as a broad phase, then checks non-adjacent triangle
pairs. Adjacency is derived from the assembled body after the vertex-weld
tolerance is applied: shared-edge neighbors are skipped, and vertex-only pairs
are skipped only when the welded topology proves they belong to the same local
vertex fan. Coplanar overlap, coplanar touch, edge/point touch, and crossing
between non-adjacent triangles are `failed`; non-adjacent pairs closer than
`self_intersection_tolerance_m` without a detected crossing are
`inconclusive`.

The diagnostic artifact always keeps `cfd_ready` false. Synthetic diagnostics
do not repair geometry, create a volume mesh, or make a watertight solver
handoff. Generated closed-body construction is a separate evaluation-side path;
it must still pass closed-volume diagnostics before it can be treated as a
closed body. By itself it does not make a CFD-ready solver handoff; the narrow
RFC 0023 handoff also requires matching fixture volume-mesh evidence.

Generated mesh packages remain open-surface artifacts. Treat their hull and
deck STLs as inspection and packaging surfaces, not as a closed volume for
high-angle stability or watertight CFD.

### `cfd profiles`

List built-in local dispatch profiles:

```bash
kayakgen cfd profiles
```

Built-in profiles are `unavailable-open-wetted-surface`,
`unavailable-watertight-solid`, `mock-failing-local-command`,
`fixture-local-command`, and `openfoam-interfoam-local`. The
unavailable/mock/fixture profiles provide deterministic job-state behavior;
`fixture-local-command` writes a `raw-result.json` fixture artifact for route
and CLI plumbing tests, but it is not a real CFD solver and does not produce
validated or calibrated output. The OpenFOAM profile is the opt-in real local
solver path described under `cfd run`.

### `cfd prepare`

Prepare a local CFD job record from a mesh package:

```bash
kayakgen cfd prepare \
  --mesh-package build/mesh-package \
  --out runs/cfd \
  --solver-profile unavailable-open-wetted-surface \
  --speed-mps 2.5
```

This writes a job directory containing `profile.json`, `job.json`, and
`run.json`. Mesh profile and readiness are checked before the job is written.

### `cfd status`

Show current state for a prepared local job:

```bash
kayakgen cfd status runs/cfd/cfd-xxxxxxxxxxxxxxxx
```

### `cfd run`

Run the selected local adapter state:

```bash
kayakgen cfd run runs/cfd/cfd-xxxxxxxxxxxxxxxx
```

No real SU2, hosted worker, Docker solver, or calibrated CFD result is
available in the current CLI. The unavailable profiles report
`solver_unavailable`; the mock local-command profile deliberately fails for
dispatch testing. The fixture local-command profile can produce a deterministic
successful raw fixture record for tests.

The `openfoam-interfoam-local` profile has a real local-execution path
behind RFC 0046's three opt-in mechanisms. The CLI accepts any one of the
three; an installed OpenCFD OpenFOAM toolchain must still be sourceable via
`KAYAKGEN_OPENFOAM_BASHRC`. The three mechanisms, ranked by precedence:

1. **Profile flag** (highest precedence). `kayakgen cfd prepare
   --allow-real-solver-execution` writes the opt-in into the job's
   `profile.json` (`allow_real_solver_execution=true`); the value
   travels with the job and is the most auditable mechanism because it
   appears in every artifact derived from that profile.
2. **Persistent setting** (middle precedence).
   `~/.config/kayakgen/cfd.json` may carry an
   `allow_real_solver_execution_profiles: ["openfoam-interfoam-local"]`
   list. Use this for long-lived operator setups; the persistent setting
   is not embedded in any artifact, so prefer the profile flag when
   provenance matters.
3. **Env knob** (lowest precedence). `KAYAKGEN_OPENFOAM_LOCAL_RUN=1`
   admits the real succeeded path in `kayakgen cfd run`. Convenient for
   shell-local runs; not recommended for CI or unattended jobs because
   the env var is not visible in the run artifacts.

The full env-knob list, including the test-only smoke gate and the
toolchain source, has distinct roles:

- `KAYAKGEN_OPENFOAM_LOCAL_RUN`: operational opt-in (RFC 0046 env-knob
  mechanism #3 above); without it and without the other two mechanisms,
  the adapter falls back to `error_kind="solver_success_blocked"`.
- `KAYAKGEN_OPENFOAM_SMOKE`: test-only smoke gate. Gates the integration test
  surface (`tests/test_openfoam_v2512_smoke.py` and the env-gated stage tests
  in `tests/test_cfd_run_stages.py`) only; the CLI does not consult it.
- `KAYAKGEN_OPENFOAM_BASHRC`: environment source. Path to the OpenFOAM bashrc
  to source for this run. With no override, kayak-gen uses the active
  `$WM_PROJECT_DIR/etc/bashrc`, then the newest numbered installation in
  `/usr/lib/openfoam` if no installation is active.

```bash
# Mechanism 1: per-job profile flag (preferred for CI / auditable runs).
kayakgen cfd prepare ... --allow-real-solver-execution --out runs/cfd

# Mechanism 2: persistent setting (long-lived operator setup).
mkdir -p ~/.config/kayakgen
cat > ~/.config/kayakgen/cfd.json <<'JSON'
{"allow_real_solver_execution_profiles": ["openfoam-interfoam-local"]}
JSON

# Mechanism 3: env knob (shell-local convenience).
export KAYAKGEN_OPENFOAM_LOCAL_RUN=1
export KAYAKGEN_OPENFOAM_BASHRC=/usr/lib/openfoam/openfoam2606/etc/bashrc
export KAYAKGEN_OPENFOAM_SMOKE=1   # only needed for the integration test suite
```

For a new job, select `--solver-profile openfoam-interfoam-local`. The runner
reads the release and build from the selected `interFoam -help` banner. v2512
and v2606 have exercised the case template. The explicit historical profile
`openfoam-v2512-interfoam-local` still requires v2512. Each persistent opt-in
applies to its named profile.

`mesh-evidence` runs the meshing tools and writes the observed `solver_release`
to `evidence.json`. A successful local solver run writes `solver_release` and
`solver_build` to `openfoam-raw-result.json` and the run's execution audit.
The case dictionary format has its own identifier,
`openfoam-v2512-interfoam-dtchull-v1`. Parsed force samples have
`claim_state="raw_unvalidated"` and empty `accepted_uses`.

The `CfdRunRecord` schema carries an additive `stages: list[CfdRunStage]`
field that models the local CFD execution pipeline as explicit, named stages
(`mesh_readiness_evidence`, `case_render`, `meshing`, `mesh_evidence_binding`,
`solver_execution`, `parser_post_processing`, `raw_result`, `validation_gate`).
A `succeeded` record records per-stage wall-clock under
`stages[*].wall_clock_seconds` so consumers can see which stage produced the
record without parsing logs. Skipped stages (`mesh_evidence_binding` and
`validation_gate` in the current slice) carry `state="skipped"` and a `notes`
entry that explains why. The blocked path and the unavailable/mock/fixture
adapters keep `stages=[]`.

Real-binary smoke wall-clock on a default `kayakgen init` hull: ~7 s meshing
plus ~2 s solve. All output remains raw and unvalidated: it is not a
calibration result, a validated CFD result, a final prediction, a
design-fitness signal, or a safety/seaworthiness claim.

All other CFD run records (unavailable, mock, fixture, or OpenFOAM without the
env knobs) remain raw and unvalidated.

### `view`

Open the desktop GUI:

```bash
kayakgen view
kayakgen view hull.json
```

Install `kayakgen[desktop]` first. The legacy `python gui.py` entry point is
still present, but `kayakgen view` is the package CLI path.

The desktop GUI exposes sliders for the implemented hull fields, including
`Cp`, `Cm`, beam-at-waterline, deck flatness, parallel mid-body, bow rake, and
stern rake. The target-speed slider only changes the live resistance readout;
it is not written into the `Hull` JSON model.

Use **Export STLs** to write the current open inspection surfaces. The button
label changed from the older "Generate STLs" wording, but the filenames are
unchanged: choosing a stem such as `kayak` writes `kayak_hull.stl` and
`kayak_deck.stl`.

The desktop review text now keeps the same four status categories used by the
workspace RFC: package, readiness, resistance, and CFD. RFC 0043 stage 4 adds
a fifth segment, `high_angle_gz`, which always reads
`cli_only_unvalidated_hydrostatic_comparison` on the desktop. The desktop
intentionally does not render a high-angle GZ curve (per D021); the staged
opt-in surfaces are `kayakgen stability --high-angle-gz`, the sweep
`evaluators.high_angle_gz` artifact, the comparison report's
`high_angle_gz_display` block, and the Trame web workspace. In the current
desktop slice these are status labels only; the GUI does not prepare mesh
packages, start CFD jobs, or promote raw resistance output to a final
prediction. The 3D preview still opens as a separate PyVista window.

### `serve`

Run the local Trame web frontend:

```bash
kayakgen serve
kayakgen serve hull.json --host 127.0.0.1 --port 8080
kayakgen serve --jobs-in-process   # opt out of the subprocess runner
```

Install `kayakgen[web]` first, then open the printed local URL. The web shell
supports interactive hull inspection, compact analysis views, comparison report
loading, a local CFD job panel, and the **Generate** tab for parametric
sweep / NSGA-II / EHVI runs (RFC 0057). Generative jobs run as detached
subprocesses by default (RFC 0057 stage 3); pass `--jobs-in-process` to run
them as background threads instead. Required local browser acceptance and
hosted-demo documentation are covered by the web verification runbook; public
hosting, full dashboard parity, hosted CFD workers, cancellation guarantees,
authentication, and real solver adapters are not complete.

The workspace is organised as a parameter rail on the left plus a tabbed
detail area on the right: **Hydro**, **Mesh**, **Comparison**, and
**Generate**. The 2026-05-22 second-pass redesign (`b82b544`) restructured
the previous monolithic layout into these four tabs; the wire payload of
`build_spec_from_form_state` is unchanged across the redesign, so saved
specs and shared URLs from before the rework continue to load correctly.
The RFC 0065 polish pass applies the shared theme tokens across the same
workspace: denser section rhythm, token-sourced focus rings, consistent
control states, explicit empty/loading/error states, and a desktop-narrow
stacking layout that keeps the active review tab usable at 1024x768 and
960x720. This is presentation-only; it does not add routes, evaluators,
solver capability, or new claim/readiness states.

**Param rail.** Sliders for the canonical hull-shape inputs. The class
selector reseeds `length_m`, `beam_oa_m`, `beam_wl_m`, `draft_m`, and `Cp`
for the touring, performance, intermediate-surfski, and elite-surfski
presets, and narrows those slider ranges to the selected class envelope.
Class presets seed and narrow only those five fields; editing any
hull-shaping slider returns the selector to `custom`, while target speed
stays view state, does not switch the preset, and is not written to `Hull`
JSON. Every parameter exposes a friendly label (e.g. "Beam WL (m)",
"Prismatic coefficient (Cp)") and a hover-for-description tooltip; the
labels and descriptions come from
`kayakgen.ui.parameter_metadata.HULL_PARAMETER_METADATA` (RFC 0060), so
the submitted JSON continues to use the raw parameter names (`beam_wl_m`,
`Cp`, ...).

**Validity badge.** A chip-styled header sits above the param rail and
reports one of `In <class> envelope`, `Custom — sub-touring`,
`Custom — beyond elite`, or `Custom (L/B_wl=X.X)` for the current hull
against the canonical web class envelopes (before custom fallback). The
badge is advisory: it is not proof of seaworthiness, calibrated
performance, design fitness, or solver readiness. Screen-reader users
get the same statement via `aria-label` (the chip carries
`role="status"` + `aria-live="polite"`). Sighted users may need to
hover for full text in narrow viewports; the chip colour mirrors the
state ("In envelope" reads as success-soft, "Custom" reads as
warn-soft) but the textual claim is the authoritative signal.

**Hydro tab.** Renders the current hydrostatics as a key/value table
(displacement, wetted surface, waterplane area, GM0, Cp/Cm actuals,
L/B at WL) sourced from `evaluate_hydrostatics(hull)`. Hydrostatics remains
available if resistance evaluation fails. The resistance table includes a
highlighted target-speed row; targets within 0.05 kt of a fixed sweep speed
highlight that existing row instead of adding a duplicate. Row labels and
units come from the RFC 0062 `HYDROSTATICS_ROW_METADATA` registry in
`kayakgen.ui.hydrostatics_metadata`, which also carries one-sentence
operator-facing `description` fields per row. The current Hydro tab
renders only label and value; the description fields are written and
covered by the regression test in
`tests/test_hydrostatics_row_metadata.py`, but no UI surface renders
them today — to read a row's description, consult
`kayakgen/ui/hydrostatics_metadata.py` directly. Hover-tooltip
rendering of descriptions is tracked as audit finding AUD-O-003 from
the 2026-05-25 full_repo audit; the follow-up workflow lands the
tooltip surface. The previous monospace `<pre>` dump is gone. High-angle GZ visualisation is still
deferred per D021; when applicable, the tab surfaces a tonal warning
saying high-angle GZ is unavailable in the workspace and pointing the
operator at the comparison-report import or `kayakgen stability
--high-angle-gz` for that data. The Hydro labels are currently
human-curated rather than registry-sourced; the audit follow-up tracks
moving them to a sibling registry of `HULL_PARAMETER_METADATA`.

**Mesh tab.** Renders hull and deck diagnostics as key/value tables
(boundary edges, non-manifold edges, open faces, thin triangles,
welded-primary counts, etc.) plus the package/readiness/profile state
when available. The readiness chip now renders as a pair when no
package is built: a neutral `No package built` chip alongside the live
`status_readiness` value. The pair resolves the previous
"unavailable" copy by showing both the package state and the underlying
hull/deck geometry readiness — they answer two different questions and
the operator sees both. `watertight-solid` remains unavailable in the
browser for authoring or promotion; use the CLI package/dispatch path
for the narrow fixture-backed RFC 0023 handoff. Mesh diagnostic labels
are currently raw diagnostic keys (e.g. `boundary_edges`,
`nonmanifold_edges`); a follow-up batch will rewrite them with
operator-facing copy and threshold guidance (non-manifold edges must
be 0, etc.).

**Comparison tab.** The 2D Pareto frontier scatter + sortable table
lives here, not on the Generate tab. A `live_frontier / imported_report`
toggle at the top of the tab chooses the source: **Live frontier** shows
candidates from the in-session jobs index (with `claim_state` colouring
and `ConvergenceFlag` marker shape per RFC 0057 D-6 / D-7);
**Imported report** reveals a JSON textarea that accepts a
`ComparisonReport` JSON payload, typically written by
`kayakgen compare <run-dir> --out comparison.json`, so a saved frontier
from another run can be inspected alongside the current session. Both
sources render with the same scatter/table widget; selecting a row
loads the candidate into the single-hull view with a one-click undo
toast.

**Generate tab.** A two-column form-builder primary input. The left
column carries variables (now rendered as a `VDataTable`, one row per
variable name + kind + bounds) plus the algorithm radio. The right
column carries the claim-admissibility-filtered objective picklist
(with a `VAlert` refusal block per refused objective that names the
admissibility cause), the RFC 0046 CFD-in-loop opt-in row with explicit
acknowledgement, and the soft 4-job in-flight advisory. CFD-in-loop is
orders of magnitude slower than the default hydrostatics-only sweep
because each candidate runs an OpenFOAM job through the local adapter;
leave the box unchecked unless calibrated CFD evidence is needed. Below
the form sits a single kind-aware Submit button that adapts its label to
"Submit Search" or "Submit Sweep" depending on the selected algorithm
(both share `data-testid="generative-submit"` for tests). A collapsible
**Raw JSON (advanced)** panel below the form-builder accepts a direct
SearchSpec / SweepSpec JSON payload for power-user cases (custom
evaluator configurations, non-standard variable distributions,
machine-generated specs); the form-builder is the primary path for
everyone else. The jobs index renders as a `VDataTable` with columns
for job ID, kind, state, elapsed time, and acceptance summary; rows
hand off to the single-hull view, expose a "Fork with new seed" button
on succeeded rows, and render bounded log tails with home-dir /
`<jobs_root>` redaction (RFC 0057).

**Responsive behavior.** On wide screens the param rail, geometry pane,
and active tab sit side-by-side and the Generate form uses its two-column
layout. At desktop-narrow widths (including 1024x768 and 960x720),
the geometry and review panes stack vertically within the content area;
review tables use the pane width, review tabs remain reachable, and the
validity badge remains pinned at the top of the rail section.

**Browser verification.** The required browser-acceptance profile now includes
hard masked visual-regression screenshots at `1440x900`, `1024x768`, and
`960x720`, plus focus-order, visible focus-ring, hit-target, contrast, Share
URL reload, STL API, nonblank-3D, and browser-cleanliness checks. Baseline
regeneration and tolerance details live in `docs/WEB_VERIFICATION.md`.

**Export menu.** Lists Hull STL, Deck STL, Hydro JSON, Stability JSON,
and Mesh package. Hull and Deck STL use the existing local STL
behavior. Hydro JSON uses current local evaluation data. Stability
JSON and Mesh package remain unavailable in the browser; use
`kayakgen stability` and `kayakgen mesh-package` for those artifacts
today. The menu does not create hosted storage, hosted solver jobs,
high-angle `GZ` exports, or watertight `cfd_ready` packages.

Browser share or reload links seed the current hull state from the
query string, so a saved URL restores the same design inputs that
were open when the link was copied. The web session preserves the full
decoded `Hull` payload, including `geometry_kind="distribution_v2"` and
other fields that the slider rail cannot edit. When such a hull is
loaded, the rail shows an unsupported-editing warning: share, view, and
export preserve the full payload until a hull-shaping slider changes.
After a slider edit, the working browser hull is converted to the
supported lofted slider model and the warning changes to make that
conversion explicit. The web shell's `data-testid`
attributes (`validity-badge`, `generative-submit`,
`comparison-source-toggle`, `mesh-no-package-chip`, etc.) are an
internal test contract documented in `docs/WEB_VERIFICATION.md`; they
are not a public API and may change without notice.

The web CFD panel and `/api/cfd/*` routes use the same local filesystem job
records as `kayakgen cfd`. They accept an explicit server-local
`mesh_package_ref`, prepare jobs under the web server's local CFD jobs root,
run the current local adapter synchronously, and expose status, logs, and raw
artifacts when present. All CFD route and panel output is raw and unvalidated;
unavailable and failed states are terminal problem states, not completed solver
work.

Current local routes:

```text
GET  /api/cfd/profiles
POST /api/cfd/jobs
GET  /api/cfd/jobs/{job_id}
POST /api/cfd/jobs/{job_id}/run
GET  /api/cfd/jobs/{job_id}/logs
GET  /api/cfd/jobs/{job_id}/raw-result
```

Set `KAYAKGEN_WEB_CFD_JOBS_ROOT` before `kayakgen serve` to choose the local
job-artifact root. Web-side mesh-package creation remains a separate follow-up
work item; create a mesh package with `kayakgen mesh-package` first.

## Mesh And CFD Readiness Caveats

Generated hull and deck meshes are useful STL surfaces for inspection and
packaging. They are not currently a closed watertight solid suitable for a
watertight CFD solver. Treat `cfd_surface_candidate` as a diagnostic staging
state, not proof that a solver can produce meaningful drag numbers.

The current local CFD layer is job plumbing: deterministic profile selection,
mesh-package gating, local job directories, status records, and adapter error
capture. The `openfoam-interfoam-local` profile can run a real local
OpenCFD OpenFOAM `interFoam` path only when an operator opts in and provides the
toolchain; all such output remains `raw_unvalidated`. The layer does not
normalize, validate, or calibrate external solver output.

## Troubleshooting

- `kayakgen: command not found`: activate the virtual environment and reinstall
  with `python -m pip install -e .`.
- `desktop GUI extras not installed`: install `python -m pip install -e '.[desktop]'`.
- `web extras not installed`: install `python -m pip install -e '.[web]'`.
- `mesh-package solver profile mismatch`: prepare CFD jobs with a solver
  profile that matches the package profile. The default package matches
  `unavailable-open-wetted-surface`.
- `mesh package readiness below solver requirement`: the selected solver
  requires a higher readiness level than the package provides. Current
  generated packages do not satisfy watertight-solid readiness.
- `unknown solver profile`: run `kayakgen cfd profiles` and use one of the
  listed names.
- `candidate failed` in a sweep: inspect `failures.jsonl` and the candidate
  record under `candidates/`; invalid parameter combinations are recorded
  rather than stopping the whole sweep.
- Resistance or CFD values look surprising: check metadata and warnings in the
  output JSON. Resistance is raw analytical screening output; CFD dispatch
  records are raw and unvalidated.

## Current Limits

- Analytical resistance is uncalibrated and accepted only as a comparative
  filter.
- CFD dispatch is local job-state plumbing with unavailable or test adapters,
  not real solver execution.
- Mesh packages are open-surface candidates by default. Only the narrow
  fixture-backed RFC 0023 evidence path can produce watertight `cfd_ready`;
  production solver-ready meshing remains roadmap work.
- High-angle `GZ`, secondary-stability peak, and full capsize-range stability
  are unavailable as real kayak claims; fixture-only comparison records use
  bounded, unvalidated hydrostatic semantics instead.
- Some class/shape parameters are reserved or partially surfaced in frontends
  while the RFC backlog lands.

## Resistance numerical quality

Resistance metadata includes `numerical_quality`. Its default `unknown` means the curve is diagnostic. Finite numbers and legacy `converged` stage flags do not establish numerical adequacy. `objectives_explicit_exploratory` retains its calibration meaning but cannot bypass numerical evidence. An unassessed resistance objective yields diagnostic candidates and an empty resistance frontier; other conservative objectives remain usable. Assessed quality names its policy, resolutions, per-speed changes, tolerance and evidence. Physical claim states are unchanged.

### Staged command deadlines (RFC 0071)

The streamed OpenFOAM helper applies its command timeout while sourcing the
bashrc, reading output and waiting for the process. Silent commands, output
without line breaks and descendants retaining stdout cannot postpone that timer.
Expiry returns exit code 124, terminates the command's owned process group and
reaps its direct child with bounded termination grace.

The returned `stdout` retains the final 64 KiB of raw output, with an explicit
truncation notice. The selected on-disk stage log retains the complete received
stream. This is a per-command deadline, not a whole-job or physical-convergence
claim. Full logs are not deleted or truncated by this change.

### CFD preparation replay and new attempts (RFC 0070)

Preparing identical full inputs again returns the existing preparation/result,
without resetting completion. Conflicting profile or mesh inputs refuse before
changing that attempt. `kayakgen cfd run <job-dir>` returns an existing terminal
result; it does not rerun it. For an intentional rerun use:

```bash
kayakgen cfd prepare --mesh-package mesh-package --out cfd-jobs \
  --solver-profile fixture-local-command --speed-mps 2.4 --new-attempt
kayakgen cfd run <new-attempt-directory>
```

The web create body accepts `new_attempt: true` with the same meaning. Each
attempt has `preparation.json` (full profile, mesh and file hashes, request and
attempt identities) and `execution-inputs.json` (actual inputs before execution).
Published profile/job/mesh edits refuse before execution; custom profiles must
be supplied at preparation and subsequent changes require a new attempt. Prior attempt results and logs remain at their own path.

An active request returns `cfd_job_busy` rather than starting another writer.
Unresolved running state returns `cfd_attempt_incomplete`; inspect retained logs
and request a distinct new attempt explicitly. Incomplete/unverified preparation
returns `cfd_preparation_unverified`. A failed preparation retains a hidden
provisional directory for diagnosis, without publishing an executable job.

Before updating or reverting active CFD job handling, stop admissions and drain
owned legacy writers. The OS lock is a local protocol, not cross-host ownership
or a power-loss guarantee. Existing historical jobs remain readable.

## Explicit evaluation inputs (RFC 0073)

Use `kayakgen evaluate hull.json --load-case load.json --out loaded.eval.json`
to request load equilibrium. For exact speed, fluid and numerical settings,
create an `EvaluationContext.for_hull(hull, ...)` JSON and pass `--context`.
The result contains its immutable inputs, actual solved pose and fingerprint.
Supplied load-field paths distinguish explicit fields from recorded defaults.
The requested quadrature is passed to the evaluator, rather than merely
copied into metadata. Numerical adequacy remains a separate result.

Render it with `kayakgen design-report hull.json --evaluation loaded.eval.json
--out report.html`. This reads saved numerical values; absent sections stay
unavailable. `design-report --load-case load.json` explicitly computes and saves
a sibling `.eval.json`. A hull-only report uses labelled legacy defaults. Old
records without input context remain unknown. Reports distinguish full-record
and physical design hashes. A run comparison must match evaluation context.

REST `POST /api/evaluate` accepts `evaluation_context` or `load_case`. Explicit
web analysis retains its context/result; the desktop Python adapter accepts
`gui.set_evaluation_context(context)` and exposes `gui.last_evaluation`. A hull
edit requires a new matching context. The default live desktop path retains its
actual cheap settings in `last_evaluation_context`; it does not claim a solved
load equilibrium.

## Installed local releases (RFC 0078)

Install the built wheel with the needed extras (`web`, `report`, `builder`,
and optionally `desktop`); it includes the runtime templates. Keep a release
virtualenv separate from an editable checkout. Run `kayakgen --help`, render
a report, and prepare an OpenFOAM case from that installed environment before
switching a local service. Bind the web workspace to loopback; D023's public
hosted-demo deferral remains in force.

## Explicit numerical resistance screening (RFC0077)

Raw resistance retains its requested speed grid and quadrature. Metadata records
`numerical_method_version=michell_linear_depth_v2`; unassessed curves remain
`numerical_quality.status=unknown`. Request an explicit study screening budget:

```python
curve = resistance_curve(hull, np.array([4., 4.5, 5., 5.5, 6.]),
                         n_stations=800, n_depths=50, n_theta=80,
                         numerical_relative_tolerance=.01)
```

Sweep/search EvaluatorOptions expose the same optional
`numerical_relative_tolerance` field; evaluation context supplies the exact speed
grid and operating inputs. A budget requests eight actual independent-axis
observations and records elapsed time. It never substitutes finer-grid results
for the requested values. Inspect achieved `absolute_uncertainty_N`, per-speed
`relative_changes`, exact `speeds_knots`, input fingerprint, observations and
reference controls. Every requested speed must meet the declared budget for
converged status. Failing a1% budget does not automatically choose a looser one.

The numerical policy's studied Fn scope is .25–.5. Outside it, raw points remain
visible and quality stays unknown. This is a numerical evidence scope, not a
physical validity envelope. Default1–6kn curves may therefore remain diagnostic.
Physical calibration and default claim gates remain unchanged, even for
numerically assessed curves.

Reported Pareto and NSGA-II/EHVI history/final frontiers use achieved numerical
intervals. Overlapping resistance intervals cannot establish strict dominance;
comparison reports expose `within_numerical_uncertainty` and the actual intervals.
Existing `within_evaluator_noise` advisories remain a separate concept. Search
sampling/crowding/acquisition uses diagnostic point estimates, explicitly recorded
in new `search_metadata.numerical_comparison_policy`; resistance history summaries
label those values as `point_estimate_min/max/median`. Missing historical achieved
bounds are never interpreted as zero error.

See `docs/research/rfc0077/README.md` for exact study inputs, all five requested
speeds, six section families, independent controls, costs and reproduction commands.

The study-derived requested-resolution floor is 400 stations, 25 depths and 40 angles.
Coarser requests retain raw values with unknown quality; they cannot borrow
the reference allowance measured at 1600/100/640. The floor is numerical study
applicability, not evidence of physical validity or automatic convergence.

The total-resistance allowance also includes actual wetted-surface refinements
at 60/120/240 longitudinal stations, evaluated with the same fluid and rigid pose.
`surface_observations` retains area, per-speed viscous resistance and time;
`viscous_uncertainty_N` is |Rv60−Rv240|+|Rv120−Rv240|. This contribution is added
to the eight-grid Michell allowance before budget admission and interval ranking.
The requested viscous values remain unchanged, and its fixed60-station surface rule
is recorded by the surface observations in numerical quality. The requested
x/z/theta quadrature metadata remains unchanged. Reported viscous inputs are recomputed
and compared before assessment, so fluid/pose mismatch stays diagnostic unknown.

Scope is calculated from actual speed, hull length and gravity; relabeling a
reported Fn cannot admit an out-of-study calculation. Typed `comparison_inputs`
binds the exact speeds, length, fluid and method/model identity. Saved assessed
curves refuse stale total/viscous observations, requested grid, fluid, method or
Fn metadata. Reported interval comparisons require common exact speeds, fluid
and method/model identity; length may vary between candidate hulls. Optional
per-metric `operating_context` must be present on both sides and equal when either
side supplies it. Standalone curves without operating context use their typed
numerical comparison conditions. Missing historical comparison inputs stay
readable and cannot establish a strict resistance winner.

Current numerical admission recognizes only the supported, verified policy.
Unknown/historical policy strings remain readable assertions and diagnostic values,
but cannot join even a singleton resistance frontier, train resistance selection,
or establish dominance. The known policy recomputes total and viscous allowances
from the eight plus three retained observations during parsing; jointly lowering
absolute and relative errors cannot manufacture zero-width comparison intervals.
Its method, scope, floor, refinement levels and reference allowance are bound to
the immutable v1 definition in `eval/michell_screening.py`, independently of a
future runtime method. Deserialization does not rerun geometry or resistance.

### Comparing the same operating request

`EvaluationContext.operating_comparison_inputs()` identifies common loads/CG,
fluid, exact speed grid and operating intent without numerical evaluation.
Comparison reports warn with `incompatible_operating_inputs` when resistance
candidates have different or missing counterpart conditions. Active search uses
the same restriction for reported frontiers. Hull identity, human labels, input
origin and resistance refinement/budget do not change these physical conditions.
When explicit load components are present, their physical mass/position/KG values
matter; names/order and overridden compact masses do not. Global KG remains
relevant when a component inherits it.

A solved load may give different realized poses for different hulls. Comparison
therefore retains the common equilibrium sampling, tolerances, iteration and trim
limits while excluding the realized pose. Resistance error bars do not cover pose
solver error. Fixed-pose requests retain sinkage and trim; unused equilibrium and
hydro display settings are excluded. Both saved context and achieved numerical
uncertainty remain available independently of this comparison projection.

Web at-speed metrics expose `evaluated_speed_kt` and label the actual sampled
speed. When the view target is absent from a supplied evaluation grid, the view
shows a sampled point with an explicit `speed_selection_warning`; it does not
insert the target into the grid or relabel that point as requested. Legacy
at-target metrics retain their existing target evaluation behavior.

Saved-result method binding compares the two recorded versions when both the
context and resistance curve supply them. A conflict refuses parsing. Matching
historical methods and missing legacy metadata remain readable without running
an evaluator or demanding the current runtime method. Runtime availability is
checked only for explicit recomputation.

## Closing doctrine citations against their packet (RFC 0086)

When evidence work relied on a Pincite doctrine packet, close the citations the
result actually used against the packet of the phase that served them. Do this
before you accept that evidence:

```bash
python -m kayakgen.operations.citation_closure close --phase final \
  --packet final-packet.json --observations final-citations.json \
  --out evidence/citations/final
```

The observations file is Pincite `citation-observations/1`. The command copies
the packet and observations into the new `--out` directory and runs the
installed `pincite-citations` on those copies. The classifier is found under
`$PINCITE_RELEASE_HOME`, by default `~/.local/share/pincite/release`. The
directory keeps the copies, the classifier report and stderr, and
`closure.json`, which records the phase, the packet hashes and ID, the classifier
and index hashes, the exit status and a disposition for each citation.

- Exit 0, `closed`: every citation is valid for this packet, or it is a
  foreign `source-locator`. A foreign locator is a repository or evidence
  path, which is kept as external provenance.
- Exit 2, `refused`: a concept or formulation was not activated in this
  packet, or it does not exist in the doctrine index. The classifier itself can
  exit zero in this case.
- Exit 1, `classifier_failed`: the classifier failed or its report does not
  match this packet and these observations.

An existing directory is refused, so a closure is never replaced.
`python -m kayakgen.operations.citation_closure verify evidence/citations/final/closure.json`
rehashes the retained files, recomputes the status and reruns the installed
classifier.

A concept can be removed from a final closure because the agent relied on it
during discovery and the final packet did not serve it. Keep the refused
original, close the corrected observations against the same final packet, and
record the correction:

```bash
python -m kayakgen.operations.citation_closure correct \
  --original evidence/citations/final-original/closure.json \
  --corrected evidence/citations/final/closure.json \
  --attribute some-concept-id=evidence/citations/discovery/closure.json \
  --out evidence/citations/final-correction.json
```

Every refused identifier needs one `--attribute ID=CLOSURE` or
`--withdraw ID=REASON`. The corrected closure must list exactly the original
accepted citations in order. An attribution needs a closed closure from a
different phase that cited that identifier. Activation in the discovery packet
alone is not enough. The correction record lists every closure by path and
SHA-256. Its `evidence_effect` is always no runtime verification and no
acceptance. A closure is a mechanical provenance check, not verification or
adjudication.

## Guarding an operational completion action (RFC 0079)

Use the maintained caller when an authorized publication, tracker or completion
action depends on an audit and task-specific receipts:

```bash
python -m kayakgen.operations.completion \
  --audit-result audit-result.json --requirements completion-requirements.json \
  -- your-authorized-command its-arguments
```

`audit-result.json` must contain integer `exit_code: 0` and no non-null
`session_id` or `cell_id`. If `status` is present, only `passed`, `succeeded` or
`success` is supported. A running handle, failed status, unknown status, boolean
exit code or missing exit code refuses the action. Use the actual command result;
normal tool return alone is insufficient.

The requirements file declares every necessary receipt. This illustrative file
binds a source tree and two predicates; replace the placeholder hashes with the
accepted source identity and SHA-256 of the actual receipt bytes:

```json
{
  "schema_version": "1",
  "expected_source": {"tree": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
  "receipts": [{
    "path": "release-receipt.json",
    "sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "source_fields": {"tree": "/source_before/tree_sha"},
    "equals": {"/status": "passed", "/source_unchanged": true}
  }]
}
```

Source identities must be lowercase 40- or 64-digit hashes. Every receipt must
bind every declared source identity and at least one equality predicate.
Pointers select receipt fields, including nested objects and arrays; `~1`
escapes `/` and `~0` escapes `~`. Missing fields refuse. Equality preserves JSON
types: `true`, `1` and `1.0` differ. Relative receipt paths resolve from the
requirements file. Unknown policy keys, duplicate JSON keys, malformed UTF-8 and
non-finite numbers refuse. The helper imposes no domain-specific receipt schema,
idle duration or current-HEAD requirement. Declare the checks this action needs.

The Python API is `guarded_completion(audit_result, requirements_path, action)`
in `kayakgen.operations.completion`; it calls `action(evidence)` once after
admission. Evidence is immutable and `evidence.as_dict()` returns a serializable
copy with requirements and receipt hashes.

The CLI writes one JSON result on stdout and action output on stderr. `refused`
includes a reason and exits 2. `action_succeeded` means the process exited zero;
`action_failed` propagates its failure status. Missing executables exit 127,
other launch failures 126, and signal exits use 128 plus the signal number.
Callback exceptions propagate in the Python API. Actions are never retried.

## Current ledger acceptance versus historical pending flags (RFC 0087)

Ledger items must have unique, nonempty string `work_id` values. Duplicate IDs
and missing identities are refused before any item can be skipped or replaced.

Check a ledger against a finalization policy before you treat a retained
`*_pending` flag as resolved:

```bash
python -m kayakgen.operations.ledger_finalization view \
  --ledger ledger.json --policy ledger-policy.json --repo /path/to/kayak-gen
```

A `mandatory` criterion declares the item's accepted `applicable_source`
(`source_tree`/`source_commit`, which must equal the item's `final_source_*`)
and RFC 0079-style receipts. Each receipt binds a subset of that source, and
together they must bind all of it. An optional `observed_at` pointer selects a
recorded time. A `pending` declaration names the flag pointer, `as_of` (RFC
3339 or `"unknown"`) and the `observed_source` with its own evidence receipts.
The flag becomes `historical` only when its evidenced commit is a strict Git
ancestor of the accepted commit, or its known `as_of` is earlier than every
supporting receipt's `observed_at`. Otherwise it stays `current_conflict`.
Other `true` pending flags in an item are reported as `undeclared_pending`.
`future` obligations carry only a requirement and stay `open_future`.

`view` exits 0 when consistent, 1 on conflict and 2 on refusal. `finalize`
takes `--out` and `--history`, both new paths. It refuses conflicts. It writes
the exact original ledger bytes to `--history`, and to `--out` a proposed
ledger in which only proven-historical flags move into `ledger_history`. It
never edits the input ledger. Applying the proposal to a live ledger stays a
separate, reviewed operator action.

The operator owns authorization and the completeness/truth of policy and audit
inputs. Hashes identify consumed bytes without authenticating them. Validation
does not lock files through execution; callers own later changes, action
deadlines, atomicity and resulting state. A later invocation may run the action
again. Admission does not certify the whole task or change scientific claim states.

## Verify an installed release

Use the maintained release command with an immutable Git commit or tree and an
operator-supplied file of exact dependency pins:

```bash
python -m kayakgen.operations.release --repo /path/to/kayak-gen --source COMMIT \
  --constraints /path/to/exact-pins.txt --out /path/outside-checkouts/new-attempt
```

The command requires uv, Python, the pinned desktop/web/builder dependencies,
Jinja2 and an actual OpenCFD OpenFOAM installation. Override its bashrc with
`--bashrc`. It creates a new inactive environment; the directory must not already
exist, and failed attempts remain inspectable. `release-receipt.json` identifies
the source tree, wheel and stage; `workflows/verification-receipt.json` records
installed origins, files, resources, selected evaluation, guarded HTML report,
export readback and real bounded legacy-fixture CFD. Command logs and receipts
record failures. No live service or current symlink changes.

Supply both `--hull /path/hull.json --context /path/context.json` to evaluate actual
owner inputs. Context is an existing `EvaluationContext` JSON matching the hull;
load, fluid, speeds, equilibrium settings and declared numerical budget are not
replaced. Originals and snapshots must retain their input hashes. A declared
numerical budget must pass; failed diagnostics remain in the attempt. Without
these flags the command uses an explicitly labelled generated analytical smoke
control. Its report and exports exercise installation; its separate CFD fixture
is not owner-hull CFD or physical validation. HTML works without WeasyPrint/PDF.
The worker forces software Mesa rendering and uses an isolated artifact index.
See RFC 0083 for the reusable runtime audit seam and precise scope.

## Shared-input semantic preflight (RFC 0081)

From the source-checkout root, use the same interpreter and extras as the full
release gate. Before freezing a change that combines evaluation context, saved
results, numerical admission or presentation, run the selected-contract checks:

```bash
python -m kayakgen.operations.semantic_preflight \
  --changed-path kayakgen/eval/contract.py \
  --out "$HOME/.local/share/kayakgen/preflight-new-attempt"
```

Repeat `--changed-path` for all relevant repository-relative paths. Repeat
`--contract operating-inputs`, `recorded-methods`, `numerical-admission` or
`presentation` to select additional groups explicitly. A shared context or
preflight-caller change selects all four. Web/desktop adapter and web-state changes select
operating inputs plus presentation because those adapters supply physical
contexts; an explicit `--contract presentation` packet selects the narrower
display checks. Unmapped paths stay in the work packet for review. Operators must select a contract explicitly for
new consumers whose paths are not yet mapped. This routing aid does not prove a
complete change-impact analysis.

The new external directory contains the work packet in `receipt.json`, selected
pytest logs/JUnit results, and the operating oracle's own files when applicable.
The packet names producers, consumers, shared inputs and exact existing test
targets. The operating oracle uses the checked-in retained curves and study
payloads, runs 34 physical-input comparisons plus compatible/incompatible public
consumers, and refuses any numerical evaluator call. Other selected regressions
exercise actual evaluation and budget-forwarding paths where required.

A successful partial receipt binds source before/after and retains interpreter,
command outcomes, logs and test counts. The wrapper refuses failed, skipped,
deselected, timed-out or interrupted checks and source changes. Existing output
is retained; use another new directory for a retry. A path selecting no groups
produces `not_applicable` without running the matrix. That means no checks were
selected, not that the change was independently proved unrelated.

Every result states `evidence_scope="semantic_preflight"`,
`release_acceptance=false`, `full_release_gate_required=true` and
`scientific_claim_promotion=false`. After reviewing the preflight, freeze the
candidate and still run the required complete pytest suite followed by Ruff.
A numerical admission or preflight pass supplies no physical-validation claim.

## Installed runtime lifecycle verification (RFC 0080)

After the maintained release command creates an inactive installed stage, run
the lifecycle command with that stage's interpreter and verification request:

```sh
/absolute/release/stage/environment/bin/python -I -B \
  -m kayakgen.operations.runtime \
  --release-request /absolute/release/verification-request.json \
  --out /absolute/new-runtime-attempt \
  --unit kayakgen.service --observe-seconds 30 \
  --readiness-url http://127.0.0.1:8093/
```

The interval is an explicit operator choice; 30 seconds is an example. The
earlier campaign's 315 seconds is evidence for that deployment. The command
reads the selected user unit without changing it. It checks the installed
entry point and effective parser settings, then records PID/start/boot,
invocation and automatic restart count. HTTP readiness must belong to that
process before and after an idle interval with no probe traffic or WebSocket
clients. Redirects are accepted as readiness without being followed.

Persistent acceptance requires timeout zero/server mode, `Restart=always`,
`KillMode=process`, a stable installed path and detached jobs. A replacement
process is a restart even when it is healthy. Loss of readiness after idle
also refuses acceptance. Backend versions and bytes must match the separately
exercised installed controls.

Omit all three service options to run backend controls only. The positive
timeout control is expected to exit cleanly, and is valid for transient use;
the timeout-zero control survives until explicit cleanup. Controls alone
leave `persistent_deployment_accepted=false`. Evidence is written to a new
external directory as `runtime-receipt.json`, per-control JSON and logs;
failed attempts remain available. See RFC 0080 for the supported Linux,
systemd, console-wrapper and aiohttp scope.
