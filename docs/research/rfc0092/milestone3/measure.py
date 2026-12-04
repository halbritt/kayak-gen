"""Time two independent CLI rebuilds and one drawing correction for the same finalist."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from time import perf_counter


def run(*args):
    start = perf_counter()
    raw = subprocess.check_output(
        [sys.executable, "-m", "kayakgen.cli.main", "hull-release", *args]
    )
    return json.loads(raw), round(perf_counter() - start, 3)


def measure(spec, out):
    out.mkdir(parents=True, exist_ok=False)
    runs = []
    for name in ("cold-1", "cold-2", "drawing-correction"):
        destination = out / ("cold-1" if name == "drawing-correction" else name)
        if name == "drawing-correction":
            revised = json.loads(spec.read_bytes())
            for role in ("design", "baseline", "tooling", "laminate", "license"):
                revised[role]["path"] = str((spec.parent / revised[role]["path"]).resolve())
            verification = revised["verification"]
            verification["root"] = str((spec.parent / verification["root"]).resolve())
            revised["drawing_units"] = "mm" if revised["drawing_units"] == "m" else "m"
            spec = out / "drawing-correction.json"
            spec.write_text(json.dumps(revised))
        record, stage_s = run("stage", spec, destination)
        checked, verify_s = run("verify", Path(record["archive"]))
        if checked["revision"] != record["revision"] or checked["numerical_replay"] != "reproduced":
            raise ValueError("standalone archive failed numerical replay")
        runs.append(
            {
                "run": name,
                "stage_seconds": stage_s,
                "independent_zip_verify_seconds": verify_s,
                **{
                    key: record[key]
                    for key in (
                        "revision",
                        "archive_sha256",
                        "numerical_reused",
                        "construction_reused",
                        "files",
                        "design",
                    )
                },
            }
        )
    if runs[0]["archive_sha256"] != runs[1]["archive_sha256"]:
        raise ValueError("independent cold archives differ")
    if runs[2]["archive_sha256"] == runs[0]["archive_sha256"] or not (
        runs[2]["numerical_reused"] and runs[2]["construction_reused"]
    ):
        raise ValueError("drawing correction did not reuse the checked construction and solve")
    return {"runs": runs, "claims": checked["claims"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("fresh_directory", type=Path)
    args = parser.parse_args()
    result = measure(args.spec.resolve(), args.fresh_directory.resolve())
    (args.fresh_directory / "measurement.json").write_text(json.dumps(result, indent=2) + "\n")
