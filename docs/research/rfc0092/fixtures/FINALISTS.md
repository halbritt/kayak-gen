# Reproducing the historical finalist comparisons

`finalists.json` contains force observations at 225 lb and 5.0, 5.5 and 6.2 kn, retained running poses, candidate and baseline identities, grid definitions, friction changes, and the historical gate inputs. Its source digest map identifies the campaign files and the exact versions of the tracked boat files. The extractor checks every grid reading against the corresponding per-solve record and recomputes design hashes from the hull bytes. The v16 hollow-filled control is a mesh.

From a kayak-gen checkout with its development Python available, regenerate the archive extraction in scratch space using the retained campaign directories and the kayak-10-9 Git repository. The extractor also compares the calculated ranks, decisions and 972 component values with the retained judgments. The compact fixture is portable. Regeneration requires the source files in its digest map.

```sh
PYTHONPATH=. .venv/bin/python docs/research/rfc0092/fixtures/extract_finalists.py \
  "$HOME/.cache/kayak-10-9/campaigns" "$HOME/git/kayak-10-9" "$scratch/finalists.json"
cmp "$scratch/finalists.json" docs/research/rfc0092/fixtures/finalists.json
```

`replay_finalists(path)` independently calculates both historical rankings. In v16 it differences absolute hull-pressure forces by grid, computes the family mean and sample standard deviation, and reconstructs the gates in level and common running pose. The second ranking applies the same gates with friction decreases given zero credit. The hollow-filled comparison uses four unseen grids at level pose and apportions the friction difference across area, length and position.

In v18 each hull has its own running sinkage and trim. At each speed the replay differences paired readings before taking the mean and half-range of the three wave-field methods. The absolute change in the mean across grids and the half-range combine in quadrature. Hull pressure remains a diagnostic. The replay adds a friction debit for increases and compares the upper end of the resulting net interval with each gate. Ledger ranking orders the reported search gains. The stage-one comparison can be calculated with or without the level diagnostic. The measured level cost sums individual GPU solver durations, which include shared assembly for the three speeds. Concurrent tasks can overlap in wall time.

`solve_pair.py` runs new NumPy panel solves at 5.5 kn for the baseline and v18 winner on both grids. It reconstructs each shell and its static flotation and uses the archived running sinkage and trim. It uses the kayak-10-9 tree at `228457c0d13ebdc899b9888b638f128e1c9d2bf9`, including its hull mesher and numerical environment. The recorded run used kayak-gen at `9958d419a17d0b704574b0a61e1a43c855c786a8`, Python 3.12.3, NumPy 2.5.5, SciPy 1.18.1, trimesh 5.2.2, numpy-stl 4.1.4, Pydantic 2.14.4 and Shapely 2.2.0. The panel-solver byte digest matches the archived CuPy solver. Run this separately from the fast arithmetic checks. Select two available CPU IDs on the current host.

```sh
mkdir -p "$scratch"
env PYTHONDONTWRITEBYTECODE=1 CUDA_VISIBLE_DEVICES='' OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 \
  MKL_NUM_THREADS=2 KAYAK109_PANEL_THREADS=2 taskset -c "$cpu_ids" \
  "$HOME/git/kayak-10-9/.venv/bin/python" docs/research/rfc0092/fixtures/solve_pair.py \
  "$HOME/git/kayak-10-9" "$HOME/.cache/kayak-10-9/campaigns" "$scratch/fresh_pair.json"
```

`compare_fresh_pair(archive, fresh)` checks the geometry, solver, load, speed, pose and grids, reports per-force backend differences, and compares both paired decision intervals. The remaining speeds, poses and finalists in the archive use retained numerical observations. The error estimate covers disagreement among readings and grids within the panel model. Model-form and measurement uncertainties remain unquantified.

The saved CPU pair gives −0.0567707980 N mean wave change with 0.0030946132 N estimated numerical error. Its upper value is −0.0536761849 N. The archived GPU upper value is −0.0536435645 N. Both clear the historical −0.050 N bar at 5.5 kn. Across both hulls, both grids and all four force readings, the largest absolute CPU/GPU difference was 0.0001302316 N. This pair exercises the gain-speed check. The no-loss speed and the full ranking use the archive observations.
