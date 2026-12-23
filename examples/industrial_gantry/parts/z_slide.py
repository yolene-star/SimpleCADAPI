# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-z-slide"
# revision = "1.1.0"
# ///
"""工业龙门工作站 - 垂直滑枕（拉丝金属，中部减重通窗与后侧两条升降导向槽）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 垂直滑枕 ----
    # ui: slider(160,360,10,unit='mm')
    ZS_L = scad.var("zs_l", 240.0, unit="mm", comment="滑枕宽 X")
    # ui: slider(90,240,5,unit='mm')
    ZS_W = scad.var("zs_w", 140.0, unit="mm", comment="滑枕深 Y")
    # ui: slider(220,520,10,unit='mm')
    ZS_H = scad.var("zs_h", 340.0, unit="mm", comment="滑枕高 Z")
    # ui: slider(60,260,10,unit='mm')
    WIN_L = scad.var("zs_win_l", 140.0, unit="mm", comment="减重窗宽")
    # ui: slider(60,130,2,unit='mm')
    GX = scad.var("zs_groove_x", 96.0, unit="mm", comment="导向槽 X 偏移")
    # ui: slider(20,50,1,unit='mm')
    GW = scad.var("zs_groove_w", 34.0, unit="mm", comment="导向槽宽")
    # ui: slider(10,28,1,unit='mm')
    GD = scad.var("zs_groove_d", 18.0, unit="mm", comment="导向槽深")
    return GD, GW, GX, WIN_L, ZS_H, ZS_L, ZS_W


@app.cell
def _(GD, GW, GX, WIN_L, ZS_H, ZS_L, ZS_W):
    _l = float(ZS_L)
    _w = float(ZS_W)
    _h = float(ZS_H)
    _wl = float(WIN_L)
    _gx = float(GX)
    _gw = float(GW)
    _gd = float(GD)
    if not (10.0 < _wl < _l - 20.0 and _h > 200.0):
        raise ValueError("滑枕减重窗必须小于滑枕宽度")
    if not (_gx - _gw / 2.0 > _wl / 2.0 + 4.0 and _gx + _gw / 2.0 < _l / 2.0 - 4.0):
        raise ValueError("导向槽必须位于减重窗与滑枕侧壁之间")
    if not (6.0 < _gd < _w / 2.0 - 20.0):
        raise ValueError("导向槽深度必须小于滑枕厚度的一半")
    _blank = scad.make_box_rsolid(_l, _w, _h, bottom_face_center=(0.0, 0.0, 0.0))
    _cuts = [
        scad.make_box_rsolid(
            _wl, _w + 80.0, _h * 0.53, bottom_face_center=(0.0, 0.0, _h * 0.18)
        )
    ]
    for _s in (-1.0, 1.0):
        _cuts.append(
            scad.make_box_rsolid(
                _gw,
                _gd + 20.0,
                _h + 20.0,
                bottom_face_center=(_s * _gx, _w / 2.0 - _gd, -10.0),
            )
        )
    _body = scad.cut_rsolid(_blank, _cuts)
    z_slide = scad.make_part_rpart(scad.notebook_id(), _body)
    z_slide = scad.set_render_appearance(
        z_slide,
        finish="brushed",
        roughness=0.35,
        metalness=0.85,
        texture_scale=8,
        bump=0.12,
        color=[0.60, 0.65, 0.70],
    )
    return (z_slide,)


if __name__ == "__main__":
    app.run()
