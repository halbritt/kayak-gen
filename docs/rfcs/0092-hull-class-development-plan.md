# RFC 0092 · From a hull-class brief to a reproducible hull release

Status: accepted (D086)

Date: 2026-12-02

The owner approved the [Milestone 1 replay](../research/rfc0092/README.md) and the [Milestone 2 execution and verdicts](../research/rfc0092/milestone2/README.md) on 2026-12-03 (D088 and D089). The repaired historical seakeeping failure remains open. See the [Milestone 3 tooling, laminate and release checks](../research/rfc0092/milestone3/README.md) for the construction and regeneration evidence.

Evidence baseline: kayak-gen `7273205`; kayak-10-9 `228457c`. The v0.2.6 tag resolves to `d893565`. The subsequent commit corrected Plate 5. Preserve both identities when comparing a release asset with source.

## The decision

**Build the pre-search verification first.** Before renting compute, a designer should be able to answer three questions from one report. What exactly must the hull do? Which parts of the predicted gain can the evaluator resolve? Would an independent check have rejected a known false winner? Use the existing 10.9 campaign to prove that workflow. A K1 brief then tests whether the same tool works for a second class with a different mission and manufacturing route.

The 10.9 retrospective attributes roughly 37 hours to searching and 26 to deciding whether apparent gains were real. Three searches totaling about 12 hours produced apparent gains that failed later checks. The largest individual category was waiting, about 40 hours, including about 25 with the owner away and nothing queued. A faster solver addresses only part of this history. An early replay of the failed comparisons is a testable intervention. These are estimates from four lead-session accounts, with overlapping work assigned to one category. I did not recount the hours or event counts. Node costs and several contributors' sessions were outside that accounting. No savings estimate below assumes all those hours are recoverable.

**Milestone 1 comes first.** It ends with an offline account of two specific hulls, one whose apparent advantage disappears and one whose comparative result survives. Approving the plan schedules neither a K1 design nor a long search. At each subsequent milestone the owner can accept the evidence, change the brief, or stop.

## What a designer receives

1. A versioned brief and an exact baseline. Every enforced condition traces to a class rule or an owner decision and has units, a measurement frame and a method. The designer can see unanswered questions together.
2. A qualification report and a costed search proposal. Each scored term shows its permitted use. Each hard limit has a measurement capable of resolving it. An unresolved hard requirement holds the campaign. Advisory observations stay visible.
3. A reproducible search and finalist comparison. The report names the hull, load, pose, speeds, method, uncertainty and comparison hull. It shows what changed, including losses. A completed search can legitimately produce zero promotable hulls.
4. A staged hull release that a second operator can regenerate. Design identity connects the selected hull to sections, mold surfaces, laminate definition, mass budget, verification records, plates and archive members. Shop observations, measured mass and on-water evidence have their own records. A published computed design can describe exactly which of those are still outstanding.

## Work sequence and approximate size

Estimates are engineering days for one contributor familiar with the code, including focused regressions and integration. They are planning ranges. Solver qualification may require new measurements, access rights or specialist review. Obtain those separately and re-estimate after the replay. Compute, physical builds and owner waiting time are excluded.

| Package | Deliverable | Depends on | Days |
| --- | --- | --- | ---: |
| A | Class brief, decision sheet and generated search inputs | Schema direction accepted in D086 | 3–5 |
| B | Reference registry, frame and baseline replay | Can start alongside A | 3–5 |
| C | Term-by-term objective and gate qualification with finalist replay | A, B | 7–12 |
| D | Constraint pricing and campaign admission | C | 3–5 |
| E | Target-host rehearsal, measured throughput and recovery | A, B for representative inputs | 3–6 |
| F | Budgeted search, checkpoint recovery and finalist verification | C, D, E | 5–9 |
| G | Female-mold geometry and tooling inspection bundle | A, B and stable outer surface | 6–10 |
| H | Laminate, mass and process evidence tied to geometry | A, G geometry interface | 6–12 |
| I | Rebuildable hull release and publication check | F, G, H for the complete profile | 4–8 |
| J | Test tiers, semantic checks and cross-host comparisons | Starts with A, expands with each package | 2–5 |

