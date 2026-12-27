"""Position references from explicit drawing constraints after a failed initial build."""

from __future__ import annotations

import math
import re
from itertools import product

from .assembly_geometry import _center, _score, _size
from .assembly_requirements import _UNIT, _number, _symmetric, assembly_targets

_ROLES = {
    "rail": r"导轨",
    "slider": r"滑块",
    "table": r"台面|顶板|底板|工作台",
    "pin": r"销",
    "nut": r"螺母",
    "flange": r"法兰",
    "seat": r"两座|支座|轴承座|座体",
    "sleeve": r"轴套",
    "shaft": r"丝杠|丝杆|传动轴|实心轴|轴(?:保持)?(?:不变|不动|固定)",
}
# A tiny angular pitch can imply hundreds of thousands of fasteners. Keep the
# explicit occurrence list and geometric pairing bounded on ambiguous input.
_MAX_OCCURRENCES = 512


def _points(centers):
    for values in product(*centers.values()):
        yield dict(zip(centers, values))


def _interval(text, axis, unit):
    match = re.search(
        rf"{axis}\s*(?:从|由|=)\s*([+-]?\d+(?:\.\d+)?)\s*(mm|cm|毫米|厘米)?"
        r"\s*(?:至|到)\s*([+-]?\d+(?:\.\d+)?)\s*(mm|cm|毫米|厘米)?",
        text,
    )
    if match:
        low = float(match[1]) * _UNIT[match[2] or match[4] or unit]
        high = float(match[3]) * _UNIT[match[4] or match[2] or unit]
        if high > low and math.isfinite(high - low):
            return low, high
    return None


def _shaft(text, unit, axis):
    """Only assign transverse coordinates with an explicit origin or axis line."""
    for clause in re.findall(r"(?:实心轴|丝杠|丝杆|传动轴)[^。；;\n]*", text):
        centers = {}
        if interval := _interval(clause, axis, unit):
            lo, hi = interval
            line = re.search(r"轴线\s*([xyz]\s*=[^。；;\n]+)", text)
            if line:
                for a in "xyz":
                    value = _number(line[1], rf"{a}\s*=", unit)
                    if a != axis and value is not None:
                        centers[a] = [value]
        elif axis == "z" and "原点为底面中心" in clause:
            lo, hi = 0, _number(clause, "长", unit)
            centers.update(x=[0], y=[0])
        else:
            continue
        if hi is not None and math.isfinite(hi - lo) and hi > lo:
            centers[axis] = [(hi + lo) / 2]
            return {
                "role": "shaft",
                "dimensions": {axis: hi - lo},
                "centers": centers,
            }
    return None


def _align(group, shaft, text, unit):
    """Share the shaft's stated axis with coaxial parts, not the seat envelope."""
    line = shaft["centers"]
    centers = group["centers"]
    if group["role"] == "nut" and re.search(r"螺母(?:为|与丝杠)?同轴", text):
        for a in "xy":
            if a in line:
                centers[a] = line[a]
    if "轴线同上" not in text or "z" not in line or "y" not in line:
        return
    if group["role"] == "sleeve" and "居中" in text:
        centers.update(y=line["y"], z=line["z"])
    if group["role"] == "seat" and "平面中点重合" in text:
        centers["y"] = line["y"]
        radius = _number(text, r"环座[^。；;]*?外半径", unit)
        bottom = _number(text, r"底脚[^。；;]*?底面\s*z", unit)
        if radius and bottom is not None:
            top = line["z"][0] + radius
            centers["z"] = [(top + bottom) / 2]
            group["dimensions"]["z"] = top - bottom


