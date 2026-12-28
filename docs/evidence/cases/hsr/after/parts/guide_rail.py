# /// script
# requires-python = ">=3.11"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "guide_rail"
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
    # ---- params: rail length ----
    # ui: slider(240,480,step=1,unit='mm')
    RAIL_L = scad.var("rail_l", 360.0, unit="mm")
    return (RAIL_L,)


@app.cell
def _(scad):
    # ---- params: rail width ----
    # ui: slider(18,32,step=0.5,unit='mm')
    RAIL_W = scad.var("rail_w", 23.0, unit="mm")
    return (RAIL_W,)


@app.cell
def _(scad):
    # ---- params: rail height ----
    # ui: slider(16,30,step=0.5,unit='mm')
    RAIL_H = scad.var("rail_h", 22.0, unit="mm")
    return (RAIL_H,)


@app.cell
def _(scad):
    # ---- params: mounting hole pattern ----
    # ui: slider(2,6,step=0.25,unit='mm')
    RAIL_HOLE_R = scad.var("rail_hole_r", 3.5, unit="mm")
    # ui: slider(4,9,step=0.25,unit='mm')
    RAIL_CBORE_R = scad.var("rail_cbore_r", 5.5, unit="mm")
    # ui: slider(0,18,step=0.5,unit='mm')
    RAIL_CBORE_DEPTH = scad.var("rail_cbore_depth", 9.0, unit="mm")
    # ui: slider(30,120,step=5,unit='mm')
    RAIL_HOLE_PITCH = scad.var("rail_hole_pitch", 60.0, unit="mm")
    # ui: slider(-170,-30,step=5,unit='mm')
    RAIL_HOLE_START_X = scad.var("rail_hole_start_x", -150.0, unit="mm")
    RAIL_HOLE_COUNT = 6  # X = -150, -90, -30, 30, 90, 150
    return (
        RAIL_CBORE_DEPTH,
        RAIL_CBORE_R,
        RAIL_HOLE_COUNT,
        RAIL_HOLE_PITCH,
        RAIL_HOLE_R,
        RAIL_HOLE_START_X,
    )


@app.cell
def _(RAIL_H, RAIL_L, RAIL_W, scad):
    # ---- feature: rail-body (build, profile=geometry) ----
    # Solid rectangular bar. Local frame: bottom face centre on the origin,
    # length along X, width along Y, +Z up (identical to the machine frame).
    rail_body = scad.make_box_rsolid(
        width=RAIL_L,
        height=RAIL_W,
        depth=RAIL_H,
        bottom_face_center=(0.0, 0.0, 0.0),
    )
    return (rail_body,)


@app.cell
def _(
    RAIL_H,
    RAIL_HOLE_COUNT,
    RAIL_HOLE_PITCH,
    RAIL_HOLE_R,
    RAIL_HOLE_START_X,
    rail_body,
    scad,
):
    # ---- feature: rail-through-holes (subtract, profile=geometry) ----
    # Six vertical through holes on the rail centreline, X = -150 .. +150.
    # Tools overshoot both faces by 1 mm to keep the boolean clean.
    _ov = 1.0
    _hole_x = [RAIL_HOLE_START_X + i * RAIL_HOLE_PITCH for i in range(RAIL_HOLE_COUNT)]
    _holes = [
        scad.make_cylinder_rsolid(
            radius=RAIL_HOLE_R,
            height=RAIL_H + 2.0 * _ov,
            bottom_face_center=(x, 0.0, -_ov),
        )
        for x in _hole_x
    ]
    rail_drilled = scad.cut_rsolid(rail_body, *_holes, on_split="error")
    return (rail_drilled,)


