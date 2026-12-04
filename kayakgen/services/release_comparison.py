"""Compare payload membership and content across independent release builds."""

from __future__ import annotations

import hashlib
import json
import re
import tarfile
import zipfile
from pathlib import Path, PurePosixPath


def _dxf_content(data: bytes) -> str:
    """Preserve drawing tags, normalizing known ASCII DXF writer metadata only."""
    lines = data.decode("utf-8").splitlines()
    if len(lines) % 2:
        raise ValueError("incomplete ASCII DXF tag")
    tags = [(int(lines[i]), lines[i + 1]) for i in range(0, len(lines), 2)]
    records = []
    for tag in tags:
        if tag[0] == 0 or not records:
            records.append([])
        records[-1].append(tag)
    if not records or records[-1] != [(0, "EOF")]:
        raise ValueError("missing ASCII DXF end marker")

    def references(record, keys):
        return {
            value
            for (code, key), (next_code, value) in zip(record, record[1:])
            if code == 3 and key in keys and next_code in (350, 360)
        }

    dictionaries = [r for r in records if r[0] == (0, "DICTIONARY")]
    meta = set().union(*(references(r, {"EZDXF_META"}) for r in dictionaries))
    writers = set().union(
        *(
            references(r, {"CREATED_BY_EZDXF", "WRITTEN_BY_EZDXF"})
            for r in dictionaries
            if any((5, h) in r for h in meta)
        )
    )
    normalized = []
    classes = []
    section = None
    for record in records:
        if record[0] == (0, "SECTION"):
            section = record[1][1] if len(record) > 1 and record[1][0] == 2 else None
        if record[0] == (0, "ENDSEC"):
            if classes:
                normalized.extend(sorted(classes))
                classes = []
            section = None
        if section == "HEADER":
            for i, (field, name) in enumerate(record[:-1]):
                if field != 9:
                    continue
                code, value = record[i + 1]
                if name in {"$TDUPDATE", "$TDUUPDATE", "$TDCREATE", "$TDUCREATE"} and code == 40:
                    float(value)
                    record[i + 1] = (code, "<writer-time>")
                elif (
                    name in {"$FINGERPRINTGUID", "$VERSIONGUID"}
                    and code == 2
                    and re.fullmatch(r"\{[0-9A-Fa-f-]{36}\}", value)
                ):
                    record[i + 1] = (code, "<writer-guid>")
        if (
            section == "OBJECTS"
            and record[0] == (0, "DICTIONARYVAR")
            and any((5, h) in record for h in writers)
        ):
            record = [
                (
                    code,
                    re.sub(r" @ \d{4}-\d\d-\d\dT[\d:.]+[+-]\d\d:\d\d$", " @ <writer-time>", value)
                    if code == 1
                    else value,
                )
                for code, value in record
            ]
        if section == "CLASSES" and record[0] == (0, "CLASS"):
            classes.append(record)
        else:
            normalized.append(record)
    return hashlib.sha256(json.dumps(normalized, separators=(",", ":")).encode()).hexdigest()


def _members(source: Path) -> dict:
    result = {}

    def add(name, stream):
        path = PurePosixPath(name)
        if (
            name != path.as_posix()
            or path.is_absolute()
            or ".." in path.parts
            or "\\" in name
            or name in result
        ):
            raise ValueError(f"ambiguous release member {name!r}")
        with stream:
            if path.suffix.lower() == ".dxf":
                data = stream.read()
                digest = hashlib.sha256(data).hexdigest()
                try:
                    content = _dxf_content(data)
                except (UnicodeError, ValueError):
                    content = None
            else:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
                content = None
        result[name] = (digest, content)

    if source.is_dir():
        for path in sorted(source.rglob("*")):
            if path.is_symlink():
                raise ValueError("release directory contains a link")
            if path.is_file():
                add(path.relative_to(source).as_posix(), path.open("rb"))
    elif zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as archive:
            for member in archive.infolist():
                if (member.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("release ZIP contains a link")
                if not member.is_dir():
                    add(member.filename, archive.open(member))
    elif tarfile.is_tarfile(source):
        with tarfile.open(source) as archive:
            for member in archive:
                if member.isfile():
                    add(member.name, archive.extractfile(member))
                elif not member.isdir():
                    raise ValueError("release tar contains a non-regular payload")
    else:
        raise ValueError("expected a directory, ZIP or tar archive")
    if not result:
        raise ValueError("release has no payload files")
    return result


def compare_release_payloads(reference: Path, candidate: Path) -> dict:
    """Report every added, missing, identical, normalized or differing payload file."""
    original, rebuilt = _members(reference), _members(candidate)
    rows = []
    for name in sorted(original.keys() | rebuilt.keys()):
        left, right = original.get(name), rebuilt.get(name)
        if left is None:
            state = "added"
        elif right is None:
            state = "missing"
        elif left[0] == right[0]:
            state = "identical"
        elif left[1] is not None and left[1] == right[1]:
            state = "equivalent_dxf"
        else:
            state = "changed"
        rows.append(
            {
                "member": name,
                "status": state,
                "reference_sha256": left and left[0],
                "candidate_sha256": right and right[0],
            }
        )
    return {
        "equivalent": all(r["status"] in {"identical", "equivalent_dxf"} for r in rows),
        "members": rows,
    }
