"""Bounded diagnostics from the SDK's sketch solver. Never change the sketch."""

import re

_HEADER = "SimpleCADError: Operation: "
_NAME = r"[A-Za-z_][A-Za-z0-9_.-]{0,63}"


def diagnose(detail):
    # Ignore older exceptions in a chained traceback, and don't infer a
    # missing constraint from a generic CAD failure or a DOF at failure.
    _, marker, block = detail.rpartition(_HEADER)
    if not marker or not block.startswith("sketch_solve\n"):
        return {}
    message = re.search(r"(?m)^What happened: ([^\n]{1,2048})$", block)
    if not message:
        return {}
    reason = message[1]
    values = dict(
        re.findall(
            r"(?m)^- (constraint count|remaining DOF|unconstrained entities): (\d{1,6})$",
            block,
        )
    )
    info = {}
    if "constraint count" in values:
        info["constraints"] = int(values["constraint count"])
    if reason.startswith("Sketch solve failed with status 'conflicting'"):
        code = "sketch_conflict"
        named = reason.partition("failing constraint(s): ")[2]
        ids = re.findall(rf"(?:^|,\s*)({_NAME})\(", named)[:6]
        info["conflicts"] = ids
        label = "、".join(ids) or "求解器列出的约束"
        hint = (
            f"草图约束冲突。先核对 {label} 及共用端点的固定、方向和尺寸约束。"
            "查找重复或矛盾的尺寸，保留图纸要求，消除冲突后重新求解。"
        )
    else:
        match = re.match(
            r"Sketch solve succeeded geometrically but (\d{1,6}) degrees? of freedom remain",
            reason,
        )
        if not match or match[1] != values.get("remaining DOF") or not int(match[1]):
            return {}
        code = "sketch_underconstrained"
        dof = info["remaining_dof"] = int(match[1])
        hint = f"草图欠约束，剩余 {dof} 个自由度。"
        if "unconstrained entities" in values:
            info["unreferenced"] = int(values["unconstrained entities"])
        if info.get("unreferenced"):
            symbols = re.search(r"(?m)^\s*symbols: ([^\n]{1,1024})$", block)
            names = re.findall(rf"({_NAME})=", symbols[1])[:6] if symbols else []
            hint += "先定位未引用的实体，检查端点连接和尺寸。"
            if names:
                hint += "相关符号有 " + "、".join(names) + "。"
        else:
            hint += "检查轮廓相对原点的平移、旋转及独立尺寸，逐项验证自由度是否下降。"
    return {
        "code": code,
        "sketch": info,
        "diagnostic": hint
        + "保持 require_fully_constrained=True，先复测相关零件，再验证整机。",
    }


class SketchProgress:
    """Compare adjacent runs of one entry, without assuming the same sketch failed."""

    def __init__(self):
        self.previous = None

    def observe(self, path, result):
        previous, self.previous = self.previous, None
        info = result.get("sketch", {})
        dof = info.get("remaining_dof")
        count = info.get("constraints")
        if dof is None or count is None or not isinstance(path, str):
            return
        entry = path.replace("\\", "/")
        self.previous = (entry, dof, count)
        if previous and previous[:2] == (entry, dof) and count > previous[2]:
            info["stalled"] = True
            result["diagnostic"] += (
                f"同一入口连续两次剩余自由度相同，约束数由 {previous[2]} 增至 {count}。"
                "先确认失败的是哪张草图，再检查新增约束是否独立，避免反复加同类约束。"
            )
