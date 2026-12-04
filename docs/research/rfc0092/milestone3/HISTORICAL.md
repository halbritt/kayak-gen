# Rebuilding the 10.9 reference

The 10.9 v0.2.5 promotion is boat commit `a028fa34c140c11fef257655382d3c6f1bc2d249`. The repository has no v0.2.5 tag or GitHub release to serve as a byte-for-byte reference. The original CAD scripts import kayak-gen at `72732055a516cf105773949d0cc19181f5bc2564`. The v0.2.6 tag resolves to `d8935655b1b2b29201462eeb549b17b2acba09ca`. The original asset run used `d47946c8eecc33905cc11ff45d9d301708a170eb`, whose difference from the tag is the changelog. Plate 5 was corrected at `228457c0d13ebdc899b9888b638f128e1c9d2bf9`.

## Historical build

Use a fresh SSD directory, the 10.9 CAD environment, and the two source checkouts. The following example takes `SCRATCH`, `BOAT_REPO`, `GEN_REPO` and the absolute path `CAD_PY` from the caller. `EVIDENCE` is this Milestone 3 directory in the current kayak-gen checkout. The controls here used Linux, two CPU threads, Mesa software rendering and one BLAS worker.

```sh
set -eu
mkdir "$SCRATCH/v025" "$SCRATCH/v025-independent" "$SCRATCH/kayakgen-727"
boat_ref=a028fa34c140c11fef257655382d3c6f1bc2d249
git -C "$BOAT_REPO" archive "$boat_ref" | tar -x -C "$SCRATCH/v025"
git -C "$BOAT_REPO" archive "$boat_ref" | tar -x -C "$SCRATCH/v025-independent"
git -C "$GEN_REPO" archive 72732055a516cf105773949d0cc19181f5bc2564 | tar -x -C "$SCRATCH/kayakgen-727"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 LP_NUM_THREADS=2
export LIBGL_ALWAYS_SOFTWARE=1 MPLBACKEND=Agg
export __EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/50_mesa.json
cd "$SCRATCH/v025"
export PYTHONPATH="$SCRATCH/kayakgen-727:$PWD/cad:$PWD"
"$CAD_PY" - <<'PY'
from pathlib import Path
from kayakgen.io.json import load_hull
from kayakgen.services.build_export import write_build_export
write_build_export(load_hull("hull/kayak-10-9.hull.json"), Path("build/base-export"))
PY
for builder in build_finished build_stepped_cradle_strongback build_hull_mold_strongback_assy \
    build_model_1to8_h2s build_hull_inspection_h2s build_mold_h2s_dovetail \
    build_mold_h2s_fullwidth build_mold_station_06 build_specs_and_ga build_plates; do
    "$CAD_PY" "cad/$builder.py"
done
"$CAD_PY" - <<'PY'
import json
from pathlib import Path
from run_capytaine_seakeeping import render_plate6
wave = json.loads(Path("data/capytaine-seakeeping.json").read_bytes())
wind = json.loads(Path("data/windage-and-stiffener.json").read_bytes())
render_plate6(wave, wind["windage_and_rudder"], wind["rear_deck_stiffener"],
              Path("build/plates/plate6_seakeeping_and_windage.png"))
PY
"$CAD_PY" cad/render_studio.py
"$CAD_PY" "$EVIDENCE/package_109_reference.py" "$PWD"
cd "$SCRATCH/v025-independent"
PYTHONPATH="$SCRATCH/kayakgen-727:$PWD/cad:$PWD" "$CAD_PY" cad/build_finished.py
```

The historical packager includes the declared builder ZIP, printable models, full-size CAD assemblies and a local reference site archive. The reconstructed site includes plates 1, 2, 3, 4, 6, 7 and 8, studio views, assembly models and the packager's previews. The original v0.2.5 solved wave field and public site inventory were unavailable. A later v0.2.6 picture would describe another hull. The v0.2.5 packager also retains local owner fields in tar headers. Keep that tar local.

## Independent comparisons

`RETAINED` denotes the original 10.9 release workspace with `build-export-v025`, `release-final`, `release-plate5` and `openfoam`. `CORRECTED_BOAT` denotes boat source at the corrected commit. `GEN_PY` is the current kayak-gen interpreter. The checked-in results permit inspection without the retained workspace.

```sh
gh release view v0.2.6 --repo halbritt/kayak-10-9 --json tagName,url,assets > "$SCRATCH/public-assets.json"
"$CAD_PY" "$CORRECTED_BOAT/cad/run_openfoam_cfd.py" --replot \
    --work-dir "$RETAINED/openfoam" --metrics-out "$CORRECTED_BOAT/data/openfoam-cfd-metrics.json" \
    --plate-out "$SCRATCH/plate5.png"
cd "$GEN_REPO"
PYTHONPATH="$PWD" "$GEN_PY" "$EVIDENCE/historical_controls.py" "$BOAT_REPO" "$SCRATCH/v025" \
    "$SCRATCH/v025-independent/build/finished" "$RETAINED" "$SCRATCH/compared" \
    "$SCRATCH/public-assets.json" "$SCRATCH/plate5.png"
```

The builder comparison takes seven original files from the separately retained export, two from the committed boat source and the finished section drawing from the independent CAD run. The comparison preserves drawing entities, text, coordinates, units and signs. It tolerates the DXF writer's document GUIDs, creation/update times, writer timestamps and ordering of class declarations. It compares other members byte for byte. The v0.2.6 check hashes every current GitHub release asset against the retained corrected files, compares the original and corrected site tar members, and checks the regenerated Plate 5 against the corrected PNG.
