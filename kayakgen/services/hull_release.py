"""Stage and verify one computed composite hull release, using immutable revisions."""

from __future__ import annotations

import html
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import uuid

import numpy as np

from kayakgen.io.stl import write_stl
from kayakgen.services.hull_release_archive import (
    digest,
    inspect_content,
    inventory,
    read_archive,
    write_archive,
)
from kayakgen.services.hull_release_inputs import (
    ReleaseSpec,
    freeze_inputs,
    member,
    selection,
    write_json,
)
from kayakgen.services import hull_release_numerics as numerical
from kayakgen.services.hull_release_geometry import (
    construction_key,
    deterministic_build_export,
    verify_geometry,
)
from kayakgen.services.identity import record_hash


_BUILDER_FILES = {
    "offsets.csv",
    "sections.dxf",
    "station_molds.dxf",
    "keel.svg",
    "waterline.svg",
    "sheer.svg",
    "deck_centreline.svg",
}


def _read(path):
    return json.loads(path.read_bytes())


def _graphics(hull, spec, scope, qualification):
    geometry = hull.to_geometry()
    outline = geometry.waterplane(121)
    xs, ys = np.asarray(outline)[:, 0], np.asarray(outline)[:, 1]
    xs, ys = np.concatenate((xs, xs[::-1])), np.concatenate((ys, -ys[::-1]))
    scale = 680 / hull.length_m
    points = " ".join(
        f"{360 + x * scale:.3f},{116 - y * scale:.3f}" for x, y in zip(xs, ys, strict=True)
    )
    title = html.escape(f"{hull.name} · {spec.edition}")
    units = spec.drawing_units
    length, beam = hull.length_m, hull.beam_oa_m
    dimensions = (
        f"Design length {length:.3f} m · nominal beam {beam:.3f} m"
        if units == "m"
        else f"Design length {1000 * length:.1f} mm · nominal beam {1000 * beam:.1f} mm"
    )
    claim = html.escape(qualification["performance_basis"])
    note = f"Dimensions in {units} · design datum amidships"
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 225">'
        f'<title>{title}</title><rect width="720" height="225" fill="white"/>'
        f'<g font-family="sans-serif" fill="#192e42"><text x="20" y="28" font-size="21">{title}</text>'
        f'<text x="20" y="54">{dimensions}</text>'
        f'<polygon points="{points}" fill="#c3d9df" stroke="#284652"/>'
        f'<text x="20" y="183">Design waterplane · top view</text>'
        f'<text x="20" y="207">{note}</text></g></svg>\n'
    )
    # Orthographic projection of the sampled hull and deck master, with a painter's depth sort.
    yaw, pitch = np.radians([30, 20])
    horizontal = np.array([np.cos(yaw), -np.sin(yaw), 0])
    vertical = np.array([np.sin(yaw) * np.sin(pitch), np.cos(yaw) * np.sin(pitch), np.cos(pitch)])
    depth = np.cross(horizontal, vertical)
    facets = []
    for side, color in [("hull", "#507384"), ("deck", "#b4d5d8")]:
        vertices, faces = geometry.mesh(side, stations=21)
        triangles = np.asarray(vertices)[faces]
        for triangle in triangles:
            pts = " ".join(
                f"{360 + x * scale:.2f},{123 - y * scale:.2f}"
                for x, y in zip(triangle @ horizontal, triangle @ vertical, strict=True)
            )
            facets.append(
                (
                    float(triangle.mean(axis=0) @ depth),
                    f'<polygon points="{pts}" fill="{color}" stroke="{color}" stroke-width=".35"/>',
                )
            )
    preview = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 260"><title>{title}</title>'
        '<rect width="720" height="260" fill="white"/>'
        + "".join(f[1] for f in sorted(facets))
        + '<text x="24" y="240" font-family="sans-serif">Untrimmed hull and deck design master</text></svg>\n'
    )
    page = (
        f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{title}</title>'
        f'<h1>{title}</h1><p>{dimensions}</p><figure><img src="../plate.svg" alt="Design waterplane">'
        f"<figcaption>{note}</figcaption></figure><p>{claim}</p>"
        '<figure><img src="../preview.svg" alt="Untrimmed hull and deck design master"></figure>'
        f"<p>{html.escape(scope['geometry_basis'])}</p>"
        "<ul>"
        + "".join(f"<li>{html.escape(t)}</li>" for t in qualification["outstanding"])
        + "</ul>"
        '<p><a href="../comparison.json">Finalist comparison</a> · '
        '<a href="../tool/manifest.json">Tool inspection</a> · '
        '<a href="../laminate/manifest.json">Laminate, mass and fit</a></p></html>\n'
    )
    return {"plate.svg": svg, "preview.svg": preview, "site/index.html": page}