def _pins(text, unit, group, axis):
    """Expand pins located by a local hole pattern or by a counterbore shoulder."""
    if "每孔" not in text or "销" not in text:
        return
    if group["role"] == "slider":
        clause = re.search(r"(?:每块|滑块)[^。；;]*?局部([^。；;]*?)通孔", text)
        local = _symmetric(clause[1], unit) if clause else {}
        pin = re.search(r"每孔[^。；;]*?销[^。；;]*?杆([^。；;]*?)头([^。；;]+)", text)
        stem = _interval(pin[1], "z", unit) if pin else None
        head = _interval(pin[2], "z", unit) if pin else None
        if not stem or not head or not math.isclose(stem[1], head[0]):
            return
        if axis in local and local.keys() <= group["centers"].keys():
            for center in _points(group["centers"]):
                for point in _points(local):
                    centers = {a: [center[a] + val] for a, val in point.items()}
                    centers["z"] = [(stem[0] + head[1]) / 2]
                    yield {
                        "role": "pin",
                        "dimensions": {"z": head[1] - stem[0]},
                        "centers": centers,
                    }
    elif group["role"] in {"nut", "flange"} and axis == "z" and "z" in group["centers"]:
        # The pin head seats on the shoulder and the stem ends flush with the disk.
        depth = _number(text, r"盘底向上沉入", unit)
        head = _number(text, r"头半径[^。；;]*?厚", unit)
        thick = _number(text, r"(?:圆盘|安装盘|底端并)[^。；;]*?厚", unit)
        count = group.get("holes", 0)
        start = re.search(r"从\s*([+-]?)\s*([xy])\s*起", text)
        if not (
            0 < count <= _MAX_OCCURRENCES
            and start
            and group.get("pcd")
            and {"x", "y"} <= group["centers"].keys()
            and "头顶贴沉孔台阶" in text
            and "至盘顶" in text
            and depth
            and head
            and thick
        ):
            return
        low = group["centers"]["z"][0] - group["dimensions"]["z"] / 2
        bottom, top = low + depth - head, low + thick
        radius = group["pcd"] / 2
        origin = (math.pi / 2 if start[2] == "y" else 0) + (
            math.pi if start[1] == "-" else 0
        )
        for index in range(count):
            angle = origin + index * math.tau / count
            yield {
                "role": "pin",
                "dimensions": {"z": top - bottom},
                "centers": {
                    "x": [group["centers"]["x"][0] + radius * math.cos(angle)],
                    "y": [group["centers"]["y"][0] + radius * math.sin(angle)],
                    "z": [(bottom + top) / 2],
                },
            }


def drawing_targets(original, axis, *, distance, span, scope, text):
    """Resolve only complete, user-specified sets of fixed and moving occurrences."""
    original = original.lower().replace("−", "-")
    spec = assembly_targets(original, {})
    units = re.search(
        r"单位\s*(?:为|[:：])?\s*(mm|毫米|cm|厘米|米|m\b|英寸|inch(?:es)?)", original
    )
    unit = units[1] if units else "mm"
    coordinate = "xyz"[axis]
    groups = list(spec["groups"])
    shaft = _shaft(original, unit, coordinate)
    if shaft:
        groups.append(shaft)
    for entry in spec["groups"]:
        if shaft:
            _align(entry, shaft, original, unit)
        groups.extend(_pins(original, unit, entry, coordinate))
    roles = {g["role"] for g in groups}
    if not groups or any(coordinate not in g["centers"] for g in groups):
        return []
    if scope != "all":
        named = {role for role, pattern in _ROLES.items() if re.search(pattern, text)}
        if not span and scope not in roles:
            return []
        if named != roles:
            return []

    targets = []
    for group in groups:
        role = group["role"]
        dimensions = {**group.get("hint", {}), **group["dimensions"]}
        for point in _points(group["centers"]):
            before = point[coordinate]
            if span:
                old, new = span
                if role in {"seat", "sleeve"} and math.isclose(
                    abs(before), old, abs_tol=0.1
                ):
                    offset = math.copysign(new, before) - before
                elif role == "shaft":
                    offset = 0
                else:
                    return []
            else:
                offset = 0 if role == scope else distance
            point[coordinate] += offset
            if not all(map(math.isfinite, (*dimensions.values(), *point.values()))):
                return []
            targets.append(
                {
                    "role": role,
                    "dimensions": dimensions,
                    "centers": point,
                    "offset": offset,
                }
            )
    if len(targets) > _MAX_OCCURRENCES or len(targets) != spec.get(
        "instances", len(targets)
    ):
        return []
    if not any(t["offset"] for t in targets):
        return []
    return targets


def match_drawing(parts, targets):
    """Bind by geometry, not generated instance names, in model and STEP coordinates."""
    if not targets or len(parts) != len(targets):
        return None
    available = set(parts)
    matched = {}
    # Bind dimensioned bodies before dependent centers such as matching pins.
    for item in sorted(targets, key=lambda t: -len(t["dimensions"])):
        dims, point = item["dimensions"], item["centers"]
        key = min(
            available,
            key=lambda k: (
                round(_score(parts[k], dims, {}), 6),
                _score(parts[k], {}, point),
                k,
            ),
        )
        available.remove(key)
        matched[key] = item
    return matched


def drawing_errors(parts, matched):
    if not matched or matched.keys() != parts.keys():
        return None
    return {
        key: max(
            [abs(_center(parts[key], a) - v) for a, v in item["centers"].items()]
            + [abs(_size(parts[key], a) - v) for a, v in item["dimensions"].items()]
        )
        for key, item in matched.items()
    }
