# /// script
# requires-python = ">=3.11"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "rail_stage"
# kind = "assembly"
# revision = "1.1.0"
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
    # ---- params: block rest centre X on the rail (half the block spacing) ----
    # ui: slider(30,110,step=1,unit='mm')
    SLIDER_X = scad.var("slider_x", 65.0, unit="mm")
    return (SLIDER_X,)


@app.cell
def _(scad):
    # ---- params: carriage centre X (common travel of both blocks along the rail) ----
    # ui: slider(-20,70,step=1,unit='mm')
    CARRIAGE_X = scad.var("carriage_x", 40.0, unit="mm")
    return (CARRIAGE_X,)


@app.cell
def _(scad):
    # ---- params: block bottom above the rail bottom (Z=0) ----
    # ui: slider(2,14,step=0.5,unit='mm')
    SLIDER_SEAT_Z = scad.var("slider_seat_z", 6.0, unit="mm")
    return (SLIDER_SEAT_Z,)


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
    # ---- params: rail length (carriage travel limit) ----
    # ui: slider(240,480,step=1,unit='mm')
    RAIL_L = scad.var("rail_l", 360.0, unit="mm")
    return (RAIL_L,)


@app.cell
def _(scad):
    # ---- params: block length (carriage travel limit) ----
    # ui: slider(50,120,step=0.1,unit='mm')
    BLOCK_L = scad.var("block_l", 83.1, unit="mm")
    return (BLOCK_L,)


@app.cell
def _(scad):
    # ---- params: block width (kept in step with the block part) ----
    # ui: slider(40,110,step=0.5,unit='mm')
    BLOCK_W = scad.var("block_w", 70.0, unit="mm")
    return (BLOCK_W,)


@app.cell
def _(scad):
    # ---- params: block height (block bottom -> block top) ----
    # ui: slider(20,50,step=0.5,unit='mm')
    BLOCK_H = scad.var("block_h", 30.0, unit="mm")
    return (BLOCK_H,)


@app.cell
def _(scad):
    # ---- params: rail width (mating interface with the block groove) ----
    # ui: slider(18,32,step=0.5,unit='mm')
    RAIL_W = scad.var("rail_w", 23.0, unit="mm")
    return (RAIL_W,)


@app.cell
def _(scad):
    # ---- params: rail height (mating interface with the block groove) ----
    # ui: slider(16,30,step=0.5,unit='mm')
    RAIL_H = scad.var("rail_h", 22.0, unit="mm")
    return (RAIL_H,)


@app.cell
def _(scad):
    # ---- params: block groove width (mating interface with the rail) ----
    # ui: slider(18,34,step=0.1,unit='mm')
    GROOVE_W = scad.var("groove_w", 23.4, unit="mm")
    return (GROOVE_W,)


@app.cell
def _(scad):
    # ---- params: block groove depth (mating interface with the rail) ----
    # ui: slider(8,24,step=0.1,unit='mm')
    GROOVE_D = scad.var("groove_depth", 16.2, unit="mm")
    return (GROOVE_D,)


@app.cell
def _(HOLE_DX, HOLE_DY, RAIL_H, RAIL_L, RAIL_W, scad):
    # ---- component: guide rail (child part, rail frame = stage frame) ----
    # The rail is authored at the stage origin, so a carriage offset never moves it.
    guide_rail = scad.use(
        "../parts/guide_rail.py",
        RAIL_L=RAIL_L,
        RAIL_W=RAIL_W,
        RAIL_H=RAIL_H,
    )
    return (guide_rail,)


@app.cell
def _(BLOCK_H, BLOCK_L, BLOCK_W, GROOVE_D, GROOVE_W, HOLE_DX, HOLE_DY, scad):
    # ---- component: slider block (child part, block frame at its bottom centre) ----
    slider_block = scad.use(
        "../parts/slider_block.py",
        BLOCK_L=BLOCK_L,
        BLOCK_W=BLOCK_W,
        BLOCK_H=BLOCK_H,
        GROOVE_W=GROOVE_W,
        GROOVE_D=GROOVE_D,
        BLOCK_HOLE_DX=HOLE_DX,
        BLOCK_HOLE_DY=HOLE_DY,
    )
    return (slider_block,)


