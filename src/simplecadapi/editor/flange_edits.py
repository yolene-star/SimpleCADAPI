"""Carry verified flange dimensions forward across edits in one chat."""

from __future__ import annotations

import json
import math
import re

from .assembly_requirements import assembly_request

_EDIT = re.compile(
    r"改为|改成|修改|调到|调整|变为|加厚|增加|新增|添加|删除|去掉|移除|保持|其余不变|改到|改至"
)
_NUMBER = r"(-?\d+(?:\.\d+)?)"
_POINT = re.compile(r"[（(]\s*" + _NUMBER + r"\s*[,，]\s*" + _NUMBER + r"\s*[)）]")
_DIM = r"\s*(?:改为|改成|修改为|调整为|调到|加厚到|为|=|:|：|改到|改至)?\s*"
_THICKNESS = re.compile(
    r"(?:盘厚|板厚|厚度|厚)" + _DIM + _NUMBER + r"\s*(mm|毫米|cm|厘米)?", re.IGNORECASE
)
_KEYS = {
    "diameter",
    "height",
    "bore",
    "pcd",
    "count",
    "hole_diameter",
    "tolerance",
    "flange_thickness",
    "extra_hole",
}


def _previous(rows):
    for row in reversed(rows):
        for part in row["parts"]:
            event = part["content"]
            if part["type"] != "tool" or event.get("name") != "model_acceptance":
                continue
            evidence = json.loads(event["text"])
            # An unsuccessful initial build has no geometry to inherit. Keep
            # the user's design targets separate from measured dimensions.
            if evidence.get("pending_flange"):
                return evidence["pending_flange"]
            if evidence.get("status") in ("checked", "built"):
                return evidence.get("flange")
    return None


def flange_request(rows, text):
    from .model_acceptance import requirements

    if assembly_request(text) or re.search(r"如何|为什么|解释|怎么", text):
        return None
    new = "法兰" in text and (
        not _EDIT.search(text) or re.search(r"新建|创建|生成|制作|另做", text)
    )
    prior = _previous(rows) if not new and _EDIT.search(text) else None
    if not new and (
        not prior
        or not _EDIT.search(text)
        or re.search("新建|另做|创建|孔板|齿轮|支架|装配体", text)
    ):
        return None
    values = dict(prior or {})
    point = _POINT.search(text)
    extra = point and "孔" in text and re.search("增加|新增|添加", text)
    if extra:
        size = re.search(
            r"(?:直径|孔径|[ØΦ⌀])\s*" + _NUMBER + r"\s*(mm|毫米|cm|厘米)?",
            text,
            re.IGNORECASE,
        )
        if not size:
            return None
        x, y = map(float, point.groups())
        d = float(size[1]) * (10 if (size[2] or "").lower() in ("cm", "厘米") else 1)
        values["extra_hole"] = [x, y, d]
    elif re.search("删除|去掉|移除", text) and "孔" in text and "extra_hole" in values:
        values.pop("extra_hole")
    else:
        parsed = requirements(
            text.replace("修改为", "改为")
            .replace("改到", "改为")
            .replace("调到", "改为")
        )
        values.update({k: v for k, v in parsed.items() if k in _KEYS})
        thickness = _THICKNESS.search(text)
        if thickness:
            values["flange_thickness"] = float(thickness[1]) * (
                10 if (thickness[2] or "").lower() in ("cm", "厘米") else 1
            )
    if prior and (
        prior["count"] != values["count"] or re.search("旋转|角度|转动", text)
    ):
        values.pop("angles", None)
    if not {"count", "pcd", "hole_diameter"}.issubset(values):
        return None
    return values


def ring_checks(body, ring, targets, check, center):
    """Separate the explicitly added local hole from the original bolt circle."""
    import simplecadapi as scad

    if "extra_hole" in targets:
        x, y, d = targets["extra_hole"]
        nearest = min(
            ring,
            key=lambda h: math.hypot(h[0] + center[0] - x, h[1] + center[1] - y),
            default=None,
        )
        if nearest is None:
            check("extra_position", None, 0, center=[x, y])
        else:
            ring.remove(nearest)
            hx, hy, diameter, through = nearest
            check(
                "extra_position",
                math.hypot(hx + center[0] - x, hy + center[1] - y),
                0,
                center=[x, y],
            )
            check("extra_diameter", diameter, d)
            check("extra_through", int(through), 1, 0)
    if "angles" in targets and targets["pcd"]:
        # Check the phase as well as the pitch. Even spacing alone misses a
        # rotation of the entire pattern. A PCD edit preserves radial directions.
        for angle in targets["angles"]:
            x, y = (targets["pcd"] / 2 * f(angle) for f in (math.cos, math.sin))
            error = min((math.hypot(x - h[0], y - h[1]) for h in ring), default=None)
            check("retained_position", error, 0, center=[x + center[0], y + center[1]])
    if "flange_thickness" in targets:
        # Straight, uncounterbored through holes span the entire flange thickness.
        walls = (
            scad.ql.faces()
            .where(scad.ql.prop("geom.type", "==", "CYLINDER"))
            .resolve(body)
        )
        depths = {}
        for face in walls:
            c = face.get_center()
            bounds = face._bounds()
            depths[round(c.x - center[0], 5), round(c.y - center[1], 5)] = (
                bounds[5] - bounds[2]
            )
        for x, y, *_ in ring:
            check(
                "flange_thickness",
                depths.get((round(x, 5), round(y, 5))),
                targets["flange_thickness"],
                center=[x + center[0], y + center[1]],
            )
        if not ring:
            check("flange_thickness", None, targets["flange_thickness"])
