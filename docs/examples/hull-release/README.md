# Stage and verify a computed composite hull

This example selects the touring fixture using its retained finalist contract, verified reference registry, hull source files and class brief. Its measurements are synthetic. The tool and laminate services share the finished cockpit trim. The outer hull and deck STL files show the untrimmed design master. The placement plan, tool trim and inner sections describe the cut opening.

From the repository root, run the installed CLI with the build-export dependencies available.

```sh
kayakgen hull-release stage docs/examples/hull-release/release.json ./staged
kayakgen hull-release verify ./staged
```

The stage result gives the immutable revision, archive path and SHA-256. A recipient can run `kayakgen hull-release verify PATH/TO/hull-release.zip` directly. The verifier checks archive headers and content, replays the finalist, regenerates the tool, laminate, exterior and builder geometry, and re-evaluates the hydrostatics when the installed solver identity matches. The manifest hashes cover the complete payload. To authenticate a transfer, compare the archive SHA-256 with the digest supplied by its trusted sender.

Open `site/index.html` inside the revision or extracted archive. Read `claims.json` for the construction load change and the remaining physical measurements. The operating-load comparison belongs to the original class brief. The hydrostatics file gives independent calculations for both design waterlines. Physical tests, operating performance after the load change and fabrication approval require separate evidence.

The packaged `release.json` contains relative paths to all inputs. Use it as the stage spec in a fresh destination to rebuild the release. To create a new edition in an existing destination, stage the revised input spec there. Changing only the plate units or edition reuses matching numerical and construction inputs. Changing the source hull, load, sampled mesh, settings or solver code invalidates the numerical identity. Failed staging leaves the previously selected revision accessible through `current.json` and records a diagnostic under `failures`.

The supported profile is `computed_composite` with hull-and-deck tooling. A trimmed shell requires matched finished openings in the tooling and laminate profiles. Every release includes the chosen license text. Supply the rights applicable to your design and source evidence. The native Hull exterior can differ from boat-specific CAD, including the sculpted stems in Kayak 10.9.

For the historical v18 finalist adapter, supply a pinned `construction_brief` file alongside the release inputs. The archived comparison gives 225 lb total. Kayak 10.9 commit `228457c`, file `rsi/evaluator.py`, used a 13.6 kg bare-hull target, a 0.25 m vertical centre of gravity and 1025 kg/m³ water in the Tier 0 calculations. The panel calculations used hull-specific longitudinal centres of gravity. A construction profile must identify the load it will build and weigh. Applying the historical performance verdict to that load requires fresh evidence.

To repeat the 10.9 control, point the script at the preserved directory containing `iter036_cand018.hull.json` and `baseline.hull.json`. Use a fresh output path.

```sh
python docs/examples/hull-release/v18_control.py /path/to/v18/inputs ./v18-control
```

The recorded run is in [v18-result.json](v18-result.json). The original winner cleared the archived finalist comparisons. At the aft deck station x = −2.72186194 m, the example tooling needed 2.31160961 µm of draw relief. The profile allows 2 µm. Staging retained the diagnostic and produced no complete revision.
