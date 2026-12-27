"""Independent reference solids for the industrial suite, in world coordinates.

These solids never go to DirectChat or the worker. The authored notebooks use
local part definitions and assembly placements. The reference instead builds
each occurrence directly at the requested coordinates from the drawing.
"""

import math

import simplecadapi as scad
from simplecadapi.versioning.geometry import _native, _solids
from tools.check_submission import compare


def box(a, b, z0, z1, x=0, y=0):
    return scad.make_box_rsolid(a, b, z1 - z0, bottom_face_center=(x, y, z0))


def z(r, a, b, x=0, y=0):
    return scad.make_cylinder_rsolid(r, b - a, bottom_face_center=(x, y, a))


def axis(r, c, w):
    return scad.make_cylinder_rsolid(
        r, w, axis=(1, 0, 0), bottom_face_center=(c - w / 2, 0, 36.5)
    )


def _reference(name, turn):
    assert turn in (1, 2)
    parts = {}
    if name == "bnf":
        low = 72 + 40 * (turn - 1)
        parts["shaft"] = z(10, 0, 240)
        flange = scad.union(z(33.5, low, low + 11), z(22, low + 10, low + 56))
        cuts = [z(10.2, low - 1, low + 57)]
        for i in range(6):
            a = math.radians(60 * i)
            p = (27.5 * math.cos(a), 27.5 * math.sin(a))
            cuts.append(
                scad.union(z(4.75, low - 1, low + 5.5, *p), z(2.75, low, low + 12, *p))
            )
            parts[f"pin{i}"] = scad.union(
                z(4.5, low + 0.5, low + 5.5, *p), z(2.5, low + 5, low + 11, *p)
            )
        parts["nut"] = scad.cut_rsolid(flange, cuts)
    elif name == "ucp":
        parts["axle"] = axis(12.4, 0, 260)
        for i, sign in enumerate((-1, 1)):
            x = sign * (80 + 20 * (turn - 1))
            raw = scad.union(box(38, 140, 0, 13, x), axis(34, x, 23))
            slots = []
            for y in [-52.5, 52.5]:
                slots.append(
                    scad.union(
                        scad.union(box(14, 4, -2, 15, x, y), z(7, -2, 15, x, y - 2)),
                        z(7, -2, 15, x, y + 2),
                    )
                )
            parts[f"seat{i}"] = scad.cut_rsolid(raw, [axis(23, x, 40), *slots])
            parts[f"bush{i}"] = scad.cut_rsolid(axis(22.8, x, 34), [axis(12.5, x, 36)])
    elif name == "hsr":
        d = 40 * (turn - 1)
        holes = []
        for j, y in enumerate((-60, 60)):
            bores = [
                scad.union(z(5.5, 13, 23, u, y), z(3.5, -1, 14, u, y))
                for u in range(-150, 151, 60)
            ]
            parts[f"rail{j}"] = scad.cut_rsolid(box(360, 23, 0, 22, 0, y), bores)
            for i, x in enumerate((d - 65, d + 65)):
                cuts = [box(90, 23.4, 5, 22.2, x, y)]
                for dx in (-22.5, 22.5):
                    for dy in (-28.5, 28.5):
                        p = (x + dx, y + dy)
                        parts[f"pin{len(holes)}"] = scad.union(
                            z(4, 6.5, 46.5, *p), z(6, 46, 51, *p)
                        )
                        bore = z(4.5, 4, 48, *p)
                        cuts.append(bore)
                        holes.append(bore)
                parts[f"block{j}{i}"] = scad.cut_rsolid(
                    box(83.1, 70, 6, 36, x, y), cuts
                )
        parts["table"] = scad.cut_rsolid(box(240, 210, 36, 46, d), holes)
    else:
        raise ValueError(name)
    return parts


def check_step(path, case, turn):
    """Match unique envelopes, then check both Boolean differences per solid."""
    expected = _reference(case, turn)
    actual = list(
        _solids(_native.import_step(path, require_valid=True)._native_wrapped)
    )
    assert len(actual) == len(expected), (
        case,
        turn,
        "solid count",
        len(actual),
        len(expected),
    )
    for label, body in expected.items():
        target = body._bounds()
        nearest = min(
            range(len(actual)), key=lambda i: math.dist(actual[i]._bounds(), target)
        )
        other = actual.pop(nearest)
        measured = other._bounds()
        error = max(abs(a - b) for a, b in zip(target, measured))
        assert error <= 0.01, (case, turn, label, "bounds mm", measured, target)
        delta = compare(body, other) + compare(other, body)
        assert delta <= 0.001, (case, turn, label, "symmetric difference mm³", delta)
