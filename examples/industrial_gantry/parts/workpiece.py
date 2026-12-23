# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-workpiece"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 工件（拉丝金属，中心通孔）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 工件 ----
    # ui: slider(80,220,5,unit='mm')
    WP_L = scad.var("wp_l", 130.0, unit="mm", comment="工件长 X")
    # ui: slider(70,180,5,unit='mm')
    WP_W = scad.var("wp_w", 110.0, unit="mm", comment="工件宽 Y")
    # ui: slider(30,100,2,unit='mm')
    WP_H = scad.var("wp_h", 60.0, unit="mm", comment="工件高 Z")
    # ui: slider(16,60,2,unit='mm')
    WP_BORE = scad.var("wp_bore", 44.0, unit="mm", comment="中心孔径")
    return WP_BORE, WP_H, WP_L, WP_W


@app.cell
def _(WP_BORE, WP_H, WP_L, WP_W):
    _l = float(WP_L)
    _w = float(WP_W)
    _h = float(WP_H)
    _br = float(WP_BORE) / 2.0
    if _br * 2.0 >= min(_l, _w) - 8.0:
        raise ValueError("工件中心孔必须小于工件截面")
    _blank = scad.make_box_rsolid(_l, _w, _h, bottom_face_center=(0.0, 0.0, 0.0))
    _bore = scad.make_cylinder_rsolid(
        radius=_br, height=_h + 20.0, bottom_face_center=(0.0, 0.0, -10.0)
    )
    _body = scad.cut_rsolid(_blank, _bore)
    workpiece = scad.make_part_rpart(scad.notebook_id(), _body)
    workpiece = scad.set_render_appearance(
        workpiece,
        finish="brushed",
        roughness=0.33,
        metalness=0.90,
        texture_scale=7,
        bump=0.12,
        color=[0.72, 0.62, 0.42],
    )
    return (workpiece,)


if __name__ == "__main__":
    app.run()
