"""Measure explicit assembly features on placed solids, independent of node names."""

from __future__ import annotations

import math
from itertools import product

from . import local_features

_AXES = "xyz"


def _center(bounds, axis):
    i = _AXES.index(axis)
    return (bounds[i] + bounds[i + 3]) / 2


def _size(bounds, axis):
    i = _AXES.index(axis)
    return bounds[i + 3] - bounds[i]


def _score(bounds, dimensions, centers):
    return sum(abs(_size(bounds, k) - v) for k, v in dimensions.items()) + sum(
        abs(_center(bounds, k) - v) for k, v in centers.items()
    )


def _cylinder_checks(group, body, emit):
    import simplecadapi as scad

    from .model_acceptance import _cylinders

    axis = group.get("axis", "z")
    if axis != "z":
        # Align the requested axis with +Z before testing the actual walls.
        shift = (_AXES.index(axis) + 1) % 3
        rotation = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]]
        body = scad.transform_rsolid(
            body, rotation[shift:] + rotation[:shift] + [[0, 0, 0, 1]]
        )
    bounds = body._bounds()
    cx, cy = _center(bounds, "x"), _center(bounds, "y")
    inner = []
    outer = []
    holes = {}
    for x, y, d, inside, through in _cylinders(body):
        x, y = x - cx, y - cy
        if math.hypot(x, y) < 1e-5 and (
            "bore" in group or "pcd" in group or "diameter" in group
        ):
            if through:
                inner.append(d)
            if not inside:
                outer.append(d)
        elif inside:
            # A counterbore has two concentric walls but only one hole.
            key = round(x, 6), round(y, 6)
            if key not in holes or holes[key][0] > d:
                holes[key] = (d, through)
    if "bore" in group:
        emit("bore", min(inner, default=None), group["bore"], axis=axis)
    if "diameter" in group:
        emit("diameter", max(outer, default=None), group["diameter"], axis=axis)
    if "holes" in group:
        emit("holes", len(holes), group["holes"], tolerance=0)
    if "pcd" in group and not holes:
        emit("pcd", None, group["pcd"], reason="No off-axis cylindrical walls")
    for (x, y), (d, through) in holes.items():
        point = [x + cx, y + cy]
        if "pcd" in group:
            emit("pcd", 2 * math.hypot(x, y), group["pcd"], center=point)
        if "hole_diameter" in group:
            emit("hole_diameter", d, group["hole_diameter"], center=point)
        if group.get("through"):
            emit("through", int(through), 1, tolerance=0, center=point)
    if group.get("pcd") and group.get("holes") and len(holes) > 1:
        angles = sorted(math.atan2(y, x) for x, y in holes)
        pitch = math.tau / group["holes"]
        for i, angle in enumerate(angles):
            gap = (angle - angles[i - 1]) % math.tau
            emit("pitch_error", abs(gap - pitch) * group["pcd"] / 2, 0)

    return [(x + cx, y + cy) for x, y in holes]


def _match_axes(points, expected, emit):
    remaining = list(points)
    for center in expected:
        nearest = min(remaining, key=lambda p: math.dist(p, center), default=None)
        offset = math.dist(nearest, center) if nearest is not None else None
        emit("axis_offset", offset, 0, center=center)
        if nearest is not None:
            remaining.remove(nearest)


def measured_fit(shaft_d, bore_d, shaft_xy, bore_xy):
    return (bore_d - shaft_d) / 2, math.dist(shaft_xy, bore_xy)


def check_fit(bodies, fit, check):
    # A simple sleeve has one complete inner wall; its mating shaft is a
    # different occurrence with one complete outer cylindrical wall.
    surfaces = [(k, axis, xy, d, lo, hi, inside)
                for k, body in bodies.items()
                for axis, xy, d, lo, hi, fraction, inside in local_features.walls(body)
                if math.isclose(fraction, 1, abs_tol=1e-6)]
    bores = [s for s in surfaces if s[-1]]
    if len(bores) != 1:
        check("fit.bore_count", len(bores), 1, tolerance=0)
        return
    sleeve, axis, center, bore, lo, hi, _ = bores[0]
    shafts = [s for s in surfaces if s[0] != sleeve and not s[-1]]
    if len(shafts) != 1 or shafts[0][1] != axis:
        check("fit.axis", None, 0, reason="Cannot resolve one parallel shaft and bore")
        return
    shaft, _, point, d, a, b, _ = shafts[0]
    gap, offset = measured_fit(d, bore, point, center)
    target = (fit["bore"] - fit["shaft"]) / 2
    detail = dict(nodes=[shaft, sleeve], axis="xyz"[axis])
    check("fit.shaft", d, fit["shaft"], **detail)
    check("fit.bore", bore, fit["bore"], **detail)
    check("fit.radial_gap", gap, target, **detail)
    check("fit.axis_offset", offset, 0, **detail)
    check("fit.positive_clearance", int(gap > offset), 1, tolerance=0, **detail)
    check("fit.engaged", int(min(b, hi) > max(a, lo)), 1, tolerance=0, **detail)
    for key, value in (("shaft_length", b-a), ("sleeve_length", hi-lo)):
        if key in fit:
            check("fit." + key, value, fit[key], **detail)


