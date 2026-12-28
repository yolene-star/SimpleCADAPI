"""Independent, scoped checks for explicit dimensions in a modeling request."""

from __future__ import annotations

import math
import re
from pathlib import Path

from .assembly_requirements import assembly_request, assembly_targets

_NUMBER = r"(\d+(?:\.\d+)?)"
_UNIT = r"\s*(mm|毫米|cm|厘米|m\b|米|inches\b|inch\b|英寸)?"
_CHANGE = r"\s*(?:改为|改成|调整为|为|设为|=|:|：|to\b)?\s*"
_FIELDS = {
    "diameter": r"外径|外直径|outer\s+diameter|(?<!孔)直径(?!\s*的?孔)|(?<![\w孔])(?:Ø|Φ|⌀)",
    "height": r"总高(?:度)?|overall height",
    "bore": r"中心(?:通)?孔(?:直径|孔径)?|内径|central bore|center bore",
    "pcd": r"分布圆(?:直径)?|节圆直径|PCD",
    "hole_diameter": r"螺栓孔(?:直径|孔径)|bolt hole diameter",
}


def requirements(text):
    """Only accept unambiguous labelled dimensions. Model output cannot override them."""
    prompt = text
    inline_tolerances = []
    targets = {}
    scale = {
        "cm": 10,
        "厘米": 10,
        "m": 1000,
        "米": 1000,
        "inch": 25.4,
        "inches": 25.4,
        "英寸": 25.4,
    }

    def put(key, raw, unit=None):
        value = float(raw) * scale.get((unit or "").lower(), 1)
        if not math.isfinite(value) or value <= 0 or targets.get(key, value) != value:
            targets[key] = None
        else:
            targets[key] = value

    def dimension_suffix(match):
        # A bare ± is meaningful only immediately after a recognised dimension.
        # In particular X=±30 is a coordinate pair, not a tolerance of 30 mm.
        suffix = re.match(
            r"\s*±\s*" + _NUMBER + _UNIT, prompt[match.end() :], re.IGNORECASE
        )
        if suffix:
            inline_tolerances.append(suffix)

    for match in list(
        re.finditer(
            r"(\d+)\s*(?:个|[x×*])\s*(?:均布)?(?:螺栓)?[ØΦ⌀]\s*" + _NUMBER + _UNIT,
            text,
            re.IGNORECASE,
        )
    ):
        put("count", match[1])
        put("hole_diameter", match[2], match[3])
        dimension_suffix(match)
        text = text[: match.start()] + " " * len(match[0]) + text[match.end() :]
    # Consume more specific labels before looking for an unqualified diameter.
    for key in ("pcd", "bore", "hole_diameter", "height", "diameter"):
        pattern = "(?:" + _FIELDS[key] + ")" + _CHANGE + r"[ØΦ⌀]?\s*" + _NUMBER + _UNIT
        for match in list(re.finditer(pattern, text, re.IGNORECASE)):
            put(key, *match.groups())
            dimension_suffix(match)
            text = text[: match.start()] + " " * len(match[0]) + text[match.end() :]
    for match in re.finditer(
        _NUMBER + _UNIT + r"\s*(?:outer\s+)?diameter\b", text, re.IGNORECASE
    ):
        put("diameter", *match.groups())
        dimension_suffix(match)
    tolerance = re.search(
        r"(?:公差|tolerance)\s*(?:为|=|:|：)?\s*±?\s*" + _NUMBER + _UNIT,
        prompt,
        re.IGNORECASE,
    )
    if assembly_request(prompt):
        from .shaft_drawing import drawing

        spec = assembly_targets(prompt, targets)
        if shaft := drawing(prompt, spec):
            spec["shaft_drawing"] = shaft
        targets = {"assembly": spec}
    if not tolerance and inline_tolerances:
        tolerance = inline_tolerances[0]
    if tolerance and targets:
        targets["tolerance"] = float(tolerance[1]) * scale.get(
            (tolerance[2] or "").lower(), 1
        )
        if not math.isfinite(targets["tolerance"]):
            raise ValueError("Invalid tolerance")
    if re.search(r"干涉|碰撞|穿插|interference|collision", text, re.IGNORECASE):
        targets["interference"] = True
    allowed = re.findall(
        r"允许过盈[（(]\s*(node/[^,，\s]+)\s*[,，]\s*(node/[^)）\s]+)\s*[)）]", text
    )
    if allowed:
        targets.update(interference=True, allowed=allowed)
    return targets


