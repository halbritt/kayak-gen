# Replaying two asymmetric sections

Both JSON files encode the same six points. The baseline uses metres relative to the
seat center. The second file uses a model at 1:3.125 scale, with lengths in centimetres.
Its first axis points to starboard, its second points forward, and its third points up.
Its origin is 1 m forward and 0.125 m to port of the seat center. The canonical axes point
aft, starboard and up. Aft distance is the station coordinate.

At the fixed stations −1 m and +0.25 m, the widths from minimum to maximum starboard
coordinate are 0.625 m and 0.3125 m respectively. Both deltas are zero. The example
contains generated geometry and carries the repository MIT license.

From the repository root, inspect and replay the baseline with Python:

```python
from pathlib import Path
from kayakgen.eval.reference_registry import compare_references, inspect_reference

registry = Path("docs/examples/reference-registry/registry.json")
baseline = inspect_reference(registry, "synthetic-sections", use="compare")
print(baseline["binding_sha256"])
result = compare_references(
    registry, "synthetic-sections", "scaled-twin",
    expected_baseline_binding=baseline["binding_sha256"], expected_pose="fixed",
)
print(result["deltas"])
```

Keep the accepted binding with a campaign so a later replay checks against the original
decision. The binding covers the source digest, normalized numeric data, measurement
frame, load, pose, rights and limitations. A native hull sidecar, when supplied, also
contributes its exact file digest. Inspection reports its design hash.

A scalar source uses `{"readings": [{"metric": "drag", "unit": "N", "value": 12.345}]}`.
Store the numerical output at source precision. Use the same frame for both scalar files.
For a running-pose comparison, declare the method and settings, operating speed, load and
each hull’s solved sinkage and trim. The replay checks shared inputs, retains both poses
and subtracts the original readings. It does not solve for a new pose or establish
physical calibration. For section points, the common datum and physical stations must
agree exactly. Specify each station explicitly in both data files.
