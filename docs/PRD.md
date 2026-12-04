# PRD

## Why this file exists

`PRD.md` records the product boundary: who this project serves,
what use cases are in scope, and what use cases are deliberately
out of scope. SPEC describes *how*; PRD describes *for whom and
why*. Decisions in `DECISION_LOG.md` cite PRD when scope is the
load-bearing rationale.

## Audience

Independent kayak builders, naval architecture enthusiasts, surfski and sea-kayak paddlers, and maker-community designers who want to produce and *evaluate* a custom kayak hull from first principles — specifying the boat's key dimensions and form coefficients rather than sculpting geometry manually in CAD. The user understands basic boat terminology (length, beam, draft, prismatic coefficient) and wants fast feedback as they design: a 3D preview, integrated hydrostatics, and an honest early-stage estimate of resistance at paddling speeds. The project now has desktop, CLI, and browser surfaces, but not every roadmap capability is equally complete on every surface.

This is not positioned against professional naval architecture suites that run full URANS / panel-method CFD on supercomputers. It is positioned as a tool that gives an individual designer a fast, honest hydrodynamic read on a hull while they are still moving the sliders.

## Delivered Today

This section describes current behavior, not the whole roadmap.

### Geometry

- User specifies overall kayak dimensions (length, beam-overall, beam-at-waterline, draft, deck height) and naval-architecture form coefficients (prismatic coefficient Cp, midship section coefficient Cm, deck flatness exponent, parallel mid-body ratio, longitudinal centre of buoyancy fraction).
- Generator computes a longitudinal station series (cross-sections) at configurable resolution and triangulates open hull and deck surfaces. Cross-section geometry is parametrically controlled: hull sections range from V-shaped through arched to U-shaped; deck camber is controlled by a power-curve exponent.
- Bow/stern geometry includes RFC 0028's independent `bow_rake` and
  `stern_rake` fields. The generated closed-body path owns exact plumb
  endpoint rings and caps and must pass diagnostics before reporting
  `closed_volume`; open hull/deck STLs remain inspection surfaces and are not
  watertight or `cfd_ready`.
- Hull JSON additionally supports `geometry_kind="distribution_v2"`
  (RFC 0048 / D029): an opt-in explicit distribution model with five
  `LongitudinalDistribution` records (waterline half-breadth, draft,
  section area, deck freeboard, rocker), six cross-section families
  (`round`, `shallow_arch`, `shallow_v`, `deep_v`, `hard_chine`,
  `multi_chine` with 2-4 chines), and explicit LCB / deadrise /
  chine-radius / bow-flare controls. The canonical closed body is
  the source of truth in v2; open inspection surfaces are derived
  from it. Default `"lofted"` hulls (and all existing hull JSON) are
  byte-stable; `kayakgen migrate-geometry` produces a best-effort v2
  sibling.
- Ends taper using a prismatic-coefficient-derived area curve. The centre parallel mid-body fraction is configurable.
- Class presets (touring sea kayak, performance sea kayak, intermediate surfski, elite surfski) seed a hull at sensible defaults derived from `docs/design/kayak_hull_design_constraints.md`. Users can deviate from the preset; surfaced constraint checks are advisory and still incomplete in the desktop GUI.
- Hull body and deck are exported as separate binary STL surfaces suitable for inspection, CAD import, or downstream packaging. RFC 0069 records full source Hull record identity, metre units and part name in each binary header. Default generated mesh packages remain open-surface candidates; only the narrow fixture-backed volume-mesh evidence path can report `cfd_ready`.

### Evaluation

