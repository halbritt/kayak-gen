"""Content identity for the two native design-waterline hydrostatics calculations."""

import hashlib
import importlib
import types
import sys
from importlib.metadata import version
from pathlib import Path
import platform

import numpy as np

from kayakgen.eval import hydrostatics
from kayakgen.services.identity import record_hash


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _geometry_case(hull, stations):
    geometry = hull.to_geometry()
    vertices, faces = geometry.mesh("hull", stations=stations)
    return dict(
        design=hull.design_hash(),
        vertices=len(vertices),
        triangles=len(faces),
        vertices_sha256=hashlib.sha256(np.asarray(vertices, dtype="<f8").tobytes()).hexdigest(),
        triangles_sha256=hashlib.sha256(np.asarray(faces, dtype="<i8").tobytes()).hexdigest(),
        midship_area_m2=geometry.section_area(0.0),
    )


def _runtime_code(function):
    # Code objects retain their checkout location; loading from a different
    # worktree must not change the identity of the same executable method.
    def constant(value):
        if isinstance(value, types.CodeType):
            return portable(value)
        if isinstance(value, (tuple, frozenset)):
            items = [constant(v) for v in value]
            return [
                type(value).__name__,
                sorted(items, key=repr) if isinstance(value, frozenset) else items,
            ]
        return [type(value).__name__, repr(value)]

    def portable(code):
        return {
            "bytecode": code.co_code.hex(),
            "exceptions": code.co_exceptiontable.hex(),
            "flags": code.co_flags,
            "parameters": [code.co_argcount, code.co_posonlyargcount, code.co_kwonlyargcount],
            "names": [code.co_names, code.co_varnames, code.co_cellvars, code.co_freevars],
            "constants": [constant(c) for c in code.co_consts],
        }

    return record_hash(portable(function.__code__))


def hydrostatic_case(hull, baseline, stations, scope):
    package = Path(hydrostatics.__file__).resolve().parents[1]
    modules = [Path(__file__).resolve(), Path(hydrostatics.__file__).resolve()]
    for subdir in ("model", "eval/closed_volume"):
        modules.extend(sorted((package / subdir).rglob("*.py")))
    numpy_binary = Path(importlib.import_module("numpy._core._multiarray_umath").__file__)
    return dict(
        method="kayakgen native design-waterline hydrostatics",
        stations=stations,
        pose="fixed design waterline",
        design=_geometry_case(hull, stations),
        baseline=_geometry_case(baseline, stations),
        brief_sha256=scope["brief_sha256"],
        load=scope["load"],
        solver_code_sha256=_runtime_code(hydrostatics.evaluate),
        solver_sources={p.relative_to(package).as_posix(): _sha(p) for p in modules},
        execution="In-process CPU integration of native generated geometry",
        runtime={
            "python_binary_sha256": _sha(Path(sys.executable).resolve()),
            "numpy": version("numpy"),
            "python": platform.python_version(),
            "architecture": platform.machine(),
            "numpy_core_sha256": _sha(numpy_binary),
        },
    )


def calculate(case, hull, baseline):
    density = case["load"]["seawater_density_kg_m3"]
    return dict(
        case_sha256=record_hash(case),
        **{
            name: hydrostatics.evaluate(
                design, stations=case["stations"], density_kg_m3=density
            ).model_dump(mode="json")
            for name, design in (("design", hull), ("baseline", baseline))
        },
    )
