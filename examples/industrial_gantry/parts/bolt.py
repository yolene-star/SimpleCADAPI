# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-bolt"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 内六角螺栓（拉丝金属，原点位于头部落座面）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 螺栓 ----
    # ui: slider(10,30,1,unit='mm')
    BOLT_D = scad.var("bolt_d", 18.0, unit="mm", comment="螺杆直径")
    # ui: slider(20,90,5,unit='mm')
    BOLT_L = scad.var("bolt_l", 45.0, unit="mm", comment="螺杆长度")
    # ui: slider(18,50,1,unit='mm')
    HEAD_D = scad.var("bolt_head_d", 30.0, unit="mm", comment="头部直径")
    # ui: slider(8,30,1,unit='mm')
    HEAD_H = scad.var("bolt_head_h", 13.0, unit="mm", comment="头部高度")
    return BOLT_D, BOLT_L, HEAD_D, HEAD_H


@app.cell
def _(BOLT_D, BOLT_L, HEAD_D, HEAD_H):
    _r = float(BOLT_D) / 2.0
    _l = float(BOLT_L)
    _hr = float(HEAD_D) / 2.0
    _hh = float(HEAD_H)
    if _hr <= _r:
        raise ValueError("螺栓头部直径必须大于螺杆直径")
    _head = scad.make_cylinder_rsolid(
        radius=_hr, height=_hh, bottom_face_center=(0.0, 0.0, 0.0)
    )
    _shank = scad.make_cylinder_rsolid(
        radius=_r, height=_l, bottom_face_center=(0.0, 0.0, -_l)
    )
    _body = scad.union_rsolid(_head, _shank)
    bolt = scad.make_part_rpart(scad.notebook_id(), _body)
    bolt = scad.set_render_appearance(
        bolt,
        finish="brushed",
        roughness=0.30,
        metalness=0.92,
        texture_scale=6,
        bump=0.10,
        color=[0.68, 0.70, 0.73],
    )
    return (bolt,)


if __name__ == "__main__":
    app.run()
