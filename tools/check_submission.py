"""Verify the submitted flange in the existing offline Docker worker."""

import hashlib
import json
import math
from pathlib import Path

from simplecadapi.editor import model_worker
from simplecadapi.editor.local_agent import INSTRUCTIONS, TOOLS
from simplecadapi.versioning.geometry import _native, _solids, _volume, occ

ROOT = Path(__file__).resolve().parents[1]
SUBMISSION = ROOT / "docs/submission"


def read_one(path):
    bodies = list(
        _solids(_native.import_step(path, require_valid=True)._native_wrapped)
    )
    if len(bodies) != 1:
        raise ValueError("Expected one valid solid")
    return bodies[0]


def compare(a, b):
    cut = occ.BRepAlgoAPI_Cut(a._native_wrapped, b._native_wrapped)
    if not cut.IsDone() or cut.Shape().IsNull():
        raise ValueError("Difference computation failed")
    return sum(_volume(body) for body in _solids(cut.Shape()))


def main():
    import tempfile

    config = json.loads((SUBMISSION / "agent.json").read_text(encoding="utf8"))
    if config["tools"] != TOOLS or config["instructions"] != INSTRUCTIONS:
        raise ValueError("Agent configuration changed")
    archive = json.loads(
        (ROOT / "docs/evidence/flange-live.json").read_text(encoding="utf8")
    )
    last = archive["turns"][-1]
    folder = SUBMISSION / "flange"
    step = folder / "model.step"
    if hashlib.sha256(step.read_bytes()).hexdigest() != last["rebuilt_sha256"]:
        raise ValueError("Submitted STEP digest mismatch")
    targets = {
        "count": 8,
        "hole_diameter": 11,
        "pcd": 82,
        "bore": 30,
        "height": 30,
        "diameter": 100,
        "flange_thickness": 12,
        "angles": [
            math.atan2(math.sin(i * math.pi / 4), math.cos(i * math.pi / 4))
            for i in range(8)
        ],
    }
    result, data = model_worker.execute(
        folder, folder / "flange.py", {"flange": targets}
    )
    if result.returncode or not data:
        raise ValueError("Isolated rebuild failed")
    report = json.loads(
        result.stdout.strip().splitlines()[-1].removeprefix("SCA_ACCEPTANCE ")
    )
    checks = report["checks"]
    if (
        report["instances"] != 1
        or not report["step_valid"]
        or len(checks) != 52
        or not all(c["ok"] for c in checks)
    ):
        raise ValueError("Rebuilt geometry failed acceptance")
    original = read_one(step)
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "rebuilt.step"
        path.write_bytes(data)
        rebuilt = read_one(path)
        delta = compare(original, rebuilt) + compare(rebuilt, original)
        if delta > 1e-6 or abs(_volume(rebuilt) - last["volume_mm3"]) > 0.001:
            raise ValueError("STEP geometry changed")
        print(
            json.dumps(
                {
                    "checks": len(checks),
                    "volume_mm3": _volume(rebuilt),
                    "symmetric_difference_mm3": delta,
                }
            )
        )


if __name__ == "__main__":
    main()
