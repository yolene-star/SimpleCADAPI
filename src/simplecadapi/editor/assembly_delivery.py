"""Local closeout for a fully measured static assembly, after a whole tool batch."""

import os


def static_summary(targets, report):
    """Return no summary if another model decision may still be necessary."""
    if os.environ.get("SCA_AGENT_AUTO_DELIVERY", "1") != "1":
        return None
    if set(targets) != {"assembly", "interference"} or not targets["interference"]:
        return None
    spec = targets["assembly"]
    coverage = report.get("coverage", {})
    if (
        # Only this parser currently consumes every clause of a static
        # drawing. Unknown instructions (including a report) must reach the model.
        not spec.get("shaft_drawing")
        or not spec.get("instances")
        or report.get("instances") != spec["instances"]
        or coverage.get("status") != "full"
        or coverage.get("unverified") != []
        or report.get("placement", {}).get("has_motion") is not False
        or report.get("placement", {}).get("step_matches_static") is False
        or report.get("motion_joints", 0)
    ):
        return None

    checks = report["checks"]
    counts = [c.get("actual") for c in checks if c["feature"] == "instances"]
    interference = [c for c in checks if c["feature"] == "interference"]
    if (
        counts != [spec["instances"]]
        or not interference
        or any(c.get("actual") != 0 or not c.get("pair") for c in interference)
    ):
        return None

    labels = {
        "seat.spacing_x": "座距",
        "seat.slot_length": "槽长",
        "seat.slot_width": "槽宽",
        "sleeve.bore": "轴套内径",
        "sleeve.diameter": "轴套外径",
    }
    dimensions = []
    for key, label in labels.items():
        values = [c.get("actual") for c in checks if c["feature"] == key]
        if values and all(type(v) in (int, float) and v == values[0] for v in values):
            dimensions.append(f"{label} {values[0]:.6g} mm")
    if not dimensions:
        return None
    return (
        f"整机共 {counts[0]} 件。实测" + "、".join(dimensions) + "。"
        f"当前静态姿态检查了 {len(interference)} 对候选零件，未发现体积干涉。"
    )
