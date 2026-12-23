# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-rail"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 横梁直线导轨（拉丝金属，底板 + 凸棱双腿面）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 导轨 ----
    # ui: slider(900,1900,10,unit='mm')
    RAIL_L = scad.var("rail_l", 1520.0, unit="mm", comment="导轨长度")
    # ui: slider(30,90,2,unit='mm')
    RAIL_W = scad.var("rail_w", 60.0, unit="mm", comment="导轨底板宽")
    # ui: slider(6,30,1,unit='mm')
    RAIL_T = scad.var("rail_t", 15.0, unit="mm", comment="导轨底板厚")
    # ui: slider(16,50,2,unit='mm')
    RIDGE_W = scad.var("ridge_w", 30.0, unit="mm", comment="凸棱宽")
    # ui: slider(6,30,1,unit='mm')
    RIDGE_T = scad.var("ridge_t", 15.0, unit="mm", comment="凸棱高")
    return RAIL_L, RAIL_T, RAIL_W, RIDGE_T, RIDGE_W


@app.cell
def _(RAIL_L, RAIL_T, RAIL_W, RIDGE_T, RIDGE_W):
    _l = float(RAIL_L)
    _w = float(RAIL_W)
    _t = float(RAIL_T)
    _rw = float(RIDGE_W)
    _rt = float(RIDGE_T)
    _base = scad.make_box_rsolid(_l, _w, _t, bottom_face_center=(0.0, 0.0, 0.0))
    _ridge = scad.make_box_rsolid(_l, _rw, _rt, bottom_face_center=(0.0, 0.0, _t))
    _body = scad.union_rsolid(_base, _ridge)
    rail = scad.make_part_rpart(scad.notebook_id(), _body)
    rail = scad.set_render_appearance(
        rail,
        finish="brushed",
        roughness=0.30,
        metalness=0.90,
        texture_scale=8,
        bump=0.12,
        color=[0.62, 0.66, 0.70],
    )
    return (rail,)


if __name__ == "__main__":
    app.run()
