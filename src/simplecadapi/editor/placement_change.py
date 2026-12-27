"""Record the measured static geometry, separate from sampled inspection poses."""

from __future__ import annotations

import json
import math
import re

from .assembly_requirements import _UNIT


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


def _motion_scope(text):
    if re.search(r"整机整体|整机一起|所有零件|整个装配体", text):
        return "all"
    locked = re.search(
        r"(丝杠|丝杆|导轨|底座|机架|基座|轴)(?:保持)?(?:固定|不动|不变)", text
    )
    if not locked:
        return None
    if locked[1] == "导轨":
        return "rail"
    if locked[1] in {"底座", "机架", "基座"}:
        return "base"
    return "shaft"


def _offsets(previous, axis, text, distance):
    kind = _motion_scope(text)
    if not kind:
        return None
    if kind == "all":
        return dict.fromkeys(previous, distance)
    if kind == "rail":
        names = r"rail|导轨"
    elif kind == "base":
        names = r"base|frame|底座|机架|基座"
    else:
        names = r"screw|shaft|axle|丝杠|丝杆"
    fixed = {
        k for k in previous if re.search(names, k.rsplit("/", 1)[-1], re.IGNORECASE)
    }
    # Two equal, axial, longest rails may have neutral instance IDs ("left", "right").
    if not fixed and kind == "rail" and re.search(r"(?:两|2|双)条?导轨", text):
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


def _delivery(text):
    """A feed is an edit unless the user explicitly asks for a demonstration."""
    requested = re.sub(
        r"(?:无需|不用|不需要|不要|不必|不做|不)(?:再|额外)?\s*"
        r"(?:(?:导出|交付|保存)\s*(?:末态\s*)?(?:STEP)?|(?:制作|生成)?(?:STEP|动画|演示|预览|关节采样|运动采样))"
        r"|STEP\s*(?:仍|继续)?(?:保持)?(?:原位|不变|不动|初始)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    sample = bool(
        re.search(
            r"预览|动画|演示|(?:关节|运动|姿态|位姿)采样|(?:只|仅)(?:需|要求|看|做)?(?:运动|关节|行程)",
            requested,
        )
    )
    static = not sample or bool(
        re.search(
            r"导出|交付|STEP|末态|最终位置|静态(?:模型|位姿|位置)?(?:也|必须)?(?:到达|移动|平移|进给|改为)",
            requested,
            re.IGNORECASE,
        )
    )
    return static, sample


def placement_request(rows, text, *, baseline=None, original=None):
    """Use the verified recovery snapshot when supplied, else the last accepted turn."""
    previous = _baseline(rows) if baseline is None else baseline
    if not previous and baseline is None and original is None:
        return None
    previous = previous or {}
    distance = spacing = None
    text = text.replace("−", "-")
    span = re.search(
        r"(?:两座|支座|轴承座)间距(?:从|由)\s*(\d+(?:\.\d+)?)\s*(mm|毫米|cm|厘米)?\s*改为\s*(\d+(?:\.\d+)?)\s*(mm|毫米|cm|厘米)?(?:[，,。 ]|$)",
        text,
        re.IGNORECASE,
    )
    sym = re.search(r"关于\s*([XYZ])\s*=\s*0\s*对称", text, re.IGNORECASE)
    if span and sym:
        axis = "XYZ".index(sym[1].upper())
        old = float(span[1]) / 2 * _UNIT[(span[2] or span[4] or "mm").lower()]
        new = float(span[3]) / 2 * _UNIT[(span[4] or span[2] or "mm").lower()]
        if not math.isfinite(old + new):
            return None
        spacing = old, new
        offsets = {}
        for key, v in previous.items():
            center = (v[axis] + v[axis + 3]) / 2
            offsets[key] = (
                math.copysign(new, center) - center
                if abs(abs(center) - old) < 0.1
                else 0
            )
        if previous and not any(offsets.values()):
            return None
        static, sample = True, False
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
                r"导程\s*(?:为|=)?\s*(\d+(?:\.\d+)?)\s*(mm|毫米|cm|厘米)",
                text,
                re.IGNORECASE,
            )
            if not lead:
                return None
            distance *= float(lead[1]) * _UNIT[lead[2].lower()]
        else:
            distance *= _UNIT[move[5].lower()]
        if not math.isfinite(distance):
            return None
        offsets = _offsets(previous, axis, text, distance) if previous else {}
        if previous and not offsets:
            return None
        static, sample = _delivery(text)
    change = {
        "previous": previous,
        "axis": axis,
        "offsets": offsets,
        "static_required": static,
        "sample_required": sample,
    }
    if not previous:
        from .placement_reference import drawing_targets

        change["drawing"] = drawing_targets(
            original or "",
            axis,
            distance=distance,
            span=spacing,
            scope=_motion_scope(text),
            text=text,
        )
    return change


