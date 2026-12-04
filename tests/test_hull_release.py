import hashlib
import json
from pathlib import Path
import shutil
from zipfile import ZipFile

import pytest

from kayakgen.services import hull_release as release
from kayakgen.services.hull_release_archive import digest, write_archive
from kayakgen.services.hull_release_inputs import ReleaseSpec, write_json
from kayakgen.services.identity import record_hash


EXAMPLE = Path(__file__).resolve().parents[1] / "docs/examples/hull-release/release.json"


def edit_spec(tmp_path, **updates):
    data = json.loads(EXAMPLE.read_bytes())
    for field in ("design", "baseline", "tooling", "laminate", "license"):
        data[field]["path"] = str((EXAMPLE.parent / data[field]["path"]).resolve())
    data["verification"]["root"] = str(EXAMPLE.parent / data["verification"]["root"])
    data.update(updates)
    location = tmp_path / "input.json"
    write_json(location, data)
    return location


@pytest.fixture(scope="module")
def staged(tmp_path_factory):
    out = tmp_path_factory.mktemp("release") / "out"
    result = release.stage_hull_release(EXAMPLE, out)
    assert not result["numerical_reused"]
    return out, result


def test_staged_bundle_rebuild_and_standalone_archive(staged, tmp_path):
    out, first = staged
    folder = out / "revisions" / first["revision"]
    rebuilt = release.stage_hull_release(folder / "release.json", tmp_path / "fresh")
    assert first["revision"] == rebuilt["revision"]
    assert first["archive_sha256"] == rebuilt["archive_sha256"]
    report = release.verify_hull_release(Path(first["archive"]))
    assert report["numerical_replay"] == "reproduced"
    assert report["revision"] == first["revision"]
    assert report["claims"]["qualification"] == "fixture_only"
    assert not report["claims"]["fabrication_qualified"]
    trim = report["claims"]["trim_state"]
    assert trim["shell_state"] == "finished_trimmed_shell" and trim["postcure_opening_area_m2"] > 0
    assert report["claims"]["construction_load_feedback"]["requires_comparison_reverification"]


def test_plot_only_uses_verified_numerics_and_solver_edits_invalidate(
    staged, tmp_path, monkeypatch
):
    # Start each test from an intact, already verified immutable revision.
    prior, first = staged
    out = tmp_path / "out"
    shutil.copytree(prior, out)
    changed = edit_spec(tmp_path, drawing_units="mm")
    with monkeypatch.context() as m:

        def unexpected(*args):
            pytest.fail("plot revision reran an unchanged hydrostatics calculation")

        m.setattr(release.numerical, "calculate", unexpected)
        plotted = release.stage_hull_release(changed, out)
    assert plotted["numerical_reused"] and plotted["construction_reused"]
    assert plotted["revision"] != first["revision"]
    assert "5200.0 mm" in (Path(plotted["archive"]).parent / "plate.svg").read_text()
    previous = release.numerical.hydrostatics.evaluate

    def new_algorithm(*args, **kwargs):
        result = previous(*args, **kwargs)
        return result.model_copy(update={"Cp_actual": result.Cp_actual + 0.025})

    monkeypatch.setattr(release.numerical.hydrostatics, "evaluate", new_algorithm)
    modified = release.stage_hull_release(changed, out)
    assert not modified["numerical_reused"]
    before = json.loads((Path(plotted["archive"]).parent / "hydrostatics.json").read_bytes())
    after = json.loads((Path(modified["archive"]).parent / "hydrostatics.json").read_bytes())
    assert after["design"]["Cp_actual"] == pytest.approx(before["design"]["Cp_actual"] + 0.025)
    assert after["case_sha256"] != before["case_sha256"]


def test_mesh_and_settings_change_identity(staged, monkeypatch):
    from kayakgen.services import build_export
    from kayakgen.services.hull_release_inputs import selection

    root = Path(staged[1]["archive"]).parent
    spec = ReleaseSpec.model_validate_json((root / "release.json").read_bytes())
    hull, baseline, _, scope = selection(root, spec)
    case = release.numerical.hydrostatic_case(hull, baseline, spec.stations, scope)
    finer = release.numerical.hydrostatic_case(hull, baseline, spec.stations + 2, scope)
    assert case["design"]["vertices_sha256"] != finer["design"]["vertices_sha256"]
    assert record_hash(case) != record_hash(finer)
    key = release.construction_key(case, root, spec)
    monkeypatch.setattr(build_export, "KAYAKGEN_VERSION", "different-writer-edition")
    assert release.construction_key(case, root, spec) != key


