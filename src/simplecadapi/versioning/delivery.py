"""Portable design-history deliveries. Execute only trusted notebooks."""

import importlib.metadata
import json
import math
import platform
import tempfile
import zipfile
from pathlib import Path

from .store import atomic_write, digest, safe_path
from .validation import same_geometry, worker

LINEAR = 0.05
RELATIVE = 1e-5


def _cylinders(body):
    import simplecadapi as scad
    from simplecadapi._cpp._native import _occt as occ

    walls = []
    for face in (
        scad.ql.faces().where(scad.ql.prop("geom.type", "==", "CYLINDER")).resolve(body)
    ):
        cylinder = occ.BRepAdaptor_Surface(face._native_wrapped).Cylinder()
        # Face extents locate finite walls, even if STEP moves the axis origin.
        walls.append([2 * cylinder.Radius(), *face._bounds()])
    return walls


def _close(left, right):
    return all(abs(a - b) <= LINEAR for a, b in zip(left, right, strict=True))


def _matches(body, other, walls):
    if not _close(body._bounds(), other._bounds()) or not math.isclose(
        body.get_volume(), other.get_volume(), rel_tol=RELATIVE, abs_tol=1e-6
    ):
        return False
    candidates = _cylinders(other)
    for wall in walls:
        match = next((w for w in candidates if _close(w, wall)), None)
        if match is None:
            return False
        candidates.remove(match)
    return not candidates


def audit(run, scene, output, world_body):
    from simplecadapi._cpp import _native

    from .geometry import _solids, _volume

    root = output.parent
    params = json.loads((root / "params.json").read_text(encoding="utf8"))
    for name, expected in params.items():
        if name not in run.values or run.values[name] != expected:
            raise ValueError(f"Rebuilt parameter differs: {name}")
    supplied = root / "supplied.step"
    step = supplied if supplied.exists() else output / "model.step"
    shape = _native.import_step(step, require_valid=True)
    remaining = list(_solids(shape._native_wrapped))
    if len(remaining) != len(scene.nodes):
        raise ValueError("STEP solid count differs")
    for solid in remaining:
        _volume(solid)
    cylinders = {}
    for node in scene.nodes:
        body = world_body(scene.solids[node.part_key], node.placement)
        walls = cylinders[node.node_id] = _cylinders(body)
        for i, other in enumerate(remaining):
            if _matches(body, other, walls):
                remaining.pop(i)
                break
        else:
            raise ValueError(
                f"STEP bounds, volume or cylindrical features differ: {node.node_id}"
            )
    return {
        "solid_count": len(scene.nodes),
        "cylinders_diameter_bounds_mm": cylinders,
        "linear_mm": LINEAR,
        "relative_volume": RELATIVE,
        "absolute_volume_mm3": 1e-6,
        "python": platform.python_version(),
        "software": {
            p: importlib.metadata.version(p) for p in ("simplecadapi", "marimo")
        },
    }


def _rebuild(root, manifest, files, step=None):
    project = root / "project"
    if manifest["entry"] not in files:
        raise ValueError("Missing delivery entry")
    for name, data in files.items():
        atomic_write(safe_path(project, name), data)
    atomic_write(root / "params.json", json.dumps(manifest["params"]).encode())
    if step is not None:
        atomic_write(root / "supplied.step", step)
    return worker(root, "delivery", safe_path(project, manifest["entry"]))


def export(store, key, destination):
    info = store.get(key)
    if info["kind"] == "backup":
        raise ValueError("Draft only")
    files = store.files(key)
    manifest = {
        "schema": 1,
        "revision": key,
        "entry": store.book,
        "params": info["params"],
        "units": info["units"],
        "saved_software": info["software"],
        "sources": {k: digest(v) for k, v in files.items()},
        "command": "sca version verify <archive.zip>",
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        report = _rebuild(root, manifest, files)
        out = root / "results"
        if not same_geometry(
            (out / "model.scapreview").read_bytes(), store.read(info["preview"])
        ):
            raise ValueError("Rebuild differs from saved preview")
        step = (out / "model.step").read_bytes()
    manifest.update(step_sha256=digest(step), report=report)
    with (
        destination.open("xb") as stream,
        zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive,
    ):
        for name, data in files.items():
            archive.writestr("project/" + name, data)
        archive.writestr("model.step", step)
        archive.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False),
        )
    return {"ok": True, "revision": key, "archive": str(destination), "report": report}


def verify(path):
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            names = manifest["sources"]
            expected = {
                "manifest.json",
                "model.step",
                *("project/" + name for name in names),
            }
            if manifest["schema"] != 1 or sorted(expected) != sorted(
                archive.namelist()
            ):
                raise ValueError("Invalid delivery file list")
            files = {name: archive.read("project/" + name) for name in names}
            step = archive.read("model.step")
            if digest(step) != manifest["step_sha256"] or any(
                digest(files[k]) != v for k, v in names.items()
            ):
                raise ValueError("Source or STEP checksum mismatch")
            revision = manifest["revision"]
            with tempfile.TemporaryDirectory() as tmp:
                report = _rebuild(Path(tmp).resolve(), manifest, files, step)
    except (zipfile.BadZipFile, KeyError, TypeError) as exc:
        raise ValueError("Invalid delivery archive") from exc
    return {"ok": True, "revision": revision, "report": report}
