# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-wrist"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 旋转腕部（拉丝金属，腕体 + 下端法兰盘）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 旋转腕部 ----
    # ui: slider(50,210,1,unit='mm')
    WRIST_D = scad.var("wrist_d", 190.0, unit="mm", comment="腕体直径")
    # ui: slider(40,120,2,unit='mm')
    WRIST_H = scad.var("wrist_h", 80.0, unit="mm", comment="腕体高度")
    # ui: slider(215,280,1,unit='mm')
    FLANGE_D = scad.var("wrist_flange_d", 236.0, unit="mm", comment="法兰盘直径")
    # ui: slider(10,40,1,unit='mm')
    FLANGE_T = scad.var("wrist_flange_t", 22.0, unit="mm", comment="法兰盘厚度")
    return FLANGE_D, FLANGE_T, WRIST_D, WRIST_H


@app.cell
def _(FLANGE_D, FLANGE_T, WRIST_D, WRIST_H):
    _r = float(WRIST_D) / 2.0
    _h = float(WRIST_H)
    _fr = float(FLANGE_D) / 2.0
    _ft = float(FLANGE_T)
    if _fr <= _r:
        raise ValueError("腕部法兰盘直径必须大于腕体直径")
    _body_cyl = scad.make_cylinder_rsolid(radius=_r, height=_h)
    _flange = scad.make_cylinder_rsolid(
        radius=_fr, height=_ft, bottom_face_center=(0.0, 0.0, -_ft)
    )
    _body = scad.union_rsolid(_body_cyl, _flange)
    wrist = scad.make_part_rpart(scad.notebook_id(), _body)
    wrist = scad.set_render_appearance(
        wrist,
        finish="brushed",
        roughness=0.28,
        metalness=0.92,
        texture_scale=6,
        bump=0.10,
        color=[0.66, 0.70, 0.74],
    )
    return (wrist,)


if __name__ == "__main__":
    app.run()
