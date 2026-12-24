# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-carriage"
# revision = "1.2.0"
# ///
"""工业龙门工作站 - 横向滑台（拉丝金属，含悬臂延长板、升降导向柱与丝杠螺母座）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 横向滑台本体 ----
    # ui: slider(240,600,10,unit='mm')
    CAR_L = scad.var("car_l", 400.0, unit="mm", comment="滑台长度 X")
    # ui: slider(200,460,10,unit='mm')
    CAR_W = scad.var("car_w", 340.0, unit="mm", comment="滑台宽度 Y")
    # ui: slider(40,120,5,unit='mm')
    CAR_H = scad.var("car_h", 70.0, unit="mm", comment="滑台厚度 Z")
    # ui: slider(20,60,2,unit='mm')
    GROOVE_W = scad.var("groove_w", 34.0, unit="mm", comment="让位槽宽")
    # ui: slider(8,30,1,unit='mm')
    GROOVE_D = scad.var("groove_d", 18.0, unit="mm", comment="让位槽深")
    # ui: slider(40,140,5,unit='mm')
    GROOVE_Y = scad.var("groove_y", 80.0, unit="mm", comment="让位槽 Y 偏移")
    return CAR_H, CAR_L, CAR_W, GROOVE_D, GROOVE_W, GROOVE_Y


@app.cell
def _():
    # ---- params: 悬臂前伸量 ----
    # ui: slider(325,420,1,unit='mm')
    ARM_Y = scad.var("arm_y", 330.0, unit="mm", comment="悬臂前伸量 Y")
    return (ARM_Y,)


@app.cell
def _():
    # ---- params: 悬臂延长板与升降导向 ----
    # ui: slider(200,420,10,unit='mm')
    ARM_X = scad.var("arm_x", 300.0, unit="mm", comment="延长板宽 X")
    # ui: slider(20,80,5,unit='mm')
    ARM_T = scad.var("arm_t", 40.0, unit="mm", comment="悬臂板厚 Z")
    # ui: slider(20,80,5,unit='mm')
    PLATE_T = scad.var("plate_t", 40.0, unit="mm", comment="导向柱厚 Y")
    # ui: slider(300,600,10,unit='mm')
    PLATE_H = scad.var("plate_h", 460.0, unit="mm", comment="导向柱长 Z")
    # ui: slider(60,160,10,unit='mm')
    PLATE_TOP = scad.var("plate_top", 120.0, unit="mm", comment="导向柱上端高")
    # ui: slider(60,130,2,unit='mm')
    RIB_X = scad.var("rib_x", 96.0, unit="mm", comment="导向棱 X 偏移")
    # ui: slider(20,50,1,unit='mm')
    RIB_W = scad.var("rib_w", 30.0, unit="mm", comment="导向棱宽")
    # ui: slider(10,26,1,unit='mm')
    RIB_D = scad.var("rib_d", 15.0, unit="mm", comment="导向棱凸出")
    # ui: slider(300,600,10,unit='mm')
    RIB_L = scad.var("rib_l", 440.0, unit="mm", comment="导向棱长 Z")
    # ui: slider(-420,-200,5,unit='mm')
    RIB_Z = scad.var("rib_z", -330.0, unit="mm", comment="导向棱下端高")
    return (
        ARM_T,
        ARM_X,
        PLATE_H,
        PLATE_T,
        PLATE_TOP,
        RIB_D,
        RIB_L,
        RIB_W,
        RIB_X,
        RIB_Z,
    )


@app.cell
def _():
    # ---- params: 丝杠螺母座（位于悬臂下方）----
    # ui: slider(60,140,5,unit='mm')
    NUT_L = scad.var("nut_l", 90.0, unit="mm", comment="螺母座长 X")
    # ui: slider(60,140,5,unit='mm')
    NUT_W = scad.var("nut_w", 80.0, unit="mm", comment="螺母座宽 Y")
    # ui: slider(210,300,5,unit='mm')
    NUT_H = scad.var("nut_h", 220.0, unit="mm", comment="螺母座高 Z")
    # ui: slider(30,60,1,unit='mm')
    NUT_D = scad.var("nut_d", 38.0, unit="mm", comment="螺母过孔直径")
    # ui: slider(-340,-220,5,unit='mm')
    NUT_Y = scad.var("nut_y", -270.0, unit="mm", comment="螺母轴向中心 Y")
    # ui: slider(-160,-30,5,unit='mm')
    NUT_Z = scad.var("nut_z", -70.0, unit="mm", comment="螺母轴向中心 Z")
    return NUT_D, NUT_H, NUT_L, NUT_W, NUT_Y, NUT_Z


@app.cell
def _(
    ARM_T,
    ARM_X,
    ARM_Y,
    CAR_H,
    CAR_L,
    CAR_W,
    GROOVE_D,
    GROOVE_W,
    GROOVE_Y,
    NUT_D,
    NUT_H,
    NUT_L,
    NUT_W,
    NUT_Y,
    NUT_Z,
    PLATE_H,
    PLATE_T,
    PLATE_TOP,
    RIB_D,
    RIB_L,
    RIB_W,
    RIB_X,
    RIB_Z,
):
    _l = float(CAR_L)
    _w = float(CAR_W)
    _h = float(CAR_H)
    _gw = float(GROOVE_W)
    _gd = float(GROOVE_D)
    _gy = float(GROOVE_Y)
    _ax = float(ARM_X)
    _ay = float(ARM_Y)
    _at = float(ARM_T)
    _pt = float(PLATE_T)
    _ph = float(PLATE_H)
    _ptop = float(PLATE_TOP)
    _rx = float(RIB_X)
    _rw = float(RIB_W)
    _rd = float(RIB_D)
    _rl = float(RIB_L)
    _rz = float(RIB_Z)
    _ny = float(NUT_Y)
    _nz = float(NUT_Z)
    _nl = float(NUT_L)
    _nw = float(NUT_W)
    _nh = float(NUT_H)
    _nd = float(NUT_D) / 2.0
    _arm_start = -(_w / 2.0 - 10.0)
    _plate_back = -(_ay - 10.0)
    _plate_front = _plate_back - _pt
    _plate_bot = _ptop - _ph
    if _gy + _gw / 2.0 > _w / 2.0 - 10.0:
        raise ValueError("让位槽必须留在滑台底面范围内")
    if not (_ax < _l - 20.0 and _ay > _w / 2.0 + _pt and _at < _h - 10.0):
        raise ValueError("悬臂延长板必须从滑台前方伸出并保留本体厚度")
    if not (_rx + _rw / 2.0 < _ax / 2.0 - 4.0 and _rx - _rw / 2.0 > 10.0):
        raise ValueError("导向棱必须位于导向柱板面内")
    if not (_rz > _plate_bot + 4.0 and _rz + _rl < _ptop - 4.0):
        raise ValueError("导向棱必须在导向柱内覆盖升降行程")
    if not (_ny - _nw / 2.0 > _plate_back + 4.0):
        raise ValueError("螺母座必须与导向柱留出间隙")
    if not (_nz - _nh / 2.0 > _plate_bot and _nz + _nh / 2.0 > _h - _at):
        raise ValueError("螺母座必须连接悬臂并保留壁厚")
    if not (_nz - _nd > _nz - _nh / 2.0 + 8.0 and _nz + _nd < _h):
        raise ValueError("螺母过孔必须在螺母座内")
    _solid_body = scad.make_box_rsolid(_l, _w, _h, bottom_face_center=(0.0, 0.0, 0.0))
    _arm = scad.make_box_rsolid(
        _ax,
        _arm_start + _ay,
        _at,
        bottom_face_center=(0.0, (_arm_start - _ay) / 2.0, _h - _at),
    )
    _plate = scad.make_box_rsolid(
        _ax, _pt, _ph, bottom_face_center=(0.0, _plate_back - _pt / 2.0, _plate_bot)
    )
    _solids = [_solid_body, _arm, _plate]
    for _s in (-1.0, 1.0):
        _solids.append(
            scad.make_box_rsolid(
                _rw,
                _rd,
                _rl,
                bottom_face_center=(_s * _rx, _plate_front - _rd / 2.0, _rz),
            )
        )
    _solids.append(
        scad.make_box_rsolid(
            _nl, _nw, _nh, bottom_face_center=(0.0, _ny, _nz - _nh / 2.0)
        )
    )
    _blank = scad.union_rsolid(*_solids)
    _cuts = [
        scad.make_box_rsolid(
            _l + 120.0, _gw, _gd + 6.0, bottom_face_center=(0.0, s * _gy, -6.0)
        )
        for s in (-1.0, 1.0)
    ]
    _cuts.append(
        scad.make_cylinder_rsolid(
            radius=_nd,
            height=_nl + 40.0,
            bottom_face_center=(-(_nl + 40.0) / 2.0, _ny, _nz),
            axis=(1.0, 0.0, 0.0),
        )
    )
    _solid = scad.cut_rsolid(_blank, _cuts)
    x_carriage = scad.make_part_rpart(scad.notebook_id(), _solid)
    x_carriage = scad.set_render_appearance(
        x_carriage,
        finish="brushed",
        roughness=0.34,
        metalness=0.88,
        texture_scale=8,
        bump=0.12,
        color=[0.58, 0.63, 0.68],
    )
    return (x_carriage,)


if __name__ == "__main__":
    app.run()
