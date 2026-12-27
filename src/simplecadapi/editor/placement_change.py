"""Record the measured static geometry, separate from sampled inspection poses."""

from __future__ import annotations

import json
import math
import re


def _baseline(rows):
    for row in reversed(rows):
        if row.get("role") != "assistant":
            continue
        for part in row["parts"]:
            value = part["content"]
            if part["type"] == "tool" and value.get("name") == "model_acceptance":
                event = json.loads(value["text"])
                if event.get("status") in ("built", "checked"):
                    return event.get("placement", {}).get("static")
    return None


def _offsets(previous, axis, text, distance):
    if re.search(r"整机整体|整机一起|所有零件|整个装配体", text):
        return dict.fromkeys(previous, distance)
    locked = re.search(
        r"(丝杠|丝杆|导轨|底座|机架|基座|轴)(?:保持)?(?:固定|不动|不变)", text
    )
    if not locked:
        return None
    kind = locked[1]
    if kind == "导轨":
        names = r"rail|导轨"
    elif kind in {"底座", "机架", "基座"}:
        names = r"base|frame|底座|机架|基座"
    else:
        names = r"screw|shaft|axle|丝杠|丝杆"
    fixed = {
        k for k in previous if re.search(names, k.rsplit("/", 1)[-1], re.IGNORECASE)
    }
    # Two equal, axial, longest rails may have neutral instance IDs ("left", "right").
    if not fixed and kind == "导轨" and re.search(r"(?:两|2|双)条?导轨", text):
        spans = {k: v[axis + 3] - v[axis] for k, v in previous.items()}
        longest = max(spans.values())
        fixed = {k for k, v in spans.items() if math.isclose(v, longest, abs_tol=1e-6)}
        if len(fixed) != 2 or any(
            spans[k]
            <= max(previous[k][j + 3] - previous[k][j] for j in range(3) if j != axis)
            for k in fixed
        ):
            return None
    if not fixed or len(fixed) == len(previous):
        return None
    return {k: 0 if k in fixed else distance for k in previous}


def placement_request(rows, text):
    """Only compare against the most recent accepted snapshot, never an assistant claim."""
    previous = _baseline(rows)
    if not previous:
        return None
    text = text.replace("−", "-")
    span = re.search(
        r"(?:两座|支座|轴承座)间距(?:从|由)\s*(\d+(?:\.\d+)?)\s*(?:mm|毫米)?\s*改为\s*(\d+(?:\.\d+)?)\s*(?:mm|毫米)?(?:[，,。 ]|$)",
        text,
    )
    sym = re.search(r"关于\s*([XYZ])\s*=\s*0\s*对称", text, re.IGNORECASE)
    if span and sym:
        axis = "XYZ".index(sym[1].upper())
        old, new = (float(v) / 2 for v in span.groups())
        offsets = {}
        for key, v in previous.items():
            center = (v[axis] + v[axis + 3]) / 2
            offsets[key] = (
                math.copysign(new, center) - center
                if abs(abs(center) - old) < 0.1
                else 0
            )
        if not any(offsets.values()):
            return None
        static = True
    else:
        move = re.search(
            r"沿\s*([+-]?)\s*([XYZ])\s*(?:方向)?\s*(进给|平移|移动)\s*(\d+(?:\.\d+)?)\s*(mm|毫米|cm|厘米|圈)",
            text,
            re.IGNORECASE,
        )
        if not move:
            return None
        axis = "XYZ".index(move[2].upper())
        distance = float(move[4]) * (-1 if move[1] == "-" else 1)
        if move[5] == "圈":
            lead = re.search(
                r"导程\s*(?:为|=)?\s*(\d+(?:\.\d+)?)\s*(?:mm|毫米)", text, re.IGNORECASE
            )
            if not lead:
                return None
            distance *= float(lead[1])
        elif move[5].lower() in {"cm", "厘米"}:
            distance *= 10
        if not math.isfinite(distance):
            return None
        offsets = _offsets(previous, axis, text, distance)
        if not offsets:
            return None
        static = bool(
            re.search(r"末态|静态|最终位置|导出|step", text, re.IGNORECASE)
        ) or (move[3] != "进给" and not re.search("关节|动画|演示|行程", text))
    return {
        "previous": previous,
        "axis": axis,
        "offsets": offsets,
        "static_required": static,
    }


def _deviations(parts, change):
    previous = change["previous"]
    if set(parts) != set(previous):
        return None
    errors = {}
    for key, values in parts.items():
        before = previous[key]
        expected = before[:6]
        for i in (change["axis"], change["axis"] + 3):
            expected[i] += change["offsets"][key]
        if not all(
            math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-5)
            for a, b in zip(values[6:], before[6:])
        ):
            return None
        errors[key] = max(abs(a - b) for a, b in zip(expected, values[:6]))
    return errors


def _sample(scene, parts, pose):
    import simplecadapi as scad

    from ..scene.presentation import motion_data
    from ..versioning.geometry import _world_body
    from .inspection_motion import joint_matrix, validate_pose

    joints = motion_data(scene.motion)["joints"]
    validate_pose(joints, pose)
    result = {}
    for node in scene.nodes:
        key = node.node_id
        body = _world_body(scene.solids[node.part_key], node.placement)
        moved = scad.transform_rsolid(body, joint_matrix(key, joints, pose).tolist())
        result[key] = [*moved._bounds(), *parts[key][6:]]
    return result


def check_placement(scene, geometry, poses, change, checks):
    parts = {
        part["id"]: [*part["bounds"], part["volume"], part["area"]]
        for part in geometry["parts"]
    }
    record = {"static": parts, "samples": poses, "has_motion": bool(scene.motion)}
    if not change:
        return record
    tol = 0.1
    errors = _deviations(parts, change)
    record["static_match"] = bool(errors and max(errors.values()) <= tol)
    record["axis"] = "XYZ"[change["axis"]]
    record["offsets_mm"] = change["offsets"]
    record["sample_match"] = None
    if scene.motion:
        for pose in poses:
            trial = _deviations(_sample(scene, parts, pose), change)
            if trial and max(trial.values()) <= tol:
                record["sample_match"] = pose
                break
    if not change["static_required"] and record["sample_match"]:
        checks.append(
            {
                "feature": "sampled_position_error",
                "ok": True,
                "actual": max(trial.values()),
                "expected": 0,
                "pose": record["sample_match"],
                "tolerance": tol,
                "unit": "mm",
            }
        )
    elif errors:
        for key, err in errors.items():
            checks.append(
                {
                    "feature": "static_position_error",
                    "ok": err <= tol,
                    "node": key,
                    "actual": err,
                    "expected": 0,
                    "deviation": err,
                    "tolerance": tol,
                    "unit": "mm",
                }
            )
    else:
        checks.append(
            {
                "feature": "unchanged_parts",
                "ok": False,
                "actual": None,
                "expected": len(change["previous"]),
                "reason": "The instance IDs, body volumes or surface areas changed.",
            }
        )
    return record
