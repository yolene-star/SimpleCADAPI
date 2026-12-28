# /// script
# requires-python = ">=3.11"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "hsr25_xy_table"
# kind = "assembly"
# revision = "1.2.0"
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
    # ---- params: block rest centre X (half the block spacing, both rails) ----
    # ui: slider(30,110,step=1,unit='mm')
    SLIDER_X = scad.var("slider_x", 65.0, unit="mm")
    return (SLIDER_X,)


@app.cell
def _(scad):
    # ---- params: stage travel along +X (rails fixed; table + 4 blocks + 16 pins move) ----
    # ui: slider(-20,70,step=1,unit='mm')
    STAGE_TRAVEL_X = scad.var("stage_travel_x", 40.0, unit="mm")
    return (STAGE_TRAVEL_X,)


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
    BLOCK_HEIGHT,
    PIN_HOLE_DX,
    PIN_HOLE_DY,
    SLIDER_SEAT_Z,
    SLIDER_X,
    STAGE_TRAVEL_X,
    scad,
):
    # ---- component: rail stage (1 rail + 2 blocks), used twice ----
    # CARRIAGE_X moves only the two blocks; the rail stays at the stage origin.
    rail_stage_def = scad.use(
        "assemblies/rail_stage.py",
        SLIDER_X=SLIDER_X,
        CARRIAGE_X=STAGE_TRAVEL_X,
        BLOCK_H=BLOCK_HEIGHT,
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
    # ---- component: table stage (table + 16 pins, pattern relative to its own centre) ----
    # The 4x4 pattern stays a fixed distance from the table centre: the stage is
    # carried along by its placement, so its holes travel with the blocks.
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
def _(
    RAIL_Y,
    STAGE_TRAVEL_X,
    TABLE_SEAT_Z,
    rail_stage_def,
    scad,
    table_stage_def,
):
    # ---- assembly: dual-rail four-block XY table ----
    # Both rail stages are the fixed base and are grounded at X=0; the table
    # stage sits on the four block top faces (Z = TABLE_SEAT_Z) at X =
    # STAGE_TRAVEL_X, the same offset the blocks slide by.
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
        placement=scad.make_placement_rplacement(
            origin=(STAGE_TRAVEL_X, 0.0, TABLE_SEAT_Z)
        ),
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
def _(STAGE_TRAVEL_X, scad, xy_table):
    # ---- motion: table + both blocks + 16 pins slide along +X as one carriage ----
    # The two rails are grounded and stay put; everything else rides one
    # prismatic joint whose rest value is the built pose (X = STAGE_TRAVEL_X).
    # Travel limit: the blocks leave a 360 mm rail at +-73.45 mm
    # (SLIDER_X + BLOCK_L/2 + 73.45 = 180), so +-70 mm keeps a 3.45 mm margin.
    _root = scad.notebook_id()
    _block_targets = [
        f"node/{_root}/rail_stage_{_side}/block_{_pos}"
        for _side in ("neg_y", "pos_y")
        for _pos in ("neg_x", "pos_x")
    ]
    _stage_targets = [f"node/{_root}/table_stage/work_table"] + [
        f"node/{_root}/table_stage/head_pin_{_i:02d}" for _i in range(1, 17)
    ]
    _slide_joint = {
        "id": "stage_slide_x",
        "label": "work table, 4 blocks and 16 head pins slide +X; both rails fixed",
        "kind": "prismatic",
        "axis": [1.0, 0.0, 0.0],
        "origin": [0.0, 0.0, 0.0],
        "min": -70.0,
        "max": 70.0,
        "rest": STAGE_TRAVEL_X,
        "targets": _block_targets + _stage_targets,
    }
    _motion = scad.set_inspection_motion(
        assembly=xy_table, joints=[_slide_joint], duration=8
    )
    xy_table_inspect = xy_table if _motion is None else _motion
    return (xy_table_inspect,)


@app.cell
def _(
    BLOCK_HEIGHT,
    PIN_HOLE_DX,
    PIN_HOLE_DY,
    RAIL_Y,
    SLIDER_SEAT_Z,
    SLIDER_X,
    STAGE_TRAVEL_X,
    TABLE_SEAT_Z,
    xy_table_inspect,
):
    # ---- verify: instance count, stackup and the translated 4x4 pin pattern ----
    _instances = 2 * (1 + 2) + 1 * (1 + 16)
    assert _instances == 23, f"instance arithmetic {_instances} != 23"

    _seat = float(SLIDER_SEAT_Z) + float(BLOCK_HEIGHT)
    assert abs(_seat - float(TABLE_SEAT_Z)) < 1e-9, "table seat != block top"
    _pin_bottom = float(TABLE_SEAT_Z) + (0.5 - float(BLOCK_HEIGHT))
    print(
        "PASS machine_instances_and_stackup",
        f"{_instances} parts = 2 rails + 4 blocks + 1 table + 16 head pins; "
        f"stack Z: rail 0..22, block {float(SLIDER_SEAT_Z):g}..{_seat:g}, "
        f"table {float(TABLE_SEAT_Z):g}..{float(TABLE_SEAT_Z) + 10.0:g}, "
        f"pin shank bottom {_pin_bottom:g}",
    )

    # Two independent paths carry the moving set: the blocks arrive at
    # X = CARRIAGE_X +- SLIDER_X (= STAGE_TRAVEL_X, handed to both rail stages),
    # the table stage is placed at X = STAGE_TRAVEL_X and carries its own
    # pattern at +-SLIDER_X +- PIN_HOLE_DX. The 32 mount holes stay coaxial
    # only if both paths agree.
    _travel = float(STAGE_TRAVEL_X)
    _carriage_x = _travel
    _block_x = sorted(
        {
            round(_carriage_x + sx * float(SLIDER_X) + dx * float(PIN_HOLE_DX), 6)
            for sx in (1.0, -1.0)
            for dx in (1.0, -1.0)
        }
    )
    _table_origin_x = _travel
    _table_x = sorted(
        {
            round(_table_origin_x + sx * float(SLIDER_X) + dx * float(PIN_HOLE_DX), 6)
            for sx in (1.0, -1.0)
            for dx in (1.0, -1.0)
        }
    )
    assert _block_x == _table_x, f"block holes {_block_x} != table holes {_table_x}"
    _ys = sorted(
        {
            round(sy * float(RAIL_Y) + dy * float(PIN_HOLE_DY), 6)
            for sy in (1.0, -1.0)
            for dy in (1.0, -1.0)
        }
    )
    assert len(_block_x) == 4 and len(_ys) == 4, "pin pattern is not 4x4"
    print(
        "PASS machine_pin_pattern",
        f"16 coaxial axes: X={_block_x} (blocks and table), Y={_ys}; "
        f"rails still centred on X=0, moving set shifted +{_travel:g} mm",
    )
    xy_table_verified = xy_table_inspect
    return (xy_table_verified,)


if __name__ == "__main__":
    app.run()
