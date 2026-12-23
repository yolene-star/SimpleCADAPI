# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-z-head"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 升降腕爪子装配（垂直滑枕、旋转腕部、夹爪本体、双指）。

子装配局部原点位于滑枕底面中心；滑枕后侧两条导向槽骑在滑台导向柱的导向棱上，
整体位于横梁前方，升降时不与横梁相交。腕部旋转中心即滑枕轴线。
"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 升降腕爪堆叠 ----
    # ui: slider(-160,-40,5,unit='mm')
    WRIST_Z = scad.var("zh_wrist_z", -80.0, unit="mm", comment="腕部上端高")
    # ui: slider(-260,-120,4,unit='mm')
    BODY_Z = scad.var("zh_body_z", -192.0, unit="mm", comment="夹爪本体底面高")
    # ui: slider(-360,-220,5,unit='mm')
    FINGER_Z = scad.var("zh_finger_z", -300.0, unit="mm", comment="手指底面高")
    # ui: slider(90,160,5,unit='mm')
    JAW_X = scad.var("zh_jaw_x", 115.0, unit="mm", comment="手指 X 偏移")
    return BODY_Z, FINGER_Z, JAW_X, WRIST_Z


@app.cell
def _(BODY_Z, FINGER_Z, JAW_X, WRIST_Z):
    z_slide = scad.use("parts/z_slide.py")
    wrist = scad.use("parts/wrist.py")
    gripper_body = scad.use("parts/gripper_body.py")
    gripper_finger = scad.use("parts/gripper_finger.py")
    _items = [
        ("z-slide", z_slide, (0.0, 0.0, 0.0)),
        ("wrist", wrist, (0.0, 0.0, float(WRIST_Z))),
        ("gripper-body", gripper_body, (0.0, 0.0, float(BODY_Z))),
        ("finger-left", gripper_finger, (-float(JAW_X), 0.0, float(FINGER_Z))),
        ("finger-right", gripper_finger, (float(JAW_X), 0.0, float(FINGER_Z))),
    ]
    _asm = scad.make_assembly_rassembly("gantry-z-head")
    for _cid, _part, _xyz in _items:
        _asm = scad.add_component_rassembly(
            _asm, _part, _cid, scad.make_placement_rplacement(_xyz)
        )
    z_head = _asm
    return (z_head,)


if __name__ == "__main__":
    app.run()