def _cylinders(body):
    """Full vertical cylindrical walls, with through openings checked on the solid."""
    import simplecadapi as scad
    from simplecadapi._cpp._native import _occt as occ
    from simplecadapi.versioning.geometry import _solids
    from .local_features import inner_wall

    lo, hi = body._bounds()[2::3]
    faces = (
        scad.ql.faces().where(scad.ql.prop("geom.type", "==", "CYLINDER")).resolve(body)
    )
    for face in faces:
        raw = face._native_wrapped
        cylinder = occ.BRepAdaptor_Surface(raw).Cylinder()
        if abs(cylinder.Axis().Direction().Z()) < 1 - 1e-8:
            continue
        r = cylinder.Radius()
        z1, z2 = face._bounds()[2::3]
        if not math.isclose(face.get_area(), math.tau * r * (z2 - z1), rel_tol=1e-6):
            continue
        x, y = cylinder.Location().X(), cylinder.Location().Y()
        inner = inner_wall(raw, cylinder)
        through = False
        if inner:
            probe = scad.make_cylinder_rsolid(
                radius=r * 0.99999,
                height=hi - lo + 2,
                bottom_face_center=(x, y, lo - 1),
                axis=(0, 0, 1),
            )
            common = occ.BRepAlgoAPI_Common(body._native_wrapped, probe._native_wrapped)
            if not common.IsDone() or common.Shape().IsNull():
                raise ValueError("Could not verify bore clearance")
            through = next(_solids(common.Shape()), None) is None
        yield x, y, 2 * r, inner, through


def measure(product, bounds, targets, *, scene=None, step_bodies=None):
    """Measure placed occurrences or an individual vertical part in mm."""
    import simplecadapi as scad

    targets = targets.get("flange", targets)
    results = []
    tol = targets.get("tolerance", 0.1)

    def check(key, actual, expected, tolerance=tol, **location):
        delta = None if actual is None or expected is None else actual - expected
        if delta is None:
            location["status"] = "unverified"
            location["bounds_mm"] = list(bounds)
            location.setdefault(
                "reason",
                "Missing or conflicting target"
                if expected is None
                else "No measurable full cylindrical wall",
            )
        results.append(
            dict(
                feature=key,
                actual=actual,
                expected=expected,
                tolerance=tolerance,
                deviation=delta,
                ok=delta is not None and abs(delta) <= tolerance,
                **location,
            )
        )

    if "assembly" in targets:
        from simplecadapi.scene.preview import compile_preview

        from .assembly_geometry import measure_assembly

        spec = targets["assembly"]
        measure_assembly(scene or compile_preview(product), spec, check)
        if step_bodies is not None and "shaft_drawing" in spec:
            from .shaft_drawing import measure as measure_shaft

            measure_shaft(step_bodies, spec, check)
        return results
    if "plate" in targets:
        spec = targets["plate"]
        for i, key in enumerate(("length", "width", "thickness")):
            check(key, bounds[i + 3] - bounds[i], spec[key])
        if not isinstance(product, scad.Part):
            check("plate", None, 1, reason="Expected one plate")
            return results
        holes = [
            (x, y, d, through)
            for x, y, d, inner, through in _cylinders(product.body)
            if inner
        ]
        check("count", len(holes), spec["count"], 0)
        cx, cy = ((bounds[i] + bounds[i + 3]) / 2 for i in (0, 1))
        centers = [(cx, cy)]
        if "centers" in spec:
            centers = [(cx + x, cy + y) for x, y in spec["centers"]]
        elif spec["count"] == 4:
            centers = [
                (
                    cx + sx * (spec["length"] / 2 - spec["edge"]),
                    cy + sy * (spec["width"] / 2 - spec["edge"]),
                )
                for sx in (-1, 1)
                for sy in (-1, 1)
            ]
        for x, y in centers:
            nearest = min(
                holes, key=lambda h: math.hypot(x - h[0], y - h[1]), default=None
            )
            if not nearest:
                check("position", None, 0, center=[x, y])
                continue
            holes.remove(nearest)
            hx, hy, d, through = nearest
            check(
                "position",
                math.hypot(hx - x, hy - y),
                0,
                center=[x, y],
                measured_center=[hx, hy],
            )
            check("hole_diameter", d, spec["hole"], center=[hx, hy])
            check("through", int(through), 1, 0, center=[hx, hy])
        return results
    if "height" in targets:
        check("height", bounds[5] - bounds[2], targets["height"])
    features = targets.keys() - {"height", "tolerance"}
    if not features:
        return results
    if not isinstance(product, scad.Part):
        for key in sorted(features):
            check(key, None, targets[key], reason="Single vertical part required")
        return results
    cx, cy = ((bounds[i] + bounds[i + 3]) / 2 for i in (0, 1))
    ring, outer, bore = [], [], []
    for x, y, d, inner, through in _cylinders(product.body):
        x, y = x - cx, y - cy
        if math.hypot(x, y) < 1e-5:
            if not inner:
                outer.append(d)
            elif through:
                bore.append(d)
        elif inner:
            ring.append((x, y, d, through))
    if {"extra_hole", "flange_thickness", "angles"}.intersection(targets):
        from .flange_edits import ring_checks

        ring_checks(product.body, ring, targets, check, (cx, cy))
    if "diameter" in features:
        check(
            "diameter", max(outer, default=None), targets["diameter"], center=[cx, cy]
        )
    if "bore" in features:
        check("bore", min(bore, default=None), targets["bore"], center=[cx, cy])
    if "count" in features:
        check("count", len(ring), targets["count"], 0)
    for key in ("hole_diameter", "pcd"):
        if key in features and not ring:
            check(key, None, targets[key], reason="No off-axis cylindrical walls")
    if not features.intersection({"pcd", "count", "hole_diameter"}):
        return results
    for x, y, d, through in ring:
        location = {"center": [x + cx, y + cy]}
        check("through", int(through), 1, 0, **location)
        if "hole_diameter" in features:
            check("hole_diameter", d, targets["hole_diameter"], **location)
        if "pcd" in features:
            check(
                "pcd",
                2 * math.hypot(x, y),
                targets["pcd"],
                angle=math.atan2(y, x),
                **location,
            )
    if len(ring) > 1 and "pcd" in features and "count" in features:
        angles = sorted(math.atan2(y, x) for x, y, *_ in ring)
        for i, angle in enumerate(angles):
            gap = (angle - angles[i - 1]) % math.tau
            error = abs(gap - math.tau / len(ring)) * (targets["pcd"] or 0) / 2
            check("pitch_error", error, 0, angle=angle)
    return results