**Milestone 1 (A–C plus the initial J fixtures).** Reproduce the v16 false winner and the v18 survivor under their recorded contracts. Show the point at which the false gain first becomes visible to the designer. This targets the largest directly identifiable block of avoidable search and re-evaluation. It can fail early if the input custody or methods are insufficient.

**Milestone 2 (D–F).** A short, bounded rehearsal produces a go/hold decision, then an existing campaign checkpoint exercises both an eligible finalist and a legitimate stop. Measure time to a defensible verdict, cost per qualifying candidate and lost work after interruption. Record the baseline and repeat on the same scope before claiming an improvement.

**Milestone 3 (G–I with J throughout).** Start G and the material data work in H alongside Milestone 2. A change to the mold surface must propagate to sections, tooling, fit and mass. A fresh build must regenerate all required files from selected inputs. Compare elapsed time from finalist selection to a checked bundle, number of hand edits, stale members and owner interventions with the 10.9 release record.

**Transfer acceptance.** Use a second, deliberately different class brief and the K1 readiness exercise below. A maintainer who did not develop the features should be able to follow the public entry points and explain each hold from the output. A package is ready to land when its valid control, failure case and prior-class regression all pass. Track engineering time and resource use as the first packages land, then revise the later estimates.

## Implementation and evidence

### A · Capture the brief before generating a search

Today `kayakgen/model/classes.py` seeds a hull from advisory dimension ranges. `SearchConstraint` in `kayakgen/search/active/spec.py` accepts a metric, optional bounds and a reason. `SearchSpec` already supplies variables, objectives, evaluators and a budget. Neither the advisory ranges nor a numeric constraint says who approved the requirement. The project-specific predecessor is `data/rsi-v023-floors.json` with the baseline loader in `rsi/baseline.py` (10.9 `ef520da`).

Add a separate class brief that compiles to the existing search inputs. Record the requested behavior in the designer's words, rule edition or decision source, units, comparator, frame and stations, load, operating conditions, tradeability, acceptance margin and evidence required. Separate a hard limit from a target, a reported quantity and an unresolved proposal. Retain the brief revision with each result. A revised power band invalidates the affected objective, verification points and derived displays. An old run keeps its original interpretation.

**Proof.** A report-only pinch diagnostic can be added without an owner ruling. An enforceable foot-room requirement with no paddler envelope must produce a specific question. Changing the paddler's load must reach geometry, evaluation, comparisons and the report. A legacy touring preset must still open and an ordinary exploratory sweep must still run.

### B · Identify the reference and its frame

Kayak-gen already has versioned `Hull.design_hash()`, `EvaluationContext` and `LoadCase` in `kayakgen/eval/contract.py`, and source-use and rights checks in `kayakgen/eval/calibration/`. The 10.9 benchmark `data/benchmarks/epic-18x-reference.npz` is in `b351c7d`. That commit identifies the repository bytes. The retrospective could not establish the original mesh source. The full-precision catch and baseline correction is in `88def9d`.

Store the reference bytes or an authorized retrieval recipe, checksum, origin, units, axes, station zero, scale, transformation, load and pose. Record whether the source is measured, modeled or a derived mesh, its permitted use and redistribution rights. Preserve raw and transformed identities. Keep published rounded text out of calculations. Allow an unverified comparator to be described with its limitation and prevent a calibrated claim or redistribution that depends on missing evidence.

**Proof.** Run a known asymmetric station and a scaled or axis-reversed twin through the transform. Same-station widths must agree after the declared transform. An undeclared transform or changed baseline digest must prevent ranking. A generated, licensed synthetic reference works without third-party data. Catch measured at the paddler's fixed station and hydrodynamics evaluated at each hull's running pose are both valid when the brief specifies those different frames.

### C · Qualify an objective and its individual gates

`kayakgen/search/objectives.py::is_objective_metric_admissible` checks metric eligibility and explicit exploratory use. `kayakgen/search/numerical_intervals.py` consumes achieved resistance bounds for comparable inputs. Neither function establishes that a new resistance component predicts a physical difference. Retain the current conservative, exploratory and display-only boundaries. RFCs 0042, 0043, 0044, 0054 and 0072–0077 govern calibration, high-angle GZ, objective admission and numerical evidence.

