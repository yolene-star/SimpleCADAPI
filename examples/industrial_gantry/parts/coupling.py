# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-coupling"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 联轴器（拉丝金属，轴向 +X，中间细腰结构）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 联轴器 ----
    # ui: slider(40,120,2,unit='mm')
    CPL_D = scad.var("cpl_d", 90.0, unit="mm", comment="联轴器外径")
    # ui: slider(30,120,5,unit='mm')
    CPL_L = scad.var("cpl_l", 50.0, unit="mm", comment="联轴器长度")
    # ui: slider(20,70,2,unit='mm')
    WAIST_D = scad.var("cpl_waist_d", 68.0, unit="mm", comment="细腰直径")
    return CPL_D, CPL_L, WAIST_D


@app.cell
def _(CPL_D, CPL_L, WAIST_D):
    _r = float(CPL_D) / 2.0
    _l = float(CPL_L)
    _wr = float(WAIST_D) / 2.0
    if _wr >= _r:
        raise ValueError("细腰直径必须小于联轴器外径")
    _end = (_l - 0.65 * _l) / 2.0
    _left = scad.make_cylinder_rsolid(
        radius=_r, height=_end, bottom_face_center=(0.0, 0.0, 0.0), axis=(1.0, 0.0, 0.0)
    )
    _waist = scad.make_cylinder_rsolid(
        radius=_wr,
        height=_l - 2.0 * _end,
        bottom_face_center=(_end, 0.0, 0.0),
        axis=(1.0, 0.0, 0.0),
    )
    _right = scad.make_cylinder_rsolid(
        radius=_r,
        height=_end,
        bottom_face_center=(_l - _end, 0.0, 0.0),
        axis=(1.0, 0.0, 0.0),
    )
    _body = scad.union_rsolid(_left, _waist, _right)
    coupling = scad.make_part_rpart(scad.notebook_id(), _body)
    coupling = scad.set_render_appearance(
        coupling,
        finish="brushed",
        roughness=0.26,
        metalness=0.94,
        texture_scale=6,
        bump=0.10,
        color=[0.70, 0.71, 0.73],
    )
    return (coupling,)


if __name__ == "__main__":
    app.run()
