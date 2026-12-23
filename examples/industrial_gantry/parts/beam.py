# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-beam"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 横梁（蓝灰涂装，腹板带减重通窗）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 横梁 ----
    # ui: slider(1200,2200,10,unit='mm')
    BEAM_L = scad.var("beam_l", 1600.0, unit="mm", comment="横梁长度")
    # ui: slider(200,520,10,unit='mm')
    BEAM_W = scad.var("beam_w", 440.0, unit="mm", comment="横梁宽度 Y")
    # ui: slider(120,260,5,unit='mm')
    BEAM_H = scad.var("beam_h", 180.0, unit="mm", comment="横梁高度 Z")
    # ui: slider(600,1500,10,unit='mm')
    WIN_L = scad.var("win_l", 1100.0, unit="mm", comment="减重窗长")
    # ui: slider(40,140,5,unit='mm')
    WIN_H = scad.var("win_h", 90.0, unit="mm", comment="减重窗高")
    # ui: slider(30,110,5,unit='mm')
    WIN_Z = scad.var("win_z", 60.0, unit="mm", comment="减重窗下缘高度")
    return BEAM_H, BEAM_L, BEAM_W, WIN_H, WIN_L, WIN_Z


@app.cell
def _(BEAM_H, BEAM_L, BEAM_W, WIN_H, WIN_L, WIN_Z):
    _l = float(BEAM_L)
    _w = float(BEAM_W)
    _h = float(BEAM_H)
    _wl = float(WIN_L)
    _wh = float(WIN_H)
    _wz = float(WIN_Z)
    if not (_wz > 4.0 and _wz + _wh < _h - 4.0 and _wl < _l - 40.0):
        raise ValueError("减重窗必须保留腹板上下翼缘与两端实体")
    _blank = scad.make_box_rsolid(_l, _w, _h, bottom_face_center=(0.0, 0.0, 0.0))
    _window = scad.make_box_rsolid(
        _wl, _w + 80.0, _wh, bottom_face_center=(0.0, 0.0, _wz)
    )
    _body = scad.cut_rsolid(_blank, _window)
    beam = scad.make_part_rpart(scad.notebook_id(), _body)
    beam = scad.set_render_appearance(
        beam,
        finish="plain",
        roughness=0.44,
        metalness=0.30,
        texture_scale=6,
        bump=0.0,
        color=[0.17, 0.24, 0.33],
    )
    return (beam,)


if __name__ == "__main__":
    app.run()
