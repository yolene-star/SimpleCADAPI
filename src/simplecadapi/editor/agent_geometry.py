"""Measure built geometry in the isolated run_model process. CAD units are mm."""
from __future__ import annotations

import json
import math
from pathlib import Path
import sys

import numpy as np

from ..runtime import run_notebook
from ..runtime.params import cell_keys, list_parameters, parameters_in_cell, parse_notebook
from ..scene.preview import compile_preview
from ..scene.presentation import motion_data


def _vector(raw):
    v = np.asarray(raw, dtype=float)
    if v.shape != (3,) or not np.isfinite(v).all():
        raise ValueError("Expected three finite coordinates")
    return v


def _unit(raw):
    v = _vector(raw)
    norm = np.linalg.norm(v)
    if not math.isfinite(norm) or norm < 1e-10:
        raise ValueError("Invalid direction")
    return v / norm


class Geometry:
    def __init__(self, scene):
        self.nodes = {}
        self.bounds = {}
        self.frames = {}
        for node in scene.nodes:
            key = node.node_id
            p = node.placement
            origin = _vector(p.origin)
            rotation = np.column_stack([_vector(v) for v in (p.x_axis, p.y_axis, p.z_axis)])
            if not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-6) or np.linalg.det(rotation) < 0:
                raise ValueError(f"{key}: invalid placement")
            if key in self.nodes:
                raise ValueError(f"Duplicate node: {key}")
            # Preview buffers use glTF metres (x,z,-y), placements use CAD millimetres.
            points = scene.parts[node.part_key].positions[:, [0, 2, 1]] * [1000., -1000., 1000.]
            world = points @ rotation.T + origin
            if not len(world) or not np.isfinite(world).all() or np.any(np.ptp(world, axis=0) <= 0):
                raise ValueError(f"{key}: empty, non-finite or degenerate mesh")
            self.nodes[key] = node
            self.frames[key] = origin, rotation
            self.bounds[key] = world.min(axis=0), world.max(axis=0)
        if not self.nodes:
            raise ValueError("No model instances")
        if scene.motion:
            for joint in motion_data(scene.motion)["joints"]:
                for target in joint["targets"]:
                    if not any(n == target or n.startswith(target + "/") for n in self.nodes):
                        raise ValueError("Missing motion target: " + target)

    def measure(self, check, params):
        key = check["node"]
        kind = check["kind"]
        origin, rotation = self.frames[key]
        point = origin + rotation @ _vector(check.get("point", [0, 0, 0]))
        axis = _unit(check.get("axis", [0, 0, 1]))
        expected = float(params[check["parameter"]] if check.get("parameter") else check.get("value", 0))
        tolerance = float(check.get("tolerance", 0.1))
        if not math.isfinite(expected) or not math.isfinite(tolerance) or tolerance < 0:
            raise ValueError("Invalid expected measurement or tolerance")
        if kind in ("size", "inside"):
            # World-axis bounding boxes, not a solid contact or interference test.
            i = int(np.argmax(abs(axis)))
            if abs(axis[i]) < 1 - 1e-9:
                raise ValueError("Bounds require a world X, Y or Z axis")
            lo, hi = self.bounds[key]
            if kind == "size":
                actual = hi[i] - lo[i]
            else:
                lower, upper = self.bounds[check["other"]]
                actual = max(0., lower[i] - lo[i], hi[i] - upper[i])
                expected = 0.
        elif kind == "parallel":
            actual = np.linalg.norm(np.cross(rotation @ axis, _unit(check["other_axis"])))
            tolerance = 1e-5
            expected = 0.
        else:
            other_origin, other_rotation = self.frames[check["other"]]
            other = other_origin + other_rotation @ _vector(check.get("other_point", [0, 0, 0]))
            delta = other - point
            if kind == "distance":
                actual = np.linalg.norm(delta)
            elif kind == "separation":
                actual = abs(delta @ axis)
            elif kind == "coaxial":
                normal = rotation @ axis
                other_normal = other_rotation @ _unit(check["other_axis"])
                if np.linalg.norm(np.cross(normal, other_normal)) > 1e-5:
                    raise ValueError("Axes are not parallel")
                actual = np.linalg.norm(np.cross(normal, delta))
                expected = 0.
            else:
                raise ValueError(f"Unknown check: {kind}")
        return dict(actual=round(float(actual), 6), expected=expected,
                    ok=bool(math.isfinite(actual) and abs(actual - expected) <= tolerance))


def _samples(path, sweep):
    specs = {s.name: s for s in list_parameters(path)}
    defaults = {name: spec.default for name, spec in specs.items()}
    yield "default", defaults, {}
    if not sweep:
        return
    # marimo skips an entire cell when any of its outputs is overridden.
    # Include undeclared sibling literals, without editing the project on disk.
    cells = list(parse_notebook(path.read_text(encoding="utf8")).cells)
    by_key = dict(zip(cell_keys(c.code for c in cells), cells))
    siblings = {}
    for name in sweep:
        if name not in specs or specs[name].min is None or specs[name].max is None:
            raise ValueError(f"Cannot sweep {name}: declare both bounds on the entry notebook")
        cell = by_key[specs[name].cell]
        for item in parameters_in_cell("# ---- params ----\n" + cell.code):
            siblings[item.name] = item.default
    for mode in ("min", "max"):
        values = {name: getattr(specs[name], mode) for name in sweep}
        yield mode, defaults | values, siblings | values


def verify(path, checks, sweep):
    report = {"samples": [], "ok": True}
    for mode, params, overrides in _samples(path, sweep):
        try:
            scene = compile_preview(run_notebook(path, overrides=overrides or None, timeout=150).product)
            geometry = Geometry(scene)
        except Exception as exc:
            raise ValueError(f"{mode} rebuild: {exc}") from exc
        ids = sorted(geometry.nodes)
        if mode == "default":
            report.update(nodes=ids, instances=len(ids), definitions=len({n.definition_id for n in scene.nodes}),
                          parameters=params, appearances=sum(bool(n.appearance) for n in scene.nodes),
                          motion_joints=len((scene.motion or {}).get("joints", [])))
        sample = dict(mode=mode, values={k: params[k] for k in sweep}, checks=[], instances=len(ids))
        if ids != report["nodes"]:
            sample["node_changes"] = sorted(set(ids) ^ set(report["nodes"]))[:10]
            report["ok"] = False
        for index, check in enumerate(checks):
            try:
                result = geometry.measure(check, params)
            except (ValueError, KeyError, TypeError, OverflowError) as exc:
                result = dict(ok=False, error=str(exc))
            sample["checks"].append(dict(index=index, **result))
            if not result["ok"]:
                report["ok"] = False
        report["samples"].append(sample)
    return report


if __name__ == "__main__":
    request = json.load(sys.stdin)
    report = verify(Path(sys.argv[1]), request["checks"], request["sweep"])
    print("SCA_RESULT " + json.dumps(report, allow_nan=False))