@app.cell
def _(
    RAIL_CBORE_DEPTH,
    RAIL_CBORE_R,
    RAIL_H,
    RAIL_HOLE_COUNT,
    RAIL_HOLE_PITCH,
    RAIL_HOLE_START_X,
    rail_drilled,
    scad,
):
    # ---- feature: rail-counterbores (subtract, profile=geometry) ----
    # Counterbore r=5.5, depth 9 from the top face: Z = RAIL_H-9 .. RAIL_H.
    _ov = 1.0
    _hole_x = [RAIL_HOLE_START_X + i * RAIL_HOLE_PITCH for i in range(RAIL_HOLE_COUNT)]
    _cbores = [
        scad.make_cylinder_rsolid(
            radius=RAIL_CBORE_R,
            height=RAIL_CBORE_DEPTH + _ov,
            bottom_face_center=(x, 0.0, RAIL_H - RAIL_CBORE_DEPTH),
        )
        for x in _hole_x
    ]
    rail_finished = scad.cut_rsolid(rail_drilled, *_cbores, on_split="error")
    return (rail_finished,)


@app.cell
def _(rail_finished, scad):
    # ---- product: guide rail ----
    guide_rail = scad.make_part_rpart(
        part_id=scad.notebook_id(),
        body=rail_finished,
        name="HSR25A guide rail 360x23x22",
    )
    return (guide_rail,)


@app.cell
def _(
    RAIL_CBORE_DEPTH,
    RAIL_CBORE_R,
    RAIL_H,
    RAIL_HOLE_COUNT,
    RAIL_HOLE_R,
    RAIL_L,
    RAIL_W,
    guide_rail,
    math,
    scad,
):
    # ---- verify: measured rail geometry against the analytic targets ----
    _body = guide_rail.body
    _n = int(RAIL_HOLE_COUNT)
    _expected = (
        float(RAIL_L) * float(RAIL_W) * float(RAIL_H)
        - _n * math.pi * float(RAIL_HOLE_R) ** 2 * float(RAIL_H)
        - _n
        * math.pi
        * (float(RAIL_CBORE_R) ** 2 - float(RAIL_HOLE_R) ** 2)
        * float(RAIL_CBORE_DEPTH)
    )
    _volume = float(_body.get_volume())
    _err = abs(_volume - _expected) / _expected
    assert _err < 1e-5, f"rail volume {_volume:.3f} != target {_expected:.3f}"
    print(
        "PASS rail_volume",
        f"{_volume:.2f} mm3 target {_expected:.2f} rel_err {_err:.2e}",
    )

    _areas = [float(f.get_area()) for f in scad.ql.faces().resolve(_body)]
    # the through-hole cylinder is only wall below the counterbore floor
    _a_through = (
        2.0 * math.pi * float(RAIL_HOLE_R) * (float(RAIL_H) - float(RAIL_CBORE_DEPTH))
    )
    _a_cbore = 2.0 * math.pi * float(RAIL_CBORE_R) * float(RAIL_CBORE_DEPTH)
    _a_floor = math.pi * (float(RAIL_CBORE_R) ** 2 - float(RAIL_HOLE_R) ** 2)
    _n_through = sum(1 for a in _areas if abs(a - _a_through) < 1e-3 * _a_through)
    _n_cbore = sum(1 for a in _areas if abs(a - _a_cbore) < 1e-3 * _a_cbore)
    _n_floor = sum(1 for a in _areas if abs(a - _a_floor) < 1e-3 * _a_floor)
    assert _n_through == _n, f"through-hole cylinder faces {_n_through} != {_n}"
    assert _n_cbore == _n, f"counterbore cylinder faces {_n_cbore} != {_n}"
    assert _n_floor == _n, f"counterbore floor faces {_n_floor} != {_n}"
    print(
        "PASS rail_holes",
        f"{_n_through} x r{float(RAIL_HOLE_R):g}/{float(RAIL_H) - float(RAIL_CBORE_DEPTH):g} wall below the counterbore, "
        f"{_n_cbore} x r{float(RAIL_CBORE_R):g}/{float(RAIL_CBORE_DEPTH):g} counterbore, "
        f"{_n_floor} floors, {len(_areas)} faces",
    )
    guide_rail_verified = guide_rail
    return (guide_rail_verified,)


if __name__ == "__main__":
    app.run()