def _trim_scope(spec, tool, material, tooling, laminate):
    if tool["layout"] != "hull_deck_split":
        raise ValueError("whole-hull profile requires both hull and deck tooling")
    if material.get("cutouts"):
        raise ValueError("section-zone cutouts cannot establish the tool's exact trim contours")
    if spec.shell_state == "finished_closed_shell" and (tool["cockpit"] or tool["inserts"]):
        raise ValueError(
            "finished closed shell conflicts with tool cockpit or insert trim geometry"
        )
    openings = material.get("deck_openings", [])
    if spec.shell_state == "finished_trimmed_shell":
        if (
            not openings
            or laminate.get("postcure_opening_area_m2", 0) <= 0
            or not tooling["files"].get("trim.json")
            or laminate.get("tool_trim_sha256") != tooling["files"]["trim.json"]
        ):
            raise ValueError(
                "finished trimmed shell lacks hull-bound removal for the inspected tool contours"
            )
    elif openings:
        raise ValueError("declared closed or untrimmed shell contains postcure openings")
    return {
        "shell_state": spec.shell_state,
        "deck_openings": openings,
        "postcure_opening_area_m2": laminate.get("postcure_opening_area_m2"),
        "tool_trim_sha256": laminate.get("tool_trim_sha256"),
        "weighing_configuration": material["weighing_configuration"],
        "cockpit_trim": tool["cockpit"],
        "insert_marks": tool["inserts"],
        "cockpit_rim_allowance_m": tool["cockpit_rim_allowance_m"],
        "seam_trim_allowance_m": tool["seam_trim_allowance_m"],
        "laminate_cutouts": material.get("cutouts", []),
    }


def _submanifest(root, spec, hull, scope):
    tooling, laminate = _read(root / "tool/manifest.json"), _read(root / "laminate/manifest.json")
    for name, data, profile in [
        ("tool", tooling, spec.tooling),
        ("laminate", laminate, spec.laminate),
    ]:
        if (data["hull_design_hash"], data["profile_sha256"]) != (
            hull.design_hash(),
            profile.sha256,
        ):
            raise ValueError(f"{name} references another hull or profile")
        actual = inventory(root / name)
        del actual["manifest.json"]
        if data["files"] != actual or not actual:
            raise ValueError(f"{name} member inventory differs")
    if (
        tooling.get("inspection_status") != "passed"
        or laminate["status"] != "go"
        or laminate.get("holds")
    ):
        raise ValueError("tool inspection or laminate digital gate held")
    if laminate["tool_manifest_sha256"] != digest(root / "tool/manifest.json"):
        raise ValueError("laminate refers to a different tool")
    tool_input = _read(root / spec.tooling.path)
    material_input = _read(root / spec.laminate.path)
    trim_state = _trim_scope(spec, tool_input, material_input, tooling, laminate)
    if (
        tool_input["brief_sha256"] != scope["brief_sha256"]
        or tooling.get("brief_sha256") != scope["brief_sha256"]
        or tool_input["brief_revision"] != scope["brief_revision"]
        or material_input["brief_revision"] != scope["brief_revision"]
        or material_input["brief_sha256"] != scope["brief_sha256"]
    ):
        raise ValueError("construction profile differs from the finalist class brief")
    from kayakgen.eval.contract import LoadCase

    approved = LoadCase.model_validate(material_input["operating_load_case"])
    if approved.model_dump(mode="json") != scope["load"]:
        raise ValueError("construction operating load differs from the finalist verification load")
    feedback = laminate["load_feedback"]
    if not isinstance(feedback, dict) or not feedback:
        raise ValueError("missing construction mass and centre of gravity feedback")
    pending = [
        "Hydrodynamic performance is limited to the finalist's model, load and comparison conditions.",
    ]
    physical = laminate["physical"]
    for record, label in (
        ("tool_inspection", "Physical tool inspection"),
        ("demolding_trial", "Demolding trial"),
        ("coupon_or_component_test", "Coupon or component test"),
        ("weigh_in", "Finished weigh-in"),
    ):
        if record not in physical["recorded"]:
            pending.append(f"{label} remains outstanding.")
    if laminate["structural"]["status"] != "reviewed_cases_pass":
        pending.append("Strength under operating loads requires independent structural evidence.")
    pending.append("Physical fit requires a trial with the intended paddler and equipment.")
    if spec.shell_state == "untrimmed_preform":
        pending.append(
            "Material mass, interior and fit are for the untrimmed shell. Recheck the installed mass, fit and centre of gravity after seam, cockpit and insert trimming."
        )
    if scope["qualification"] == "historical_v18":
        pending.append(
            "The historical comparison gives total load only. The declared construction load requires fresh qualification."
        )
        pending.append(
            "Kayak 10.9 boat-specific sculpted stems and historical CAD are outside this generated exterior."
        )
    if scope["qualification"] == "fixture_only":
        pending.append("Synthetic reference measurements qualify only the worked fixture.")
    if feedback.get("requires_comparison_reverification", True):
        pending.append(
            "Construction load feedback requires independent re-verification before transferring the finalist verdict."
        )
    return {
        "performance_basis": scope["conditions"],
        "outer_master": "The hull and deck STL files describe the untrimmed design master. The tool trim tracks and laminate sections define the installed openings.",
        "physical": physical,
        "structural": laminate["structural"],
        "trim_state": trim_state,
        "qualification": scope["qualification"],
        "geometry_basis": scope["geometry_basis"],
        "construction_load_feedback": feedback,
        "outstanding": pending,
        "fabrication_qualified": False,
        "profile_scope": {
            "performance": "Only the selected finalist comparison and native design-waterline hydrostatics are included.",
            "cad": "Native design sections, offsets, tool assembly and split solids are included. A boat-specific parametric CAD master requires its original construction history.",
            "operating_load": "The constructed mass and longitudinal centre of gravity are calculated. Sea trials and an updated finalist comparison require separate records.",
        },
    }


