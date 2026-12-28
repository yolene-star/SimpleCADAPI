"""Local measurements in world coordinates, independent of notebook names."""
import math

import simplecadapi as scad
from simplecadapi._cpp._native import _occt as occ


def inner_wall(raw, cylinder):
    """Face reversal and an indirect cylinder frame each flip the surface normal."""
    frame = cylinder.Position()
    a, b, c = frame.XDirection(), frame.YDirection(), frame.Direction()
    handedness = (
        (a.Y() * b.Z() - a.Z() * b.Y()) * c.X()
        + (a.Z() * b.X() - a.X() * b.Z()) * c.Y()
        + (a.X() * b.Y() - a.Y() * b.X()) * c.Z()
    )
    return (raw.Orientation() == occ.TopAbs_REVERSED) != (handedness < 0)


def walls(body):
    for face in scad.ql.faces().where(scad.ql.prop("geom.type", "==", "CYLINDER")).resolve(body):
        raw = face._native_wrapped
        cylinder = occ.BRepAdaptor_Surface(raw).Cylinder()
        direction = cylinder.Axis().Direction()
        vector = [direction.X(), direction.Y(), direction.Z()]
        axis = max(range(3), key=lambda i: abs(vector[i]))
        if abs(vector[axis]) < 1 - 1e-8:
            continue
        center = cylinder.Location()
        xy = tuple(v for i, v in enumerate((center.X(), center.Y(), center.Z())) if i != axis)
        lo, hi = face._bounds()[axis::3]
        d = 2 * cylinder.Radius()
        fraction = face.get_area() / (math.pi * d * (hi - lo))
        yield axis, xy, d, lo, hi, fraction, inner_wall(raw, cylinder)


def counterbores(body, spec, emit, count):
    lo, hi = body._bounds()[2::3]
    surface = hi if spec["top"] else lo
    found = []
    for axis, xy, d, a, b, fraction, inner in walls(body):
        if axis != 2 or not inner or not math.isclose(fraction, 1, abs_tol=1e-6):
            continue
        if abs((b if spec["top"] else a) - surface) > 1e-5 or b-a >= hi-lo-1e-5:
            continue
        found.append((xy, d, b-a))
    xs = spec.get("xs", [])
    emit("counterbore_count", len(found), len(xs) or count or 1, tolerance=0)
    for i, (xy, d, depth) in enumerate(sorted(found)):
        emit("counterbore_diameter", d, spec["diameter"], center=xy)
        emit("counterbore_depth", depth, spec["depth"], center=xy)
        if i < len(xs):
            emit("counterbore_x", xy[0], xs[i], center=xy)
            bounds = body._bounds()
            emit("counterbore_y", xy[1], (bounds[1]+bounds[4])/2, center=xy)


def slots(body, spec, emit):
    bounds = body._bounds()
    cx, cy = ((bounds[i] + bounds[i+3])/2 for i in (0, 1))
    ends = [(xy, d, a, b) for axis, xy, d, a, b, fraction, inner in walls(body)
            if axis == 2 and inner and math.isclose(fraction, .5, abs_tol=1e-5)]
    emit("slot_ends", len(ends), 2*len(spec["ys"]), tolerance=0)
    along = "xy".index(spec["axis"])
    for y in spec["ys"]:
        center = (cx + spec["x"], cy + y)
        pair = sorted(ends, key=lambda e: math.dist(e[0], center))[:2]
        if len(pair) < 2:
            break
        for e in pair:
            ends.remove(e)
        (u, d1, a1, b1), (v, d2, a2, b2) = pair
        for j in range(2):
            emit("slot_center_" + "xy"[j], (u[j]+v[j])/2, center[j])
        emit("slot_direction_error", abs(u[1-along]-v[1-along]), 0)
        emit("slot_length", abs(u[along]-v[along])+(d1+d2)/2, spec["length"])
        for d in (d1, d2):
            emit("slot_width", d, spec["width"])
        emit("slot_floor", max(a1, a2)-bounds[2], 0)
        # A residual web anywhere between the two end walls blocks the slot.
        from simplecadapi.versioning.geometry import _solids
        a, b = min(a1, a2), max(b1, b2)
        size = [min(d1, d2)*0.9999]*2
        size[along] = abs(u[along]-v[along])
        if size[along] > 1e-6:
            probe = scad.make_box_rsolid(*size, b-a+2, bottom_face_center=(
                (u[0]+v[0])/2, (u[1]+v[1])/2, a-1))
            op = occ.BRepAlgoAPI_Common(body._native_wrapped, probe._native_wrapped)
            if not op.IsDone() or op.Shape().IsNull():
                raise ValueError("Unable to measure slot opening")
            emit("slot_open", int(next(_solids(op.Shape()), None) is None), 1, tolerance=0)


def groove(body, spec, emit):
    x, y, z, X, Y, Z = body._bounds()
    floors = []
    for face in scad.ql.faces().where(scad.ql.prop("geom.type", "==", "PLANE")).resolve(body):
        a,b,c,d,e,f = face._bounds()
        if abs(c-f) < 1e-5 and z+1e-5 < c < Z-1e-5 and abs(d-a-(X-x)) < 1e-5:
            floors.append((e-b, c-z, (e+b-Y-y)/2))
    emit("groove_floor_count", len(floors), 1, tolerance=0)
    if len(floors) == 1:
        width, depth, offset = floors[0]
        emit("groove_width", width, spec["width"])
        emit("groove_depth", depth, spec["depth"])
        emit("groove_center", offset, 0)
