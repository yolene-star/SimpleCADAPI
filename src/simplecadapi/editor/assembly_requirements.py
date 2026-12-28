"""Recognise requests which need occurrence-level rather than single-part checks."""

import math
import re


def assembly_request(text):
    """Keep multi-part context when a plate or flange is only one component."""
    return bool(
        re.search(
            r"装配体|多零件|多件装配|组装|组成整机|双导轨|"
            r"(?:共|合计|总计)\s*(?:[2-9]|\d{2,}|[二两三四五六七八九十]+)\s*(?:个零件|件)|"
            r"\bassembly\b",
            text,
            re.IGNORECASE,
        )
    )


_VALUE = r"\s*(?:为|=|:|：)?\s*([+-]?\d+(?:\.\d+)?)\s*(mm|毫米|cm|厘米|英寸|inch(?:es)?|米|m\b)?"
_UNIT = {
    "mm": 1,
    "毫米": 1,
    "cm": 10,
    "厘米": 10,
    "m": 1000,
    "米": 1000,
    "inch": 25.4,
    "inches": 25.4,
    "英寸": 25.4,
}
_TOTAL = re.compile(r"(?:共|合计|总计)\s*(\d+)\s*(?:个零件|件)")


def _number(text, prefix, unit):
    match = re.search("(?:" + prefix + ")" + _VALUE, text)
    if match:
        value = float(match[1]) * _UNIT[match[2] or unit]
        if math.isfinite(value):
            return value
    return None


def _symmetric(text, unit):
    """Parse coordinates only in the sentence that identifies the component."""
    coords = {}
    for axis in "xyz":
        offset = _number(text, rf"{axis}\s*=\s*±", unit)
        if offset is not None and offset > 0:
            coords[axis] = [-offset, offset]
    return coords


def _rectangles(text, unit):
    """Axis-aligned length/width/height descriptions with explicit centres."""
    rails = {}
    slider_pattern = None
    for role, noun in (
        ("rail", "导轨"),
        ("slider", "滑块"),
        ("table", "台面|顶板|底板"),
    ):
        found = re.search(r"(?:" + noun + r")\s*(?=长|宽)([^。；;\n]+)", text)
        if not found:
            continue
        clause = found[1]
        # A groove, hole or chamfer describes a feature, not the outer envelope.
        envelope = re.split(r"开|局部|通孔|孔径", clause)[0]
        sizes = {}
        for axis, label in zip("xyz", ("长", "宽", "高|厚")):
            size = _number(envelope, label, unit)
            if size:
                sizes[axis] = size
        if not sizes:
            continue
        centers = _symmetric(envelope, unit)
        if re.search(r"xy\s*(?:中点|中心)(?:为|在|位于)原点", envelope):
            centers.update(x=[0], y=[0])
        for coordinate in "xy":
            center = _number(envelope, rf"(?:中点|中心)\s*{coordinate}", unit)
            if center is not None:
                centers[coordinate] = [center]
        zmin = _number(envelope, r"底面\s*z", unit)
        extent = re.search(
            r"z\s*=\s*(-?\d+(?:\.\d+)?)\s*(?:至|到)\s*(-?\d+(?:\.\d+)?)\s*(mm|cm|毫米|厘米)?",
            envelope,
        )
        if extent:
            low, high = (
                float(s) * _UNIT[extent[3] or unit] for s in extent.group(1, 2)
            )
            sizes["z"] = high - low
            centers["z"] = [(low + high) / 2]
        elif zmin is not None and "z" in sizes:
            centers["z"] = [zmin + sizes["z"] / 2]
        if role == "rail":
            rails = centers
        if role == "slider":
            position = re.search(
                r"滑块[，,]\s*(?:初始)?(?:中点|中心)([^。；;\n]+)", text
            )
            if position:
                centers.update(_symmetric(position[1], unit))
                if re.search(r"y\s*对齐导轨", position[1]) and "y" in rails:
                    centers["y"] = rails["y"]
        group = {"role": role, "dimensions": sizes, "centers": centers}
        holes = re.search(r"开\s*(\d{1,6})\s*个[^。；;]*?通孔", clause)
        if holes:
            group["holes"] = int(holes[1])
            group["through"] = True
        if role == "slider":
            pattern = re.search(
                r"每(?:滑)?块在局部([^。；;\n]+?)组合处开\s*(四|4)\s*个半径"
                + _VALUE + r"\s*竖直通孔", text
            )
            if pattern:
                local = _symmetric(pattern[1], unit)
                diameter = 2 * float(pattern[3]) * _UNIT[pattern[4] or unit]
                if "x" in local and "y" in local and 0 < diameter < math.inf:
                    slider_pattern = diameter
                    group.update(holes=4, through=True, hole_diameter=diameter,
                                 local_holes=local)
        if role == "table" and holes and slider_pattern and "同轴同半径" in holes[0]:
            group.update(hole_diameter=slider_pattern, match_slider=True)
        if role == "rail":
            counter = re.search(r"顶面沉孔([^。；;]+)", text)
            if counter:
                clause = counter[1]
                diameter = _number(clause, "直径|ø|φ", unit)
                radius = _number(clause, "半径", unit)
                depth = _number(clause, "深", unit)
                if depth and (radius or diameter):
                    group["counter"] = dict(diameter=diameter or 2 * radius, depth=depth, top=True)
                    pattern = re.search(r"从\s*x\s*=\s*(-?\d+(?:\.\d+)?)\s*到\s*(\d+(?:\.\d+)?)\s*每\s*(\d+(?:\.\d+)?)", text)
                    if pattern:
                        start, end, pitch = [float(v) * _UNIT[unit] for v in pattern.groups()]
                        if all(map(math.isfinite, (start, end, pitch))) and pitch > 0 and 0 <= (end-start)/pitch <= 256:
                            group["counter"]["xs"] = [start+i*pitch for i in range(1+round((end-start)/pitch))]
        if role == "slider" and "沿 x 贯通全长的居中直槽" in clause:
            width = _number(clause, "槽宽", unit)
            depth = _number(clause, "深", unit)
            if width and depth:
                group["groove"] = dict(width=width, depth=depth)
        yield group


