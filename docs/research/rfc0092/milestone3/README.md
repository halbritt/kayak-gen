# Milestone 3 · From a selected hull to a checked construction bundle

The owner approved the digital milestone on 2026-12-03 at revision `48724b4` ([decision D090](../../../DECISION_LOG.md)).

The touring example turns a qualified synthetic finalist into a local computed release. Its recipient can reproduce the geometry, check the finished cockpit trim against the tool, recalculate the laminate and hydrostatics, and see the outstanding physical tests. The original kayak 10.9 serves as a separate historical control. Its selected v0.2.6 exterior holds under the touring mold profile.

## What changed when the hull changed

Increasing only the touring beam from 570 to 580 mm increased the cavity width read back from the midship solid by 10.020 mm, consistent with the declared 1.002 compensation scale. All four split hull/deck tool segments changed. The two flat stem closure plates retained their geometry. The wider shell added 8.156 mm of usable seat width, 7.432 mm at the foot rail and 46.33 g of installed mass under the same layup. The 3MF assembly carries millimetre units and aligns six parts. A one-piece draw, excessive relief, a shifted or reversed surface, a missing part or an oversized flange can block the digital tooling gate. The touring build's maximum contour difference was 0.000015 mm at the prescribed stations and 6.36 mm halfway between stations. The example permits 18 mm between stations. A shop requiring tighter conformance needs a tighter profile and its own verified result. [Inspection manifest](female-tool/touring-manifest.json) [Section and solid measurements](female-tool/geometry-propagation.json)

The same synthetic laminate and outfitting schedule produces **4.295–4.758 kg** installed on the touring hull and **4.845–5.351 kg** on the 10.9 geometry. Both include the trimmed shell, joined seam, coating, seat and foot rail. Material purchased includes the cockpit area removed after cure. In the touring assembly the trim removes 0.1832 m² of deck. The interior sections check the seat and foot envelope. The updated touring operating load is **82.527 kg** versus the finalist's **94 kg**. The equilibrium calculation converged. Transferring a performance verdict to the new loading requires a new comparison. The historical Plate 8 fabric labels alone leave cured mass and thickness unknown. [Paired laminate estimates and source-data control](laminate-comparison.json)

At the v0.2.6 deck station 13.138 mm aft of the bow, the computed mold requires 2.312 μm of draw relief. The profile permits 2.000 μm. The generator held before emitting the tool. This result is specific to the native Hull, chosen pull directions, sampled stations and allowances. The original 10.9 CAD also applies boat-specific stem shaping. Running the complete staging command with the original v18 finalist and baseline also stopped at this station. The independent historical comparison still qualified the v18 hull at its original load. Staging selected zero construction revisions. [Finalist and staging decisions](../../../examples/hull-release/v18-result.json) [Historical tooling hold](tool-v026.json)

## Time and manual work

A fresh CLI process started from the selected finalist and its frozen inputs on each run. The second command opened the ZIP in isolation, regenerated its geometry and laminate, and repeated the numerical checks. Both runs used CPU threads 0 and 1 with one BLAS worker. Each built the same 99 payload files and the same ZIP. The drawing correction changed the plate units in the input and reused the checked geometry and numerical result.

| Run | Generate and stage | Independently verify ZIP | Total |
| --- | ---: | ---: | ---: |
| Fresh directory A | 6.248 s | 5.944 s | 12.192 s |
| Fresh directory B | 6.822 s | 6.032 s | 12.854 s |
| Drawing correction | 1.248 s | 5.833 s | 7.081 s |

The two cold ZIPs had SHA-256 `6deeb482bc1ad09692796d690fe1d8059db5df558592dbeff4eb9530a599da60`. The worked runs required zero edits to generated members, zero owner interventions during execution and left zero stale members. These counts start after the fixture and profiles were selected. [Timed results and scope of claims](measurements.json)

The 10.9 campaign's recorded v18 shell-to-plates step took **9 min 6 s**, including panel and Capytaine solves. Its v0.2.6 release record describes nine CAD builders, three rerun on the second pass, on four CPU threads. One stale site member, Plate 5, required a subsequent correction. The records do not establish an exact finalist-selection-to-verified-public-bundle time, total hand edits or intervention count for that version. The historical build did more work and used different hardware settings. These observations establish a repeatable baseline for the new pipeline and leave the relative speed of an equivalent historical workload unknown.

To repeat the timing with the installed Python environment and a fresh output directory, run this command.

```sh
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONPATH=. taskset -c 0,1 \
    python docs/research/rfc0092/milestone3/measure.py \
    docs/examples/hull-release/release.json /path/to/fresh-measurement
```

The restart, digest and content checks exercise one Linux host. Cross-host numerical equivalence, finished weighing, physical fit, demolding, structural strength and on-water comparison each require their own evidence.

## Historical release comparison

- **v0.2.5.** An independent rebuild from promotion commit `a028fa3` recovered the finished shell hash recorded in its OpenFOAM, Capytaine and windage datasets. All ten declared builder ZIP members matched their reference. Seven matched byte for byte and three matched after DXF writer normalization. The original packager also produced the model and mold archives and a 20-file local site reference. The v0.2.5 public site inventory and solved Plate 5 field were unavailable. The reconstructed tar has 23 headers with local owner names.
- **v0.2.6.** The original archive from the tagged-source build and the corrected archive contain 101 site files each. Plate 5 was the only changed member. The retained solver results matched between the two source commits. Redrawing the corrected plate from those fields reproduced the corrected PNG byte for byte. All ten corrected local release assets match the GitHub release digests and sizes.

The checked-in [comparison](historical.json), [published asset digests](published-v026.json) and [reproduction recipe](HISTORICAL.md) identify the source of each check.

## Running the workflow

Run the [worked release](../../../examples/hull-release/README.md) from a kayak-gen checkout with its build-export dependencies installed.

```sh
kayakgen hull-release stage docs/examples/hull-release/release.json staged
kayakgen hull-release verify staged
```

The stage result names the immutable revision and ZIP. A recipient can verify the ZIP directly with `kayakgen hull-release verify path/to/hull-release.zip`. The profile includes the untrimmed master surfaces, the trim plan, female molds and cross sections, purchased and installed laminate quantities, fit and load checks, numerical comparison records, builder drawings, a rendered plate, a local site and license. The claims file carries the limits of each comparison. See the [tool profile](../../../examples/female-tool/README.md), [laminate profile](../../../examples/laminate/README.md) and [K1 intake sheet](K1-INTAKE.md).
