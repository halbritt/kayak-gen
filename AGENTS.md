# Contributing to kayakgen

Start with the [user guide](docs/USER_GUIDE.md) to run the CLI, desktop GUI
or web workspace. For changes to hull geometry, read the
[hull design constraints](docs/design/kayak_hull_design_constraints.md)
and the implementation in `kayakgen/model/hull.py` and
`kayakgen/model/geometry.py`. The root Python modules support legacy imports.

The [product requirements](docs/PRD.md) define project scope. The
[architecture map](docs/ARCHITECTURE_MAP.md) lists package boundaries, CLI
commands and durable artifacts. Check the [RFC index](docs/rfcs/README.md)
and [decision log](docs/DECISION_LOG.md) for the design behind a feature.
The [glossary](docs/UBIQUITOUS_LANGUAGE.md) defines the claim and readiness
labels shared by the UI, evaluators and saved results.

## Verification

Follow the [release discipline](docs/RELEASE_DISCIPLINE.md) before landing a
change. Use checks scoped to the diff before merging. Run the full gate for release
candidates and when the impact of a change calls for it.

```sh
.venv/bin/python -m pytest -q tests/test_form_metrics.py
scripts/full-gate.sh  # frozen release candidate
```

Where the shared host tasks are installed, `mise run test -- <paths>`,
`mise run lint`, `mise run test:fast` and `mise run test:full` provide the
same project checks. Browser setup is in [web verification](docs/WEB_VERIFICATION.md).

## Landing changes

Use separate worktrees for concurrent edits. Land verified changes on
`main` and remove the merged branch and worktree. Update the changelog for
user-facing changes and the RFC index when a design's status changes.
Use the project's Plane tracker (KAYGEN) for maintainer work items.

<!-- BEGIN PROXIMAL BUILD CACHE -->
## Build storage on proximal

On `proximal`, put build trees, compiler caches and campaign scratch under
`$HOME/.cache` on SSD3. Check `findmnt -T "$HOME/.cache"` before a large build
and confirm it resolves to the same device as `/srv/ssd3`.

Reuse a build directory per repo and worktree when the tool supports it. For
an isolated run, `build_dir=$(mktemp -d "$HOME/.cache/build.XXXXXXXX")` creates
one on SSD3. Set `CARGO_TARGET_DIR="$build_dir"` in the build environment or
pass `--target-dir "$build_dir"` to Cargo. For CMake, use `-B "$build_dir"`.
Pass that path through wrappers that select their own output directory. If a
tool requires an in-tree build, use an SSD3-backed worktree. Copy the final
binaries, reports and other required evidence to the run's durable location.
<!-- END PROXIMAL BUILD CACHE -->
