# /// script
# requires-python = ">=3.11"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "slider_block"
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
    # ---- params: block envelope ----
    # ui: slider(50,120,step=0.1,unit='mm')
    BLOCK_L = scad.var("block_l", 83.1, unit="mm")
    # ui: slider(40,110,step=0.5,unit='mm')
    BLOCK_W = scad.var("block_w", 70.0, unit="mm")
    # ui: slider(20,50,step=0.5,unit='mm')
    BLOCK_H = scad.var("block_h", 30.0, unit="mm")
    return BLOCK_H, BLOCK_L, BLOCK_W


@app.cell
def _(scad):
    # ---- params: under groove (straddles the rail) ----
    # ui: slider(18,34,step=0.1,unit='mm')
    GROOVE_W = scad.var("groove_w", 23.4, unit="mm")
    # ui: slider(8,24,step=0.1,unit='mm')
    GROOVE_D = scad.var("groove_depth", 16.2, unit="mm")
    return GROOVE_D, GROOVE_W


@app.cell
def _(scad):
    # ---- params: block mounting hole radius ----
    # ui: slider(3,7,step=0.25,unit='mm')
    BLOCK_HOLE_R = scad.var("block_hole_r", 4.5, unit="mm")
    return (BLOCK_HOLE_R,)


@app.cell
def _(scad):
    # ---- params: block mounting hole offset X ----
    # ui: slider(10,34,step=0.5,unit='mm')
    BLOCK_HOLE_DX = scad.var("block_hole_dx", 22.5, unit="mm")
    return (BLOCK_HOLE_DX,)


@app.cell
def _(scad):
    # ---- params: block mounting hole offset Y ----
    # ui: slider(14,34,step=0.5,unit='mm')
    BLOCK_HOLE_DY = scad.var("block_hole_dy", 28.5, unit="mm")
    return (BLOCK_HOLE_DY,)


@app.cell
def _(BLOCK_H, BLOCK_L, BLOCK_W, scad):
    # ---- feature: block-body (build, profile=geometry) ----
    # Local frame: bottom face centre on the origin (Z = 6 in the machine),
    # block length along X, width along Y.
    block_body = scad.make_box_rsolid(
        width=BLOCK_L,
        height=BLOCK_W,
        depth=BLOCK_H,
        bottom_face_center=(0.0, 0.0, 0.0),
    )
    return (block_body,)


@app.cell
def _(BLOCK_L, GROOVE_D, GROOVE_W, block_body, scad):
    # ---- feature: block-under-groove (subtract, profile=geometry) ----
    # Centred straight groove, open at both X ends, full block length,
    # width 23.4, depth 16.2 from the bottom face.
    _ov = 1.0
    _groove = scad.make_box_rsolid(
        width=BLOCK_L + 2.0 * _ov,
        height=GROOVE_W,
        depth=GROOVE_D + _ov,
        bottom_face_center=(0.0, 0.0, -_ov),
    )
    block_grooved = scad.cut_rsolid(block_body, _groove, on_split="error")
    return (block_grooved,)


@app.cell
def _(
    BLOCK_H,
    BLOCK_HOLE_DX,
    BLOCK_HOLE_DY,
    BLOCK_HOLE_R,
    block_grooved,
    scad,
):
    # ---- feature: block-mounting-holes (subtract, profile=geometry) ----
    # Four vertical through holes at local (X,Y) = (+-22.5, +-28.5).
    _ov = 1.0
    _holes = [
        scad.make_cylinder_rsolid(
            radius=BLOCK_HOLE_R,
            height=BLOCK_H + 2.0 * _ov,
            bottom_face_center=(sx * BLOCK_HOLE_DX, sy * BLOCK_HOLE_DY, -_ov),
        )
        for sx in (1.0, -1.0)
        for sy in (1.0, -1.0)
    ]
    block_finished = scad.cut_rsolid(block_grooved, *_holes, on_split="error")
    return (block_finished,)


@app.cell
def _(block_finished, scad):
    # ---- product: slider block ----
    slider_block = scad.make_part_rpart(
        part_id=scad.notebook_id(),
        body=block_finished,
        name="HSR25A slider block 83.1x70x30",
    )
    return (slider_block,)


@app.cell
def _(
    BLOCK_H,
    BLOCK_HOLE_DX,
    BLOCK_HOLE_DY,
    BLOCK_HOLE_R,
    BLOCK_L,
    BLOCK_W,
    GROOVE_D,
    GROOVE_W,
    math,
    scad,
    slider_block,
):
    # ---- verify: measured block geometry against the analytic targets ----
    _body = slider_block.body
    _expected = (
        float(BLOCK_L) * float(BLOCK_W) * float(BLOCK_H)
        - float(BLOCK_L) * float(GROOVE_W) * float(GROOVE_D)
        - 4.0 * math.pi * float(BLOCK_HOLE_R) ** 2 * float(BLOCK_H)
    )
    _volume = float(_body.get_volume())
    _err = abs(_volume - _expected) / _expected
    assert _err < 1e-5, f"block volume {_volume:.3f} != target {_expected:.3f}"
    print(
        "PASS block_volume",
        f"{_volume:.2f} mm3 target {_expected:.2f} rel_err {_err:.2e}",
    )

    _areas = [float(f.get_area()) for f in scad.ql.faces().resolve(_body)]
    _a_ceil = float(BLOCK_L) * float(GROOVE_W)
    _a_wall = float(BLOCK_L) * float(GROOVE_D)
    _a_hole = 2.0 * math.pi * float(BLOCK_HOLE_R) * float(BLOCK_H)
    _n_ceil = sum(1 for a in _areas if abs(a - _a_ceil) < 1e-3 * _a_ceil)
    _n_wall = sum(1 for a in _areas if abs(a - _a_wall) < 1e-3 * _a_wall)
    _n_hole = sum(1 for a in _areas if abs(a - _a_hole) < 1e-3 * _a_hole)
    assert _n_ceil == 1, f"groove ceiling faces {_n_ceil} != 1"
    assert _n_wall == 2, f"groove side wall faces {_n_wall} != 2"
    assert _n_hole == 4, f"hole cylinder faces {_n_hole} != 4"
    print(
        "PASS block_groove",
        f"ceiling {_n_ceil} x {_a_ceil:.1f} mm2, walls {_n_wall} x {_a_wall:.1f} mm2 "
        f"(w={float(GROOVE_W):g}, d={float(GROOVE_D):g}, l={float(BLOCK_L):g})",
    )
    print(
        "PASS block_holes",
        f"{_n_hole} x r{float(BLOCK_HOLE_R):g}/{float(BLOCK_H):g} at "
        f"({float(BLOCK_HOLE_DX):g}, {float(BLOCK_HOLE_DY):g})",
    )
    slider_block_verified = slider_block
    return (slider_block_verified,)


if __name__ == "__main__":
    app.run()