Adapt the running-pose evaluator (`rsi/evaluator.py`, `394a1b5`), the wave-field reading (`rsi/panel_solver.py`, `d408ceb`), separate CFD reporting (`rsi/gates.py`, `24ff41f`) and error-aware judgment (`rsi/finalists.py`, `db1deeb`). Parameterize the loads, pose, speeds, credits, penalties and thresholds from the brief. For every stage best, show the exact baseline, wave and friction deltas, credited amount, level/running pose, reading, grid and uncertainty. Save the independent reading and a filled twin for a disputed hollow. A second numerical method can qualify a comparative check inside its demonstrated envelope. A physical prediction needs a rights-cleared, in-envelope measured comparator and accepted fit.

Qualify the *measurement* before evaluating the *design*. For each gate run a null pair, a near-twin, and a known violation on either side of the decision. Vary the source of error relevant to that measurement, such as grid, station spacing, frequency, reference, solver window or execution backend. Check cross-host agreement when portability is claimed. Record detectable change, achieved bound, failure modes and qualified range. Preserve the required limit. If noise spans a binding limit, give an unresolved verdict and the next discriminating test. Turning off a mandatory check cannot produce a pass.

**Proof.** The v16 candidate `r0_s5_iter007_cand015` must lose the apparent win due to unqualified friction credit. The old v6 catch/friction example tests the earlier frame and decomposition defects. Exercise a paired CFD null and near-twin before allowing any discrimination claim. Replay the seakeeping frequency spike and its repair (`cad/run_capytaine_seakeeping.py`, `7f02cfd`), plus a genuine bow-dip failure. Preserve the corrected valid case. Compare sampled hollow depth with its extremum (`cad/inspect_entry.py`, `b4ebcfc`).

The v18 hull `iter036_cand018` is the positive historical control. At 5.5 kn its reported running-pose net change plus error is about −0.054 N against the −0.050 N bar. The level-pose result is slightly worse. The 10.9 release explicitly discloses two hydrostatic floors passed only within their recorded tolerances. The replay must reproduce those distinctions with source precision. It must also distinguish the faster-ranked search candidate whose interval missed the bar. A future stricter class may reach a different promotion decision on the same evidence.

### D · Price the opportunity while preserving every binding limit

`kayakgen/services/sensitivity.py::compute_sensitivity` perturbs a hull parameter. It does not estimate the return of a permitted multi-parameter trade. The 10.9 probes (`rsi/loop.py` and `rsi/gates.py`, `17f18b2`, `a3713ac`) deliberately explored relaxed gates. Transfer the comparison and reporting logic. Explore only the owner's declared trade space inside the approved envelope. Identify a fixed limit explicitly as fixed. Keep any historical out-of-envelope counterfactual ineligible for selection.

Show the paired difference at each requested power, interval and seconds over the declared distance. Convert speed to travel time separately for the reference and candidate. Report incremental verification time, achievable trials, estimated total compute cost and low/high return assumptions using E's measured rate before asking for a run. If no rate or price exists, label the estimate incomplete. The owner chooses the smallest worthwhile gain and acceptable spend.

**Proof.** Exercise a binding fixed limit, a trade with resolvable return, a coupled trade and a return smaller than the resolution. Only the resolvable opportunity in the permitted envelope can support a positive proposal. “Stop here” with a costed explanation is a successful output.

### E · Rehearse on the actual execution profile

Kayak-gen has same-host attempt ownership and recovery (RFC 0075) and a native OpenFOAM adapter with per-run provenance (RFC 0090). A solver version or detected GPU alone says little about search throughput. Take the portable calculations from `scripts/search-kit/node_profile.py`, `rehearsal_report.py`, `health.sh` and the multi-device fixes (`ec86b08`, `3676a52`, `8af2810`). Separate them from account details, machine names, job launch and rental policy.

A short rehearsal must exercise the same evaluation path, device assignment, baseline build, ledger pull and expected parallelism as the planned search. Record time per stage, completed and feasible hulls/hour, active device per chain, allocated memory, lease and expiry, and pull lag. Show rates beside workload, method, backend and concurrency. Benchmark the exact and accelerated paths on the same inputs. Fail a requested GPU rehearsal on silent CPU fallback. Use native OpenFOAM on Ubuntu 26.04 for a requested CFD run. Record actual dependencies, solver identity and settings for each run.

