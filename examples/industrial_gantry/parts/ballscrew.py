# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-screw"
# revision = "1.1.0"
# ///
"""工业龙门工作站 - 横移滚珠丝杠（拉丝金属，轴向 +X）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 滚珠丝杠 ----
    # ui: slider(20,60,1,unit='mm')
    SCREW_D = scad.var("screw_d", 36.0, unit="mm", comment="丝杠直径")
    # ui: slider(900,2200,10,unit='mm')
    SCREW_L = scad.var("screw_l", 1500.0, unit="mm", comment="丝杠长度")
    return SCREW_D, SCREW_L


@app.cell
def _(SCREW_D, SCREW_L):
    _r = float(SCREW_D) / 2.0
    _l = float(SCREW_L)
    _body = scad.make_cylinder_rsolid(
        radius=_r, height=_l, bottom_face_center=(0.0, 0.0, 0.0), axis=(1.0, 0.0, 0.0)
    )
    ballscrew = scad.make_part_rpart(scad.notebook_id(), _body)
    ballscrew = scad.set_render_appearance(
        ballscrew,
        finish="brushed",
        roughness=0.22,
        metalness=0.95,
        texture_scale=5,
        bump=0.08,
        color=[0.74, 0.76, 0.79],
    )
    return (ballscrew,)


if __name__ == "__main__":
    app.run()