def test_failed_restage_and_mismatched_selection_preserve_current(staged, tmp_path, monkeypatch):
    prior, first = staged
    out = tmp_path / "out"
    shutil.copytree(prior, out)
    pointer = (out / "current.json").read_bytes()
    p = edit_spec(tmp_path)
    data = json.loads(p.read_bytes())
    data["design"] = data["baseline"]
    write_json(p, data)
    with pytest.raises(ValueError, match="identity mismatch"):
        release.stage_hull_release(p, out)
    with monkeypatch.context() as m:

        def failed(*args, **kwargs):
            raise RuntimeError("simulated CAD writer interruption")

        m.setattr(release, "deterministic_build_export", failed)
        with pytest.raises(RuntimeError, match="CAD writer"):
            release.stage_hull_release(edit_spec(tmp_path, stations=13), out)
    assert (out / "current.json").read_bytes() == pointer
    assert len(list((out / "failures").glob("*/failure.json"))) == 2
    assert release.verify_hull_release(out)["revision"] == first["revision"]


def test_resealed_wrong_plate_and_missing_tool_part_fail(staged, tmp_path):
    from kayakgen.services.hull_release_archive import inventory

    folder = Path(staged[1]["archive"]).parent
    root = tmp_path / "bad"
    shutil.copytree(folder, root)

    def reseal():
        old = json.loads((root / "manifest.json").read_bytes())
        (root / "manifest.json").unlink()
        (root / "hull-release.zip").unlink()
        old["files"] = inventory(root)
        write_json(root / "manifest.json", old)
        write_archive(root, set(old["files"]) | {"manifest.json"})

    (root / "plate.svg").write_text(
        (root / "plate.svg").read_text().replace("fixture-r1", "fixture-r0")
    )
    reseal()
    with pytest.raises(ValueError, match="stale or mislabeled"):
        release.verify_hull_release(root)
    shutil.copyfile(folder / "plate.svg", root / "plate.svg")
    (next((root / "tool").glob("*.stl"))).unlink()
    reseal()
    with pytest.raises(ValueError, match="member inventory"):
        release.verify_hull_release(root)


def test_archive_hygiene_and_source_private_identifier(staged, tmp_path):
    _, result = staged
    broken = tmp_path / "private.zip"
    with ZipFile(result["archive"]) as z, ZipFile(broken, "w") as output:
        for entry in z.infolist():
            if entry.filename == "plate.svg":
                entry.comment = b"private owner"
            output.writestr(entry, z.read(entry.filename))
    with pytest.raises(ValueError, match="archive header"):
        release.verify_hull_release(broken)
    shutil.copyfile(result["archive"], broken)
    with broken.open("ab") as stream:
        stream.write(b"private notes in trailing ZIP data")
    with pytest.raises(ValueError, match="archive header or trailing"):
        release.verify_hull_release(broken)
    from kayakgen.services.hull_release_archive import inspect_content

    path = tmp_path / "test.svg"
    path.write_text("<svg><text>/home/private/notes</text></svg>")
    with pytest.raises(ValueError, match="private path"):
        inspect_content("plate.svg", path, [])
    path.write_text("<svg><text>PRIVATELOGIN</text></svg>")
    with pytest.raises(ValueError, match="private identifier"):
        inspect_content("plate.svg", path, [hashlib.sha256(b"privatelogin").hexdigest()])


def test_trim_and_class_profiles_must_match(staged, tmp_path):
    out, _ = staged
    with pytest.raises(ValueError, match="closed shell conflicts"):
        release.stage_hull_release(
            edit_spec(tmp_path, shell_state="finished_closed_shell"), tmp_path / "badtrim"
        )
    spec = json.loads(edit_spec(tmp_path).read_bytes())
    profile = json.loads(Path(spec["tooling"]["path"]).read_bytes())
    profile["brief_sha256"] = "1" * 64
    alternative = tmp_path / "different.json"
    write_json(alternative, profile)
    spec["tooling"] = {"path": str(alternative), "sha256": digest(alternative)}
    changed = tmp_path / "input.json"
    write_json(changed, spec)
    with pytest.raises(ValueError, match="class brief|digital gate"):
        release.stage_hull_release(changed, tmp_path / "badbrief")
    assert (out / "current.json").is_file()
