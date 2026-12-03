"""Regenerate extract.json from a retained 10.9 campaign cache passed as argv[1]."""

import hashlib
import json
import sys
from pathlib import Path
from statistics import fmean

root = Path(sys.argv[1])
sources = {}


def read(path):
    raw = (root / path).read_bytes()
    sources[str(path)] = hashlib.sha256(raw).hexdigest()
    return raw


def mean_blocks(case_path):
    groups = []
    for filename, axes in [("force", (0, 2)), ("moment", (1,))]:
        raw = read(case_path / "postProcessing/forces/4000" / f"{filename}.dat")
        rows = [
            list(map(float, line.split()))
            for line in raw.splitlines()
            if line.strip() and not line.startswith(b"#")
        ]
        rows = [r for r in rows if 4301 <= r[0] <= 4900]
        if [r[0] for r in rows] != list(range(4301, 4901)):
            raise ValueError(f"incomplete {filename} history")
        for axis in axes:
            values = [2 * (r[4 + axis] + r[7 + axis]) for r in rows]
            groups.append([fmean(values[i : i + 100]) for i in range(0, 600, 100)])
    return dict(zip(("drag_N", "vertical_N", "pitch_Nm"), groups, strict=True))


historical = json.loads(read("campaigns/k109_rsi_v16_deep/recheck_r0_extended/gate_null.json"))
nulls = []
for speed, table in historical.items():
    for case, windows in table["later_windows"].items():
        if case.startswith("null_s"):
            for end, values in windows.items():
                nulls.append(
                    dict(
                        speed=speed,
                        case=case,
                        end_step=int(end),
                        **{k: values[k] for k in ("pitch", "drag", "drift", "vert", "jump")},
                    )
                )
paths = {
    "baseline": Path("cfd-reference/cfdref_0b18816388e36b450f6606d8/pair_base/5p5kn"),
    "iter036_cand003": Path(
        "campaigns/k109_rsi_v13_cloud/promote_stage05/work/compare/096b37dcb356d66f/cfd/pair_5p5kn"
    ),
    "iter038_cand009": Path(
        "campaigns/k109_rsi_v13_cloud/promote_stage06/work/compare/db34f5374425b29c/cfd/pair_5p5kn"
    ),
}
extract = dict(
    null_windows=nulls, near_twins={k: mean_blocks(p) for k, p in paths.items()}, sources=sources
)
print(json.dumps(extract, indent=2, allow_nan=False))
