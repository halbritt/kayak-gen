# Which finalist survives the replay?

At 225 lb total displacement (102.06 kg including the 13.6 kg hull), the apparent v16 winner depends on a friction saving the method could not establish. Removing that credit turns a 0.0524 N benefit into a 0.1201 N penalty on the deciding comparison. The v18 selected hull survives its historical running-pose test. Its advantage clears the specified minimum by only 0.00364 N after the panel-method error allowance.

## The decision at 5.5 kn

Negative values mean lower calculated resistance than the corresponding baseline. Each campaign has its own baseline, estimator and acceptance contract.

| Hull | Decision quantity | Historical bar | Outcome |
| --- | ---: | ---: | --- |
| v16 stage 5, `r0_s5_iter007_cand015`, signed friction | −0.052416 N | ≤ −0.050 N | Apparent pass |
| Same v16 hull, friction savings withheld | +0.120078 N | ≤ −0.050 N | Reject |
| v18 selected, `iter036_cand018`, running | −0.056689 + 0.003046 = **−0.053644 N** | ≤ −0.050 N | Clears |
| v18 largest ledger speed gain, `iter003_cand018`, running | −0.052681 + 0.004218 = **−0.048463 N** | ≤ −0.050 N | Misses |

The first opportunity to catch the v16 error is the objective review, before search. The deciding result changes sign when the model loses its −0.172494 N friction credit. Independent wave readings and a filled-hollow twin also challenge the proposed benefit. A second gate fails on the shape itself. The sparse hollow check reads 0.740042 mm against a 0.75 mm cap. The dense sweep measures 1.112621 mm at 56 mm height. The filled twin measures 0.092181 mm.

Three of six v18 finalists clear the recorded error-aware promotion checks. The selected hull’s level-pose change is **+0.006022 N** at 5.5 kn. The original contract used running pose. Including the level-pose error gives +0.009430 N. Its two hydrostatic shortfalls are **0.00085506 cm in GM** and **0.00004171 mm in GZ at 20°**, both inside the historical arithmetic tolerances. A strict floor would reject the hull. The panel error allowance covers disagreement among readings and grids. Physical resistance and hydrostatic measurement error remain unquantified.

## Fresh numerical check

Four new CPU panel solves used the archived 5.5 kn running sinkage and trim for the v18 baseline and selected hull on both grids. The resulting upper net change was **−0.053676 N**, compared with **−0.053644 N** from the archived GPU run. The largest individual force difference was 0.000131 N. The new calculation independently repeats this comparison at one speed and pose. The remainder of the finalist replay uses retained numerical observations.

## What the historical controls resolve

| Measurement | Observation | Permitted conclusion |
| --- | --- | --- |
| Catch frame | At 1 m, the pre-v6 hull widens 35.67 mm at the fixed station and 31.28 mm relative to its own equilibrium location. | A moving datum hides 4.39 mm of widening. This incident predates the v6 friction run. |
| Friction decomposition | The v6 finalist adds 0.07509 N using one coefficient and 0.10656 N using position weighting while its wave term drops 0.22406 N. | The model components move in opposite directions. The position correction supplies no validated friction-saving credit. |
| Paired free-surface CFD | 11 of 26 overlapping unchanged-design windows trigger a check. All three null runs pass in the original gate window. One 5.5 kn near twin appears 0.58534 N better and fails the contemporary settling check. Three later branch indicators also trip in replay. | Retain CFD as report-only. The three later thresholds were developed on the stage 6 failure. The correlated null windows cannot establish a transferable resolution. |
| Seakeeping repair | At 5.7 kn in head-on Bay chop, two archived rates fall from 44.17 and 22.24 to 15.69 and 15.65 bow dips/min. The unaffected hull stays at 15.59. | The repaired near twins pass both replayed metrics across all 16 retained conditions. |
| Known bow-dip violation | The lowered-deck v4 hull fails its contemporary floor. On the repaired response, lowering the crossing height by 30 mm at fixed wetted shape yields 21.154–21.171 dips/min against 18.91. | The modern failure is a controlled freeboard perturbation. A full repaired run of a historical hull violating the authorized floor remains open. |

## Reproduce the report

From the checkout, run `kayakgen presearch historical docs/research/rfc0092`. The command returns the component readings, candidate and baseline identities, hydrostatic headroom, thresholds and source digests. The package includes portable observations for eight v16 and six v18 finalists. Ordinary replay reads the stored force records and recomputes the decisions. The [finalist notes](fixtures/FINALISTS.md) also describe the separate fresh CPU check. The individual [geometry](geometry-controls/README.md), [CFD](paired-cfd/README.md) and [seakeeping](seakeeping/README.md) records identify original data and their limitations.

To exercise a new brief, use the worked examples in the [user guide](../../USER_GUIDE.md#presearch). The synthetic reference twins recover widths of 0.625 m and 0.3125 m after scaling and axis reversal. A changed baseline, frame mismatch or missing enforced measurement stays visible. Qualification applies to the declared controls and conditions. These runs establish neither physical calibration nor a K1 brief.