@app.cell
def _(CARRIAGE_X, SLIDER_SEAT_Z, SLIDER_X, guide_rail, scad, slider_block):
    # ---- assembly: rail stage (rail grounded at the origin, two blocks on it) ----
    # The blocks sit at CARRIAGE_X +- SLIDER_X: their spacing is unchanged and
    # the pair slides as a rigid carriage along the fixed rail.
    rail_stage = scad.make_assembly_rassembly(
        assembly_id=scad.notebook_id(),
        name="HSR25A rail stage: 1 rail + 2 blocks",
    )
    rail_stage = scad.add_component_rassembly(
        assembly=rail_stage,
        item=guide_rail,
        component_id="rail",
        placement=scad.make_placement_rplacement(origin=(0.0, 0.0, 0.0)),
        name="guide rail",
    )
    for _key, _side in (("block_neg_x", -1.0), ("block_pos_x", 1.0)):
        rail_stage = scad.add_component_rassembly(
            assembly=rail_stage,
            item=slider_block,
            component_id=_key,
            placement=scad.make_placement_rplacement(
                origin=(CARRIAGE_X + _side * SLIDER_X, 0.0, SLIDER_SEAT_Z)
            ),
            name=f"slider block {_key}",
        )
    rail_stage = scad.ground_component_rassembly(
        assembly=rail_stage, component_id="rail"
    )
    rail_stage = scad.solve_assembly_constraints_rassembly(assembly=rail_stage)
    return (rail_stage,)


@app.cell
def _(
    BLOCK_H,
    BLOCK_L,
    CARRIAGE_X,
    GROOVE_D,
    GROOVE_W,
    RAIL_H,
    RAIL_L,
    RAIL_W,
    SLIDER_SEAT_Z,
    SLIDER_X,
    rail_stage,
):
    # ---- verify: rail/block mating fit and carriage placement in this stage ----
    _side_clear = (float(GROOVE_W) - float(RAIL_W)) / 2.0
    _rail_above_seat = float(RAIL_H) - float(SLIDER_SEAT_Z)
    _top_clear = float(GROOVE_D) - _rail_above_seat
    assert _side_clear > 0.0, f"groove too narrow: side clearance {_side_clear:.3f} mm"
    assert _top_clear > 0.0, f"groove too shallow: top clearance {_top_clear:.3f} mm"
    print(
        "PASS rail_block_fit",
        f"side clearance {_side_clear:.3f} mm per side, groove-top clearance {_top_clear:.3f} mm",
    )

    # the travelling carriage must stay on the fixed rail
    _blk_lo = float(CARRIAGE_X) - float(SLIDER_X) - float(BLOCK_L) / 2.0
    _blk_hi = float(CARRIAGE_X) + float(SLIDER_X) + float(BLOCK_L) / 2.0
    _rail_lo = -float(RAIL_L) / 2.0
    _rail_hi = float(RAIL_L) / 2.0
    assert _blk_lo > _rail_lo and _blk_hi < _rail_hi, (
        f"carriage X {_blk_lo:.2f}..{_blk_hi:.2f} leaves the rail {_rail_lo:.2f}..{_rail_hi:.2f}"
    )
    print(
        "PASS rail_block_on_rail",
        f"blocks X {_blk_lo:.2f}..{_blk_hi:.2f} inside rail {_rail_lo:.2f}..{_rail_hi:.2f}, "
        f"margins {_blk_lo - _rail_lo:.2f} / {_rail_hi - _blk_hi:.2f} mm",
    )
    print(
        "PASS rail_stage_layout",
        f"rail fixed at X {_rail_lo:g}..{_rail_hi:g}, Z 0..{float(RAIL_H):g}; blocks at "
        f"X={float(CARRIAGE_X) - float(SLIDER_X):g} and {float(CARRIAGE_X) + float(SLIDER_X):g} "
        f"(carriage X={float(CARRIAGE_X):g}), Z {float(SLIDER_SEAT_Z):g}"
        f"..{float(SLIDER_SEAT_Z) + float(BLOCK_H):g}",
    )
    rail_stage_verified = rail_stage
    return (rail_stage_verified,)


if __name__ == "__main__":
    app.run()
