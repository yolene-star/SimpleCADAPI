"""Confirm a single shaft/sleeve clearance pair before entering unattended CAD."""
import json
import math
import re

from .assembly_requirements import _UNIT

_FIELDS = {
    "shaft": ("轴径", r"轴(?:的)?(?:直径|外径|径)"),
    "bore": ("轴套内径", r"(?:轴套|套筒|套|孔)(?:的)?内径|孔径"),
    "gap": ("间隙", r"(?:直径|径向)?间隙"),
    "shaft_length": ("轴长", r"轴长(?:度)?"),
    "sleeve_length": ("套长", r"(?:轴套|套筒|套)长(?:度)?"),
}
_UNITS = "|".join(sorted(_UNIT, key=len, reverse=True))


def suggested_bore(shaft_mm, gap_mm, kind):
    return round(shaft_mm + {"radial": 2, "diametral": 1}[kind] * gap_mm, 10)


def fit_request(rows, text):
    if re.search(r"过盈|怎么|如何|解释|取消|放弃|为什么|不要建模", text):
        return None
    prior = {}
    for row in reversed(rows):
        if row["role"] == "assistant":
            for part in row["parts"]:
                c = part.get("content", {})
                if part["type"] == "tool" and c.get("name") == "fit_requirements":
                    prior = json.loads(c["text"])
            break
    if re.search(r"另做|重新设计|新建|从空项目", text):
        prior = {}
    if not prior:
        if re.search(r"双支|多组|两组|各轴套|[三四五六七八九]件|共\s*(?!2\s*件)\d+\s*件", text):
            return None
        if not (re.search(r"轴套|套筒|套内径|轴孔", text)
                and re.search(r"轴(?:的)?(?:直径|外径|径)|间隙配合", text)):
            return None
    elif not re.search(r"建议|间隙|直径|内径|孔径|轴径|轴长|套长|单位", text):
        return None

    values = dict(prior.get("confirmed_mm", {}))
    source = dict(prior.get("source", {}))
    pending = dict(prior.get("pending", {}))
    kind = prior.get("kind")
    if "径向间隙" in text:
        kind = "radial"
    if "直径间隙" in text:
        kind = None if "径向间隙" in text else "diametral"
    default = re.search(r"单位\s*(?:为|[:：])?\s*(" + _UNITS + ")", text.lower())
    if default:
        for key, raw in list(pending.items()):
            if raw is not None:
                values[key] = raw * _UNIT[default[1]]
                source[key] = "user"
                del pending[key]
    if re.fullmatch(r"\s*(?:采用建议|按建议|确认建议)[。！]?\s*", text):
        for key, val in prior.get("suggested_mm", {}).items():
            values[key] = val
            source[key] = "accepted_suggestion"
    for key, (_, label) in _FIELDS.items():
        matches = re.findall(
            f"(?:{label})" + r"\s*(?:改为|改成|调整为|为|=|:|：)?\s*[Ø⌀Φ]?\s*"
            r"(-?\d+(?:\.\d+)?)\s*(" + _UNITS + ")?", text, re.I)
        if not matches:
            continue
        pending.pop(key, None)
        values.pop(key, None)
        source.pop(key, None)
        found = set()
        for raw, unit in matches:
            unit = unit.lower() or (default[1] if default else "")
            number = float(raw)
            if not math.isfinite(number) or number <= 0:
                pending[key] = None
            elif not unit:
                pending[key] = number
            else:
                found.add(number * _UNIT[unit])
        if len(found) > 1 or len(matches) > 1 and key in pending:
            pending[key] = None
        if key not in pending:
            values[key] = found.pop()
            source[key] = "user"
    issues, suggested = [], {}
    for key in pending:
        issues.append("请确认唯一的正数及单位：" + _FIELDS[key][0])
    if not kind and ("gap" in values or "gap" in pending):
        issues.append("请明确径向间隙或直径间隙及数值")
    if "shaft" not in values:
        issues.append("请提供轴径及单位")
    if kind and "gap" not in values:
        issues.append("请提供间隙及单位")
    if kind and "gap" in values and "shaft" in values and "bore" not in pending:
        expected = suggested_bore(values["shaft"], values["gap"], kind)
        if not math.isclose(values.get("bore", -1), expected, abs_tol=1e-7, rel_tol=0):
            suggested["bore"] = expected
            issues.append(f"内径缺失或与配合条件冲突，建议轴套内径 {expected:g} mm。请回复“采用建议”或更正尺寸")
    elif "bore" not in values:
        issues.append("请提供轴套内径或明确径向/直径间隙及单位")
    elif "shaft" in values and values["bore"] <= values["shaft"]:
        issues.append("间隙配合要求内径大于轴径，请确认尺寸及配合类型")
    return dict(ready=not issues, confirmed_mm=values, source=source, pending=pending,
                suggested_mm=suggested, kind=kind, question="。".join(issues))
