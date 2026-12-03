# 10.9 seakeeping replay

The two near-twin candidates originally produced 44.17 and 22.24 bow dips/min in 5.7 kn head-on Bay chop. Repairing isolated irregular-frequency points reduced the rates to 15.69 and 15.65. Neither exceeded the applicable bow-dip or seat-acceleration limits on the sixteen retained conditions. The control hull, `iter063_cand002`, had no repaired points and kept its original rates.

The diagnostic for `iter075_cand007` at 1.20 s shows the source of the discrepancy. The standard lid produced a negative heave added mass and heave excitation 12.55 times the larger adjacent value. A finer lid yielded positive added mass at this point. Its 1.05 s row still has negative added mass. The finer mesh is a sensitivity check at the disputed frequency.

## Source selection

[controls.json](controls.json) records original file SHA-256 values, source keys and numeric observations. It can be replayed without the boat checkout or a solver.

- The reference arrays come from `data/rsi-seakeeping-reference.json` in the 10.9 checkout at `7f02cfde79f5ddbb9ee472e66603cf34d5e8f3f7`. Use `k10_9_225.rows` and `epic18x_225.rows`, matched by speed, heading and complete sea description. The full 225 lb case uses 4.5 and 5.7 kn in head, bow-quarter, following and stern-quarter seas in Bay chop and steep whitecaps. The original source keys refer to the *modeled* reference hulls.
- The `pairs` observations come from `seak/<candidate>/capytaine_seakeeping.json` and `seakfix/<candidate>/capytaine_seakeeping.json` in the archived finalist ranking. The `values` arrays follow `reference.conditions` and `reference.metric_fields` exactly. The source fields are `rows[].bow_dips_per_min` and `rows[].seat_acc_rms_ms2`. Hull files, panel counts and load identify each pair. The repair annotations come from `info.irregular_points_repaired`.
- `seakdiag/diag2.json` contains the default- and fine-lid head-sea frequency vectors. Its reader records the columns and increasing period order. The extract retains the point at 1.20 s and its immediate neighbors. At commit `7f02cfd`, `cad/run_capytaine_seakeeping.py::find_irregular_points` flags negative diagonal heave/pitch added mass or excitation above four times both neighbors, among other checks. The archived repaired rates were computed after frequency-domain interpolation. This replay reads those integrated results.
- The modern limit comes from `rsi/gates.py` at the same revision. In a full run the following and stern-quarter limits are the modeled Epic 18X values. In the other two headings the upper limit is the larger of the Epic 18X and archived 10.9 reference values for that condition and metric. Neither quick-run slack nor a speculative 5% bow-dip limit applies.
- The old probes come from the archived `v4/tier2_lp750.json`, `v4/tier2_held100.json` and `v5/v5_held100.json`. The v4 no-lid criterion used the 10.9 reference times 1.015 plus 0.1 dips/min. The lowered-deck hull exceeded this limit on all eight retained conditions. The deck-held geometry passed v4 and v5. Its matching design hash establishes the same-hull comparison across those two records. The lowered-deck hull has a different design hash.

## Missing control

A full repaired run that exceeds the authorized bow-dip limit remains missing. A local inventory of 168 archived files named `capytaine_seakeeping.json` found 57 full-run files with repair annotations. None had a bow-dip violation on the historical target rows examined. Files may repeat cached runs. An independently verified violating hull at the same load, on the full frequency grid and under the applicable floor is still required. The replay therefore returns `held`.

## Synthetic above-water control

At 5.7 kn in head-on Bay chop, lower only the bow crossing threshold at 3% of length from the stem by 30 mm, leaving it above the waterline. Keep the wetted hull, prescribed operating load, mass properties and repaired linear response of `iter075_cand007` fixed. This models a change to the freeboard threshold used in the linear crossing calculation. It does not predict changes to a constructed hull or water on deck.

The historical Rice rate has the form $r(h) = C \exp[-h^2/(2m_0)]$, where $C$ depends on the unchanged second and zeroth spectral moments. Dividing the two rates cancels $C$. Recover $m_0$ from the stored significant relative bow motion, $200\sqrt{m_0}$ in cm. The original observations were 30.34 cm and 15.69 crossings/min at a height of 0.244524 m. Propagating half of the published reporting increments gives **21.154–21.171 dips/min** for the lowered threshold. Even the lower endpoint exceeds the authorized 18.91 dips/min limit. This interval covers reporting precision only. The historical negative-control requirement above remains open.