**Proof.** Detect one idle card on a two-card allocation. A smaller allocation or explicit CPU profile can pass at its measured rate. A deliberately stopped test chain must alarm while a known slow baseline remains healthy. Reconstruct the last durable checkpoint after an interrupted pull. Long runs and new spend always go to the owner with the measured proposal.

### F · Search, stop and verify the finalists

`kayakgen/search/active/runner.py` already enforces evaluation and time budgets and saves pending work. `candidate_reuse.py` and RFC 0076 constrain which outcomes may be reused. The 10.9 `scripts/search-kit/stop_rule.py` uses a fixed knot threshold across seed chains and discovers chains from directories (`ec86b08`, `b2b273d`). Generalize the rule against an expected roster. Use the declared objective units, resolution, minimum coverage, budget and stage window. A missing chain is missing evidence. Prove its fate, resume from a verified checkpoint, or finish with a recorded partial outcome under a predeclared policy. No duplicate evaluation credit for migrated chains. Unknown ownership requires reconciliation.

Run cheap geometry checks before expensive solves where rejection is equivalent. Replay the proposal step on a real checkpoint, retaining feasible perturbations and rejection reasons. Keep the exact path for finalists and expose any accelerated approximation in the ledger. Recompute on held-out resolution and compare to the frozen baseline. Reapply every load, geometry and seakeeping condition before promotion. Import the staged evidence pattern from `rsi/finalists.py::judge_hull` and `run_stage2` at `228457c`. A fresh reference invalidates dependent comparisons.

**Proof.** Drop one chain, resume another, exhaust a budget mid-stage and replay deterministic pending work. A missing first-stage result cannot count as convergence. A legitimate plateau may stop early. Replay v18 with stage one only, then with stage two. Only a complete, qualified comparison is eligible for selection. Retain losing candidates, stage-skipped reasons and exact inputs. A flat or worse search can finish successfully without selecting a new hull.

### G · Generate the female tool from the finished exterior

`kayakgen/services/build_export.py::write_build_export` stages seven builder files and a checksum manifest. Station-mold DXF sections, CSV offsets and profile SVGs provide an independent section check. RFCs 0069 and 0091 already connect them to the common geometry and faired surface. The 10.9 female sections and strongback sketches are practical fixtures (`cad/build_mold_h2s_fullwidth.py` at `460e055`, `cad/build_hull_mold_strongback_assy.py` at `62de376`). They contain specific station ranges, bed limits, flanges and holes. Extract geometry operations and parameterize the manufacturing constraints.

The mold input must specify the finished outer surface, units and datum, finish or process allowance, parting surfaces, pull directions, segments, assembly registration, shop envelope and process limits. Generate cavity segments, seams, flange/trim references, alignment features, section drawings and a tool assembly with per-part identities. Preserve the distinction between the finished exterior, the cavity after any declared compensation, and the inner laminate surface. Take cockpit, rim, seam and insert allowances from the brief. Re-evaluate fit and displacement when the finished geometry or construction mass changes.

**Proof.** Read the exported solids back and independently section them at specified datums, including segment joins and ends. Compare with the compensated design sections under a declared tolerance. Check gaps, overlaps, normals, manifold closure, withdrawal/undercut and shop envelope across the assembly. Detect a reversed offset, an undercut and a flange outside the envelope. A legitimate split tool must still pass when a one-piece tool could not release the same form. A manufacturing profile needs a review of process compatibility and a representative tool trial before claiming demonstrated demolding or dimensional accuracy.

### H · Reconcile laminate, process, mass and structural evidence

The 10.9 Plate 8 writer (`cad/build_plates.py`, snapshot `228457c`) draws a laminate schedule and subsystem weights using hard-coded chart values. Its mold preview illustrates the route. Neither supplies a general calculation for another hull. Kayak-gen can export exterior sections; the roadmap explicitly identifies shell thickness and seat position as gaps in the current fit metrics. Build H with G, starting with a simple known-area panel and a synthetic split shell.

