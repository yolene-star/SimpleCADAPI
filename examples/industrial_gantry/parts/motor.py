# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-motor"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 横移伺服电机（拉丝金属，法兰 + 机壳，轴向 -X）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 伺服电机 ----
    # ui: slider(90,180,2,unit='mm')
    MOTOR_D = scad.var("motor_d", 140.0, unit="mm", comment="机壳直径")
    # ui: slider(80,220,5,unit='mm')
    MOTOR_L = scad.var("motor_l", 140.0, unit="mm", comment="机壳长度")
    # ui: slider(120,240,5,unit='mm')
    FLANGE_D = scad.var("motor_flange_d", 176.0, unit="mm", comment="法兰直径")
    # ui: slider(12,50,2,unit='mm')
    FLANGE_T = scad.var("motor_flange_t", 30.0, unit="mm", comment="法兰厚度")
    return FLANGE_D, FLANGE_T, MOTOR_D, MOTOR_L


@app.cell
def _(FLANGE_D, FLANGE_T, MOTOR_D, MOTOR_L):
    _r = float(MOTOR_D) / 2.0
    _l = float(MOTOR_L)
    _fr = float(FLANGE_D) / 2.0
    _ft = float(FLANGE_T)
    if _fr <= _r:
        raise ValueError("法兰直径必须大于机壳直径")
    _flange = scad.make_cylinder_rsolid(
        radius=_fr, height=_ft, bottom_face_center=(0.0, 0.0, 0.0), axis=(-1.0, 0.0, 0.0)
    )
    _case = scad.make_cylinder_rsolid(
        radius=_r,
        height=_l,
        bottom_face_center=(-_ft + 2.0, 0.0, 0.0),
        axis=(-1.0, 0.0, 0.0),
    )
    _body = scad.union_rsolid(_flange, _case)
    motor = scad.make_part_rpart(scad.notebook_id(), _body)
    motor = scad.set_render_appearance(
        motor,
        finish="brushed",
        roughness=0.32,
        metalness=0.86,
        texture_scale=8,
        bump=0.12,
        color=[0.52, 0.57, 0.62],
    )
    return (motor,)


if __name__ == "__main__":
    app.run()