- **Hydrostatics, computed from the integrated geometry** — not from a formula envelope. Delivered readouts include displaced volume, displaced mass at seawater density, wetted surface area, waterplane area, longitudinal centre of buoyancy, and primary metacentric height GM₀. Upright trim equilibrium exists for explicit component load cases.
- **High-angle GZ surface (opt-in, display-only).** Fixed-trim generated-body v1 GZ-vs-heel is available on opt-in surfaces: `kayakgen stability --high-angle-gz`, sweep-side `evaluators.high_angle_gz` artifacts, and a display-only `high_angle_gz_display` block in the comparison report and Trame web workspace. The result semantics are `unvalidated_hydrostatic_comparison`; the project does not claim a measured validation, a calibrated curve, a capsize range, a final prediction, or a safety/seaworthiness statement. High-angle GZ metrics are explicitly refused as Pareto objectives.
- **Turning and edged-waterline metrics (opt-in, display-only).** `kayakgen evaluate --turning` (RFC 0053 / D034) writes a `TurningMetrics` block with the heeled vs upright waterline length, lateral-plane shift, and a rocker-weighted maneuverability proxy. All four metrics are registered as `display_only` and refused as Pareto/search objectives.
- **Target-load workflows.** RFC 0074 adds fixed canonical-body waterplane/trim operation for v2 load solving and explicit posed hydrostatics/resistance; no-pose legacy calculations retain their behavior. `kayakgen target-draft` solves upright sinkage for a given load; `kayakgen target-trim` solves draft + trim for loads with non-zero longitudinal CG; `--report-only --draft N` emits a `TargetDraftMismatchReport` (RFC 0050 / D031).
- **Local-finite-difference sensitivity (opt-in).** `kayakgen sensitivity` (RFC 0052 / D033) emits a `SensitivityResult` with auto-stepped central-difference partials and convergence-flag metadata on every `EvaluationResult`. The comparison report gains a `pairwise_notes` advisory flagging Pareto-front pairs within evaluator noise. Sensitivity output is local, not a global reliability claim.
- **Computed hull release.** A local release binds the selected finalist, class, baseline, hull geometry, inspected tooling and laminate accounting. The operator can verify its archive, material and load assumptions, and outstanding physical evidence.
- **Lower-shell construction survey.** The initial RFC 0092 G/H profile produces sectioned cavity solids and installed ply bounds from a declared geometry and material schedule. Process and structural qualification require further evidence.
- **Builder exports.** `kayakgen build-export` (RFC 0051 / D032; requires `kayakgen[builder]` extras for the DXF writer) writes seven CAD-friendly artifacts (offsets CSV, sections + station_molds DXF, sheer/keel/waterline/deck-centreline SVG) plus a checksum manifest, deterministic across two invocations modulo CAD-library timestamps. RFC 0069 supports both lofted and every admitted v2 section family via shared geometry capabilities; complete bundles publish into a new or empty destination.
- **Resistance estimation at user-selected paddling speeds.** Viscous resistance via the ITTC-57 friction line; wave-making resistance via the Michell (thin-ship) integral. This is an exploratory analytical screening filter for comparing candidates, not a calibrated final prediction.
- **Speed sweep curve** broken into viscous and wave components, plotted against speed in knots and Froude number, with the user's target speed marked.
- **Local CFD dispatch with an opt-in real OpenFOAM succeeded path.** Baseline CFD support is job/run/profile plumbing with readiness gates, local artifact directories, unavailable solver state, mock failed-command state, CLI commands, and local web job routes. The `openfoam-interfoam-local` profile additionally has a real local-execution path that runs `blockMesh + surfaceFeatureExtract + snappyHexMesh + checkMesh + setFields + interFoam` against the selected OpenCFD installation when an RFC 0046 opt-in mechanism is set and `KAYAKGEN_OPENFOAM_BASHRC` can source the toolchain. The resulting `CfdOpenFoamRawResult` records the solver release and build and preserves `claim_state="raw_unvalidated"`, empty `accepted_uses`, and the locked case-template version. SU2, hosted workers, Dockerized solvers, and validated CFD output remain roadmap items; the public hosted demo is deferred indefinitely (D023).

### Frontends and tooling

