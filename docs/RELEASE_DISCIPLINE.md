# Release Discipline

## One phase / one RFC per landing

Land architectural changes in single coherent units. A phase or step
from a roadmap document becomes one RFC (or a small set of focused
RFCs if the phase has independent sub-scopes — e.g. Phase 3 split
into A/B/C/D). Each RFC follows the
`docs/rfcs/0001-template.md` template:

- Status, Date, Context up top.
- Problem → Goals → Non-Goals → Proposal → Acceptance Criteria →
  Open Questions → Implementation Path → Domain Modeling.
- Status header literally matches the entry in
  `docs/rfcs/README.md`.

A landed RFC's status reads `landed <short qualifier>` (e.g.
`landed v1 NSGA-II + kayakgen search CLI`). Partial landings use
`partial landed <slice description>`. Proposed RFCs use `proposed`.

## Public-behavior-change checklist

When a commit changes any of:

- a CLI command surface,
- a public JSON schema (`schema_version`, field name/type/default),
- a durable artifact name or location,
- a claim state, accepted-use, or readiness literal,
- a `docs/PRD.md` scope/status assertion,
- a `docs/SPEC.md` invariant,

then the same commit (or the next commit in a tight sequence)
updates **every** affected file in this list:

1. `docs/USER_GUIDE.md` — surface description.
2. `docs/PRD.md` — if scope or status changes.
3. `docs/ROADMAP.md` — feature status and open work.
4. `docs/rfcs/README.md` — RFC status header.
5. `docs/DECISION_LOG.md` — new row when a decision changes; cite
   the RFC.
6. `CHANGELOG.md` — `### Added` / `### Changed` / `### Fixed` entry.
7. `docs/ARCHITECTURE_MAP.md` — when the package layout, CLI list,
   or durable-artifact table changes.
8. `docs/UBIQUITOUS_LANGUAGE.md` — when a new term is introduced;
   the `tests/test_vocabulary_coverage.py` regression catches drift.

## Pre-merge requirements

Choose checks for the behavior changed in the proposed merge (D087). Check the
complete diff going onto the target branch, including earlier commits on it.

| Change | Before merging |
| --- | --- |
| Prose, roadmap, RFC or decision only | Run `git diff --check` on the change. Check the affected links, decision IDs, status and agreement between documents. Run any documentation-specific test that consumes a changed contract or example. |
| Python code or tests | Run `mise run lint` and focused pytest for the changed behavior and affected callers. For example, a form-metric change starts with `mise run test -- tests/test_form_metrics.py`. Include search or exporter tests when they consume the changed metric. |
| Build scripts, hooks or configuration | Exercise the changed command through its normal entry point, including a failure case. Include affected packaging, installation or integration checks. |
| Shared contracts or uncertain impact | Check the affected producers and consumers. Use the semantic preflight below when applicable. Use the broader fast suite or the full gate when focused checks cannot bound the impact. |

For a mixed change, combine the relevant checks. Record which checks ran
and their results when landing. The installed push hook checks branch diffs
for whitespace errors and conflict markers. Behavioral checks are selected
by the contributor before the push.

### Release candidates

Run `mise run test:full` (or `scripts/full-gate.sh`) on the frozen release
candidate. It runs complete pytest followed by Ruff. The four default skips
are the two OpenFOAM smoke tests and two real-solver stage tests. With both
documented OpenFOAM opt-ins enabled, those tests must pass. Investigate any
other skip count before release.

### Git requirements

1. **No `git push --force`** to `main`. Force-push is only
   permitted on operator-owned feature branches, never on `main`
   even via `--force-with-lease`.
2. **Co-author attribution** on any commit an agent participated
   in: `Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>`.

### Running tests with mise

`mise.toml` names the test entry points. Each task wraps a command
described in this document and adds nothing to its meaning:

```bash
mise tasks ls                                      # what exists
mise run test -- tests/test_form_metrics.py -k class   # focused pytest; a selector is required
mise run lint                                      # Ruff over kayakgen and tests
mise run test:fast                                 # scripts/fast-gate.sh, optional broader check
mise run test:full                                 # scripts/full-gate.sh, the release gate
mise run test:full -- --receipt /outside/source/full-gate.json
```

The two mise gate tasks require the shared `host:exec` task. On other hosts,
run `scripts/fast-gate.sh` or `scripts/full-gate.sh` directly. The shared task
waits for host capacity, enforces a deadline (30 min fast, 60 min full)
and stops every process the gate started. Exit 124 or 137 with a
`timeout:` line, 143, or 75 from `host:exec` is a host condition, not a
test failure. `scripts/test-python.sh` picks the interpreter:
`KAYAKGEN_PY`, then this worktree's `.venv`, then the primary
checkout's `.venv`, so a linked worktree needs no setup. The scripts
still work when called directly.

