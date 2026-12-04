"""Compare independent 10.9 builder outputs and the original/corrected v0.2.6 release."""

import argparse
import hashlib
import json
import subprocess
import tarfile
from pathlib import Path
from zipfile import ZipFile

from kayakgen.services.release_comparison import compare_release_payloads

V025 = "a028fa34c140c11fef257655382d3c6f1bc2d249"
V026 = "d8935655b1b2b29201462eeb549b17b2acba09ca"
CORRECTED = "228457c0d13ebdc899b9888b638f128e1c9d2bf9"
BUILDER = "kayak-10-9-builder-dxf-offsets.zip"
SITE = "kayak-10-9-site-assets.tar.gz"
PLATE = "plates/plate5_openfoam_cfd.png"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git_bytes(repo, revision, path):
    return subprocess.check_output(["git", "-C", repo, "show", f"{revision}:{path}"])


def controls(boat, source, second_finished, retained, evidence_dir, published, redraw):
    # The release packager for this exact source selects ten payload files.
    expected = evidence_dir / "v025-reference-members"
    expected.mkdir()
    recorded = retained / "build-export-v025"
    manifest = json.loads((recorded / "manifest.json").read_bytes())
    for row in manifest["artifacts"]:
        raw = (recorded / row["path"]).read_bytes()
        if len(raw) != row["bytes"] or hashlib.sha256(raw).hexdigest() != row["sha256"]:
            raise ValueError(f"invalid retained builder file {row['path']}")
        (expected / row["path"]).write_bytes(raw)
    for name in ("hull/kayak-10-9.hull.json", "data/kayak-10-9-specs.json"):
        (expected / Path(name).name).write_bytes(git_bytes(boat, V025, name))
    (expected / "finished-stations.dxf").write_bytes(
        (second_finished / "finished-stations.dxf").read_bytes()
    )
    if len(list(expected.iterdir())) != 10:
        raise ValueError("incomplete original builder reference")
    builder = compare_release_payloads(expected, source / "release" / BUILDER)
    if not builder["equivalent"]:
        raise ValueError(f"v0.2.5 builder differs: {builder}")
    finished = source / "build/finished"
    shell = "kayak-10-9-outer-shell.stl"
    shell_hash = sha(finished / shell)
    for dataset in (
        "capytaine-seakeeping.json",
        "openfoam-cfd-metrics.json",
        "windage-and-stiffener.json",
    ):
        metadata = json.loads(git_bytes(boat, V025, f"data/{dataset}"))["metadata"]
        if shell_hash != metadata["kayak_10_9_outer_stl_sha256"]:
            raise ValueError(f"v0.2.5 exterior differs from {dataset}")
    if shell_hash != sha(second_finished / shell):
        raise ValueError("independent v0.2.5 exterior rebuild differs")
    github = json.loads(published.read_bytes())
    tagged, corrected = retained / "release-final", retained / "release-plate5"
    assets = {a["name"]: a for a in github["assets"]}
    if set(assets) != {p.name for p in corrected.iterdir()} or github["tagName"] != "v0.2.6":
        raise ValueError("published release membership or tag differs")
    corrected_assets = []
    for name, asset in sorted(assets.items()):
        if (
            sha(corrected / name) != asset["digest"].removeprefix("sha256:")
            or (corrected / name).stat().st_size != asset["size"]
        ):
            raise ValueError(f"published corrected asset differs: {name}")
        if sha(tagged / name) != sha(corrected / name):
            corrected_assets.append(name)
    site = compare_release_payloads(tagged / SITE, corrected / SITE)
    changes = [r for r in site["members"] if r["status"] != "identical"]
    if (
        len(changes) != 1
        or changes[0]["member"] != PLATE
        or sha(redraw) != changes[0]["candidate_sha256"]
    ):
        raise ValueError("v0.2.6 plot-only replay differs")
    if git_bytes(boat, V026, "data/openfoam-cfd-metrics.json") != git_bytes(
        boat, CORRECTED, "data/openfoam-cfd-metrics.json"
    ):
        raise ValueError("the recorded solver results changed between revisions")
    release = source / "release"
    checksum_lines = (release / "SHA256SUMS.txt").read_text().splitlines()
    payloads = {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in checksum_lines}
    if set(payloads) != {p.name for p in release.iterdir()} - {"SHA256SUMS.txt"}:
        raise ValueError("incomplete v0.2.5 checksum inventory")
    zip_counts = {}
    for name, expected_hash in sorted(payloads.items()):
        if sha(release / name) != expected_hash:
            raise ValueError(f"invalid v0.2.5 asset checksum: {name}")
        if name.endswith((".zip", ".3mf")):
            with ZipFile(release / name) as archive:
                if not archive.namelist() or archive.testzip():
                    raise ValueError(f"empty or invalid v0.2.5 archive: {name}")
                zip_counts[name] = len(archive.namelist())
    with tarfile.open(release / SITE) as site_archive:
        members = site_archive.getmembers()
        site_files = sorted(m.name for m in members if m.isfile())
        retained_owner_headers = sum(bool(m.uname or m.gname) for m in members)
    return {
        "v025": {
            "source": V025,
            "hull_json_sha256": sha(expected / "kayak-10-9.hull.json"),
            "outer_stl_sha256": shell_hash,
            "builder": builder,
            "rebuilt_zip_member_counts": zip_counts,
            "rebuilt_site_reference_files": site_files,
            "tar_headers_with_owner_names": retained_owner_headers,
            "reference_basis": "seven retained base exports, two committed inputs, one independently regenerated finished section drawing",
        },
        "v026": {
            "tag_source": V026,
            "plot_source": CORRECTED,
            "release_url": github["url"],
            "corrected_assets_verified": len(assets),
            "changed_assets": corrected_assets,
            "site_member_count": len(site["members"]),
            "changed_site_members": changes,
            "retained_numerical_sha256": hashlib.sha256(
                git_bytes(boat, V026, "data/openfoam-cfd-metrics.json")
            ).hexdigest(),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in (
        "boat",
        "source",
        "second_finished",
        "retained",
        "new_evidence_dir",
        "github_assets_json",
        "redrawn_plate",
    ):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    args.new_evidence_dir.mkdir(parents=True, exist_ok=False)
    result = controls(
        args.boat,
        args.source,
        args.second_finished,
        args.retained,
        args.new_evidence_dir,
        args.github_assets_json,
        args.redrawn_plate,
    )
    (args.new_evidence_dir / "historical.json").write_text(json.dumps(result, indent=2) + "\n")