Define material data source and revision, whether areal mass includes resin, cured thickness and uncertainty, core and adhesive properties, zone boundaries, ply orientation/coverage, overlaps, reinforcements, seams, trim, fittings and finish. Distinguish purchased material and offcuts from installed mass. Produce zone areas, ply schedule, cutting/placement references, assembly parts list and a bounded total with inclusions and omissions. Reconcile overlapping zones once. Bind nominal thickness to interior offsets, seat/foot clearance and hardware. Feed finished mass and center of gravity back into the approved operating loads. The “20ish pounds” interest needs a defined weighing configuration and an owner-set target before comparison.

Carry supplier evidence for the selected prepreg, the tooling temperature/dimensional capability, cure/process window and shop capabilities. Report compatibility gaps. For a load-bearing claim, bind declared load cases, supports, material allowables, laminate calculation and uncertainty to the as-designed part. Require appropriate independent engineering review and recorded coupon, joint or component evidence for any claimed physical performance. A design-stage structural calculation, a successful export and a measured finished mass each support different statements.

**Proof.** A known-area panel with known cured areal mass closes analytically. Add a local doubler and core insert and verify the local thickness, mass and inner clearance change once. Removing a material datum must leave mass or structural adequacy unknown as applicable. A geometrically good tool with incompatible cure capability must hold the fabrication package. A backed material set and moldable coupon may pass the digital checks with physical trials still pending. For physical acceptance retain tool inspection, coupon/panel results, release from the tool and a weigh-in with the specified outfitting.

### I · Stage a hull release in one command

The existing `kayakgen/operations/release.py`, `release_manifest.py` and `release_verify.py` build and verify a selected **software wheel**, audit installed files and run installed workflows. Keep that test of the tool. Use a separate hull-release manifest, reusing the staged builder publication and file hashing. The 10.9 sources supply a stale-output list (`rsi/promote.py`, `1958fd8`), archive membership and ownership cleanup (`cad/package_release.py`, `d47946c`) and a plot-only rebuild (`cad/run_openfoam_cfd.py`, `228457c`).

Model which derived files depend on geometry, requirements, operating conditions, method and drawing labels. In `rsi/paired_cfd.py::_case_settings_digest` a plot change currently alters the digest of two whole modules. Key reusable numerical work on the actual generated case, model/solver semantics and settings, mesh, baseline and operating inputs. Retain software/binary versions and execution provenance. Test a solver algorithm change with identical user-facing settings. A settings-only key can wrongly reuse that result. Keep cosmetic rendering independent.

From a fresh destination, the command checks the finalist evidence and full gate, generates all required hull artifacts, validates internal references and inventories payloads before making the complete bundle visible. Include design JSON, class and baseline identities, comparison report, outer/inner geometry and sections, applicable mold and laminate outputs, mass/BOM, plates, previews, site files, licenses and checksums. Derive version labels, dimensions and units from the selected data. Inspect archive paths, headers, metadata and rendered text for private identifiers. Record unsupported or inapplicable outputs with reasons under a declared release profile. Interrupted stages preserve diagnostics and the last complete bundle. Tagging or publishing requires explicit owner action.

**Proof.** Rebuild a v0.2.5 reference bundle and compare declared members, stable bytes and normalized geometric/content equivalence for CAD writers with timestamps. Compare v0.2.6 tagged source and the later Plate 5 correction separately. A wrong label, stale plate, private archive header, wrong hull, missing mold part or failed subprocess blocks staging. A plot-only correction must reuse verified numerical data. A changed mesh, solver or setting must invalidate it. An authorized publication is verified by fetching the public asset list and hashes against the staged manifest.

### J · Preserve the test contract while reducing the cost of finding defects

`kayakgen/operations/gate.py` already owns fixed fast and full plans, renderer checks and skip accounting. RFC 0081 adds selected semantic preflight. RFC 0084 binds the full gate receipt to the candidate source. The 10.9 hygiene defect and its fix (`tests/test_search_kit.py`, `176d60a`) and cross-device numerical regression (`d00b9fd`) are adversarial fixtures. The reported 17-minute sharded run was on the boat suite. It establishes neither a kayak-gen runtime target nor equivalent coverage.