The release runner `scripts/full-gate.sh`
runs the full suite, **enforces** the skip count, then runs Ruff — it
exports `KAYAKGEN_ENFORCE_SKIP_PIN=1` so `tests/conftest.py` also
enforces the count inside pytest, then parses the final pytest summary
line as a redundant script-level check. The expected count is derived
from the OpenFOAM env knobs: default gates expect 4 skips; a full
OpenFOAM smoke+local-run opt-in expects those tests to pass instead of
skip.
The env knob is intentionally explicit so partial invocations such as
`pytest tests/test_x.py` are not punished for having zero skips.

RFC 0084 / D070 adds optional persistent receipts to this same canonical
runner. Use `scripts/full-gate.sh --receipt /outside/source/full-gate.json`
or `KAYAKGEN_GATE_RECEIPT`; the path must be new and outside source or in
a Git-ignored directory. `KAYAKGEN_PY` still selects a supported external
interpreter. Inherited `PYTEST_ADDOPTS` is cleared so environment-only
selectors cannot narrow the full suite; tracked pytest configuration stays
effective. No subset or arbitrary-command option is supported.

Freeze source before starting. The receipt binds actual candidate bytes and
a Git tree captured through a copied index, including staged, dirty and
nonignored untracked content. It records both snapshots, interpreter,
declared renderer settings, actual renderer observation status, command
durations/exits and expected/observed skips. `passed` requires both checks,
the skip pin and unchanged source; failures and caught interruptions are
distinct terminal outcomes. A `running` receipt is incomplete. The original
index is unchanged; committing the identical tested content afterward keeps
the recorded tree identity. Endpoint checks do not detect transient edits
restored between snapshots, so they do not replace the freeze requirement.
Renderer `unobserved` is an explicit absence, never proof of a CPU/GPU mode.
RFC 0082 adds the actual context probe and resource admission described below.
See [RFC 0084](rfcs/0084-source-bound-full-gate.md) for the receipt schema,
output ownership and interruption limits.

Both gate entry points and `tests/conftest.py` remove Git's repository-local
environment variables before any check runs. Git exports `GIT_DIR` to hooks in
a linked worktree, and a fixture repository created under it would otherwise
be the real repository. Do not reintroduce those variables into a check's
environment; pass an explicit `GIT_INDEX_FILE` only to a single Git command, as
the source snapshot does.

## Renderer admission for full and fast gates (RFC 0082)

Both shell entry points use the same maintained runner and renderer policy.
`--renderer software` is the default; `KAYAKGEN_GATE_RENDERER` selects the
same profile when a flag is inconvenient. The software profile fixes Mesa EGL
settings in the probe and every gate child, then renders a real context. It
requires Mesa llvmpipe/softpipe capabilities, loaded GL-library evidence and no
NVIDIA OpenGL mappings. Missing vendor support, failed/crashed probes or
contradictory observations refuse before pytest or Ruff starts. Verified software
gates may overlap; this does not establish unlimited CPU/RAM capacity.

`--renderer hardware` preserves the caller's renderer environment and holds
`~/.cache/kayakgen-release-gate.lock` across its actual probe and all check
commands. The supported hardware profile currently requires observed NVIDIA
capabilities and corresponding loaded GL libraries. Software fallback refuses.
The advisory lock coordinates participating gate processes; it does not reserve
VRAM or stop unrelated GPU workloads. Nested targeted checks should use software
mode instead of recursively requesting the hardware lock.

Receipts retain requested profile, original/effective renderer environment,
actual VTK/window/OpenGL identity and capabilities, mapped GL libraries, probe
exit/duration/stderr, and the hardware lock's policy/path/state when applicable.
A native probe failure, partial suite or stale running receipt is never a pass.
The profile is currently Linux-specific (EGL vendor files, `/proc` and `flock`);
current observations do not establish future driver/dependency compatibility.

The fast subset still runs Ruff before its fixed pytest plan; full release
verification still runs complete pytest followed by mandatory Ruff. The exact
11 ignore paths and two deselections now live in `FAST_PYTEST_ARGS` in
`kayakgen.operations.gate`; manifest tests continue to verify existing paths and
collectible node IDs, and real caller tests enforce the skip pin. Both plans
clear inherited `PYTEST_ADDOPTS`; no arbitrary-command or full-entry-point subset
option is added. Fast receipts use `gate: "fast"` and cannot satisfy a full-gate
requirement.

