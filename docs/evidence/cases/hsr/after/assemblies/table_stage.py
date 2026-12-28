# /// script
# requires-python = ">=3.11"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "table_stage"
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
    # ---- params: block rest centre X ----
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
    HOLE_DX = scad.var("hole_dx", 22.5, unit="mm")
    return (HOLE_DX,)


@app.cell
def _(scad):
    # ---- params: mount hole offset Y inside a block ----
    # ui: slider(14,34,step=0.5,unit='mm')
    HOLE_DY = scad.var("hole_dy", 28.5, unit="mm")
    return (HOLE_DY,)


@app.cell
def _(scad):
    # ---- params: block height (block bottom -> block top / table seat) ----
    # ui: slider(20,50,step=0.5,unit='mm')
    BLOCK_HEIGHT = scad.var("block_height", 30.0, unit="mm")
    return (BLOCK_HEIGHT,)


@app.cell
def _(scad):
    # ---- params: pin shank bottom above the block bottom ----
    # ui: slider(0.1,3,step=0.1,unit='mm')
    PIN_SEAT_GAP = scad.var("pin_seat_gap", 0.5, unit="mm")
    return (PIN_SEAT_GAP,)


@app.cell
def _(HOLE_DX, HOLE_DY, RAIL_Y, SLIDER_X, scad):
    # ---- component: work table (child part, table frame = stage frame) ----
    work_table = scad.use(
        "../parts/work_table.py",
        SLIDER_X=SLIDER_X,
        RAIL_Y=RAIL_Y,
        PIN_MOUNT_DX=HOLE_DX,
        PIN_MOUNT_DY=HOLE_DY,
    )
    return (work_table,)


@app.cell
def _(scad):
    # ---- component: head pin (child part, pin shank bottom at its origin) ----
    head_pin = scad.use("../parts/head_pin.py")
    return (head_pin,)


@app.cell
def _(
    BLOCK_HEIGHT,
    HOLE_DX,
    HOLE_DY,
    PIN_SEAT_GAP,
    RAIL_Y,
    SLIDER_X,
    head_pin,
    scad,
    work_table,
):
    # ---- assembly: table stage (table grounded, 16 head pins in the 4x4 pattern) ----
    # Stage frame = table frame: table bottom face at Z = 0 of the stage.
    # Pins sit at the 4x4 hole pattern, their bottoms PIN_SEAT_GAP above the
    # block bottom, i.e. at (PIN_SEAT_GAP - BLOCK_HEIGHT) in the table frame.
    table_stage = scad.make_assembly_rassembly(
        assembly_id=scad.notebook_id(),
        name="work table stage: 1 table + 16 head pins",
    )
    table_stage = scad.add_component_rassembly(
        assembly=table_stage,
        item=work_table,
        component_id="work_table",
        placement=scad.make_placement_rplacement(origin=(0.0, 0.0, 0.0)),
        name="work table",
    )
    _pin_z = PIN_SEAT_GAP - BLOCK_HEIGHT
    _index = 0
    for _sx in (1.0, -1.0):
        for _dx in (1.0, -1.0):
            for _sy in (1.0, -1.0):
                for _dy in (1.0, -1.0):
                    _index = _index + 1
                    table_stage = scad.add_component_rassembly(
                        assembly=table_stage,
                        item=head_pin,
                        component_id=f"head_pin_{_index:02d}",
                        placement=scad.make_placement_rplacement(
                            origin=(
                                _sx * SLIDER_X + _dx * HOLE_DX,
                                _sy * RAIL_Y + _dy * HOLE_DY,
                                _pin_z,
                            )
                        ),
                        name=f"head pin {_index:02d}",
                    )
    table_stage = scad.ground_component_rassembly(
        assembly=table_stage, component_id="work_table"
    )
    table_stage = scad.solve_assembly_constraints_rassembly(assembly=table_stage)
    return (table_stage,)


@app.cell
def _(
    BLOCK_HEIGHT,
    HOLE_DX,
    HOLE_DY,
    PIN_SEAT_GAP,
    RAIL_Y,
    SLIDER_X,
    table_stage,
):
    # ---- verify: pin pattern of this stage ----
    _pts = [
        (
            round(float(sx * SLIDER_X + dx * HOLE_DX), 6),
            round(float(sy * RAIL_Y + dy * HOLE_DY), 6),
        )
        for sx in (1.0, -1.0)
        for dx in (1.0, -1.0)
        for sy in (1.0, -1.0)
        for dy in (1.0, -1.0)
    ]
    assert len(_pts) == 16, f"pin count {len(_pts)} != 16"
    assert len(set(_pts)) == 16, "duplicate pin positions"
    _z = float(PIN_SEAT_GAP) - float(BLOCK_HEIGHT)
    print(
        "PASS table_stage_pins",
        f"16 unique pins at X=+-{float(SLIDER_X):g}-+{float(HOLE_DX):g}, "
        f"Y=+-{float(RAIL_Y):g}-+{float(HOLE_DY):g}, pin bottom Z={_z:g} in the table frame",
    )
    table_stage_verified = table_stage
    return (table_stage_verified,)


if __name__ == "__main__":
    app.run()
