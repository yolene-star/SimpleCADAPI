# /// script
# requires-python = ">=3.11"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "head_pin"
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
    # ---- params: head pin ----
    # One-piece pin. In the machine the shank spans Z 6.5 .. 46 and the head
    # Z 46 .. 51; the part is authored with its shank bottom on the origin.
    # ui: slider(2,7,step=0.25,unit='mm')
    PIN_SHANK_R = scad.var("pin_shank_r", 4.0, unit="mm")
    # ui: slider(4,10,step=0.25,unit='mm')
    PIN_HEAD_R = scad.var("pin_head_r", 6.0, unit="mm")
    # ui: slider(20,60,step=0.5,unit='mm')
    PIN_SHANK_L = scad.var("pin_shank_l", 39.5, unit="mm")
    # ui: slider(2,12,step=0.5,unit='mm')
    PIN_HEAD_L = scad.var("pin_head_l", 5.0, unit="mm")
    return PIN_HEAD_L, PIN_HEAD_R, PIN_SHANK_L, PIN_SHANK_R


@app.cell
def _(PIN_SHANK_L, PIN_SHANK_R, scad):
    # ---- feature: pin-shank (build, profile=geometry) ----
    # Local frame: shank bottom centre on the origin, axis +Z.
    pin_shank = scad.make_cylinder_rsolid(
        radius=PIN_SHANK_R,
        height=PIN_SHANK_L,
        bottom_face_center=(0.0, 0.0, 0.0),
    )
    return (pin_shank,)


@app.cell
def _(PIN_HEAD_L, PIN_HEAD_R, PIN_SHANK_L, pin_shank, scad):
    # ---- feature: pin-head (add, profile=geometry) ----
    # Head seats on the table top face (Z = 46 in the machine). The head
    # underside stays exactly on the shank end plane: starting the head lower
    # would move the seat face down and drive the head into the table.
    pin_head = scad.make_cylinder_rsolid(
        radius=PIN_HEAD_R,
        height=PIN_HEAD_L,
        bottom_face_center=(0.0, 0.0, PIN_SHANK_L),
    )
    # The shank end disc sits inside the head underside disc: finite-area face
    # contact, which merges into one manifold solid.
    pin_finished = scad.union_rsolid(pin_shank, pin_head)
    return (pin_finished,)


@app.cell
def _(pin_finished, scad):
    # ---- product: head pin ----
    head_pin = scad.make_part_rpart(
        part_id=scad.notebook_id(),
        body=pin_finished,
        name="head pin r4/6 x 44.5",
    )
    return (head_pin,)


@app.cell
def _(
    PIN_HEAD_L,
    PIN_HEAD_R,
    PIN_SHANK_L,
    PIN_SHANK_R,
    head_pin,
    math,
    scad,
):
    # ---- verify: measured pin geometry against the analytic targets ----
    _body = head_pin.body
    _expected = math.pi * float(PIN_SHANK_R) ** 2 * float(
        PIN_SHANK_L
    ) + math.pi * float(PIN_HEAD_R) ** 2 * float(PIN_HEAD_L)
    _volume = float(_body.get_volume())
    _err = abs(_volume - _expected) / _expected
    assert _err < 1e-5, f"pin volume {_volume:.3f} != target {_expected:.3f}"
    print(
        "PASS pin_volume",
        f"{_volume:.2f} mm3 target {_expected:.2f} rel_err {_err:.2e}",
    )

    _areas = [float(f.get_area()) for f in scad.ql.faces().resolve(_body)]
    _a_shank = 2.0 * math.pi * float(PIN_SHANK_R) * float(PIN_SHANK_L)
    _a_head = 2.0 * math.pi * float(PIN_HEAD_R) * float(PIN_HEAD_L)
    _a_top = math.pi * float(PIN_HEAD_R) ** 2
    _n_shank = sum(1 for a in _areas if abs(a - _a_shank) < 1e-3 * _a_shank)
    _n_head = sum(1 for a in _areas if abs(a - _a_head) < 1e-3 * _a_head)
    _n_top = sum(1 for a in _areas if abs(a - _a_top) < 1e-3 * _a_top)
    assert _n_shank == 1, f"shank cylinder faces {_n_shank} != 1"
    assert _n_head == 1, f"head cylinder faces {_n_head} != 1"
    assert _n_top == 1, f"head top faces {_n_top} != 1"
    assert len(_areas) == 5, f"one-piece pin should have 5 faces, got {len(_areas)}"
    print(
        "PASS pin_integrity",
        f"one solid, 5 faces, shank r{float(PIN_SHANK_R):g}/{float(PIN_SHANK_L):g}, "
        f"head r{float(PIN_HEAD_R):g}/{float(PIN_HEAD_L):g}",
    )
    head_pin_verified = head_pin
    return (head_pin_verified,)


if __name__ == "__main__":
    app.run()
