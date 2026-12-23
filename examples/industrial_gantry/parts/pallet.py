# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-pallet"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 木托盘（木纹外观，底面两条叉车叉孔）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 木托盘 ----
    # ui: slider(280,620,10,unit='mm')
    PAL_L = scad.var("pal_l", 400.0, unit="mm", comment="托盘长 X")
    # ui: slider(200,420,10,unit='mm')
    PAL_W = scad.var("pal_w", 300.0, unit="mm", comment="托盘宽 Y")
    # ui: slider(30,80,2,unit='mm')
    PAL_T = scad.var("pal_t", 45.0, unit="mm", comment="托盘厚 Z")
    # ui: slider(40,120,5,unit='mm')
    FORK_L = scad.var("fork_l", 64.0, unit="mm", comment="叉孔宽")
    # ui: slider(40,140,5,unit='mm')
    FORK_PITCH = scad.var("fork_pitch", 95.0, unit="mm", comment="叉孔中心距一半")
    # ui: slider(10,40,2,unit='mm')
    FORK_D = scad.var("fork_d", 26.0, unit="mm", comment="叉孔高")
    return FORK_D, FORK_L, FORK_PITCH, PAL_L, PAL_T, PAL_W


@app.cell
def _(FORK_D, FORK_L, FORK_PITCH, PAL_L, PAL_T, PAL_W):
    _l = float(PAL_L)
    _w = float(PAL_W)
    _t = float(PAL_T)
    _fl = float(FORK_L)
    _fp = float(FORK_PITCH)
    _fd = float(FORK_D)
    if not (_fd < _t - 8.0 and _fp + _fl / 2.0 < _l / 2.0 - 10.0):
        raise ValueError("托盘叉孔必须保留面板并位于托盘范围内")
    _blank = scad.make_box_rsolid(_l, _w, _t, bottom_face_center=(0.0, 0.0, 0.0))
    _forks = [
        scad.make_box_rsolid(
            _fl, _w + 80.0, _fd + 6.0, bottom_face_center=(s * _fp, 0.0, -6.0)
        )
        for s in (-1.0, 1.0)
    ]
    _body = scad.cut_rsolid(_blank, _forks)
    pallet = scad.make_part_rpart(scad.notebook_id(), _body)
    pallet = scad.set_render_appearance(
        pallet,
        finish="wood",
        roughness=0.72,
        metalness=0.0,
        texture_scale=140,
        bump=0.25,
        color=[0.62, 0.44, 0.24],
    )
    return (pallet,)


if __name__ == "__main__":
    app.run()
