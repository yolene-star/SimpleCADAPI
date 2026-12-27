"""Clarify a rectangular plate with a central hole or four symmetric through holes."""

from __future__ import annotations

import json
import math
import re

from .assembly_requirements import assembly_request

_LABELS = {
    "length": "板长",
    "width": "板宽",
    "thickness": "板厚",
    "hole": "孔径",
    "edge": "孔心到相邻两边的距离",
}
_FIELDS = {
    "length": r"(?:板长|长度|长)",
    "width": r"(?:板宽|宽度|宽)",
    "thickness": r"(?:板厚|厚度|厚)",
    "hole": r"(?:孔径|孔直径|直径|[ØΦ⌀])",
    "edge": r"(?:孔心距边|孔中心距边|距边缘?|边距|距相邻两边|距两边)",
}
_NUM = r"(-?\d+(?:\.\d+)?)"
_UNIT = r"\s*(mm|毫米|cm|厘米)?"
_SCALE = {"mm": 1, "毫米": 1, "cm": 10, "厘米": 10}


def _previous(rows):
    for row in reversed(rows):
        for part in row.get("parts", []):
            event = part.get("content", {})
            if part["type"] == "tool" and event.get("name") == "plate_requirements":
                return json.loads(event["text"])
        if row["role"] == "assistant":
            break
    return None


def plate_request(rows, text):
    """Return None for unrelated requests. User messages alone supply dimensions."""
    if assembly_request(text):
        return None
    if re.search(r"怎么|如何|为什么|解释|能否|可不可以|取消|不用做|盲孔|法兰", text):
        return None
    four = re.search(
        r"(?<![\dØΦ⌀])(?:四|4)\s*(?:个|处)?\s*(?:[ØΦ⌀]\s*[\d.]+\s*(?:mm|毫米)?)?(?:通)?孔|四角",
        text,
        re.IGNORECASE,
    )
    fresh = (
        "板" in text
        and ("孔" in text or four)
        and re.search(r"做|建|画|生成|制作|开|设计|加工|打孔", text)
    )
    prior = _previous(rows)
    if fresh:
        if not four and not re.search(r"中心|居中|完整通孔|一个通孔", text):
            return None
        prior = None
    elif (
        not prior
        or re.search(r"齿轮|轴承|圆柱|支架|装配体|新建|另做", text)
        or (prior["ready"] and not re.search(r"改|调整|加厚|变为", text))
        or not re.search(
            r"\d|居中|中心|毫米|厘米|采用建议|按建议|mm|cm", text, re.IGNORECASE
        )
    ):
        return None

    count = prior["count"] if prior else 4 if four else 1
    raw = dict(prior["inputs"]) if prior else {}
    if (
        prior
        and prior["ready"]
        and not any(re.search(label, text) for label in _FIELDS.values())
    ):
        return None
    units = set(re.findall(r"mm|毫米|cm|厘米", text.lower()))
    unit = prior["unit"] if prior else None
    if len(units) == 1:
        unit = next(iter(units))
    if (
        re.search(r"^(?:好的?[，, ]*)?(?:采用建议|按建议)", text)
        and prior
        and prior["suggested_mm"]
    ):
        raw.update(
            {
                k: [v, "mm", "accepted_suggestion"]
                for k, v in prior["suggested_mm"].items()
            }
        )
    triple = re.search(
        _NUM + r"\s*[×x*]\s*" + _NUM + r"\s*[×x*]\s*" + _NUM + _UNIT,
        text,
        re.IGNORECASE,
    )
    if triple:
        for i, name in enumerate(("length", "width", "thickness"), 1):
            raw[name] = [float(triple[i]), triple[4] and triple[4].lower(), "user"]
    for key, label in _FIELDS.items():
        for match in re.finditer(
            label
            + r"\s*(?:改为|改成|为|设为|调整为|=|:|：)?\s*[ØΦ⌀]?\s*"
            + _NUM
            + _UNIT,
            text,
            re.IGNORECASE,
        ):
            raw[key] = [float(match[1]), match[2] and match[2].lower(), "user"]
    for item in raw.values():
        if not item[1]:
            item[1] = unit
    values = {k: v * _SCALE[u] for k, (v, u, _) in raw.items() if u}
    needed = ["length", "width", "thickness", "hole"] + (["edge"] if count == 4 else [])
    missing = [_LABELS[k] for k in needed if k not in raw]
    if any(not v[1] for v in raw.values()) or not raw:
        missing.append("单位（mm 或 cm）")
    centered = not re.search("不居中|不在中心|偏心", text) and (
        count == 4
        or bool(re.search("居中|中心|正中", text))
        or bool(prior and prior["centered"])
    )
    if not centered:
        missing.append("通孔位置（当前支持单孔居中或四角对称）")
    conflicts = []
    for key, value in values.items():
        if not math.isfinite(value) or value <= 0:
            conflicts.append(_LABELS[key] + "必须是正数")
    hole, edge = values.get("hole"), values.get("edge")
    for key in ("length", "width"):
        side = values.get(key)
        if hole and side and hole >= side:
            conflicts.append(
                f"孔径 {hole:g} mm 不小于{_LABELS[key]} {side:g} mm，无法形成完整通孔"
            )
        elif count == 4 and hole and edge and side and 2 * edge + hole >= side:
            conflicts.append(_LABELS[key] + "方向的孔会重叠或相切")
    if count == 4 and edge and hole and 2 * edge <= hole:
        conflicts.append("孔心边距必须大于孔半径")
    suggested = {"length": 100, "width": 60, "thickness": 5, "hole": 6, "edge": 10}
    suggestions = (
        {k: suggested[k] for k in needed if k not in raw} if not conflicts else {}
    )
    return {
        "structure": "rectangular_plate",
        "count": count,
        "inputs": raw,
        "unit": unit,
        "centered": centered,
        "confirmed_mm": values,
        "suggested_mm": suggestions,
        "missing": missing,
        "conflicts": conflicts,
        "ready": not missing and not conflicts,
    }


def question(spec):
    lines = list(spec["conflicts"])
    if spec["missing"]:
        lines.append("请补充" + "、".join(spec["missing"]) + "。")
    if spec["suggested_mm"]:
        labels = "、".join(f"{_LABELS[k]} {v}" for k, v in spec["suggested_mm"].items())
        lines.append(f"建议值为{labels}（mm）。可回复“采用建议”或给出具体尺寸。")
    if spec["conflicts"]:
        lines.append("请调整冲突的尺寸后再建模。")
    return "\n".join(lines)
