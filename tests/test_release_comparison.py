import json
import tarfile
from pathlib import Path
from zipfile import ZipFile

import pytest
from typer.testing import CliRunner

from kayakgen.cli.main import app
from kayakgen.services.release_comparison import compare_release_payloads


def write_zip(path, members):
    with ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)


def test_zip_vs_tar_checks_every_member(tmp_path):
    a, b = tmp_path / "base.zip", tmp_path / "new.tar.gz"
    write_zip(a, {"same.txt": b"same", "changed.csv": b"-0.01", "gone": b""})
    with tarfile.open(b, "w:gz") as archive:
        for name, text in {"same.txt": "same", "changed.csv": "0.01", "added": "new"}.items():
            path = tmp_path / name
            path.write_text(text)
            archive.add(path, arcname=name)
    run = CliRunner().invoke(
        app, ["hull-release", "compare", str(a), str(b)], catch_exceptions=False
    )
    assert run.exit_code == 0
    report = json.loads(run.output)
    assert not report["equivalent"]
    assert {r["member"]: r["status"] for r in report["members"]} == {
        "changed.csv": "changed",
        "same.txt": "identical",
        "added": "added",
        "gone": "missing",
    }


def test_dxf_writer_time_preserves_geometry_units_and_drawing_text(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")

    left, right = tmp_path / "left", tmp_path / "right"
    left.mkdir()
    right.mkdir()

    def draw(path: Path, y: float, label: str, units: int = 6):
        doc = ezdxf.new("R2010", units=units)
        doc.modelspace().add_line((1, y), (2, 3))
        doc.modelspace().add_text(label)
        doc.saveas(path / "section.dxf")

    draw(left, 1, "frame at t=0")
    draw(right, 1, "frame at t=0")
    assert compare_release_payloads(left, right)["members"][0]["status"] == "equivalent_dxf"
    for y, text, units in [(-1, "frame at t=0", 6), (1, "frame at t=1", 6), (1, "frame at t=0", 4)]:
        draw(right, y, text, units)
        assert not compare_release_payloads(left, right)["equivalent"]


def test_reject_ambiguous_archive_member(tmp_path):
    file = tmp_path / "bad.zip"
    write_zip(file, {"../bad": b"content"})
    with pytest.raises(ValueError, match="ambiguous"):
        compare_release_payloads(file, file)
