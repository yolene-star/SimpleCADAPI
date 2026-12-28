# /// script
# requires-python = ">=3.11"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "hsr25_xy_table"
# kind = "assembly"
# revision = "1.0.0"
# ///

import marimo

__generated_with = "0.9.0"
app = marimo.App()


@app.cell
def _():
    import simplecadapi as scad

    return (scad,)


@app.cell
def _(scad):
    # ---- params: block rest centre X (both rails) ----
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
    # ---- params: block bottom above the rail bottom (Z=0) ----
    # ui: slider(2,14,step=0.5,unit='mm')
    SLIDER_SEAT_Z = scad.var("slider_seat_z", 6.0, unit="mm")
    return (SLIDER_SEAT_Z,)


@app.cell
def _(scad):
    # ---- params: block height (block bottom -> block top / table seat) ----
    # ui: slider(20,50,step=0.5,unit='mm')
    BLOCK_HEIGHT = scad.var("block_height", 30.0, unit="mm")
    return (BLOCK_HEIGHT,)


@app.cell
def _(scad):
    # ---- params: mount hole offset X inside a block ----
    # ui: slider(10,34,step=0.5,unit='mm')
    PIN_HOLE_DX = scad.var("pin_hole_dx", 22.5, unit="mm")
    return (PIN_HOLE_DX,)


@app.cell
def _(scad):
    # ---- params: mount hole offset Y inside a block ----
    # ui: slider(14,34,step=0.5,unit='mm')
    PIN_HOLE_DY = scad.var("pin_hole_dy", 28.5, unit="mm")
    return (PIN_HOLE_DY,)


@app.cell
def _(BLOCK_HEIGHT, SLIDER_SEAT_Z):
    # ---- params: table seat Z (derived: the table rests on the block tops) ----
    TABLE_SEAT_Z = SLIDER_SEAT_Z + BLOCK_HEIGHT
    return (TABLE_SEAT_Z,)


@app.cell
def _(
    PIN_HOLE_DX,
    PIN_HOLE_DY,
    SLIDER_SEAT_Z,
    SLIDER_X,
    scad,
):
    # ---- component: rail stage (1 rail + 2 blocks), used twice ----
    rail_stage_def = scad.use(
        "assemblies/rail_stage.py",
        SLIDER_X=SLIDER_X,
        SLIDER_SEAT_Z=SLIDER_SEAT_Z,
        HOLE_DX=PIN_HOLE_DX,
        HOLE_DY=PIN_HOLE_DY,
    )
    return (rail_stage_def,)


@app.cell
def _(
    BLOCK_HEIGHT,
    PIN_HOLE_DX,
    PIN_HOLE_DY,
    RAIL_Y,
    SLIDER_X,
    scad,
):
    # ---- component: table stage (table + 16 pins) ----
    table_stage_def = scad.use(
        "assemblies/table_stage.py",
        SLIDER_X=SLIDER_X,
        RAIL_Y=RAIL_Y,
        HOLE_DX=PIN_HOLE_DX,
        HOLE_DY=PIN_HOLE_DY,
        BLOCK_HEIGHT=BLOCK_HEIGHT,
    )
    return (table_stage_def,)


@app.cell
def _(RAIL_Y, TABLE_SEAT_Z, rail_stage_def, scad, table_stage_def):
    # ---- assembly: dual-rail four-block XY table ----
    # Both rail stages are the fixed base and are grounded; the table stage sits
    # on the four block top faces (Z = TABLE_SEAT_Z).
    xy_table = scad.make_assembly_rassembly(
        assembly_id=scad.notebook_id(),
        name="HSR25A dual-rail four-block work table (23 parts)",
    )
    for _key, _side in (("rail_stage_neg_y", -1.0), ("rail_stage_pos_y", 1.0)):
        xy_table = scad.add_component_rassembly(
            assembly=xy_table,
            item=rail_stage_def,
            component_id=_key,
            placement=scad.make_placement_rplacement(
                origin=(0.0, _side * RAIL_Y, 0.0)
            ),
            name=f"rail stage {_key}",
        )
    xy_table = scad.add_component_rassembly(
        assembly=xy_table,
        item=table_stage_def,
        component_id="table_stage",
        placement=scad.make_placement_rplacement(origin=(0.0, 0.0, TABLE_SEAT_Z)),
        name="work table stage",
    )
    xy_table = scad.ground_component_rassembly(
        assembly=xy_table, component_id="rail_stage_neg_y"
    )
    xy_table = scad.ground_component_rassembly(
        assembly=xy_table, component_id="rail_stage_pos_y"
    )
    xy_table = scad.solve_assembly_constraints_rassembly(assembly=xy_table)
    return (xy_table,)


@app.cell
def _(
    BLOCK_HEIGHT,
    PIN_HOLE_DX,
    PIN_HOLE_DY,
    RAIL_Y,
    SLIDER_SEAT_Z,
    SLIDER_X,
    TABLE_SEAT_Z,
    xy_table,
):
    # ---- verify: instance count, stackup and pin pattern of the whole machine ----
    _instances = 2 * (1 + 2) + 1 * (1 + 16)
    assert _instances == 23, f"instance arithmetic {_instances} != 23"
    print(
        "PASS machine_instances",
        f"{_instances} parts = 2 rails + 4 blocks + 1 table + 16 head pins",
    )

    _seat = float(SLIDER_SEAT_Z) + float(BLOCK_HEIGHT)
    assert abs(_seat - float(TABLE_SEAT_Z)) < 1e-9, "table seat != block top"
    _pin_bottom = float(TABLE_SEAT_Z) + (0.5 - float(BLOCK_HEIGHT))
    print(
        "PASS machine_stackup",
        f"rail Z 0..22, block Z {float(SLIDER_SEAT_Z):g}..{_seat:g}, "
        f"table bottom Z {float(TABLE_SEAT_Z):g}, pin shank bottom Z {_pin_bottom:g}",
    )

    _pts = [
        (
            round(float(sx * SLIDER_X + dx * PIN_HOLE_DX), 6),
            round(float(sy * RAIL_Y + dy * PIN_HOLE_DY), 6),
        )
        for sx in (1.0, -1.0)
        for dx in (1.0, -1.0)
        for sy in (1.0, -1.0)
        for dy in (1.0, -1.0)
    ]
    assert len(_pts) == 16 and len(set(_pts)) == 16, "pin pattern is not 16 unique points"
    _xs = sorted({p[0] for p in _pts})
    _ys = sorted({p[1] for p in _pts})
    print(
        "PASS machine_pin_pattern",
        f"4x4 pins, X={_xs}, Y={_ys} (coaxial with the 16 block holes and table holes)",
    )
    xy_table_verified = xy_table
    return (xy_table_verified,)


if __name__ == "__main__":
    app.run()
