"""Verify the three course bundles offline; never import their notebooks on the host."""
import hashlib
import json
import math
from pathlib import Path
import tempfile

from simplecadapi.editor import model_worker
from simplecadapi.versioning.geometry import _native, _solids
from tools.check_submission import compare

ROOT = Path(__file__).resolve().parents[1]


def check_index(root, cases):
    if set(cases) != {"flange", "linkage", "hsr"}:
        raise ValueError("Expected three distinct cases")
    for name, case in cases.items():
        files = case["files"]
        required = {"source", "before_source", "trace", "before_step",
                    "after_step", "measurements", "view"}
        if not required <= files.keys():
            raise ValueError(f"{name} missing {required - files.keys()}")
        for role, item in files.items():
            path = (root / item["path"]).resolve()
            if (Path(item["path"]).is_absolute() or not path.is_relative_to(root.resolve())
                    or not path.is_file()
                    or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]):
                raise ValueError(f"{name}/{role} digest mismatch")


def compare_all(step, generated, count):
    def read(path):
        return list(_solids(_native.import_step(path, require_valid=True)._native_wrapped))

    expected = read(step)
    actual = read(generated)
    if len(expected) != count or len(actual) != count:
        raise ValueError("Unexpected STEP solid count")
    errors = []
    for shape in expected:
        index = min(range(len(actual)), key=lambda i: math.dist(shape._bounds(), actual[i]._bounds()))
        body = actual.pop(index)
        delta = compare(shape, body) + compare(body, shape)
        if not math.isfinite(delta) or delta > 0.001:
            raise ValueError(f"Symmetric difference {delta} mm³")
        errors.append(delta)
    return max(errors)


def main():
    cases = json.loads((ROOT / "docs/evidence/cases.json").read_text("utf8"))
    check_index(ROOT, cases)
    for name, case in cases.items():
        for version, key in (("before", "before_source"), ("after", "source")):
            entry = ROOT / case["files"][key]["path"]
            step = ROOT / case["files"][version + "_step"]["path"]
            proc, raw = model_worker.execute(entry.parent, entry, {})
            if proc.returncode or not raw:
                raise ValueError(f"{name} {version} failed to rebuild in isolated worker")
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "generated.step"
                path.write_bytes(raw)
                difference = compare_all(step, path, case["count"])
            print(name, version, case["count"], difference, "mm³ max", flush=True)

    base = ROOT / "docs/evidence/linkage/live"
    data = json.loads((base / "report.json").read_bytes())
    for version, row in zip(("before", "after"), data["turns"], strict=True):
        folder = base / version
        entry = folder / row["delivery"]["entry"]
        proc, raw = model_worker.execute(folder, entry, {})
        if proc.returncode or not raw:
            raise ValueError(f"Live linkage {version} failed to rebuild in isolated worker")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "generated.step"
            path.write_bytes(raw)
            difference = compare_all(folder / "model.step", path, 8)
        print("live linkage", version, 8, difference, "mm³ max", flush=True)


if __name__ == "__main__":
    main()