- **Headless CLI.** `kayakgen generate / evaluate / sweep / view` makes every capability scriptable from a terminal, a notebook, or CI. The GUI is one consumer of the core, not its entry point.
- **Desktop GUI.** PyQt6 + matplotlib + PyVista. Sliders for all design parameters; live 2D cross-section, sheer plan, and plan-view previews; a separate interactive 3D window with hull+deck rendered as distinct surfaces and smooth shading.
- **Portable web frontend.** Browser-based UI built on Trame, with parameter editing, rendered hull inspection, compact analysis views, comparison report loading, local filesystem CFD job inspection, and optional browser smoke coverage. Full desktop parity, console-clean Lighthouse acceptance, hosted-demo acceptance, hosted CFD workers, Dockerized solver paths, and validated CFD operation remain roadmap items.
- **Design-report export.** `kayakgen design-report` (RFC 0055 / D036; requires `kayakgen[report]` extras) renders a self-contained HTML (10 sections: header / parameters / rendered views / hydrostatics / stability / resistance / mesh readiness / optional comparison position / artifact refs + SHA-256 / claim-state explanations) with an embedded base64 PNG preview. The renderer scans the output against the forbidden-copy regex and refuses non-clean reports. Optional `--pdf` uses weasyprint.
- **Cross-run inspection.** `kayakgen runs list/query/reindex` (RFC 0049 / D030) read the SQLite cross-run index at `~/.local/share/kayakgen/index.sqlite` (override `KAYAKGEN_INDEX_DB`). Sweep, search, and CFD writes route through `FilesystemArtifactStore` which hard-link-mirrors content-addressed bytes under a per-run `_store/` while leaving canonical paths byte-stable. RFC 0067 adds per-run manifests preserving instance identity and expected hashes across SQLite loss; legacy gaps are explicitly incomplete. `Hull.record_hash()` and `Hull.design_hash()` are the public hash accessors; `Hull.hash()` is the byte-stable alias.
- **Verified generative reuse.** RFC 0076 keeps completed scientific outcomes
  eligible across resume, verifies required candidate evidence before sweep or
  active-search reuse, and restores missing canonical files only from trusted
  recorded content. Sweep records distinguish requested/processed scope,
  cancellation, incomplete execution and reuse. Unknown legacy history remains
  unknown; synchronous runs require a single writer per output directory.
- **Calibration-campaign on-disk tooling.** `kayakgen calibration ingest-tank-test`, `ingest-inclining-test`, `accept-fit`, `residual-plot` (RFC 0054 / D035) ship the schemas + validators that would let a future operator-run measurement campaign land cleanly. The campaign itself remains operator action; no current source resolves the calibration_fixture gate.
- **Staged command lifetime.** Streamed local solver stages enforce their command timeout while draining output, terminate the owned command group on expiry, and retain a bounded returned output tail with complete selected disk logs (RFC 0071). This is a command execution bound, not a numerical-convergence or whole-job guarantee.