def _seat_and_sleeve(text, unit):
    seat = re.search(r"(?:轴承座|座体|两座)(?:的)?(?:中心|中点)([^。；;\n]+)", text)
    seat_centers = _symmetric(seat[1], unit) if seat else {}
    if seat_centers:
        group = {"role": "seat", "centers": seat_centers, "dimensions": {}}
        foot = re.search(
            r"座体[^。；;]*?(\d+(?:\.\d+)?)\s*[×x*]\s*(\d+(?:\.\d+)?)\s*[×x*]\s*\d+[^。；;]*?底脚[^。；;]*?xyz",
            text,
        )
        if foot:
            # The housing can extend above its foot. Only use the footprint to
            # identify candidates, never read its thickness from total height.
            group["hint"] = {
                a: float(v) * _UNIT[unit] for a, v in zip("xy", foot.groups())
            }
        slots = re.search(r"底脚在局部([^。；;]+通槽[^。；;]+)", text)
        if slots:
            clause = slots[1]
            axis = re.search(r"槽沿\s*([xy])", clause)
            centers = _symmetric(clause, unit)
            length, width = (_number(clause, label, unit) for label in ("总长", "宽"))
            x = _number(clause, "x", unit)
            if axis and centers.get("y") and length and width and x is not None:
                group["slot"] = dict(axis=axis[1], ys=centers["y"], x=x,
                                     length=length, width=width)
        yield group

    sleeve = re.search(
        r"轴套\s*沿\s*([xyz])[^。；;\n]*(?:内径|内半径|外径|外半径)[^。；;\n]*", text
    )
    if sleeve:
        clause = sleeve[0]
        axis = sleeve[1]
        group = {"role": "sleeve", "dimensions": {}, "centers": {}, "axis": axis}
        width = _number(clause, "宽|长", unit)
        if width:
            group["dimensions"][axis] = width
        if "居中" in clause and axis in seat_centers:
            group["centers"][axis] = seat_centers[axis]
        for key, word in (("bore", "内"), ("diameter", "外")):
            radius = _number(clause, word + "半径", unit)
            d = 2 * radius if radius else _number(clause, word + "径", unit)
            if d:
                group[key] = d
        if "bore" in group or "diameter" in group:
            yield group


