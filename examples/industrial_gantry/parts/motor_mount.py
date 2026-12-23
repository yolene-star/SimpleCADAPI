# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-motor-mount"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 电机座板（蓝灰涂装，含电机轴过孔）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 电机座板 ----
    # ui: slider(20,70,2,unit='mm')
    MM_L = scad.var("mm_l", 40.0, unit="mm", comment="座板厚度 X")
    # ui: slider(140,280,10,unit='mm')
    MM_W = scad.var("mm_w", 200.0, unit="mm", comment="座板宽度 Y")
    # ui: slider(160,340,10,unit='mm')
    MM_H = scad.var("mm_h", 260.0, unit="mm", comment="座板高度 Z")
    # ui: slider(60,140,2,unit='mm')
    BORE_D = scad.var("mm_bore_d", 90.0, unit="mm", comment="轴过孔直径")
    # ui: slider(100,260,10,unit='mm')
    BORE_Z = scad.var("mm_bore_z", 200.0, unit="mm", comment="孔中心高度")
    return BORE_D, BORE_Z, MM_H, MM_L, MM_W


@app.cell
def _(BORE_D, BORE_Z, MM_H, MM_L, MM_W):
    _l = float(MM_L)
    _w = float(MM_W)
    _h = float(MM_H)
    _br = float(BORE_D) / 2.0
    _bz = float(BORE_Z)
    if not (_bz - _br > 10.0 and _bz + _br < _h - 10.0 and 2.0 * _br < _w - 16.0):
        raise ValueError("电机轴过孔必须在座板轮廓内并保留壁厚")
    _blank = scad.make_box_rsolid(_l, _w, _h, bottom_face_center=(0.0, 0.0, 0.0))
    _bore = scad.make_cylinder_rsolid(
        radius=_br,
        height=_l + 40.0,
        bottom_face_center=(-(_l + 40.0) / 2.0, 0.0, _bz),
        axis=(1.0, 0.0, 0.0),
    )
    _body = scad.cut_rsolid(_blank, _bore)
    motor_mount = scad.make_part_rpart(scad.notebook_id(), _body)
    motor_mount = scad.set_render_appearance(
        motor_mount,
        finish="plain",
        roughness=0.50,
        metalness=0.28,
        texture_scale=6,
        bump=0.0,
        color=[0.19, 0.26, 0.35],
    )
    return (motor_mount,)


if __name__ == "__main__":
    app.run()