def measure_assembly(scene, spec, check):
    """Assign each requested occurrence at most once using its dimensions and centre."""
    from simplecadapi.versioning.geometry import _world_body

    if "instances" in spec:
        check("instances", len(scene.nodes), spec["instances"], 0)
    if not spec["groups"] and "fit" not in spec:
        return
    bodies = {
        n.node_id: _world_body(scene.solids[n.part_key], n.placement)
        for n in scene.nodes
    }
    if "fit" in spec:
        check_fit(bodies, spec["fit"], check)
    remaining = {key: body._bounds() for key, body in bodies.items()}
    slider_axes = []
    for group in spec["groups"]:
        role = group["role"]
        centers = group["centers"]
        dimensions = dict(group["dimensions"])
        if group.get("diameter"):
            for axis in _AXES:
                if axis != group["axis"]:
                    dimensions[axis] = group["diameter"]
        search = {**group.get("hint", {}), **dimensions}
        matched = []
        for target in product(*centers.values()):
            point = dict(zip(centers, target))
            if not remaining:
                check(f"{role}.occurrence", 0, 1, 0, reason="Missing occurrence")
                continue
            scores = {k: _score(b, search, point) for k, b in remaining.items()}
            best = min(scores.values())
            candidates = [
                k for k, v in scores.items() if math.isclose(v, best, abs_tol=1e-6)
            ]
            key = candidates[0]
            # Tied envelopes (or an isolated PCD target) cannot be resolved by
            # declaration order. Use measured cylindrical walls to break ties.
            if len(candidates) > 1 and group.keys() & {
                "bore",
                "diameter",
                "holes",
                "pcd",
            }:
                minimum = math.inf
                for candidate in candidates:
                    errors = []

                    def error(_, actual, expected, *, errors=errors, **meta):
                        errors.append(
                            abs(actual - expected) if actual is not None else math.inf
                        )

                    _cylinder_checks(group, bodies[candidate], error)
                    total = sum(errors)
                    if total < minimum:
                        minimum, key = total, candidate
                    if minimum < 1e-7:
                        break
            bounds = remaining.pop(key)
            matched.append(bounds)

            def emit(feature, actual, expected, *, node=key, role=role, **meta):
                check(f"{role}.{feature}", actual, expected, node=node, **meta)

            for axis, value in group["dimensions"].items():
                emit(f"size_{axis}", _size(bounds, axis), value)
            for axis, value in point.items():
                emit(f"center_{axis}", _center(bounds, axis), value)
            if group.keys() & {"bore", "diameter", "holes", "pcd"}:
                axes = _cylinder_checks(group, bodies[key], emit)
                if "local_holes" in group:
                    offsets = group["local_holes"]
                    expected = [(_center(bounds, "x") + x, _center(bounds, "y") + y)
                                for x, y in product(offsets["x"], offsets["y"])]
                    _match_axes(axes, expected, emit)
                    slider_axes.extend(axes)
                if group.get("match_slider"):
                    emit("matching_axes", len(slider_axes), group["holes"], tolerance=0)
                    _match_axes(axes, slider_axes, emit)
            if "counter" in group:
                local_features.counterbores(bodies[key], group["counter"], emit, group.get("holes"))
            if "slot" in group:
                local_features.slots(bodies[key], group["slot"], emit)
            if "groove" in group:
                local_features.groove(bodies[key], group["groove"], emit)
        for axis, values in centers.items():
            if len(values) == 2 and len(matched) == 2:
                actual = abs(_center(matched[0], axis) - _center(matched[1], axis))
                check(f"{role}.spacing_{axis}", actual, values[1] - values[0])