def _bolt_circle(text, unit, labels):
    # Keep the circle and the axial bore scoped to the flanged component.
    if "螺母" in text or "法兰" in text:
        role = "nut" if "螺母" in text else "flange"
        direction = re.search(r"(?:轴线平行|法兰沿|法兰轴线沿|螺母沿)\s*([xyz])", text)
        group = {
            "role": role,
            "dimensions": {},
            "centers": {},
            "axis": direction[1] if direction else "z",
        }
        diameter = _number(text, "分布圆直径|节圆直径|pcd", unit)
        radius = _number(text, "孔心半径", unit)
        if diameter or radius:
            group["pcd"] = diameter or 2 * radius
            match = re.search(r"每\s*(\d+(?:\.\d+)?)\s*(?:度|°)", text)
            step = float(match[1]) if match else 0
            if 0.001 <= step <= 360 and math.isclose(360 / step, round(360 / step)):
                group["holes"] = round(360 / step)
            elif labels.get("count"):
                group["holes"] = int(labels["count"])
            if labels.get("hole_diameter"):
                group["hole_diameter"] = labels["hole_diameter"]
            small = _number(text, "小孔半径", unit)
            if small:
                group["hole_diameter"] = 2 * small
            if re.search(
                r"(?:小孔|螺栓孔)[^，。,]*贯穿|[Øφ⌀]\s*\d+(?:\.\d+)?\s*通孔", text
            ):
                group["through"] = True
        nut = re.search(r"螺母[^。；;\n]*?底端\s*z[^。；;\n]*", text)
        if nut:
            bottom = _number(nut[0], r"底端\s*z", unit)
            length = _number(nut[0], "长", unit)
            if bottom is not None and length:
                group["dimensions"]["z"] = length
                group["centers"]["z"] = [bottom + length / 2]
            bore = _number(text, "轴孔半径", unit)
            if bore:
                group["bore"] = 2 * bore
        step = re.search(r"大孔半径([^。；;]+)由盘底向上沉入([^。；;]+)", text)
        if step:
            radius = _number(text, "大孔半径", unit)
            depth = _number(text, "盘底向上沉入", unit)
            if radius and depth:
                group["counter"] = dict(diameter=radius * 2, depth=depth, top=False)
        if group.get("pcd") or group["dimensions"]:
            yield group


def assembly_targets(prompt, labelled):
    """Extract supported constraints only. Never infer dimensions from model output."""
    text = prompt.lower().replace("−", "-")
    unit = re.search(
        r"单位\s*(?:为|[:：])?\s*(mm|毫米|cm|厘米|米|m\b|英寸|inch(?:es)?)", text
    )
    unit = unit[1] if unit else "mm"
    groups = [
        *_rectangles(text, unit),
        *_seat_and_sleeve(text, unit),
        *_bolt_circle(text, unit, labelled),
    ]
    spec = {"labelled": labelled, "groups": groups}
    counts = {int(n) for n in _TOTAL.findall(text) if len(n) < 10}
    if counts:
        spec["instances"] = counts.pop() if len(counts) == 1 else None
    missing = []
    if not groups and (
        labelled or re.search(r"\d|孔|槽|中心|中点", _TOTAL.sub("", text))
    ):
        missing.append("未识别零件归属的尺寸和位置")
    if groups:
        for name in (
            "安装槽",
            "通槽",
            "直槽",
            "沉孔",
            "头销",
            "圆头销",
            "轴线",
            "贴合",
        ):
            covered = {"沉孔": "counter", "直槽": "groove", "通槽": "slot"}.get(name)
            if name in text and not any(covered in g for g in groups):
                missing.append(name)
        missing.append("未列入实测的其余尺寸和装配关系")
    spec["unverified"] = missing
    return spec
