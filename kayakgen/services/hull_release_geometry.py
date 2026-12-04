"""Compare regenerated hull files and normalize volatile CAD writer metadata."""

import hashlib
import importlib
import json
import re
import uuid
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from kayakgen.io.stl import write_stl
from kayakgen.services.build_export import BuildExportSpec, write_build_export
from kayakgen.services.hull_release_archive import digest, inventory
from kayakgen.services.identity import record_hash


def dxf_signature(path):
    import ezdxf
    from ezdxf.lldxf.tagwriter import TagCollector

    doc = ezdxf.readfile(path)
    h = hashlib.sha256()
    for value in (
        doc.units,
        sorted(doc.header.custom_vars),
        sorted(layer.dxf.name for layer in doc.layers),
    ):
        h.update(repr(value).encode())
    for entity in doc.modelspace():
        collector = TagCollector()
        entity.export_dxf(collector)
        for tag in collector.tags:
            if tag.code not in {5, 330}:  # generated entity/owner handles
                h.update(repr((tag.code, tag.value)).encode())
    return h.hexdigest()


def deterministic_build_export(hull, folder, stations):
    """Normalize only the writer clock and document GUIDs in these ASCII exports."""
    manifest_path = write_build_export(hull, folder, spec=BuildExportSpec(n_stations=stations))
    manifest = json.loads(manifest_path.read_bytes())
    for artifact in manifest["artifacts"]:
        path = folder / artifact["path"]
        if path.suffix != ".dxf":
            continue
        before = dxf_signature(path)
        lines = path.read_text(encoding="utf-8").splitlines()
        for i in range(0, len(lines) - 1, 2):
            code, value = lines[i].strip(), lines[i + 1]
            if code == "9" and value in {"$TDCREATE", "$TDUPDATE", "$TDUCREATE", "$TDUUPDATE"}:
                lines[i + 3] = "2451544.5"
            elif code == "9" and value in {"$FINGERPRINTGUID", "$VERSIONGUID"}:
                public_id = uuid.uuid5(uuid.NAMESPACE_OID, f"{hull.record_hash()}/{before}/{value}")
                lines[i + 3] = "{" + str(public_id).upper() + "}"
            elif code == "1" and re.fullmatch(r"[0-9.]+ @ [0-9-]+T[0-9:.+Z-]+", value):
                lines[i + 1] = value.split(" @ ")[0] + " @ 2000-01-01T00:00:00+00:00"
        # ezdxf registers classes from sets. CLASS record order has no drawing semantics.
        tags = list(zip(lines[::2], lines[1::2], strict=True))
        records = []
        for tag in tags:
            if tag[0].strip() == "0" or not records:
                records.append([])
            records[-1].append(tag)
        classes = [r for r in records if r[0][1] == "CLASS"]
        ordered = iter(sorted(classes))
        lines = [
            line
            for record in records
            for tag in (next(ordered) if record[0][1] == "CLASS" else record)
            for line in tag
        ]
        path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
        if dxf_signature(path) != before:
            raise ValueError(f"CAD normalization changed drawing geometry: {path.name}")
        artifact.update(bytes=path.stat().st_size, sha256=digest(path))
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def construction_key(case, root, spec):
    modules = (
        "female_tool",
        "female_tool_sections",
        "female_tool_assembly",
        "cavity_segments",
        "construction_survey",
        "laminate",
        "laminate_geometry",
        "laminate_profile",
        "build_export",
        "hull_release_geometry",
    )
    sources = {
        name: digest(Path(importlib.import_module(f"kayakgen.services.{name}").__file__))
        for name in modules
    }
    from kayakgen import eval as evaluation

    from kayakgen import io
    from kayakgen.services import build_export

    for file in Path(io.__file__).parent.rglob("*.py"):
        sources[f"io/{file.relative_to(Path(io.__file__).parent).as_posix()}"] = digest(file)
    for file in Path(evaluation.__file__).parent.rglob("*.py"):
        sources[f"eval/{file.relative_to(Path(evaluation.__file__).parent).as_posix()}"] = digest(
            file
        )
    return record_hash(
        {
            "hydrostatic_case": case,
            "builder_writer_version": build_export.KAYAKGEN_VERSION,
            "tool": spec.tooling.sha256,
            "laminate": spec.laminate.sha256,
            "hull_record": spec.design.sha256,
            "laminate_sources": inventory((root / spec.laminate.path).parent),
            "sources": sources,
            "libraries": {p: version(p) for p in ("ezdxf", "numpy-stl", "pydantic")},
        }
    )


def verify_geometry(root, hull, spec):
    from kayakgen.services.female_tool import verify_female_tool
    from kayakgen.services.laminate import build_laminate

    verify_female_tool(hull, root / spec.tooling.path, root / "tool")
    with TemporaryDirectory() as temporary:
        scratch = Path(temporary)
        build_laminate(
            hull,
            root / spec.laminate.path,
            scratch / "laminate",
            tool_manifest=root / "tool/manifest.json",
        )
        if inventory(root / "laminate") != inventory(scratch / "laminate"):
            raise ValueError(
                "regenerated laminate, installed mass, inner sections or evidence differ"
            )
        deterministic_build_export(hull, scratch / "builder", spec.stations)
        if inventory(scratch / "builder") != inventory(root / "builder"):
            raise ValueError("regenerated builder geometry or drawing properties differ")
        for role in ("hull", "deck"):
            out = scratch / f"{role}.stl"
            write_stl(hull, role, out)
            if digest(out) != digest(root / "outer" / out.name):
                raise ValueError(f"regenerated outer geometry differs: {role}")
