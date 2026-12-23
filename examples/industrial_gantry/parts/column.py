# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-column"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 立柱（蓝灰涂装，底部带地脚法兰与 4 个锚栓孔）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 立柱 ----
    # ui: slider(220,700,10,unit='mm')
    COL_H = scad.var("col_h", 500.0, unit="mm", comment="立柱高度")
    # ui: slider(80,200,5,unit='mm')
    COL_W = scad.var("col_w", 120.0, unit="mm", comment="立柱截面 X")
    # ui: slider(100,260,5,unit='mm')
    COL_D = scad.var("col_d", 160.0, unit="mm", comment="立柱截面 Y")
    # ui: slider(160,320,10,unit='mm')
    FOOT_L = scad.var("foot_l", 240.0, unit="mm", comment="地脚法兰长")
    # ui: slider(200,400,10,unit='mm')
    FOOT_W = scad.var("foot_w", 300.0, unit="mm", comment="地脚法兰宽")
    # ui: slider(20,60,2,unit='mm')
    FOOT_T = scad.var("foot_t", 40.0, unit="mm", comment="地脚法兰厚")
    # ui: slider(12,30,1,unit='mm')
    ANCHOR_D = scad.var("anchor_d", 20.0, unit="mm", comment="锚栓孔直径")
    # ui: slider(50,120,5,unit='mm')
    ANCHOR_X = scad.var("anchor_x", 85.0, unit="mm", comment="锚栓孔 X 偏移")
    # ui: slider(60,150,5,unit='mm')
    ANCHOR_Y = scad.var("anchor_y", 110.0, unit="mm", comment="锚栓孔 Y 偏移")
    return (
        ANCHOR_D,
        ANCHOR_X,
        ANCHOR_Y,
        COL_D,
        COL_H,
        COL_W,
        FOOT_L,
        FOOT_T,
        FOOT_W,
    )


@app.cell
def _(
    ANCHOR_D,
    ANCHOR_X,
    ANCHOR_Y,
    COL_D,
    COL_H,
    COL_W,
    FOOT_L,
    FOOT_T,
    FOOT_W,
):
    _h = float(COL_H)
    _cw = float(COL_W)
    _cd = float(COL_D)
    _fl = float(FOOT_L)
    _fw = float(FOOT_W)
    _ft = float(FOOT_T)
    _ar = float(ANCHOR_D) / 2.0
    _ax = float(ANCHOR_X)
    _ay = float(ANCHOR_Y)
    _foot = scad.make_box_rsolid(_fl, _fw, _ft, bottom_face_center=(0.0, 0.0, 0.0))
    _post = scad.make_box_rsolid(_cw, _cd, _h, bottom_face_center=(0.0, 0.0, 0.0))
    _blank = scad.union_rsolid(_foot, _post)
    _holes = [
        scad.make_cylinder_rsolid(
            radius=_ar,
            height=_ft + 20.0,
            bottom_face_center=(sx * _ax, sy * _ay, -10.0),
        )
        for sx in (-1.0, 1.0)
        for sy in (-1.0, 1.0)
    ]
    _body = scad.cut_rsolid(_blank, _holes)
    column = scad.make_part_rpart(scad.notebook_id(), _body)
    column = scad.set_render_appearance(
        column,
        finish="plain",
        roughness=0.45,
        metalness=0.30,
        texture_scale=6,
        bump=0.0,
        color=[0.15, 0.21, 0.29],
    )
    return (column,)


if __name__ == "__main__":
    app.run()