Run focused fixture checks while developing each package. Put unit/frame/claim consistency, the known false gain, publication hygiene and complete archive membership on the early path. Use focused checks before merge under D087. Preserve full pytest, documented skips and Ruff for release candidates. Compare exact identities and discrete outcomes exactly. For numerical outputs, bind existing tolerances to quantity, method, scale and evidence. A shared helper must reject a genuinely different result. If later proposing shards, prove exact node-ID membership, fixtures/isolation, skip reasons, resource and renderer policy, aggregation of errors and equivalent source-bound receipts against the canonical full run first.

**Proof.** Inject a private path into a synthetic archive and a sign error into a component. Both must fail before release. A documented last-bit difference inside the existing numeric contract must pass while an out-of-contract value fails on both hosts. A lost or duplicated shard must refuse completion. Retain the serial full gate until equivalence is demonstrated and accepted.

## K1 transfer test and meaning of done

**The present K1 input is an intent.** Direct-to-female-mold prepreg and a hull “around 20 lb” motivate the workflow. The class discipline, applicable rule edition, measurement protocol, bare shell versus outfitted mass, acceptable mass range, paddler and race profile are open. A tool that reports those unknowns before optimizing passes the first test. Inventing dimensions, a laminate or a rule minimum would invalidate it.

| Exercise | Observable acceptance |
| --- | --- |
| Intake with the sparse K1 brief | Produce one decision sheet for rule source, mission/distance, paddler fit and mass, seat/CG and loads, power/speed band, permitted trades, mass definition, manufacturing process and required evidence. Identify which outputs can already be generated. |
| Two-class software demonstration | Reproduce the historic 10.9 replay and run a non-K1 synthetic class with a different load, frame, split-tool geometry, material and mass target. A maintainer changes inputs only. Swapping class or baseline invalidates the affected results. |
| K1 readiness review after the owner supplies inputs | Produce a requirements-to-check matrix naming the evaluator, comparator, resolution, manufacturing output and unresolved evidence for each binding item. Show any unsupported shape variables or fixed-displacement search limitations before scheduling work. |
| Future K1 end-to-end acceptance, separately commissioned | Use an approved brief to qualify comparisons, price and authorize a search, verify a finalist against every applicable row, stage a hash-checked design and tooling package, then verify the owner-authorized public release. Retain reproducible holds wherever evidence is missing. A hold demonstrates correct tool behavior but cannot close this end-to-end acceptance. |
| Future physical acceptance | Inspect and trial the female tool, check cured laminate or component evidence against the declared loads, measure finished mass and fit in the declared configuration. Measured hydrodynamic or seaworthiness claims require their own appropriate evidence. Report the actual scope achieved. |

## Owner decision sheet

On 2026-12-02 the owner accepted all twelve recommendations as written. The table records the adopted directions, including the choices deferred to commissioning. The first milestone is the 10.9 replay. Its results go to the owner for review. Spending, hours-long runs, fabrication and release publication retain their per-run approval requirements.

