# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "industrial-gantry"
# revision = "1.2.0"
# ///
"""工业龙门搬运与夹持工作站（顶层装配）。

结构：
  industrial-gantry
    ├── bed      → bed.py      底板、台面、双立柱、木托盘、工件、螺栓
    ├── x-drive  → x_drive.py  横梁、双导轨、横向滑台(含悬臂延长板/导向柱)、驱动
    └── z-head   → z_head.py   垂直滑枕、旋转腕部、夹爪本体、双指

滑枕与腕爪整体移到横梁前方（y=-131），由滑台悬臂延长板上的导向柱导向，
升降全程不穿横梁；丝杠位于横梁前立面之外，不穿插滑枕。

检查动作：横移(X) → 升降(Z) → 腕部旋转 → 双指闭合。
"""

import marimo

__generated_with = "0.25.2"
app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 运动行程 ----
    # ui: slider(120,280,10,unit='mm')
    X_TRAVEL = scad.var("x_travel", 280.0, unit="mm", comment="横移行程")
    # ui: slider(10,30,1,unit='mm')
    Z_STROKE = scad.var("z_stroke", 30.0, unit="mm", comment="下降取件行程")
    # ui: slider(50,80,5,unit='mm')
    Z_RETRACT = scad.var("z_retract", 50.0, unit="mm", comment="抬起行程")
    # ui: slider(8,20,1,unit='mm')
    JAW_STROKE = scad.var("jaw_stroke", 20.0, unit="mm", comment="单指闭合行程")
    # ui: slider(90,180,10,unit='deg')
    WRIST_TURN = scad.var("wrist_turn", 120.0, unit="deg", comment="腕部旋转角")
    return JAW_STROKE, WRIST_TURN, X_TRAVEL, Z_RETRACT, Z_STROKE


@app.cell
def _():
    # ---- params: 装配布局（与子装配导出一致）----
    # 450 mm half-bed minus the 150 mm foot. At the closest pickup
    # position the guide needs at least 426 mm between gantry and ram.
    # ui: slider(295,300,1,unit='mm')
    GANTRY_Y = scad.var("as_gantry_y", 300.0, unit="mm", comment="龙门中心 Y 偏移")
    # ui: slider(-170,-131,1,unit='mm')
    RAM_Y = scad.var("as_ram_y", -131.0, unit="mm", comment="滑枕中心 Y")
    # ui: slider(475,560,1,unit='mm')
    RAM_Z = scad.var("as_ram_z", 478.0, unit="mm", comment="滑枕底面高")
    return GANTRY_Y, RAM_Y, RAM_Z


@app.cell
def _(
    GANTRY_Y,
    JAW_STROKE,
    RAM_Y,
    RAM_Z,
    WRIST_TURN,
    X_TRAVEL,
    Z_RETRACT,
    Z_STROKE,
):
    # 龙门中心 Y 由顶层参数下传到 bed / x-drive（每处一次给出该 cell 全部参数）
    bed = scad.use(
        "bed.py",
        GANTRY_Y=float(GANTRY_Y),
        PICK_Y=float(RAM_Y),
    )
    x_drive = scad.use(
        "x_drive.py",
        GANTRY_Y=float(GANTRY_Y),
        SCREW_Y=float(GANTRY_Y) - 270.0,
        # Keep the guide against the back of the 140 mm ram.
        ARM_Y=float(GANTRY_Y) - float(RAM_Y) - 101.0,
        SCREW_Z=700.0,
    )
    z_head = scad.use("z_head.py")
    _top = scad.make_assembly_rassembly("industrial-gantry")
    for _cid, _item, _xyz in (
        ("bed", bed, (0.0, 0.0, 0.0)),
        ("x-drive", x_drive, (0.0, 0.0, 0.0)),
        ("z-head", z_head, (0.0, float(RAM_Y), float(RAM_Z))),
    ):
        _top = scad.add_component_rassembly(
            _top, _item, _cid, scad.make_placement_rplacement(_xyz)
        )
    # ---- 检查运动：祖先优先（运动原点随 GANTRY_Y / RAM_Y / RAM_Z）----
    _gy = float(GANTRY_Y)
    _ry = float(RAM_Y)
    _rz = float(RAM_Z)
    _root = "node/industrial-gantry"
    _carriage = f"{_root}/x-drive/carriage"
    _head = f"{_root}/z-head"
    _zslide = f"{_head}/z-slide"
    _wrist = f"{_head}/wrist"
    _body = f"{_head}/gripper-body"
    _finger_l = f"{_head}/finger-left"
    _finger_r = f"{_head}/finger-right"
    _joints = [
        {
            "id": "x-travel",
            "label": "横移 X",
            "kind": "prismatic",
            "axis": [1.0, 0.0, 0.0],
            "origin": [0.0, _gy, 805.0],
            "min": -float(X_TRAVEL),
            "max": float(X_TRAVEL),
            "rest": 0.0,
            "targets": [_carriage, _head],
        },
        {
            "id": "z-lift",
            "label": "升降 Z",
            "kind": "prismatic",
            "axis": [0.0, 0.0, 1.0],
            "origin": [0.0, _ry, _rz],
            "min": -float(Z_STROKE),
            "max": float(Z_RETRACT),
            "rest": 0.0,
            "targets": [_zslide, _wrist, _body, _finger_l, _finger_r],
        },
        {
            "id": "wrist-rotate",
            "label": "腕部旋转",
            "kind": "revolute",
            "axis": [0.0, 0.0, 1.0],
            "origin": [0.0, _ry, _rz - 80.0],
            "min": -float(WRIST_TURN),
            "max": float(WRIST_TURN),
            "rest": 0.0,
            "targets": [_wrist, _body, _finger_l, _finger_r],
        },
        {
            "id": "jaw-left",
            "label": "左指闭合",
            "kind": "prismatic",
            "axis": [1.0, 0.0, 0.0],
            "origin": [-115.0, _ry, _rz - 245.0],
            "min": 0.0,
            "max": float(JAW_STROKE),
            "rest": 0.0,
            "targets": [_finger_l],
        },
        {
            "id": "jaw-right",
            "label": "右指闭合",
            "kind": "prismatic",
            "axis": [-1.0, 0.0, 0.0],
            "origin": [115.0, _ry, _rz - 245.0],
            "min": 0.0,
            "max": float(JAW_STROKE),
            "rest": 0.0,
            "targets": [_finger_r],
        },
    ]
    _motion = scad.set_inspection_motion(_top, joints=_joints, duration=8)
    industrial_gantry = _top if _motion is None else _motion
    return


@app.cell(hide_code=True)
def _():
    # ---- selection ----
    # solid (of gantry-beam, node node/industrial-gantry/x-drive/beam)
    selected_solid = scad.ql.solids().where(scad.ql.and_(
        scad.ql.prop("geom.volume", ">=", 82328400),
        scad.ql.prop("geom.volume", "<=", 83991600),
    )).exactly(1)
    selected_item = [selected_solid]
    return


if __name__ == "__main__":
    app.run()