def _build(root, spec, previous):
    from kayakgen.services.female_tool import build_female_tool
    from kayakgen.services.laminate import build_laminate

    hull, baseline, report, scope = selection(root, spec)
    write_json(root / "comparison.json", report)
    write_json(root / "class-and-load.json", scope)
    case = numerical.hydrostatic_case(hull, baseline, spec.stations, scope)
    construction = construction_key(case, root, spec)
    cached_geometry = (
        previous is not None
        and _read(previous / "manifest.json")["construction_key"] == construction
    )
    if cached_geometry:
        for directory in ("outer", "builder", "tool", "laminate"):
            shutil.copytree(previous / directory, root / directory)
    else:
        (root / "outer").mkdir()
        for part in ("hull", "deck"):
            write_stl(hull, part, root / "outer" / f"{part}.stl")
        deterministic_build_export(hull, root / "builder", spec.stations)
        build_female_tool(hull, root / spec.tooling.path, root / "tool")
        build_laminate(
            hull,
            root / spec.laminate.path,
            root / "laminate",
            tool_manifest=root / "tool/manifest.json",
        )
    claims = _submanifest(root, spec, hull, scope)
    write_json(root / "claims.json", claims)
    (root / "site").mkdir()
    for name, contents in _graphics(hull, spec, scope, claims).items():
        (root / name).write_text(contents, encoding="utf-8")
    write_json(root / "hydrostatic-case.json", case)
    reused = previous is not None and _read(previous / "hydrostatic-case.json") == case
    if reused:
        shutil.copyfile(previous / "hydrostatics.json", root / "hydrostatics.json")
    else:
        write_json(root / "hydrostatics.json", numerical.calculate(case, hull, baseline))
    files = inventory(root)
    for name in files:
        inspect_content(name, root / name, spec.private_identifier_sha256)
    manifest = dict(
        schema_version="computed-hull-release/1",
        edition=spec.edition,
        profile=spec.profile,
        entrant=spec.verification.entrant,
        design=hull.design_hash(),
        baseline=baseline.design_hash(),
        brief_sha256=scope["brief_sha256"],
        numerical_case_sha256=record_hash(case),
        construction_key=construction,
        files=files,
    )
    write_json(root / "manifest.json", manifest)
    write_archive(root, set(files) | {"manifest.json"})
    return reused, cached_geometry


