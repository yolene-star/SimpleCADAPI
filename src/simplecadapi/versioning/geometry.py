"""One-shot history worker. Inputs are staged by the editor in a private directory.

Run with ``check notebook.py output/``.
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


def _world_bounds(body, placement) -> list[float]:
    # Axis-aligned bounds of a rotated local bounding box may overestimate a
    # curved part. Transform the shape before measuring it.
    axes = (placement.x_axis, placement.y_axis, placement.z_axis)
    if axes == ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
        return [v + placement.origin[i % 3] for i, v in enumerate(body._bounds())]
    matrix = [list(row) for row in zip(*axes, placement.origin)]
    return list(scad.transform_rsolid(body, [*matrix, [0.0, 0.0, 0.0, 1.0]])._bounds())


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


def check(notebook: Path, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    run = run_notebook(notebook, editor_parameters=True)
    scene = compile_preview(run.product)
    report = inspect_product(run.product, scene)
    package = output / "model.scadpkg"
    step = output / "model.step"
    scad.capture(run.definition, package)
    scad.validate_product_package(scad.read_product_package(package))
    scad.exporter.step.export_product_package_to_step(data=package, output_path=step)
    readback = _native.import_step(step, require_valid=True)
    volumes = [_volume(body) for body in _solids(readback._native_wrapped)]
    if len(volumes) != len(report["parts"]) or not math.isclose(
        sum(volumes), report["volume"], rel_tol=1e-4, abs_tol=1e-5
    ):
        raise ValueError("STEP round trip changed the number of solids or total volume")
    if any(abs(x - y) > 0.05 for x, y in zip(readback._bounds(), report["bounds"])):
        raise ValueError(
            "STEP round trip changed the model bounds by more than 0.05 mm"
        )
    (output / "model.scapreview").write_bytes(encode_preview(scene))
    return dict(ok=True, step_valid=True, step_volume=sum(volumes), **report)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    checker = commands.add_parser("check")
    checker.add_argument("notebook", type=Path)
    checker.add_argument("output", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    try:
        result = check(args.notebook.resolve(), output)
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
