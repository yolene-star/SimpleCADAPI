# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-bearing-block"
# revision = "1.1.0"
# ///
"""工业龙门工作站 - 丝杠轴承支座（拉丝金属，背面贴合横梁立面，含丝杠过孔）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 丝杠轴承支座 ----
    # ui: slider(60,140,5,unit='mm')
    BB_L = scad.var("bb_l", 90.0, unit="mm", comment="轴承座长 X")
    # ui: slider(60,180,5,unit='mm')
    BB_W = scad.var("bb_w", 110.0, unit="mm", comment="支座悬伸深度 Y")
    # ui: slider(120,320,10,unit='mm')
    BB_H = scad.var("bb_h", 200.0, unit="mm", comment="支座高度 Z")
    # ui: slider(24,80,2,unit='mm')
    BORE_D = scad.var("bb_bore_d", 42.0, unit="mm", comment="丝杠过孔直径")
    # ui: slider(100,260,10,unit='mm')
    BORE_Z = scad.var("bb_bore_z", 150.0, unit="mm", comment="孔中心高度")
    # ui: slider(30,120,5,unit='mm')
    BORE_Y = scad.var("bb_bore_y", 50.0, unit="mm", comment="孔中心距安装面")
    return BB_H, BB_L, BB_W, BORE_D, BORE_Y, BORE_Z


@app.cell
def _(BB_H, BB_L, BB_W, BORE_D, BORE_Y, BORE_Z):
    _l = float(BB_L)
    _w = float(BB_W)
    _h = float(BB_H)
    _r = float(BORE_D) / 2.0
    _bz = float(BORE_Z)
    _by = float(BORE_Y)
    if not (_bz - _r > 12.0 and _bz + _r < _h - 12.0):
        raise ValueError("丝杠过孔必须在支座高度内并保留壁厚")
    if not (_by - _r > 12.0 and _by + _r < _w - 12.0):
        raise ValueError("丝杠过孔必须距安装面与前端面保留壁厚")
    _blank = scad.make_box_rsolid(_l, _w, _h, bottom_face_center=(0.0, -_w / 2.0, 0.0))
    _bore = scad.make_cylinder_rsolid(
        radius=_r,
        height=_l + 40.0,
        bottom_face_center=(-(_l + 40.0) / 2.0, -_by, _bz),
        axis=(1.0, 0.0, 0.0),
    )
    _body = scad.cut_rsolid(_blank, _bore)
    bearing_block = scad.make_part_rpart(scad.notebook_id(), _body)
    bearing_block = scad.set_render_appearance(
        bearing_block,
        finish="brushed",
        roughness=0.36,
        metalness=0.88,
        texture_scale=8,
        bump=0.12,
        color=[0.60, 0.64, 0.69],
    )
    return (bearing_block,)


if __name__ == "__main__":
    app.run()