def _checks(root, manifest, *, archive=None, deep=False):
    files = inventory(root)
    actual_manifest = files.pop("manifest.json")
    files.pop("hull-release.zip", None)
    fields = {
        "schema_version",
        "edition",
        "profile",
        "entrant",
        "design",
        "baseline",
        "brief_sha256",
        "numerical_case_sha256",
        "construction_key",
        "files",
    }
    if (
        set(manifest) != fields
        or manifest["schema_version"] != "computed-hull-release/1"
        or files != manifest["files"]
    ):
        raise ValueError("hull release file inventory or digest mismatch")
    archived = archive if archive is not None else read_archive(root / "hull-release.zip")
    if archived != {**files, "manifest.json": actual_manifest}:
        raise ValueError("archive members or contents differ from the staged release")
    spec = ReleaseSpec.model_validate_json((root / "release.json").read_bytes())
    inspect_content("manifest.json", root / "manifest.json", spec.private_identifier_sha256)
    # Packaged inputs name canonical locations. They may never reach outside a fetched bundle.
    required = {
        "design": "design.hull.json",
        "baseline": "baseline.hull.json",
        "tooling": "tool-profile.json",
        "laminate": "laminate/profile.json",
        "license": "LICENSE.txt",
    }
    if spec.construction_brief:
        required["construction_brief"] = "construction-brief.json"
    if {k: getattr(spec, k).path for k in required} != {
        k: f"inputs/{v}" for k, v in required.items()
    }:
        raise ValueError("noncanonical release input locations")
    if spec.verification.root != "evidence":
        raise ValueError("noncanonical finalist evidence root")
    member(spec.verification.contract.path)
    from kayakgen.services.hull_release_inputs import _copy_finalist

    with TemporaryDirectory() as temp:
        _copy_finalist(spec.verification, root, Path(temp))
        if inventory(Path(temp)) != inventory(root / "evidence"):
            raise ValueError("unexpected or missing finalist source")
    for name in files:
        inspect_content(name, root / name, spec.private_identifier_sha256)
    hull, baseline, report, scope = selection(root, spec)
    for ref in (spec.tooling, spec.laminate, spec.license):
        ref.read(root)
    if (
        manifest["design"],
        manifest["baseline"],
        manifest["edition"],
        manifest["profile"],
        manifest["entrant"],
        manifest["brief_sha256"],
    ) != (
        hull.design_hash(),
        baseline.design_hash(),
        spec.edition,
        spec.profile,
        spec.verification.entrant,
        scope["brief_sha256"],
    ):
        raise ValueError("release labels or physical identities differ from selection")
    if _read(root / "comparison.json") != report or _read(root / "class-and-load.json") != scope:
        raise ValueError(
            "release comparison, class or operating context differs from verified evidence"
        )
    builder = _read(root / "builder/manifest.json")
    built = {x["path"]: x["sha256"] for x in builder["artifacts"]}
    if (
        builder["hull_sha256"] != hull.record_hash()
        or builder["n_stations"] != spec.stations
        or built.keys() != _BUILDER_FILES
        or len(builder["artifacts"]) != len(built)
        or any(
            (root / "builder" / a["path"]).stat().st_size != a["bytes"]
            for a in builder["artifacts"]
        )
        or {k: v for k, v in inventory(root / "builder").items() if k != "manifest.json"} != built
    ):
        raise ValueError("builder sections or geometry bindings differ")
    for role in ("hull", "deck"):
        with (root / "outer" / f"{role}.stl").open("rb") as f:
            if f.read(80).rstrip() != f"sha256:{hull.record_hash()} m {role}".encode():
                raise ValueError("outer geometry uses another source or unit")
    claims = _submanifest(root, spec, hull, scope)
    if claims != _read(root / "claims.json"):
        raise ValueError("release claim scope differs from its construction evidence")
    for name, expected in _graphics(hull, spec, scope, claims).items():
        if (root / name).read_text(encoding="utf-8") != expected:
            raise ValueError(f"stale or mislabeled rendered output: {name}")
    case = _read(root / "hydrostatic-case.json")
    result = _read(root / "hydrostatics.json")
    if (
        record_hash(case) != manifest["numerical_case_sha256"]
        or result["case_sha256"] != record_hash(case)
        or case["design"]["design"] != hull.design_hash()
        or case["baseline"]["design"] != baseline.design_hash()
        or case["load"] != scope["load"]
        or case["brief_sha256"] != scope["brief_sha256"]
        or case["stations"] != spec.stations
    ):
        raise ValueError("stale numerical case or result")
    from kayakgen.services.hull_release_inputs import material_evidence

    evidence_files = material_evidence(
        _read(root / spec.laminate.path), (root / spec.laminate.path).parent
    )
    for name in ("inputs", "outer", "site"):
        expected = {
            "inputs": set(required.values()) | {"laminate/" + p for p in evidence_files},
            "outer": {"hull.stl", "deck.stl"},
            "site": {"index.html"},
        }[name]
        if set(inventory(root / name)) != expected:
            raise ValueError(f"unexpected release members under {name}")
    top = {p.name for p in root.iterdir()} - {"hull-release.zip"}
    if top != {
        "inputs",
        "release.json",
        "evidence",
        "comparison.json",
        "class-and-load.json",
        "outer",
        "builder",
        "tool",
        "laminate",
        "claims.json",
        "plate.svg",
        "preview.svg",
        "site",
        "hydrostatic-case.json",
        "hydrostatics.json",
        "manifest.json",
    }:
        raise ValueError("unexpected or missing release payload")
    replay = "verified stored output"
    if deep:
        verify_geometry(root, hull, spec)
        current_case = numerical.hydrostatic_case(hull, baseline, spec.stations, scope)
        if any(current_case[k] != case.get(k) for k in ("design", "baseline", "pose", "method")):
            raise ValueError("stored numerical mesh, method or pose differs from the release hulls")
        if current_case == case:
            if construction_key(case, root, spec) != manifest["construction_key"]:
                raise ValueError("construction software or input identity differs")
            if numerical.calculate(case, hull, baseline) != result:
                raise ValueError("native solver replay differs from staged numerical evidence")
            replay = "reproduced"
        else:
            raise ValueError(
                "installed numerical identity differs from release; restage to reproduce"
            )
    return {
        "status": "verified",
        "revision": actual_manifest,
        "numerical_replay": replay,
        "edition": spec.edition,
        "design": manifest["design"],
        "files": len(files),
        "claims": claims,
    }