def interference(scene, parts, *, pose=None, allowed=()):
    """Evaluate contacts at rest or at one explicitly specified pose."""
    from itertools import combinations

    import simplecadapi as scad
    from simplecadapi._cpp._native import _occt as occ
    from simplecadapi.editor.inspection_motion import joint_matrix, validate_pose
    from simplecadapi.scene.presentation import motion_data
    from simplecadapi.versioning.geometry import _solids, _volume

    if pose is not None:
        joints = motion_data(scene.motion)["joints"] if scene.motion else []
        validate_pose(joints, pose)
    nodes = {node.node_id: node for node in scene.nodes}
    bodies = {}

    def world(key):
        if key not in bodies:
            node = nodes[key]
            p = node.placement
            rows = zip(p.x_axis, p.y_axis, p.z_axis, p.origin)
            matrix = [list(row) for row in rows] + [[0.0, 0.0, 0.0, 1.0]]
            if pose:
                matrix = (joint_matrix(key, joints, pose) @ matrix).tolist()
            bodies[key] = scad.transform_rsolid(scene.solids[node.part_key], matrix)
        return bodies[key]._native_wrapped

    if pose:
        for part in parts:
            world(part["id"])
        parts = [dict(part, bounds=bodies[part["id"]]._bounds()) for part in parts]
    if len(parts) < 2:
        yield {
            "feature": "interference",
            "actual": None,
            "expected": 0,
            "ok": False,
            "pose": pose or "current",
            "reason": "Requires multiple occurrences",
        }
        return
    candidates = 0
    for a, b in combinations(parts, 2):
        x, y = a["bounds"], b["bounds"]
        if any(min(x[i + 3], y[i + 3]) < max(x[i], y[i]) - 1e-7 for i in range(3)):
            continue
        candidates += 1
        left, right = world(a["id"]), world(b["id"])
        common = occ.BRepAlgoAPI_Common(left, right)
        pair = [a["id"], b["id"]]
        if not common.IsDone() or common.Shape().IsNull():
            yield {
                "feature": "interference",
                "pair": pair,
                "actual": None,
                "expected": 0,
                "ok": False,
                "pose": pose or "current",
                "reason": "Boolean failed",
            }
            continue
        volume = sum(_volume(body) for body in _solids(common.Shape()))
        if volume > 1e-6:
            relation = "allowed_fit" if frozenset(pair) in allowed else "overlap"
        else:
            distance = occ.BRepExtrema_DistShapeShape(left, right)
            if not distance.IsDone():
                raise ValueError(f"Distance unavailable for {pair}")
            relation = "contact" if distance.Value() <= 1e-7 else "clear"
        yield {
            "feature": "interference",
            "pair": pair,
            "actual": volume,
            "unit": "mm³",
            "expected": 0,
            "deviation": volume,
            "tolerance": 1e-6,
            "relation": relation,
            "pose": pose or "current",
            "ok": relation != "overlap",
        }
    if not candidates:
        yield {
            "feature": "interference",
            "pose": pose or "current",
            "relation": "clear",
            "actual": 0,
            "expected": 0,
            "ok": True,
        }


