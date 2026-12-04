"""Verify the public payload and deterministic ZIP container, including header metadata."""

import hashlib
import re
import shutil
import stat
import struct
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from kayakgen.services.hull_release_inputs import member


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(root):
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f"unsupported release member {path.name!r}")
        if path.is_file():
            name = member(path.relative_to(root).as_posix())
            result[name] = digest(path)
    return result


_PRIVATE = re.compile(
    rb"(?:/(?:home|Users|root|tmp)/|[a-z]:[\\/]+Users[\\/]|file://|"
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|://[^\s/]+:[^\s/]+@)",
    re.I,
)


def inspect_content(name, path, private):
    # STL payloads are IEEE floats, but the entire 80-byte user-defined header is text.
    with path.open("rb") as stream:
        raw = stream.read(80) if name.lower().endswith(".stl") else stream.read()
    data = name.encode() + b"\n" + raw
    if _PRIVATE.search(data):
        raise ValueError(f"private path or credential marker in {name}")
    if private:
        for token in set(re.findall(rb"[\w-]+", data.lower())):
            if hashlib.sha256(token).hexdigest() in private:
                raise ValueError(f"private identifier in {name}")


def _entry(name):
    info = ZipInfo(member(name), (1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | 0o644) << 16
    info.compress_type = ZIP_DEFLATED
    return info


def write_archive(root, names):
    with ZipFile(root / "hull-release.zip", "x") as archive:
        for name in sorted(names):
            with (root / name).open("rb") as src, archive.open(_entry(name), "w") as out:
                shutil.copyfileobj(src, out)


def read_archive(archive_path, *, extract=None):
    actual = {}
    with ZipFile(archive_path) as archive, archive_path.open("rb") as raw:
        # The ZIP reader permits preambles, extra local-header fields and arbitrary
        # bytes after the end marker. None belong in a public computed release.
        raw.seek(-22, 2)
        end = struct.unpack("<4s4H2LH", raw.read(22))
        if (
            end[0] != b"PK\x05\x06"
            or any((end[1], end[2], end[-1]))
            or end[3] != end[4]
            or end[4] != len(archive.infolist())
            or end[5] + end[6] != raw.tell() - 22
        ):
            raise ValueError("noncanonical archive header or trailing content")
        offset = 0
        if archive.namelist() != sorted(archive.namelist()):
            raise ValueError("noncanonical archive member ordering")
        if archive.comment:
            raise ValueError("unexpected archive comment")
        for info in archive.infolist():
            name = member(info.filename)
            expected = _entry(name)
            raw.seek(offset)
            local = struct.unpack("<4s5H3L2H", raw.read(30))
            if (
                info.header_offset != offset
                or local
                != (
                    b"PK\x03\x04",
                    info.extract_version,
                    0,
                    ZIP_DEFLATED,
                    0,
                    33,
                    info.CRC,
                    info.compress_size,
                    info.file_size,
                    len(name),
                    0,
                )
                or raw.read(len(name)) != name.encode("ascii")
            ):
                raise ValueError(f"noncanonical local archive header: {name}")
            offset = raw.tell() + info.compress_size
            if (
                name in actual
                or info.comment
                or info.extra
                or info.flag_bits
                or any(
                    getattr(info, k) != getattr(expected, k)
                    for k in (
                        "date_time",
                        "create_system",
                        "external_attr",
                        "internal_attr",
                        "compress_type",
                        "create_version",
                        "extract_version",
                        "volume",
                        "reserved",
                    )
                )
            ):
                raise ValueError(f"noncanonical or duplicate archive header: {name}")
            if extract is None:
                with archive.open(info) as stream:
                    actual[name] = hashlib.file_digest(stream, "sha256").hexdigest()
            else:
                dest = extract / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)
                actual[name] = digest(dest)
        if offset != archive.start_dir:
            raise ValueError("unrepresented data before archive directory")
    return actual