| # | Choice and recommendation | What the answer controls |
| ---: | --- | --- |
| 1 | **Class inputs and worthwhile gain.** Recommend accepting the class schema now and deferring actual K1 values to its commissioning. Then supply discipline/rule edition, paddler and outfitting, loads and seat datum, race distance, power band, permitted trades, weighing configuration, meaningful seconds gained, maximum cost and time. | A can be built now. D can demonstrate a proposal on fixtures. Actual K1 campaign admission waits for these values. |
| 2 | **Friction credit.** Recommend debiting increases and withholding credit for decreases in the 10.9 comparative replay. Admit credit for a new envelope only after predeclared perturbations, independent wall-resolved comparisons, held-out checks and an error bound resolve its sign and scale. Measured validation remains necessary for a calibrated prediction. | C and F objective policy. A diagnostic friction term may still be reported. |
| 3 | **Near a hard floor.** Recommend reporting the value, signed margin, tolerance and uncertainty separately. Reproduce the historical accepted tolerance exactly. For new requirements choose the margin and decision rule in advance. An interval straddling a strict floor holds promotion. | A, C, F, I. A change after seeing a winner requires a revised brief and applicable re-verification. |
| 4 | **Release cadence.** Recommend staging a full bundle at each promotion and asking the owner whether to tag and publish that version. An internal exploratory promotion may remain staged. | I. Site content advances only against a verified published manifest. |
| 5 | **Older speed and Epic comparisons.** Recommend keeping historical tables method-labeled. Offer a same-method three-boat comparison only when reference provenance, comparable operating points and compute permission are established. | B and report wording. Recomputing the boat archive is separate follow-up. |
| 6 | **Historical “settled” CFD wording.** Recommend a dated correction to the v0.2.5 account explaining the null-pair limitation, keeping the original figures traceable. | Boat-maintainer decision. It does not block tool development. |
| 7 | **Container and identity check.** Recommend native OpenFOAM for the tool and retained solver identity for provenance and reproducibility. Qualify any proposed hard identity gate by its scientific purpose. Defer removal of dormant boat code to a separate maintenance decision. | E, F and numerical cache identity in I. |
| 8 | **Cost of level-pose solves.** Recommend keeping the diagnostic for finalists and replaying the v18 rankings with and without it before deciding its search frequency. Require measured time saved and any rank reversals. | C, E and F. Running pose remains explicit in the 10.9 replay. |
| 9 | **GPU compiler behavior.** Recommend preserving a minimal cross-device regression and offering the vendor a separate, approved reproducer for the numerical division issue. | J. An external report can be deferred independently. |
| 10 | **Hosts, rentals and test capacity.** Recommend short local rehearsals, shared workstation tests on two pinned threads, one suite at a time. Desktop use stays within tests and short rehearsals. Use interruptible compute only when expected lost work fits the budget and the verified pull interval. Price on-demand and reserved test capacity from measurements. | E, F and J. Owner designates the deep-search host, cap and duration per run. |
| 11 | **Long-run coordination.** Recommend choosing the subscription with verified capacity when the run is commissioned. Keep an on-disk brief, a durable campaign checkpoint, last pull, remaining time/cost and next decision. Send progress in hulls/hour and seconds over distance with measured causes. | E and F operating practice. Subscription failure stops the affected operation. |
| 12 | **Feedback route, forefoot emergence and seat height.** Recommend the ordinary owner conversation for answers. Defer any wall-board repair as independent infrastructure work. Put forefoot emergence and seat height in the class questionnaire, with datum, load case and whether each is advisory or enforced. | A, C, G and H for applicable classes. Infrastructure repair has no dependency. |

## What changes from the retrospective

Qualification and a small exact finalist replay move **before** pricing or scaling. Otherwise pricing can reward the same bad term as the optimizer. Test tiers start with the first fixtures. Tooling and laminate run alongside search development because the finished outer surface, inner room and construction mass affect both streams. The first release command stages locally. Tags, assets and site publication remain owner decisions.

The plan retains the 10.9 repository as evidence. It excludes a wholesale port of its thresholds, host scripts, boat geometry and archive naming, edits to historic releases, a hosted CFD farm, a full UI redesign and any physical K1 work. Offer the brief, holds and reports through CLI first, then reuse their records in the existing web workspace. Shop process qualification and calibrated hydrodynamic claims have external evidence dependencies. A software milestone cannot complete them.

**Evidence and domain boundaries.** Inspect kayak-gen RFCs 0044, 0051, 0054, 0068, 0069, 0072–0077, 0081–0084 and 0088–0091 with the files cited above. The existing Hull keeps physical design identity. The brief is a versioned input, a qualification applies to a method and envelope, and the release manifest refers to selected immutable outputs. Register any new durable terms through the domain-model and glossary process at implementation. Decision D086 records the approval.

For the historical replay, the retained v16 finalist file has SHA-256 prefix `6795db62223e` and the v18 finalist file `9ab35a03c754`. These identify input file bytes. The v18 verification summary records six hulls and three verified finalists. The two files and recorded verdicts were inspected for this proposal. A fresh numerical replay is the first milestone's deliverable. Historical context comes from retrospective findings B, C1–C10 and F, and from the lead evidence extracts for the v6 catch and friction changes, v7 independent solver comparison, v16 friction decomposition and v18 finalist verification. The historical counts and reported gains remain attributed to their original methods.