- **Retained CFD attempts.** Repeated full-input preparation and terminal execution preserve prior results. `cfd prepare --new-attempt` (also the web create body's `new_attempt`) publishes a distinct retained history; input conflicts, incomplete preparation and active local writers refuse explicitly (RFC 0070).

- **Local subprocess ownership.** Managed generative jobs on Linux hold an
  OS lease in the actual runner, retain attempt/process evidence, and permit
  successors only after proven-dead reconciliation (RFC 0075). Unknown or legacy
  ownership refuses automatic resume. In-process operation remains available
  separately; no cross-host or fixed cancellation-latency guarantee is implied.
- **Installation and local operation.** The Python package and CLI run locally; deployment and packaging work continues through RFC-backed slices. Optional extras: `desktop`, `web`, `browser`, `builder`, `calibration`, `report`, `dev`.

## Roadmap And Deferrals

These capabilities remain in scope, but they should not be described as delivered until their RFCs and tests land:

- Production watertight, closed-volume hull-plus-deck meshing for *ordinary* generated packages with a named readiness profile suitable for real solver dispatch. The RFC 0040 `snappyHexMesh` evidence harness produces real polyMesh evidence on a per-case basis under the OpenFOAM env knobs, and the RFC 0045 `mesh-evidence + --bind-evidence` path can promote an explicitly-bound package, but ordinary (unbound) generated packages still remain below `cfd_ready`.
- Calibrated resistance prediction backed by licensed, relevant kayak-scale measured validation fixtures. As of 2026-05-17, no in-envelope public source exists; closing this gate requires author outreach (Pendergast/Gomes, Tzabiras/NTUA) or a commissioned tank campaign. See `docs/research/CALIBRATION_DATA_FINDINGS_2026-05-16.md`. The on-disk ingest/acceptance/validator plumbing is landed (RFC 0054 / D035); the campaign itself is operator action.
- **Measured** validation of the existing fixed-trim generated-body v1 high-angle GZ surface. Real kayak/surfski GZ-vs-heel data does not exist publicly today; closing this gate requires a commissioned pool/tank inclining campaign. The current surface remains `unvalidated_hydrostatic_comparison`. RFC 0056 sketches the strain-gauged moment-arm rig design; RFC 0058's `StabilityFitRecord` + `resolve_analytical_claim_label` define the path from `unvalidated_hydrostatic_comparison` to `validated_hydrostatic_comparison` once measured rig data and an accepted fit land.
- A real `succeeded` CFD path that is not env-gated, plus normalized validated outputs, Docker/container execution, hosted workers, and browser job-management beyond the local filesystem route/panel slice. The env-gated path landed under D012/D022/D027.
- Successor active-search algorithms after the v1 NSGA-II + v2 EHVI surface (RFC 0044/0047). v1 + v2 are landed; v3 (e.g. transfer-learning, library-level surrogate reuse) remains a future-RFC concern.
- Full native desktop parity with the web workspace remains intentionally not a goal (D009); the web workspace is the primary UI composition target.

## Out of scope

The list below is deliberately short. If something hard-but-desirable is missing, it is *not* out of scope — it is on the RFC trail or reserved for a future RFC. The genuine non-goals are domain boundaries, not difficulty walls:

- **Production-ready build assembly into a finished manifold boat.** The project may add closed-volume geometry for analysis and solver readiness, but joining, detailing, thickening, and preparing a build-ready solid hull-plus-deck assembly remains a CAD operation left to the user's tool. This is a domain boundary (hull *generation* vs. finished solid *modeling*), not a difficulty boundary.
- **Structural / scantling design.** Wall thickness, rib placement, material selection, layup schedules, and structural adequacy are a different engineering domain. The mesh this project produces is the input to that work, not the output.
- **Outfitting.** Cockpit ergonomics, hatch placement and sealing, deck fittings, foot-brace and rudder geometry, rigging, and seat shape are out of scope. The project produces hull and deck shells; everything that gets bolted to them is somebody else's tool.
- **Non-kayak hull forms.** Catamarans, sailing-craft keels, planing powerboat hulls, and cargo vessels are not supported. The parameter ranges, preset classes, and resistance regime (displacement, Fn ≲ 0.6) are tuned for human-powered single hulls.

What is *not* on this list, and why:

- *Hydrostatics, web frontend, and resistance estimation* are in scope per the relevant RFCs, with the delivered/roadmap split above.
- *High-fidelity CFD* (panel method, RANS) is reserved for the asynchronous evaluation tier — it has local job-state plumbing and future solver seams, not a delivered real-solver path.
- *Generative search / multi-objective optimisation* landed: RFC 0044 v1 NSGA-II + RFC 0047 v2 EHVI under an additive opt-in `kayakgen search` CLI. A hard claim-admissibility gate refuses `raw_unvalidated`, `uncalibrated_comparative`, and high-angle-GZ-display-only metrics as Pareto objectives unless `objectives_explicit_exploratory: true` is set (and even then the high-angle-GZ token still wins).
- *Native installer packaging* is moot once the web frontend ships — anyone with a browser can use the tool. A single-binary distribution via PyInstaller is a low-priority convenience, not a non-goal.

## Success criteria

### Geometry and export

- A builder can take a set of parameters (length, beam, draft, Cp, etc.), run the generator, and have STL files ready for slicing within 30 seconds on a typical laptop.
- The generated hull and deck surfaces are visually fair (no hard chines or faceting artifacts at the design mesh density) and carry explicit mesh-readiness diagnostics. Watertight solid readiness is a roadmap criterion, not a current baseline.
- Parameters produce predictably different results: increasing Cp visibly fills the ends; decreasing Cm visibly sharpens the V of the sections; adjusting deck flatness visibly changes the camber profile; setting `bow_rake → 0` produces a recognisably plumb stem.
- At least one builder has used the output STL to cut foam molds or print hull sections for a real boat build.

### Evaluation

- Hydrostatic readouts in the GUI are computed from the integrated mesh and agree with an independent reference (e.g., Wigley parabolic hull, analytical) within 1%.
- Resistance estimates at paddling speeds are useful for ranking nearby candidate hulls. Matching published kayak model-test data within 25% across the Fn 0.25–0.50 range remains a calibration-roadmap criterion.
- High-angle GZ from 0° to 90° heel is computed and surfaced on opt-in CLI, sweep-artifact, comparison-report, and web read-model paths under `unvalidated_hydrostatic_comparison` semantics. Promoting that label to "validated" remains gated on measured kayak-envelope GZ data.

### Frontends

- The 3D view renders a full hull+deck model smoothly (no perceptible lag) on a standard laptop as sliders are dragged, so the design loop feels interactive rather than batch.
- The web frontend exposes the core design loop and compact analysis/comparison views; full visual and functional parity with the desktop GUI remains a roadmap criterion.
- A hull URL produced by one user reconstructs the same design parameters on another user's machine — byte-identical export guarantees remain a stricter roadmap criterion.

### Codebase

- The codebase has enough documentation (PRD, SPEC, ubiquitous language, RFCs, AGENTS.md) and test coverage that a second contributor can add a new hull-form parameter without breaking existing STL output or hydrostatic readouts.
- A new contributor can run `kayakgen evaluate hull.json` on a CI runner with no display, and the output is identical (within numerical tolerance) to what the GUI shows for the same hull.

## Numerical status and diagnostic results

Resistance estimates carry numerical quality separately from physical claims. Unassessed finite output is diagnostic and cannot drive a ranked resistance frontier even with exploratory opt-in. Measuring a method-specific adequate policy remains separate from physical calibration.
RFC 0073 binds explicit evaluation inputs to saved results and renders selected results in reports. Default compatibility computations disclose their assumptions; old missing context remains unknown.

RFC0077 corrects the sampled-depth integration of the existing analytical model.
Explicit numerical screening budgets yield per-speed achieved uncertainties and
preserve unresolved comparisons. No budget is selected by default. This supplies
numerical evidence only; physical resistance calibration remains evidence-gated.

RFC0077 operating comparison requires the same physical load/CG, fluid, speeds
and operating intent before resistance can establish a strict winner. Numerical
refinement remains independent; reported intervals do not cover operating pose
solver error. Incompatible conditions stay visible with an explicit warning.

Operational completion tooling (RFC 0079) gates an explicitly supplied action on
a successful terminal audit and declared source-bound receipt predicates. Its
local admission result does not grant authorization, certify an overall release
or promote any scientific claim/readiness state.

RFC 0083 adds maintained local installed-release acceptance: immutable source and
wheel byte identity, pinned dependencies, actual selected HTML report and export
workflows, and bounded real legacy-fixture OpenFOAM smoke. It stages an inactive
environment only. HTML does not require the optional PDF extra; owner-hull CFD and
physical validation remain outside this operational acceptance scope.

Semantic preflight tooling (RFC 0081) selects existing shared-input contract
checks before a candidate freeze and records partial evidence against its actual
source. Complete release gates and physical-validation requirements remain separate.

RFC 0080 separately adds installed idle controls and read-only local persistent
runtime observation with an explicit idle interval and process-owned readiness.
