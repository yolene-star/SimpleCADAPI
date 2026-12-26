"""Rebuild frozen inputs separately from the running editor. Only for trusted local notebooks."""

import difflib
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from ..editor.preview_parts import parse_preview
from ..scene.preview import SURFACE_NODE_PREFIX
from .store import atomic_write, label, safe_path


def _segments(coords, indices):
    # A rebuild may enumerate the same undirected CAD edges in another order.
    # Coordinates are in metres. Normalize numerical noise at the origin only.
    values = (0.0 if abs(x) < 1e-15 else x for x in coords)
    points = list(zip(values, values, values, strict=True))
    pairs = iter(indices)
    edges = zip(pairs, pairs, strict=True)
    return sorted(tuple(sorted((points[a], points[b]))) for a, b in edges)


def same_geometry(first: bytes, second: bytes) -> bool:
    """Check occurrences. Re-serialization can change BREP bytes for the same shape."""

    def index(data):
        preview = parse_preview(data)
        return {
            n["node_id"]: (n["transform"], preview.parts[n["part"]])
            for n in preview.nodes
            if not n["node_id"].startswith(SURFACE_NODE_PREFIX)
        }

    def samples(part, field):
        descriptor = part.meta[field]
        offset = descriptor["offset"]
        view = memoryview(part.data)[offset : offset + 4 * descriptor["count"]]
        # Numeric comparison also handles a change of sign for zero coordinates.
        return view.cast("I" if field.endswith("indices") else "f")

    a, b = index(first), index(second)
    if a.keys() != b.keys():
        return False
    for identity, (pose, left) in a.items():
        other_pose, right = b[identity]
        if pose != other_pose:
            return False
        if left.meta["key"].split("-")[0] == right.meta["key"].split("-")[0]:
            continue
        if any(
            samples(left, f) != samples(right, f)
            for f in ("positions", "indices", "vertex_positions")
        ):
            return False
        if _segments(
            samples(left, "edge_positions"), samples(left, "edge_indices")
        ) != _segments(
            samples(right, "edge_positions"), samples(right, "edge_indices")
        ):
            return False
    return True


def sources(store, key):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in store.files(key).items():
            safe_path(store.root, name)
            archive.writestr(name, content)
    return data.getvalue()


def worker(root, *args):
    out = root / "results"
    out.mkdir()
    env = os.environ.copy()
    env["PYTHONPATH"] = (
        str(Path(__file__).resolve().parents[2])
        + os.pathsep
        + env.get("PYTHONPATH", "")
    )
    if args[0] == "delivery":
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    env["PYTHONUTF8"] = "1"
    # Prefetch workers inherit cwd. On Windows a lingering worker pins the
    # staging directory after the geometry process exits.
    env["SCA_JOBS"] = "1"
    cmd = [sys.executable, "-m", "simplecadapi.versioning.geometry", *args, out]
    proc = subprocess.Popen(
        cmd,
        cwd=root / "project",
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=env,
        start_new_session=os.name != "nt",
    )
    try:
        _, err = proc.communicate(timeout=180)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/pid", str(proc.pid), "/t", "/f"],
                capture_output=True,
                check=False,
            )
        else:
            import signal

            os.killpg(proc.pid, signal.SIGKILL)
        proc.kill()
        proc.wait()
        raise ValueError("Geometry worker timed out after 180 seconds") from None
    path = out / "report.json"
    if not path.exists():
        raise ValueError(
            err.decode("utf-8", "replace")[-500:] or "Geometry worker stopped"
        )
    report = json.loads(path.read_text(encoding="utf-8"))
    if proc.returncode or not report.get("ok"):
        raise ValueError(report.get("error") or "Geometry operation failed")
    return report


def check(store, key, *, name=None, guard=None, force=False):
    info = store.get(key)
    if info["kind"] == "backup":
        raise ValueError("Draft only")
    if not force and info.get("artifacts") and name is None:
        for obj in info["artifacts"].values():
            store.read(obj)
        return info["check"]
    if name is not None:
        name = label(name)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        project = root / "project"
        for file, data in store.files(key).items():
            atomic_write(safe_path(project, file), data)
        try:
            report = worker(root, "check", project / store.book)
            if not report.get("valid"):
                raise ValueError(report.get("error") or "Invalid model")
            rebuilt = (root / "results" / "model.scapreview").read_bytes()
            if not same_geometry(rebuilt, store.read(info["preview"])):
                raise ValueError(
                    "Rebuilt geometry or component placement differs from the recorded preview"
                )
            old = info.get("check")
            if old and old.get("valid"):
                import math

                for prop in ("volume", "area"):
                    if old.get(prop) is not None and not math.isclose(
                        report[prop], old[prop], rel_tol=1e-6, abs_tol=1e-6
                    ):
                        raise ValueError(f"Rebuild changed {prop}")
            artifacts = {}
            for ext in ("scadpkg", "step"):
                data = (root / "results" / ("model." + ext)).read_bytes()
                if not data:
                    raise ValueError("Empty " + ext)
                artifacts[ext] = store.put(data)
        except (ValueError, OSError) as exc:
            if not info.get("artifacts"):
                store.update(key, check={"valid": False, "error": str(exc)})
            raise
        changes = {"check": report, "artifacts": artifacts}
        if name:
            changes.update(kind="named", name=name)
    store.update(key, guard=guard, **changes)
    return report


def compare(store, left, right):
    a, b = store.get(left), store.get(right)
    params = []
    for name in sorted(a["params"].keys() | b["params"].keys()):
        if a["params"].get(name) != b["params"].get(name):
            item = {"name": name}
            for side, info in (("before", a), ("after", b)):
                if name in info["params"]:
                    item[side] = info["params"][name]
                if name in info.get("units", {}):
                    item["unit"] = info["units"][name]
            params.append(item)
    files = []
    for path in sorted(a["files"].keys() | b["files"].keys()):
        if a["files"].get(path) == b["files"].get(path):
            continue

        def lines(info, path=path):
            return (
                store.read(info["files"][path]).decode("utf-8-sig").splitlines()
                if path in info["files"]
                else []
            )

        try:
            diff = "\n".join(
                difflib.unified_diff(lines(a), lines(b), path, path, lineterm="")
            )
        except UnicodeError:
            diff = "[binary]"
        files.append({"path": path, "diff": diff})
    result = {"params": params, "files": files, "meshes": {}}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "project").mkdir()
            for side, key in (("left", left), ("right", right)):
                result[side + "Check"] = check(store, key)
                content = store.read(store.get(key)["artifacts"]["scadpkg"])
                (root / (side + ".scadpkg")).write_bytes(content)
            result["geometry"] = worker(
                root, "compare", root / "left.scadpkg", root / "right.scadpkg"
            )
            for layer in ("added", "removed", "common"):
                path = root / "results" / (layer + ".scapreview")
                if path.is_file():
                    data = path.read_bytes()
                    atomic_write(
                        store.directory / "comparisons" / left / right / path.name, data
                    )
                    result["meshes"][layer] = (
                        f"/api/history/{left}/compare/{right}/{layer}"
                    )
    except (OSError, ValueError) as exc:
        result["geometry"] = {"mode": "unavailable", "error": str(exc)}
    return result
