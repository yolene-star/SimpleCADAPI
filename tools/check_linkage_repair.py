"""Check a live four-bar repair against the independently rebuilt 0-degree STEP."""

import argparse
import json
import math
from pathlib import Path

if __package__:
    from .bench_repair import verify
else:
    from bench_repair import verify


def compare(reference, candidate):
    from simplecadapi.versioning.geometry import _native, _solids, _volume, occ

    def read(path):
        bodies = list(
            _solids(_native.import_step(path, require_valid=True)._native_wrapped)
        )
        if len(bodies) != 8:
            raise ValueError("Expected eight STEP solids")
        return bodies

    remaining = read(candidate)
    differences = []
    for expected in read(reference):
        nearby = [
            b for b in remaining if math.dist(b._bounds(), expected._bounds()) < 0.0001
        ]
        if len(nearby) != 1:
            raise ValueError("Ambiguous or missing STEP match")
        actual = nearby[0]
        remaining.remove(actual)
        delta = []
        for a, b in [(actual, expected), (expected, actual)]:
            cut = occ.BRepAlgoAPI_Cut(a._native_wrapped, b._native_wrapped)
            if not cut.IsDone() or cut.Shape().IsNull():
                raise ValueError("STEP comparison failed")
            delta.append(sum(_volume(body) for body in _solids(cut.Shape())))
        if sum(delta) > 1e-6:
            raise ValueError(f"Changed solid: {delta}")
        differences.append(
            {
                "bounds": [round(v, 6) for v in expected._bounds()],
                "volume": round(_volume(actual), 6),
                "added_mm3": delta[0],
                "removed_mm3": delta[1],
            }
        )
    return differences


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("linkage", type=Path)
    parser.add_argument("reference", type=Path)
    args = parser.parse_args()
    root = args.linkage.resolve()
    row = json.loads((root / "report.json").read_text(encoding="utf8"))["turns"][0]
    events = json.loads((root / "v1/trace.json").read_text(encoding="utf8"))["events"]
    if not verify(root, row, events):
        raise ValueError("Repair evidence incomplete or model changed")
    evidence = row["evidence"]
    step = root / "workspace" / evidence["directory"] / evidence["step"]
    print(
        json.dumps(
            {
                "step_sha256": evidence["step_sha256"],
                "solids": compare(args.reference, step),
            },
            indent=2,
        )
    )
