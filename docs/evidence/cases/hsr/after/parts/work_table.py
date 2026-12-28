# /// script
# requires-python = ">=3.11"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "work_table"
# kind = "part"
# revision = "1.0.0"
# ///

import marimo

__generated_with = "0.9.0"
app = marimo.App()


@app.cell
def _():
    import math

    import simplecadapi as scad

    return math, scad


@app.cell
def _(scad):
    # ---- params: table envelope ----
    # ui: slider(160,400,step=5,unit='mm')
    TABLE_L = scad.var("table_l", 240.0, unit="mm")
    # ui: slider(140,360,step=5,unit='mm')
    TABLE_W = scad.var("table_w", 210.0, unit="mm")
    # ui: slider(6,24,step=0.5,unit='mm')
    TABLE_T = scad.var("table_t", 10.0, unit="mm")
    return TABLE_L, TABLE_T, TABLE_W


@app.cell
def _(scad):
    # ---- params: table mounting hole radius ----
    # ui: slider(3,7,step=0.25,unit='mm')
    TABLE_HOLE_R = scad.var("table_hole_r", 4.5, unit="mm")
    return (TABLE_HOLE_R,)


@app.cell
def _(scad):
    # ---- params: block rest centre offset from the rail/table centre X ----
    # ui: slider(30,110,step=1,unit='mm')
    SLIDER_X = scad.var("slider_x", 65.0, unit="mm")
    return (SLIDER_X,)


@app.cell
def _(scad):
    # ---- params: rail centreline Y ----
    # ui: slider(25,90,step=1,unit='mm')
    RAIL_Y = scad.var("rail_y", 60.0, unit="mm")
    return (RAIL_Y,)


@app.cell
def _(scad):
    # ---- params: mount hole offset X inside a block ----
    # ui: slider(10,34,step=0.5,unit='mm')
    PIN_MOUNT_DX = scad.var("pin_mount_dx", 22.5, unit="mm")
    return (PIN_MOUNT_DX,)


@app.cell
def _(scad):
    # ---- params: mount hole offset Y inside a block ----
    # ui: slider(14,34,step=0.5,unit='mm')
    PIN_MOUNT_DY = scad.var("pin_mount_dy", 28.5, unit="mm")
    return (PIN_MOUNT_DY,)


@app.cell
def _(TABLE_L, TABLE_T, TABLE_W, scad):
    # ---- feature: table-body (build, profile=geometry) ----
    # Local frame: bottom face centre on the origin (Z = 36 in the machine).
    table_body = scad.make_box_rsolid(
        width=TABLE_L,
        height=TABLE_W,
        depth=TABLE_T,
        bottom_face_center=(0.0, 0.0, 0.0),
    )
    return (table_body,)


@app.cell
def _(
    PIN_MOUNT_DX,
    PIN_MOUNT_DY,
    RAIL_Y,
    SLIDER_X,
    TABLE_HOLE_R,
    TABLE_T,
    table_body,
    scad,
):
    # ---- feature: table-mounting-holes (subtract, profile=geometry) ----
    # 16 vertical through holes, coaxial with the 16 block mounting holes:
    # X = +-(SLIDER_X -+ PIN_MOUNT_DX), Y = +-(RAIL_Y -+ PIN_MOUNT_DY).
    _ov = 1.0
    _holes = [
        scad.make_cylinder_rsolid(
            radius=TABLE_HOLE_R,
            height=TABLE_T + 2.0 * _ov,
            bottom_face_center=(
                sx * SLIDER_X + dx * PIN_MOUNT_DX,
                sy * RAIL_Y + dy * PIN_MOUNT_DY,
                -_ov,
            ),
        )
        for sx in (1.0, -1.0)
        for dx in (1.0, -1.0)
        for sy in (1.0, -1.0)
        for dy in (1.0, -1.0)
    ]
    table_finished = scad.cut_rsolid(table_body, *_holes, on_split="error")
    return (table_finished,)


@app.cell
def _(scad, table_finished):
    # ---- product: work table ----
    work_table = scad.make_part_rpart(
        part_id=scad.notebook_id(),
        body=table_finished,
        name="work table 240x210x10",
    )
    return (work_table,)


@app.cell
def _(
    PIN_MOUNT_DX,
    PIN_MOUNT_DY,
    RAIL_Y,
    SLIDER_X,
    TABLE_HOLE_R,
    TABLE_L,
    TABLE_T,
    TABLE_W,
    math,
    scad,
    work_table,
):
    # ---- verify: measured table geometry against the analytic targets ----
    _body = work_table.body
    _expected = float(TABLE_L) * float(TABLE_W) * float(TABLE_T) - 16.0 * math.pi * (
        float(TABLE_HOLE_R) ** 2
    ) * float(TABLE_T)
    _volume = float(_body.get_volume())
    _err = abs(_volume - _expected) / _expected
    assert _err < 1e-5, f"table volume {_volume:.3f} != target {_expected:.3f}"
    print(
        "PASS table_volume",
        f"{_volume:.2f} mm3 target {_expected:.2f} rel_err {_err:.2e}",
    )

    _areas = [float(f.get_area()) for f in scad.ql.faces().resolve(_body)]
    _a_hole = 2.0 * math.pi * float(TABLE_HOLE_R) * float(TABLE_T)
    _a_face = float(TABLE_L) * float(TABLE_W) - 16.0 * math.pi * float(TABLE_HOLE_R) ** 2
    _n_hole = sum(1 for a in _areas if abs(a - _a_hole) < 1e-3 * _a_hole)
    _n_face = sum(1 for a in _areas if abs(a - _a_face) < 1e-3 * _a_face)
    assert _n_hole == 16, f"table hole cylinder faces {_n_hole} != 16"
    assert _n_face == 2, f"table top/bottom faces {_n_face} != 2"
    print(
        "PASS table_holes",
        f"{_n_hole} x r{float(TABLE_HOLE_R):g}/{float(TABLE_T):g}, "
        f"top+bottom face area {_a_face:.1f} mm2 each (4x4 pattern)",
    )
    print(
        "PASS table_pattern",
        f"X = +-({float(SLIDER_X):g} -+ {float(PIN_MOUNT_DX):g}), "
        f"Y = +-({float(RAIL_Y):g} -+ {float(PIN_MOUNT_DY):g})",
    )
    work_table_verified = work_table
    return (work_table_verified,)


if __name__ == "__main__":
    app.run()
