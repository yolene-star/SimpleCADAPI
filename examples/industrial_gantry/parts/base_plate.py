# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-base-plate"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 底座底板（蓝灰涂装，含 4 个地脚孔）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 底座底板 ----
    # ui: slider(1200,2200,10,unit='mm')
    BASE_L = scad.var("base_l", 1700.0, unit="mm", comment="底板长度")
    # ui: slider(600,1200,10,unit='mm')
    BASE_W = scad.var("base_w", 900.0, unit="mm", comment="底板宽度")
    # ui: slider(40,100,2,unit='mm')
    BASE_T = scad.var("base_t", 60.0, unit="mm", comment="底板厚度")
    # ui: slider(12,40,1,unit='mm')
    HOLE_D = scad.var("hole_d", 26.0, unit="mm", comment="地脚孔径")
    # ui: slider(300,760,10,unit='mm')
    HOLE_X = scad.var("hole_x", 650.0, unit="mm", comment="孔位 X 偏移")
    # ui: slider(150,400,10,unit='mm')
    HOLE_Y = scad.var("hole_y", 380.0, unit="mm", comment="孔位 Y 偏移")
    return BASE_L, BASE_T, BASE_W, HOLE_D, HOLE_X, HOLE_Y


@app.cell
def _(BASE_L, BASE_T, BASE_W, HOLE_D, HOLE_X, HOLE_Y):
    _l = float(BASE_L)
    _w = float(BASE_W)
    _t = float(BASE_T)
    _r = float(HOLE_D) / 2.0
    _hx = float(HOLE_X)
    _hy = float(HOLE_Y)
    _plate = scad.make_box_rsolid(_l, _w, _t, bottom_face_center=(0.0, 0.0, 0.0))
    _holes = [
        scad.make_cylinder_rsolid(
            radius=_r,
            height=_t + 20.0,
            bottom_face_center=(sx * _hx, sy * _hy, -10.0),
        )
        for sx in (-1.0, 1.0)
        for sy in (-1.0, 1.0)
    ]
    _body = scad.cut_rsolid(_plate, _holes)
    base_plate = scad.make_part_rpart(scad.notebook_id(), _body)
    base_plate = scad.set_render_appearance(
        base_plate,
        finish="plain",
        roughness=0.52,
        metalness=0.22,
        texture_scale=6,
        bump=0.0,
        color=[0.16, 0.22, 0.30],
    )
    return (base_plate,)


if __name__ == "__main__":
    app.run()