def _deviations(parts, change, *, sampled=False):
    if "drawing" in change:
        from .placement_reference import drawing_errors, match_drawing

        # A pitch can be smaller than the requested shift. Repeated fasteners
        # nearest the drawn targets in a sample can differ from those at rest.
        matched = (
            match_drawing(parts, change["drawing"]) if sampled else change["matched"]
        )
        return drawing_errors(parts, matched)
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


def _step_positions(parts, readback):
    """Match by measured volume and world bounds, never by STEP traversal order."""
    if len(parts) != len(readback):
        return None
    remaining = list(readback)
    measured = {}
    for key, part in parts.items():
        candidates = [
            (max(abs(a - b) for a, b in zip(bounds, part[:6])), i)
            for i, (bounds, volume) in enumerate(remaining)
            if math.isclose(volume, part[6], rel_tol=1e-4, abs_tol=1e-5)
        ]
        if not candidates:
            return None
        error, index = min(candidates)
        if error > 0.05:  # Same round-trip limit as the whole assembly.
            return None
        bounds, _ = remaining.pop(index)
        measured[key] = [*bounds, *part[6:]]
    return measured


def check_placement(scene, geometry, poses, change, checks, *, readback=None):
    parts = {
        part["id"]: [*part["bounds"], part["volume"], part["area"]]
        for part in geometry["parts"]
    }
    record = {"static": parts, "samples": poses, "has_motion": bool(scene.motion)}
    if not change:
        return record
    tol = 0.1
    record["static_required"] = change["static_required"]
    record["sample_required"] = change.get(
        "sample_required", not change["static_required"]
    )
    if "drawing" in change:
        from .placement_reference import match_drawing

        matched = match_drawing(parts, change["drawing"])
        record["reference"] = "drawing"
        change = dict(
            change,
            matched=matched,
            offsets={k: v["offset"] for k, v in (matched or {}).items()},
        )
    errors = _deviations(parts, change)
    record["static_match"] = bool(errors and max(errors.values()) <= tol)
    record["axis"] = "XYZ"[change["axis"]]
    record["offsets_mm"] = change["offsets"]
    record["sample_match"] = None
    best_sample = None
    if scene.motion:
        for pose in poses:
            trial = _deviations(_sample(scene, parts, pose), change, sampled=True)
            if not trial:
                continue
            error = max(trial.values())
            if best_sample is None or error < best_sample:
                best_sample = error
            if error <= tol:
                record["sample_match"] = pose
                break
    if record["sample_required"]:
        sample_check = {
            "feature": "sampled_position_error",
            "ok": record["sample_match"] is not None,
            "actual": best_sample,
            "expected": 0,
            "pose": record["sample_match"],
            "tolerance": tol,
            "unit": "mm",
        }
        if best_sample is None:
            sample_check["reason"] = (
                "Provide a valid joint pose reaching the requested displacement."
            )
        checks.append(sample_check)
    if not errors and "drawing" in change:
        checks.append(
            {
                "feature": "position_reference",
                "ok": False,
                "actual": None,
                "expected": len(change["drawing"]) or None,
                "reason": "Missing or ambiguous initial positions. Verify the complete assembly, initial coordinates and moving parts.",
            }
        )
    elif not errors:
        checks.append(
            {
                "feature": "unchanged_parts",
                "ok": False,
                "actual": None,
                "expected": len(change["previous"]),
                "reason": "The instance IDs, body volumes or surface areas changed.",
            }
        )
    elif record["static_required"]:
        for key, err in errors.items():
            static_check = {
                "feature": "static_position_error",
                "ok": err <= tol,
                "node": key,
                "axis": record["axis"],
                "offset_mm": change["offsets"][key],
                "actual": err,
                "expected": 0,
                "deviation": err,
                "tolerance": tol,
                "unit": "mm",
            }
            if "drawing" in change:
                target = change["matched"][key]
                static_check["role"] = target["role"]
                static_check["target_center_mm"] = target["centers"]
            if err > tol and record["sample_match"]:
                static_check["reason"] = (
                    "The sample reaches the target. Move the modeled occurrence too: STEP exports the static placement."
                )
            checks.append(static_check)
    if readback is not None:
        measured = _step_positions(parts, readback)
        step_errors = _deviations(measured, change) if measured else None
        record["step_matches_static"] = measured is not None
        record["step_match"] = bool(step_errors and max(step_errors.values()) <= tol)
        require_target = record["static_required"]
        ok = record["step_match"] if require_target else record["step_matches_static"]
        checks.append(
            {
                "feature": "step_position",
                "target": "requested" if require_target else "static",
                "ok": ok,
                "actual": int(ok),
                "expected": 1,
            }
        )
    return record