def rebuild(path, targets, *, step=None):
    from simplecadapi.runtime import run_notebook
    from simplecadapi.scene.presentation import motion_data
    from simplecadapi.scene.preview import compile_preview
    from simplecadapi.versioning.geometry import inspect_product

    targets = targets.copy()
    run = run_notebook(path, timeout=150)
    scene = compile_preview(run.product)
    ids = [node.node_id for node in scene.nodes]
    if not ids:
        raise ValueError("No model instances")
    if scene.motion:
        for joint in motion_data(scene.motion)["joints"]:
            for target in joint["targets"]:
                if not any(n == target or n.startswith(target + "/") for n in ids):
                    raise ValueError("Missing motion target: " + target)
    geometry = inspect_product(run.product, scene)
    change = targets.pop("placement_change", None)
    shaft = targets.get("assembly", {}).get("shaft_drawing")
    step_bodies = [] if shaft and step is not None and not change and not scene.motion else None
    readback = [] if change and step is not None else None
    if step is not None:
        from simplecadapi.versioning.geometry import export_checked_step

        export_checked_step(run.definition, geometry, step, readback_parts=readback,
                            readback_bodies=step_bodies)
    poses = targets.pop("poses", [])
    allowed = {frozenset(pair) for pair in targets.pop("allowed", [])}
    if any(len(pair) != 2 or not pair.issubset(ids) for pair in allowed):
        raise ValueError("Allowed fit requires two distinct existing node IDs")
    inspect_pairs = targets.pop("interference", False)
    checks = measure(run.product, geometry["bounds"], targets, scene=scene, step_bodies=step_bodies)
    if inspect_pairs:
        for pose in [None, *poses]:
            checks.extend(
                interference(scene, geometry["parts"], pose=pose, allowed=allowed)
            )

    extra = {}
    if change or scene.motion or len(ids) > 1:
        from .placement_change import check_placement

        extra["placement"] = check_placement(
            scene, geometry, poses, change, checks, readback=readback
        )
    if "assembly" in targets:
        unverified = targets["assembly"]["unverified"]
        if step_bodies is not None and inspect_pairs:
            unverified = [item for item in unverified
                          if item not in ("轴线", "未列入实测的其余尺寸和装配关系")]
        status = "partial" if unverified or not checks else "full"
        extra["coverage"] = {
            "status": status if all(c["ok"] for c in checks) else "failed",
            "unverified": unverified,
        }
    root = Path.cwd()
    sources = sorted(
        {
            file.relative_to(root).as_posix()
            for file in {path, *run.dependencies}
            if file.is_relative_to(root) and file.suffix == ".py"
        }
    )
    return {
        "sources": sources,
        "nodes": ids,
        "definitions": len({n.definition_id for n in scene.nodes}),
        "instances": len(ids),
        "motion_joints": len((scene.motion or {}).get("joints", [])),
        "bounds": geometry["bounds"],
        "volume": geometry["volume"],
        "step_valid": step is not None,
        "checks": checks,
        **extra,
    }


if __name__ == "__main__":
    import json
    import sys

    result = rebuild(Path(sys.argv[1]), json.load(sys.stdin))
    print("SCA_ACCEPTANCE " + json.dumps(result, allow_nan=False))
