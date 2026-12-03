# Lower-shell construction survey

Create a default hull and a pair of cavity segments using the synthetic two-ply schedule in this directory.

```sh
kayakgen init hull.json
kayakgen construction-survey hull.json docs/examples/construction/lower-shell.json --tool-dir lower-tool > survey.json
```

Each STL uses metres. The two parts share a bed plane and a section at midships. Inspect the signed volumes, dimensions, section-coordinate errors and part hashes in `lower-tool/manifest.json`. The exporter reads the binary solids back before publishing the directory. An open or misoriented edge, a sampled undercut, a missed section coordinate or an over-envelope tool part holds the export. Supply a fresh output directory each time.

The profile places the parting boundary at the edges of the geometry model’s lower hull. The cavity uses zero process compensation and a vertical pull. The survey reports the sampled surface and numerical agreement at the chosen station planes. Surface interpolation between those planes, alignment features, process compatibility and a demolding trial remain for detailed tooling design.

Each segment has a full-coverage ply schedule. Bounds use the sampled lower-shell exterior area. Dry-fiber data alone leave installed mass unknown. Cured thickness is a stack estimate in millimetres. The fixture supplies synthetic material data for arithmetic checks. Deck, joints, end closures, hardware, finish and cutting waste have separate scopes. Increasing the number of intervals per segment lets the designer check area convergence before using the estimate.

## 10.9 replay

The v0.2.6 hull file at boat commit `228457c0` has SHA-256 `9ab35a03c754bbd95b0b61456a21f8e90bd0c79f6ff1d801ad4fbf30f56456c5`. With the synthetic profile above, the sampled lower surface spans 2.16555 m². Two 2.735 m parts meet at midships. Read-back found 4,208 triangles in each solid and a maximum station vertex error of 0.000105 mm. The two modeled plies account for 1.256–1.343 kg over that surface. The 10.9 boat’s actual materials and construction mass require their own evidence.