The opt-in OpenFOAM smoke is the recommended pre-push gate when a
change touches CFD, the OpenFOAM adapter, the case templates, or the
provenance probe. Run it locally with:

```bash
KAYAKGEN_OPENFOAM_SMOKE=1 KAYAKGEN_OPENFOAM_LOCAL_RUN=1 \
  .venv/bin/python -m pytest tests/test_openfoam_v2512_smoke.py -q
```

## Shared-input semantic preflight (RFC 0081)

For a change that combines evaluation context, numerical admission, saved results
or presentation, run the relevant semantic preflight before the expensive full
freeze. Supply all relevant changed paths or select contracts explicitly:

```bash
python -m kayakgen.operations.semantic_preflight \
  --changed-path kayakgen/eval/contract.py --out /external/new-preflight-attempt
```

The work packet names producers, consumers and shared inputs. Existing context,
method-binding, admission/interval and display regressions remain the oracles;
operating-input checks also replay the retained 34-case no-evaluator consumer
oracle. Review unmapped paths and explicitly select a group for a new consumer.
Unrelated changes do not require the whole matrix. See the user guide for the
four groups and physical-adapter routing.

This command emits partial source-bound evidence. `not_applicable` means no group
was selected. Every outcome keeps `release_acceptance=false` and
`full_release_gate_required=true`; the full release gate and its skip pin still apply to release candidates.

## Local enforcement (pre-push hook)

Run `scripts/install-hooks.sh` in each clone to install the current hook,
including clones with the older fast-suite hook. The hook checks the Git
objects being pushed. For an existing branch it compares the remote tip and
the proposed tip. For a new branch it compares against the merge base with
the remote-tracking main branch, or the empty tree if there is no such base.
Tags and branch deletions have no branch diff to check.

## No-claim invariants (load-bearing)

The following claim boundaries MUST stay closed until their named
evidence gates pass. Every regression test in the project that
checks forbidden copy enforces a subset of these; the list below is
the canonical statement.

- **Calibrated prediction** — refused for resistance output until
  RFC 0042 promotes an in-envelope kayak/surfski measured source AND
  RFC 0054 records an `AcceptedFitRecord` per D006.
- **Final design fitness** — refused everywhere; no accepted
  evaluator exists.
- **Seaworthiness / safety / capsize-range** — refused everywhere;
  no measured comparator exists.
- **Validated CFD** — refused everywhere; `raw_unvalidated` is the
  ceiling under D012 / D022 / D027.
- **Production CFD hosted-worker** — refused; D023 defers public
  hosted demo indefinitely.
- **High-angle GZ as Pareto/search objective** — refused via
  `RFC_0043_HIGH_ANGLE_GZ_DISPLAY_ONLY`.
- **`raw_unvalidated` / `uncalibrated_comparative` as default
  search/Pareto objective** — refused via
  `RFC_0044_SEARCH_OBJECTIVE_CLAIM_ADMISSIBILITY` unless
  `objectives_explicit_exploratory: true`.

Any commit that proposes to widen one of the above must:

1. Cite the new RFC + DECISION_LOG row that justifies the widening.
2. Update the `tests/test_desktop_layout.py::test_desktop_status_
   segments_carry_*` and the `tests/test_web_read_models.py::
   test_web_high_angle_section_forbidden_claim_copy_absent`
   forbidden-copy regressions to reflect the new admitted wording.
3. Update `docs/SPEC.md` invariants list and `docs/PRD.md` "Roadmap
   And Deferrals" / "What is *not* on this list" sections.
4. Update `docs/ARCHITECTURE_MAP.md` claim-state vocabulary table.

## Persistent runtime observation (RFC 0080 / D066)

Installed-release workflow acceptance does not by itself prove persistent
service lifetime. `python -I -B -m kayakgen.operations.runtime` reuses the
selected installed verification request and byte audit. Backend-only controls
retain `persistent_deployment_accepted=false`. Persistent observation requires
an explicit unit, idle interval and loopback readiness URL, effective installed
parser settings, process/invocation continuity, restart count and HTTP readiness
before and after that interval. No WebSocket or HTTP keepalive is introduced
during the interval. A healthy replacement still counts as a restart.

Keep stable release paths, timeout zero/server mode, `Restart=always`, detached
workers and `KillMode=process`. Positive timeout remains valid for intentionally
transient servers. Retain failed attempts and their reasons. The campaign's
315 seconds is one deployment observation, not a universal policy. The verifier
reads the unit; activation or configuration remains separately authorized work.