def _current(out):
    pointer = _read(out / "current.json")
    revision = pointer["revision"]
    if (
        not isinstance(revision, str)
        or len(revision) != 64
        or any(c not in "0123456789abcdef" for c in revision)
    ):
        raise ValueError("invalid release revision")
    folder = out / "revisions" / revision
    if (
        folder.is_symlink()
        or digest(folder / "manifest.json") != revision
        or digest(folder / "hull-release.zip") != pointer["archive_sha256"]
    ):
        raise ValueError("published revision differs from pointer")
    return folder


def verify_hull_release(out: Path) -> dict:
    """Verify a release directory, one immutable revision, or a downloaded ZIP."""
    out = Path(out)
    if out.is_file():
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            archive = read_archive(out, extract=folder)
            return _checks(folder, _read(folder / "manifest.json"), archive=archive, deep=True)
    if (out / "current.json").exists():
        out = _current(out)
    return _checks(out, _read(out / "manifest.json"), deep=True)


def stage_hull_release(spec: Path, out: Path) -> dict:
    """Generate, verify and atomically select a complete local release revision."""
    spec, out = Path(spec).resolve(), Path(out).absolute()
    if out.is_symlink():
        raise ValueError("release destination is a symlink")
    out.mkdir(parents=True, exist_ok=True)
    if any(
        p.name not in {"current.json", "revisions", "failures"}
        and not p.name.startswith(".stage-")
        or p.is_symlink()
        for p in out.iterdir()
    ):
        raise ValueError("destination contains unrelated files or symlinks")
    previous = _current(out) if (out / "current.json").exists() else None
    if previous:
        _checks(previous, _read(previous / "manifest.json"))
    staging = out / f".stage-{uuid.uuid4().hex}"
    staging.mkdir()
    try:
        spec_record = freeze_inputs(spec, staging)
        reused, geometry_reused = _build(staging, spec_record, previous)
        verified = _checks(staging, _read(staging / "manifest.json"))
        revisions = out / "revisions"
        revisions.mkdir(exist_ok=True)
        final = revisions / verified["revision"]
        try:
            staging.rename(final)
        except OSError:
            if not final.is_dir() or final.is_symlink():
                raise
            if _checks(final, _read(final / "manifest.json"))["revision"] != verified["revision"]:
                raise ValueError("existing immutable release revision differs")
            shutil.rmtree(staging)
        pointer = {
            "revision": verified["revision"],
            "archive_sha256": digest(final / "hull-release.zip"),
        }
        # UUID temporary names support independent threads and separate processes.
        temporary = out / f".stage-{uuid.uuid4().hex}"
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(pointer, sort_keys=True) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, out / "current.json")
        finally:
            temporary.unlink(missing_ok=True)
        return {
            **verified,
            "archive_sha256": pointer["archive_sha256"],
            "numerical_reused": reused,
            "construction_reused": geometry_reused,
            "archive": str(final / "hull-release.zip"),
        }
    except Exception as exc:
        if staging.exists():
            failures = out / "failures"
            failures.mkdir(exist_ok=True)
            write_json(staging / "failure.json", {"error": str(exc), "type": type(exc).__name__})
            staging.rename(failures / staging.name.removeprefix(".stage-"))
        raise
