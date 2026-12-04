"""Package the v0.2.5 reference from its locally rebuilt CAD, drawings and retained data."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys


def package(source):
    out = source / "release"
    stage = source / "site-reference"
    if stage.exists() or out.exists():
        raise ValueError("use a fresh staging and release directory")
    build = source / "build"
    models = [
        build / "finished/kayak-10-9-finished.glb",
        build / "finished/kayak-10-9-xray-cutaway.glb",
        build / "mold_stepped_cradle_assy/kayak-10-9-h2s-stepped-cradle-strongback.glb",
        build / "model_1to8_h2s/kayak-10-9-scale-1to8-h2s-plate-preview.glb",
    ]
    payload = {
        "models": models,
        "plates": sorted((build / "plates").glob("*.png")),
        "renders": sorted((build / "renders").glob("*.png")),
    }
    if {p.name.split("_", 1)[0] for p in payload["plates"]} != {
        f"plate{i}" for i in (1, 2, 3, 4, 6, 7, 8)
    }:
        raise ValueError("expected the seven reference drawings with recoverable numerical inputs")
    if len(payload["renders"]) != 4:
        raise ValueError("expected the four original studio views")
    for name, paths in payload.items():
        folder = stage / name
        folder.mkdir(parents=True)
        for path in paths:
            shutil.copy2(path, folder / path.name)
    subprocess.run(
        [
            sys.executable,
            source / "cad/package_release.py",
            "--build-dir",
            build,
            "--build-export-dir",
            build / "base-export",
            "--site-stage-dir",
            stage,
            "--release-dir",
            out,
        ],
        check=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    package(parser.parse_args().source.resolve())
