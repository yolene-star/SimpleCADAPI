# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-finger"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 夹爪手指（拉丝金属，左右各一件）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 夹爪手指 ----
    # ui: slider(30,90,2,unit='mm')
    FG_L = scad.var("fg_l", 60.0, unit="mm", comment="手指厚度 X")
    # ui: slider(30,80,2,unit='mm')
    FG_W = scad.var("fg_w", 50.0, unit="mm", comment="手指宽度 Y")
    # ui: slider(60,180,5,unit='mm')
    FG_H = scad.var("fg_h", 110.0, unit="mm", comment="手指长度 Z")
    return FG_H, FG_L, FG_W


@app.cell
def _(FG_H, FG_L, FG_W):
    _l = float(FG_L)
    _w = float(FG_W)
    _h = float(FG_H)
    _body = scad.make_box_rsolid(_l, _w, _h, bottom_face_center=(0.0, 0.0, 0.0))
    gripper_finger = scad.make_part_rpart(scad.notebook_id(), _body)
    gripper_finger = scad.set_render_appearance(
        gripper_finger,
        finish="brushed",
        roughness=0.32,
        metalness=0.90,
        texture_scale=6,
        bump=0.10,
        color=[0.70, 0.72, 0.76],
    )
    return (gripper_finger,)


if __name__ == "__main__":
    app.run()
