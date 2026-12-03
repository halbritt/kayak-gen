# Historical catch, friction and entry-hollow controls

These three controls replay arithmetic from independent measurements of the Kayak 10.9.
The extract names each input file and its SHA-256. The extraction script selects the
original JSON fields. The replay reads the portable extract and checks the full filled
mesh before returning the results. No solver is needed.

| Control | Measurement and result |
| --- | --- |
| Pre-v6 catch frame, 225 lb | At 1.0 m forward of the reference longitudinal center of gravity, `iter046_cand006` widened by 35.6723 mm against the fixed baseline. Measuring each hull relative to its own equilibrium position gives 31.2791 mm. The baseline and two candidates had passed the old gate set. Both candidates violate the subsequent 2 mm widening limit. |
| v6 friction, 225 lb at 5.5 kn | The later position-weighted reading for v6 finalist `iter129_cand005` gives +0.106562 N friction against baseline, versus +0.075089 N using one coefficient. The Michell wave term falls by 0.224055 N. A net reduction in the numerical model therefore conceals a friction increase. The later method still has no validated physical friction-saving credit. |
| v16 hollow, r0 stage 5 `iter007_cand015` | The gate sampled six heights and reported 0.740042 mm against a strict 0.75 mm cap. A 1 mm vertical sweep located 1.112621 mm at 56 mm above the keel and 0.361 m aft of the bow. This one observed violation suffices to fail the cap. The fully filled twin gives 0.092181 mm on the same sweep. Its level Michell wave reading at 5.5 kn changes by −0.002664 N against the original winner. |

The catch result uses plane cuts at the baseline longitudinal center of gravity minus
each forward offset. Width includes the section envelope at and above the baseline
225 lb waterline plus 0.10 m. The original source records each candidate’s own-frame
cut separately. `tier1_clean_results.json` contains both arrays; `verify_tier1.py`
identifies the candidates. The later 2 mm rule and exact baseline speed fields are in Kayak
10.9 commit `88def9d7c2873de0595c1a6532752dc46e236330`. The reported speed
deltas use the original full-precision values. The rounded display table remains
in the extract for comparison.

The v6 candidate’s numeric split comes from the v7 comparison of v0.2.3 and
`iter129_cand005` in `split_iter013_cand002.json`. Its candidate hull path
identifies the v6 deck-held campaign. Commit `7d89fc8f39688fe46d772d3076a87cd4a6daec99`
introduced the position-dependent reading. The separate v6 work directory for
`iter033_cand002` contains hull files and the archive README describes the
direction of its drag changes. The numerical split here belongs to `iter129_cand005`.

The v16 ledger carries the baseline and finalist design hashes, gate values and
margins. The panel sweep’s `hulls.json` identifies the same designs. Its dense
measurement reads the gap under a taut string at 2 mm longitudinal spacing and
1 mm vertical spacing over 40–90 mm above keel. The six original gate heights were
50, 60, 70, 80, 90 and 101.6 mm. The finer sweep establishes a sampled maximum
and does not bound the continuous peak. The fully filled twin moved 1,710 vertices.
`Wfill100.npz` is the original archive of vertices `V` in metres and triangle
indices `F`. Its readings come from `peak_hollow.json` and `fill_twins.json`.

From the repository root:

```sh
.venv/bin/python -c 'from pathlib import Path; from kayakgen.search.geometry_controls import replay_geometry_controls as replay; import json; print(json.dumps(replay(Path("docs/research/rfc0092/geometry-controls/extract.json")), indent=2))'
```

To audit the extraction on a host with the original 10.9 archive:

```sh
python3 docs/research/rfc0092/geometry-controls/extract_readings.py ~/.cache/kayak-10-9 | cmp - docs/research/rfc0092/geometry-controls/extract.json
```

The filled-twin geometry adapts the v16 hull by filling the measured entry hollow.
Credit for the source geometry belongs to Heath Albritton and kayak-gen. [Kayak 10.9](https://github.com/halbritt/kayak-10-9) · [kayak-gen](https://github.com/halbritt/kayak-gen) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
