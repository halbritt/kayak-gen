"""Create and inspect zero-compensation lower-shell tool segments on a flat bed."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from stl import Mode, mesh


def _grid_triangles(points: np.ndarray) -> np.ndarray:
    a, b = points[:-1, :-1], points[1:, :-1]
    c, d = points[:-1, 1:], points[1:, 1:]
    return np.stack((a, b, c, c, b, d), axis=-2).reshape(-1, 3, 3)


def _tool_triangles(segment: dict, flange_m: float, bed_z_m: float) -> np.ndarray:
    sections = segment["cavity_sections"]
    yz = np.asarray([s["yz_m"] for s in sections])
    # The rim follows the sampled section at each station. Flanges extend outboard.
    left = yz[:, :1] - [flange_m, 0]
    right = yz[:, -1:] + [flange_m, 0]
    upper = np.concatenate((left, yz, right), axis=1)
    xs = np.asarray([s["x_m"] for s in sections])
    top = np.concatenate((np.broadcast_to(xs[:, None, None], (*upper.shape[:2], 1)), upper), axis=2)
    base = top.copy()
    base[:, :, 2] = bed_z_m
    panels = [
        top,
        base[:, ::-1],
        np.stack((base[:, 0], top[:, 0]), axis=1),
        np.stack((top[:, -1], base[:, -1]), axis=1),
        np.stack((top[0], base[0]), axis=1),
        np.stack((base[-1], top[-1]), axis=1),
    ]
    tris = np.concatenate([_grid_triangles(panel) for panel in panels]).astype(np.float32)
    # At collapsed tips or zero-width flanges, a strip can reduce to a triangle or line.
    return tris[np.any(np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]) != 0, axis=1)]


def _inspect(path: Path, segment: dict, envelope: list[float], tolerance: float) -> dict:
    triangles = mesh.Mesh.from_file(str(path)).vectors.astype(float)
    vertices, faces = np.unique(triangles.reshape(-1, 3), axis=0, return_inverse=True)
    faces = faces.reshape(-1, 3)
    edges = np.concatenate((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]))
    _, edge_ids, counts = np.unique(
        np.sort(edges, axis=1), axis=0, return_inverse=True, return_counts=True
    )
    if (counts != 2).any() or len(np.unique(edges, axis=0)) != len(edges):
        raise ValueError("serialized cavity has an open, non-manifold or misoriented edge")
    # A disconnected inclusion can itself be a closed, consistently oriented shell.
    face_pairs = (np.argsort(edge_ids.ravel()) % len(faces)).reshape(-1, 2)
    neighbors = [[] for _ in faces]
    for first, second in face_pairs:
        neighbors[first].append(second)
        neighbors[second].append(first)
    reached = {0}
    pending = [0]
    while pending:
        for neighbor in neighbors[pending.pop()]:
            if neighbor not in reached:
                reached.add(neighbor)
                pending.append(neighbor)
    if len(reached) != len(faces):
        raise ValueError("serialized cavity contains disconnected shells")
    volume = (
        np.einsum("ij,ij->i", triangles[:, 0], np.cross(triangles[:, 1], triangles[:, 2])).sum() / 6
    )
    if volume <= 0:
        raise ValueError("serialized cavity has nonpositive signed volume")
    dims = np.ptp(vertices, axis=0)
    # STL rounding and cavity-section tolerances have separate meanings.
    roundoff = 2 * np.spacing(np.max(np.abs(vertices), axis=0).astype(np.float32))
    if np.any(dims > np.asarray(envelope) + roundoff):
        raise ValueError("serialized cavity exceeds the shop envelope")
    # Compare against the original design sections in metres at every sampled plane.
    # Read station coordinates from STL so missing planes or reversed offsets fail.
    error = 0.0
    xs = np.unique(vertices[:, 0])
    if len(xs) != len(segment["cavity_sections"]):
        raise ValueError("serialized cavity station count differs")
    for x, section in zip(xs, segment["cavity_sections"]):
        points = vertices[vertices[:, 0] == x, 1:]
        yz = np.asarray(section["yz_m"])
        distances = np.linalg.norm(yz[:, None] - points[None, :], axis=2)
        error = max(error, float(np.hypot(abs(x - section["x_m"]), distances.min(axis=1)).max()))
    if error > tolerance:
        raise ValueError("serialized cavity misses design section coordinates")
    return {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "triangles": len(triangles),
        "extents_m": dims.tolist(),
        "signed_volume_m3": float(volume),
        "max_section_vertex_error_m": error,
    }


def write_cavity_segments(survey: dict, destination: Path) -> dict:
    """Publish read-back checked binary STLs and their design-bound manifest atomically."""
    if destination.exists() or destination.is_symlink():
        raise ValueError("tool output directory already exists")
    profile = survey["profile"]
    if any(
        s["undercut_stations_x_m"] or s["shop_envelope_exceeded_axes"] for s in survey["segments"]
    ):
        raise ValueError("sampled undercut or shop envelope holds the tool")
    destination.parent.mkdir(parents=True, exist_ok=True)
    parts = []
    # A common bed keeps adjacent end faces coincident at every split.
    bed = survey["bed_z_m"]
    with TemporaryDirectory(dir=destination.parent, prefix=".cavity-") as staging:
        bundle = Path(staging) / "tool"
        bundle.mkdir()
        for index, segment in enumerate(survey["segments"], 1):
            path = bundle / f"lower-cavity-{index:03d}.stl"
            triangles = _tool_triangles(segment, profile["flange_width_m"], bed)
            solid = mesh.Mesh(np.zeros(len(triangles), dtype=mesh.Mesh.dtype))
            solid.vectors[:] = triangles
            solid.save(str(path), mode=Mode.BINARY)
            with path.open("r+b") as stream:
                stream.write(b"kayakgen lower cavity segment; metres".ljust(80, b" "))
            checks = _inspect(
                path, segment, profile["shop_envelope_m"], profile["inspection_tolerance_m"]
            )
            parts.append(
                {
                    "file": path.name,
                    "x_limits_m": [segment["cavity_sections"][i]["x_m"] for i in (0, -1)],
                    **checks,
                }
            )
        manifest = {
            "schema_version": "lower-cavity/1",
            "units": "m",
            "bed_z_m": bed,
            "hull_design_hash": survey["hull_design_hash"],
            "profile_sha256": survey["profile_sha256"],
            "parts": parts,
            "inspection_tolerance_m": profile["inspection_tolerance_m"],
        }
        (bundle / "manifest.json").write_text(
            json.dumps(manifest, indent=2, allow_nan=False) + "\n"
        )
        bundle.rename(destination)
    return manifest
