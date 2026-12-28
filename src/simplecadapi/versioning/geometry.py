"""One-shot history worker. Inputs are staged by the editor in a private directory.

Run with ``check notebook.py output/`` or ``compare a.scadpkg b.scadpkg output/``.
Notebook output goes to stdout. Only the atomic report is a protocol message.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import simplecadapi as scad
from simplecadapi._cpp import _native
from simplecadapi._cpp._native import _occt as occ
from simplecadapi.artifacts.feature_graph import load_feature_graph_artifact
from simplecadapi.product.packages import _definition_closure
from simplecadapi.runtime import run_notebook
from simplecadapi.scene.preview import (
    compile_open_bodies,
    compile_preview,
    encode_preview,
)


def _solids(shape):
    explorer = occ.TopExp_Explorer(shape, occ.TopAbs_SOLID)
    while explorer.More():
        yield _native._from_occt(explorer.Current())
        explorer.Next()


def _volume(body) -> float:
    volume = float(body.get_volume())
    if (
        not math.isfinite(volume)
        or volume <= 0
        or not occ.BRepCheck_Analyzer(body._native_wrapped).IsValid()
    ):
        raise ValueError("invalid B-rep or non-positive volume")
    return volume


def _world_body(body, placement):
    # Axis-aligned bounds of a rotated local bounding box may overestimate a
    # curved part. Transform the shape before measuring it.
    axes = (placement.x_axis, placement.y_axis, placement.z_axis)
    if axes == ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
        return (
            scad.translate_shape(body, placement.origin)
            if any(placement.origin)
            else body
        )
    matrix = [list(row) for row in zip(*axes, placement.origin)]
    return scad.transform_rsolid(body, [*matrix, [0.0, 0.0, 0.0, 1.0]])


def _world_bounds(body, placement) -> list[float]:
    return list(_world_body(body, placement)._bounds())


def inspect_product(product, scene=None) -> dict:
    """Measure every occurrence in mm. Totals sum parts, not a fused assembly."""
    scene = scene or compile_preview(product)
    parts = []
    measures = {}
    for node in scene.nodes:
        body = scene.solids[node.part_key]
        if node.part_key not in measures:
            faces = scad.ql.faces().resolve(body)
            measures[node.part_key] = {
                "volume": _volume(body),
                "area": sum(f.get_area() for f in faces),
            }
        parts.append(
            dict(
                id=node.node_id,
                bounds=_world_bounds(body, node.placement),
                **measures[node.part_key],
            )
        )
    bounds = [(min if i < 3 else max)(p["bounds"][i] for p in parts) for i in range(6)]
    is_assembly = isinstance(product, scad.Assembly)
    ground, explode = [], {}
    if is_assembly:
        ground = list(product.grounded_component_ids)
        exploded = scad.explode_rassembly(
            product, 1.0, weights=dict.fromkeys(ground, 0.0)
        )
        explode = exploded.get_metadata("explode")["displacements"]
        if product.constraint_ids():
            constraints = scad.inspect_assembly_constraints_rconstraintreport(
                assembly=product
            )
            if not all(r.within_tolerance for r in constraints.residuals):
                raise ValueError("assembly constraint residual exceeds tolerance")
    return {
        "kind": "assembly" if is_assembly else "part",
        "valid": True,
        "parts": parts,
        "bounds": bounds,
        "volume": sum(p["volume"] for p in parts),
        "area": sum(p["area"] for p in parts),
        "ground": ground,
        "explode": explode,
    }


def export_checked_step(definition, report, step, *, readback_parts=None, readback_bodies=None):
    """Optionally retain per-solid measurements from the same validated STEP read."""
    package = step.with_suffix(".scadpkg")
    scad.capture(definition, package)
    scad.validate_product_package(scad.read_product_package(package))
    scad.exporter.step.export_product_package_to_step(data=package, output_path=step)
    readback = _native.import_step(step, require_valid=True)
    volumes = []
    for body in _solids(readback._native_wrapped):
        volume = _volume(body)
        volumes.append(volume)
        if readback_bodies is not None:
            readback_bodies.append(body)
        if readback_parts is not None:
            readback_parts.append((body._bounds(), volume))
    if len(volumes) != len(report["parts"]) or not math.isclose(
        sum(volumes), report["volume"], rel_tol=1e-4, abs_tol=1e-5
    ):
        raise ValueError("STEP round trip changed the number of solids or total volume")
    if any(abs(x - y) > 0.05 for x, y in zip(readback._bounds(), report["bounds"])):
        raise ValueError(
            "STEP round trip changed the model bounds by more than 0.05 mm"
        )
    return sum(volumes)


def check(notebook: Path, output: Path, *, delivery=False) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    run = run_notebook(notebook, editor_parameters=True, cache=not delivery)
    scene = compile_preview(run.product)
    report = inspect_product(run.product, scene)
    step = output / "model.step"
    step_volume = export_checked_step(run.definition, report, step)
    if delivery:
        from .delivery import audit

        report["delivery"] = audit(run, scene, output, _world_body)
    (output / "model.scapreview").write_bytes(encode_preview(scene))
    return dict(ok=True, step_valid=True, step_volume=step_volume, **report)


def _parts(product):
    scene = compile_preview(product)
    return {n.node_id: n for n in scene.nodes}


def part_changes(left, right) -> list[dict]:
    """Component paths identify occurrences. The part key excludes placement."""
    a, b = _parts(left), _parts(right)
    changes = []
    for key in sorted(a.keys() | b.keys()):
        if key not in a:
            status = "added"
        elif key not in b:
            status = "removed"
        elif a[key].part_key != b[key].part_key:
            status = "modified"
        elif a[key].placement.to_dict() != b[key].placement.to_dict():
            status = "moved"
        else:
            status = "unchanged"
        changes.append({"id": key, "status": status})
    return changes


def _operations(root):
    for name, definition in _definition_closure(root).items():
        artifact = load_feature_graph_artifact(
            definition.blobs[definition.feature_graph_ref.path]
        )
        for node in artifact.graph["nodes"]:
            yield (name, node["node_id"]), node


def operation_changes(left, right) -> list[dict]:
    """Match by definition and stable id. Re-keyed duplicates are ambiguous."""
    a, b = dict(_operations(left)), dict(_operations(right))
    new = {(k[0], b[k]["op"]) for k in b.keys() - a.keys()}
    old = {(k[0], a[k]["op"]) for k in a.keys() - b.keys()}
    changes = []
    for key in sorted(a.keys() | b.keys()):
        before, after = a.get(key), b.get(key)
        op = (after or before)["op"]
        if not before or not after:
            status = "added" if after else "removed"
            if (key[0], op) in (old if after else new):
                status = "uncertain"
        elif before["op"] != op:
            status = "uncertain"
        elif any(
            before.get(field) != after.get(field)
            for field in ("params", "context", "inputs")
        ):
            status = "modified"
        else:
            continue
        changes.append({"id": "/".join(key), "op": op, "status": status})
    return changes


def compare_regions(left, right, output: Path) -> dict[str, float]:
    """Keep disjoint pieces, dropping zero-volume face contacts and empty regions."""
    a, b = left._native_wrapped, right._native_wrapped
    volumes, previews = {}, {}
    for name, op, x, y in (
        ("added", occ.BRepAlgoAPI_Cut, b, a),
        ("removed", occ.BRepAlgoAPI_Cut, a, b),
        ("common", occ.BRepAlgoAPI_Common, a, b),
    ):
        boolean = op(x, y)
        if not boolean.IsDone() or boolean.Shape().IsNull():
            raise ValueError(f"OCCT could not compute {name}")
        pieces = {str(i): body for i, body in enumerate(_solids(boolean.Shape()))}
        volumes[name] = sum((_volume(body) for body in pieces.values()), 0.0)
        if pieces:
            previews[name] = encode_preview(compile_open_bodies(name, pieces))
    for body, extra in ((left, "removed"), (right, "added")):
        total = volumes["common"] + volumes[extra]
        if not math.isclose(total, body.get_volume(), rel_tol=1e-5, abs_tol=1e-6):
            raise ValueError("boolean result failed volume conservation")
    for name, data in previews.items():
        (output / f"{name}.scapreview").write_bytes(data)
    return volumes


def compare(left: Path, right: Path, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    a, b = scad.load_product_package(left), scad.load_product_package(right)
    x, y = scad.materialize_definition(a), scad.materialize_definition(b)
    result: dict[str, Any] = {
        "ok": True,
        "mode": "parts",
        "parts": part_changes(x, y),
        "operations": operation_changes(a, b),
    }
    if isinstance(x, scad.Part) and isinstance(y, scad.Part):
        try:
            result["volumes"] = compare_regions(x.body, y.body, output)
            result["mode"] = "boolean"
        except (RuntimeError, ValueError, ArithmeticError) as error:
            result["reason"] = f"Boolean comparison unavailable: {error}"
    else:
        result["reason"] = "Assembly comparison uses occurrence geometry and placement"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    checker = commands.add_parser("check")
    checker.add_argument("notebook", type=Path)
    commands.add_parser("delivery").add_argument("notebook", type=Path)
    comparer = commands.add_parser("compare")
    comparer.add_argument("left", type=Path)
    comparer.add_argument("right", type=Path)
    for command in commands.choices.values():
        command.add_argument("output", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    try:
        if args.command in ("check", "delivery"):
            result = check(
                args.notebook.resolve(), output, delivery=args.command == "delivery"
            )
        else:
            result = compare(args.left.resolve(), args.right.resolve(), output)
        payload = json.dumps(result, allow_nan=False)
    except Exception as error:  # noqa: BLE001 - serialize even notebook-defined errors across the process boundary
        result = {
            "ok": False,
            "valid": False,
            "error": f"{type(error).__name__}: {error}"[:1200],
        }
        payload = json.dumps(result)
    temp = output / "report.json.tmp"
    temp.write_text(payload, encoding="utf-8")
    temp.replace(output / "report.json")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
