# Stopping and selecting a finalist

The six v18 chains had recorded 55,760 stage evaluations at their last completed stage boundaries. Five had settled under the historical three-stage rule. The sixth was still moving by 0.000708 kn against the 0.0002 kn threshold. Two chains changed hosts. Their earlier copies agree with the new owners' prefixes and receive no additional credit.

```sh
example=docs/examples/campaign-finalists
kayakgen presearch stop "$example/stop.json"
kayakgen presearch verify-finalists "$example/verify.json" --stage 1
kayakgen presearch verify-finalists "$example/verify.json"
```

Stage one recomputes paired resistance intervals for six hulls from the pinned M1 force fixture. Three clear the running-pose bar. Stage one alone selects none. Under the full historical contract, the same three pass all 75 stage-two checks, including geometry, hydrostatics and seakeeping. The extractor re-evaluates the original gate code from the full unguided tier-0/1 and Capytaine records, verifies hull identities and retains the native signed margins and source digests. A margin includes the original gate tolerance. Zero passes an inclusive gate and fails a strict one. Only the historical primary-load conditions bind this decision. Other computed loads retain their original report-only status. These results describe the original numerical model and contract.

For a bounded no-winner example, replay chain `arm_strict_r3` by itself. Across its last three completed stage intervals, its best had advanced by 0 kn. Its best ledger hull was `iter003_cand018`. The decision value of −0.048463 N on the exact gain-speed comparison misses the historical −0.050 N limit. Stage two is skipped with the reason and the eligible list is empty.

```sh
kayakgen presearch stop "$example/plateau.json"
kayakgen presearch verify-finalists "$example/r3-frontier.json"
```

The chain-three scope is a retrospective control. The six-chain replay still includes the improving chain. The stop examples use the published progress through each completed stage. They exclude in-flight ledger rows and use an intentionally nonbinding illustrative evaluation budget. The recovered chain-five checkpoint, 15 iterations inside its next stage, is preserved separately.

## A new comparison

The stop policy specifies an expected roster, authoritative owner for each chain, direction, objective unit, resolution, stage window, coverage and evaluation budget. A stamped progress source supplies each stage's evaluation count, feasible count and best feasible value for that stage. An explicit policy permits a partial result at budget exhaustion. An unaccounted chain, conflicting copy, interrupted stage or uncovered window appears in the report. A completed window requires fresh feasible observations at each stage.

A native NSGA-II chain can use a rehearsal checkpoint directly in `chains.<chain>.copies[].record`. Supply `pull_dir`, `snapshot_sha256`, `run_id` and `spec_sha256` from its pull receipt. Use a finalized pull that contains `run.json`. The adapter verifies the snapshot and replays the seeded proposal and selection sequence against the recorded candidate outcomes. It reports pending keys when a generation ends partway. An interrupted or migrated generation earns credit for a candidate only once. A numerical objective requiring achieved intervals needs a separate interval-aware stop policy.

For a new finalist, declare the baseline and candidate design hashes, both stages' methods, common conditions, gate units and interval bounds. Pin each evidence file by SHA-256. An entrant roster can narrow the selection under a sealed parent contract. Full qualification uses `method_inputs.brief` and `method_inputs.registry`, a candidate-specific `qualification.packet`, and its `candidate_references` mapping brief requirement IDs to candidate reference entries. These use the M1 class brief, registry and qualification packet formats. Both sides of each comparison require hull-bound references. The verifier replays the matched measurements, controls, load, pose, units, uncertainty and binding requirements. Synthetic sources report fixture-only qualification. An ordinary gate screen without this evidence reports the observed checks and holds selection.

## Reproduce the archive extraction

`extract_v18.py` reads the retained 10.9 campaign and extracts the pre-promotion boat source and baseline at `57bd4ae22d9a9c7a4b332e9a9193966b9cf1f88c`. Select two available CPU threads and an existing scratch directory. Run the extractor from the kayak-gen checkout.

```sh
env PYTHONPATH="$PWD" OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 \
  TMPDIR="$scratch" taskset -c "$cpu_ids" "$boat/.venv/bin/python" \
  docs/examples/campaign-finalists/extract_v18.py "$boat" "$v18_campaign" "$scratch/extracted"
```

Compare the generated JSON files to the checked-in examples. The original `node_runpod-hull-96/arm_strict_r5/stage05/state.json` and its ledger seed the eight-proposal control in `proposal-replay.json`. Seven perturbations pass the same fast waterline-hollow screen used before an expensive solve. One fails at 0.02023944°. The source checkpoint records an unknown boat Git revision, the measured design-space digest, a fixed baseline, and an accelerated guided search grid. The replay records its actual proposal-code revision. It exercises the next proposal step without continuing the original campaign or determining full candidate feasibility.
