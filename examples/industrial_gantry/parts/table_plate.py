# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-table"
# revision = "1.1.0"
# ///
"""工业龙门工作站 - 台面（蓝灰涂装，顶面三条 T 型槽用于工件装夹）。"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 工作台面 ----
    # ui: slider(600,1300,10,unit='mm')
    TABLE_L = scad.var("table_l", 900.0, unit="mm", comment="台面长度")
    # ui: slider(320,700,10,unit='mm')
    TABLE_W = scad.var("table_w", 640.0, unit="mm", comment="台面宽度")
    # ui: slider(25,80,1,unit='mm')
    TABLE_T = scad.var("table_t", 40.0, unit="mm", comment="台面厚度")
    # ui: slider(10,36,1,unit='mm')
    SLOT_W = scad.var("slot_w", 24.0, unit="mm", comment="T 型槽宽")
    # ui: slider(6,24,1,unit='mm')
    SLOT_D = scad.var("slot_d", 15.0, unit="mm", comment="T 型槽深")
    # ui: slider(80,240,5,unit='mm')
    SLOT_PITCH = scad.var("slot_pitch", 200.0, unit="mm", comment="槽间距")
    return SLOT_D, SLOT_PITCH, SLOT_W, TABLE_L, TABLE_T, TABLE_W


@app.cell
def _(SLOT_D, SLOT_PITCH, SLOT_W, TABLE_L, TABLE_T, TABLE_W):
    _l = float(TABLE_L)
    _w = float(TABLE_W)
    _t = float(TABLE_T)
    _sw = float(SLOT_W)
    _sd = float(SLOT_D)
    _sp = float(SLOT_PITCH)
    if not (_sp + _sw / 2.0 < _w / 2.0 - 20.0 and _sd < _t - 8.0):
        raise ValueError("T 型槽必须位于台面内并保留台面厚度")
    _slab = scad.make_box_rsolid(_l, _w, _t, bottom_face_center=(0.0, 0.0, 0.0))
    _slots = [
        scad.make_box_rsolid(
            _l + 40.0,
            _sw,
            _sd + 10.0,
            bottom_face_center=(0.0, _sp * _k, _t - _sd),
        )
        for _k in (-1.0, 0.0, 1.0)
    ]
    _body = scad.cut_rsolid(_slab, _slots)
    table_plate = scad.make_part_rpart(scad.notebook_id(), _body)
    table_plate = scad.set_render_appearance(
        table_plate,
        finish="plain",
        roughness=0.48,
        metalness=0.28,
        texture_scale=6,
        bump=0.0,
        color=[0.20, 0.27, 0.36],
    )
    return (table_plate,)


if __name__ == "__main__":
    app.run()
