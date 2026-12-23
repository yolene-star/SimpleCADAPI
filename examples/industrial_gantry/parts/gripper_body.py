# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-gripper-body"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 夹爪本体（蓝灰涂装，底面双指滑块导槽）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 夹爪本体 ----
    # ui: slider(200,420,10,unit='mm')
    GB_L = scad.var("gb_l", 300.0, unit="mm", comment="本体长度 X")
    # ui: slider(100,240,5,unit='mm')
    GB_W = scad.var("gb_w", 160.0, unit="mm", comment="本体宽度 Y")
    # ui: slider(60,140,5,unit='mm')
    GB_H = scad.var("gb_h", 90.0, unit="mm", comment="本体高度 Z")
    # ui: slider(180,380,10,unit='mm')
    JAW_L = scad.var("jaw_l", 292.0, unit="mm", comment="导槽长度")
    # ui: slider(40,120,5,unit='mm')
    JAW_W = scad.var("jaw_w", 72.0, unit="mm", comment="导槽宽度")
    # ui: slider(10,40,1,unit='mm')
    JAW_D = scad.var("jaw_d", 22.0, unit="mm", comment="导槽深度")
    return GB_H, GB_L, GB_W, JAW_D, JAW_L, JAW_W


@app.cell
def _(GB_H, GB_L, GB_W, JAW_D, JAW_L, JAW_W):
    _l = float(GB_L)
    _w = float(GB_W)
    _h = float(GB_H)
    _jl = float(JAW_L)
    _jw = float(JAW_W)
    _jd = float(JAW_D)
    if not (_jl < _l and _jw < _w - 20.0 and _jd < _h - 10.0):
        raise ValueError("夹爪导槽必须位于本体内并保留顶板")
    _blank = scad.make_box_rsolid(_l, _w, _h, bottom_face_center=(0.0, 0.0, 0.0))
    _groove = scad.make_box_rsolid(
        _jl, _jw, _jd + 6.0, bottom_face_center=(0.0, 0.0, -6.0)
    )
    _body = scad.cut_rsolid(_blank, _groove)
    gripper_body = scad.make_part_rpart(scad.notebook_id(), _body)
    gripper_body = scad.set_render_appearance(
        gripper_body,
        finish="plain",
        roughness=0.46,
        metalness=0.32,
        texture_scale=6,
        bump=0.0,
        color=[0.18, 0.25, 0.34],
    )
    return (gripper_body,)


if __name__ == "__main__":
    app.run()
