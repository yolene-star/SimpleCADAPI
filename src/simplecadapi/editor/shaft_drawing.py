"""Static, coaxial shaft drawings. Measure the exported solids, never notebook labels."""

import math
import re

from .assembly_requirements import _number
from .placement_reference import _shaft


def drawing(prompt, spec):
    """Require a closed dimension set. Additional or ambiguous clauses stay partial."""
    if spec.get("instances") != 5 or len(spec["groups"]) != 2:
        return None
    seat, sleeve = spec["groups"]
    slot = seat.get("slot", {})
    if (
        seat["role"] != "seat"
        or sleeve["role"] != "sleeve"
        or slot.get("axis") != "y"
        or sleeve.get("axis") != "x"
        or not {"bore", "diameter"} <= sleeve.keys()
        or not sleeve["dimensions"].get("x")
        or not seat.get("hint")
        or not seat["centers"].get("x")
        or seat["centers"] != sleeve["centers"]
    ):
        return None

    if len(prompt) > 8192 or re.search(r"\d{10}", prompt):
        return None
    text = re.sub(r"\s+", "", prompt.lower().replace("−", "-"))
    text = text.translate(str.maketrans("，、（）", ",,()"))
    # Recognise each geometric clause just once. A second axis, another
    # feature, a tolerance or a different unit must not silently disappear.
    clauses = {
        "units": r"单位(?:为|:|：)?(?:mm|毫米)",
        "axis": r"轴沿x,轴线y=#,z=#",
        "shaft": r"实心轴半径#,x(?:从|由|=)#(?:至|到)#",
        "seats": r"(?:两座|座体|轴承座)中心x=±#(?:,各由一件座体(?:及|和)一件轴套组成)?",
        "foot": (
            r"(?:每个)?座体将#[×x*]#[×x*]#的长方形底脚\(按xyz,底面z=#\)"
            r"与沿x的环座并为一体,环座宽#,外半径#,内半径#,轴线同上,(?:二者)?平面中点重合"
        ),
        "slots": r"底脚在局部x=#,y=±#各开一条竖直通槽,槽沿y总长#,宽#,两端半圆",
        "bush": r"(?:各)?轴套沿x宽#,内(?:半)?径#,外(?:半)?径#,轴向与环座居中",
        "total": r"(?:共|合计|总计)#件",
    }
    found = {}
    for sentence in filter(None, re.split("[。；;]", text)):
        if re.fullmatch(
            r"(?:从空项目)?(?:用simplecadapi)?(?:做|建立|创建)?(?:参数化)?装配体"
            r"(?:,实际运行整机并检查装配干涉)?|(?:检查装配干涉|检查干涉)"
            r"|参考[a-z0-9.-]+的双支点输送轴|各实例独立(?:,不做螺纹,滚道,倒角,装饰或其它零件)?",
            sentence,
        ):
            continue
        key = next(
            (
                k
                for k, pat in clauses.items()
                if re.fullmatch(pat.replace("#", r"[+-]?\d+(?:\.\d+)?"), sentence)
            ),
            None,
        )
        if not key or key in found:
            return None
        found[key] = sentence
    if found.keys() != clauses.keys():
        return None

    shaft = _shaft(text, "mm", "x")
    if not shaft or set(shaft["centers"]) != set("xyz"):
        return None
    x, y, z = (shaft["centers"][a][0] for a in "xyz")
    foot = found["foot"]
    a, b = (seat["hint"][k] for k in "xy")
    h = _number(foot, r"[×x*]\d+(?:\.\d+)?[×x*]", "mm")
    bottom = _number(foot, "底面z", "mm")
    w, outer, inner = (_number(foot, k, "mm") for k in ("环座宽", "外半径", "内半径"))
    r = _number(found["shaft"], "半径", "mm")
    if None in (h, bottom, w, outer, inner, r):
        return None
    gap = z - bottom - h
    # Analytic volume below assumes the foot intersects only the outer
    # cylinder, the slots clear the ring and neither slot breaks the edge.
    if not (
        0 < r <= sleeve["bore"] / 2 < sleeve["diameter"] / 2 <= inner <= gap < outer
        and z - outer >= bottom
        and 0 < w <= a
        and h > 0
        and slot["length"] > slot["width"] > 0
        and abs(slot["x"]) + slot["width"] / 2 < a / 2
        and outer < slot["ys"][1] - slot["length"] / 2
        and slot["ys"][1] + slot["length"] / 2 < b / 2
    ):
        return None
    return {
        "center": [x, y, z],
        "radius": r,
        "length": shaft["dimensions"]["x"],
        "foot": [a, b, h, bottom],
        "ring": [w, outer, inner],
    }


def measure(bodies, spec, check):
    """Match by world envelope and verify axial walls and independent volumes."""
    from .local_features import walls

    data = spec["shaft_drawing"]
    seat, sleeve = spec["groups"]
    x, y, z = data["center"]
    left = list(bodies)

    def inspect(role, cx, width, outer, inner=0, *, envelope=None, volume=None):
        bounds = envelope or (
            cx - width / 2,
            y - outer,
            z - outer,
            cx + width / 2,
            y + outer,
            z + outer,
        )
        if not left:
            check(role + ".step_body", None, 1)
            return
        body = left.pop(
            min(range(len(left)), key=lambda i: math.dist(left[i]._bounds(), bounds))
        )
        error = max(abs(u - v) for u, v in zip(bounds, body._bounds()))
        check(role + ".step_bounds", error, 0, 0.01, center_x=cx)
        surfaces = [s for s in walls(body) if s[0] == 0]
        for name, radius, inside in (("outer", outer, False), ("inner", inner, True)):
            if not radius:
                continue
            offsets = [
                max(
                    math.dist(center, (y, z)),
                    abs(d - 2 * radius),
                    abs(lo - cx + width / 2),
                    abs(hi - cx - width / 2),
                )
                for _, center, d, lo, hi, _, inward in surfaces
                if inward == inside
            ]
            check(
                f"{role}.{name}_axis_error",
                min(offsets, default=None),
                0,
                0.01,
                center_x=cx,
            )
        if volume is None:
            volume = math.pi * (outer**2 - inner**2) * width
        check(role + ".volume_mm3", body.get_volume(), volume, 0.001, center_x=cx)

    inspect("shaft", x, data["length"], data["radius"])
    w, outer, inner = data["ring"]
    a, b, h, bottom = data["foot"]
    slot = seat["slot"]
    d = slot["width"]
    area = d * (slot["length"] - d) + math.pi * d * d / 4
    gap = z - bottom - h
    overlap = outer**2 * math.acos(gap / outer) - gap * math.sqrt(outer**2 - gap**2)
    volume = (a * b - len(slot["ys"]) * area) * h + (
        math.pi * (outer**2 - inner**2) - overlap
    ) * w
    for cx in seat["centers"]["x"]:
        inspect(
            "sleeve",
            cx,
            sleeve["dimensions"]["x"],
            sleeve["diameter"] / 2,
            sleeve["bore"] / 2,
        )
        inspect(
            "seat",
            cx,
            w,
            outer,
            inner,
            volume=volume,
            envelope=(cx - a / 2, y - b / 2, bottom, cx + a / 2, y + b / 2, z + outer),
        )
