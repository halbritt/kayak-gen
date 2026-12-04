"""Portable multi-object 3MF assembly in physical millimetres."""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import numpy as np
from stl import mesh


MODEL = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
TYPES = b"""<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
</Types>"""
RELS = b"""<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Target="/3D/3dmodel.model" Id="rModel" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>"""


def _triangles_mm(path):
    return mesh.Mesh.from_file(str(path)).vectors.astype(float) * 1000


def write_assembly(out: Path, parts: list[dict]) -> None:
    model = ET.Element("model", {"xmlns": MODEL, "xml:lang": "en-US", "unit": "millimeter"})
    resources = ET.SubElement(model, "resources")
    build = ET.SubElement(model, "build")
    for i, part in enumerate(parts, 1):
        obj = ET.SubElement(
            resources,
            "object",
            id=str(i),
            type="model",
            name=part["file"],
            partnumber=part["sha256"],
        )
        data = ET.SubElement(obj, "mesh")
        points, index = np.unique(
            _triangles_mm(out / part["file"]).reshape(-1, 3), axis=0, return_inverse=True
        )
        vertices = ET.SubElement(data, "vertices")
        for x, y, z in points:
            ET.SubElement(vertices, "vertex", x=str(float(x)), y=str(float(y)), z=str(float(z)))
        faces = ET.SubElement(data, "triangles")
        for a, b, c in index.reshape(-1, 3):
            ET.SubElement(faces, "triangle", v1=str(a), v2=str(b), v3=str(c))
        ET.SubElement(build, "item", objectid=str(i))
    contents = ET.tostring(model, encoding="utf-8", xml_declaration=True)
    path = out / "assembly.3mf"
    with ZipFile(path, "w") as package:
        for name, payload in [
            ("[Content_Types].xml", TYPES),
            ("_rels/.rels", RELS),
            ("3D/3dmodel.model", contents),
        ]:
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.compress_type = ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            package.writestr(entry, payload)
    inspect_assembly(path, parts)


def inspect_assembly(path, parts):
    with ZipFile(path) as package:
        model = ET.fromstring(package.read("3D/3dmodel.model"))
    ns = {"": MODEL}
    objects = model.findall("resources/object", ns)
    ids = [str(i) for i in range(1, len(parts) + 1)]
    if (
        model.get("unit") != "millimeter"
        or [item.attrib for item in model.findall("build/item", ns)]
        != [{"objectid": i} for i in ids]
        or len(objects) != len(parts)
    ):
        raise ValueError("3MF assembly units, membership or placement differ")
    for obj, part, ident in zip(objects, parts, ids):
        if (obj.get("name"), obj.get("partnumber"), obj.get("id")) != (
            part["file"],
            part["sha256"],
            ident,
        ):
            raise ValueError("3MF part identity differs from inspected solid")
        vertices = np.array(
            [
                [float(v.attrib[k]) for k in ("x", "y", "z")]
                for v in obj.findall("mesh/vertices/vertex", ns)
            ]
        )
        faces = np.array(
            [
                [int(t.attrib[k]) for k in ("v1", "v2", "v3")]
                for t in obj.findall("mesh/triangles/triangle", ns)
            ]
        )
        if (
            np.any(faces < 0)
            or np.any(faces >= len(vertices))
            or not np.array_equal(vertices[faces], _triangles_mm(path.parent / part["file"]))
        ):
            raise ValueError("3MF part geometry differs from inspected solid")
