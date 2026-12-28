# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "housing"
# revision = "1.0.0"
# tolerance_profile = "simplecad-default"
# kind = "part"
# ///
import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: foot ----
    FOOT_X = scad.var("foot_x", 38.0, unit="mm")  # ui: slider(24, 60, step=0.5, unit='mm', label="Foot length along X")
    FOOT_Y = scad.var("foot_y", 140.0, unit="mm")  # ui: slider(100, 200, step=1, unit='mm', label="Foot width along Y")
    FOOT_Z = scad.var("foot_z", 13.0, unit="mm")  # ui: slider(6, 30, step=0.5, unit='mm', label="Foot height")
    return FOOT_X, FOOT_Y, FOOT_Z


@app.cell
def _():
    # ---- params: ring-seat ----
    RING_OUTER_RADIUS = scad.var("ring_outer_radius", 34.0, unit="mm")  # ui: slider(25, 60, step=0.5, unit='mm', label="Ring seat outer radius")
    RING_INNER_RADIUS = scad.var("ring_inner_radius", 23.0, unit="mm")  # ui: slider(13, 50, step=0.5, unit='mm', label="Ring seat bore radius")
    RING_WIDTH = scad.var("ring_width", 23.0, unit="mm")  # ui: slider(10, 45, step=0.5, unit='mm', label="Ring seat axial width")
    AXIS_Z = scad.var("axis_z", 36.5, unit="mm")  # ui: slider(20, 90, step=0.5, unit='mm', label="Ring axis height (product frame)")
    BORE_OVERSHOOT = 1.0  # boolean cut margin, not a design dimension
    return AXIS_Z, BORE_OVERSHOOT, RING_INNER_RADIUS, RING_OUTER_RADIUS, RING_WIDTH


@app.cell
def _():
    # ---- params: foot-slots ----
    SLOT_OFFSET_Y = scad.var("slot_offset_y", 52.5, unit="mm")  # ui: slider(20, 62, step=0.5, unit='mm', label="Slot centre offset from Y=0")
    SLOT_WIDTH = scad.var("slot_width", 14.0, unit="mm")  # ui: slider(6, 28, step=0.5, unit='mm', label="Slot width along X")
    SLOT_LENGTH = scad.var("slot_length", 18.0, unit="mm")  # ui: slider(8, 40, step=0.5, unit='mm', label="Slot overall length along Y (incl. round ends)")
    SLOT_RADIUS = SLOT_WIDTH / 2.0  # end radius of the obround slot (derived)
    SLOT_STRAIGHT = SLOT_LENGTH - SLOT_WIDTH  # straight flank length between the round ends (derived)
    return SLOT_LENGTH, SLOT_OFFSET_Y, SLOT_RADIUS, SLOT_STRAIGHT, SLOT_WIDTH


@app.cell
def _(FOOT_X, FOOT_Y, SLOT_LENGTH, SLOT_OFFSET_Y, SLOT_RADIUS, SLOT_WIDTH):
    # ---- params: slot feasibility guards ----
    assert SLOT_LENGTH > SLOT_WIDTH > 0.0
    assert SLOT_OFFSET_Y + SLOT_LENGTH / 2.0 < FOOT_Y / 2.0
    assert SLOT_OFFSET_Y - SLOT_LENGTH / 2.0 > 0.0
    assert SLOT_RADIUS < FOOT_X / 2.0
    return


@app.cell
def _(AXIS_Z, FOOT_X, FOOT_Y, FOOT_Z, RING_INNER_RADIUS, RING_OUTER_RADIUS, RING_WIDTH):
    # ---- params: ring feasibility guards ----
    assert RING_OUTER_RADIUS > RING_INNER_RADIUS
    assert AXIS_Z - RING_INNER_RADIUS > FOOT_Z  # bore stays clear of the foot
    assert AXIS_Z - RING_OUTER_RADIUS < FOOT_Z  # ring overlaps the foot for the union
    assert RING_OUTER_RADIUS < FOOT_Y / 2.0
    assert RING_WIDTH < FOOT_X
    assert 2.0 * AXIS_Z - RING_OUTER_RADIUS > 0.0  # ring stays above the mounting plane
    return


@app.cell
def _(
    FOOT_X,
    FOOT_Y,
    FOOT_Z,
    SLOT_LENGTH,
    SLOT_OFFSET_Y,
    SLOT_RADIUS,
    SLOT_STRAIGHT,
    SLOT_WIDTH,
):
    # ---- feature: base-foot (build, profile=sketch) ----
    # Foot plate FOOT_X x FOOT_Y x FOOT_Z on Z=0, centred on plane X=0, Y=0, with the two
    # vertical obround mounting slots (local X=0, Y=+-SLOT_OFFSET_Y, overall length
    # SLOT_LENGTH along Y, width SLOT_WIDTH along X, semicircular ends of SLOT_RADIUS)
    # already in the sketch profile as inner loops.
    _sk = scad.make_sketch_rsketch(name="foot_plate", plane="XY")
    _sk = scad.add_point_rsketch(_sk, "pt_c0", 0.0 - FOOT_X / 2.0, 0.0 - FOOT_Y / 2.0)
    _sk = scad.add_point_rsketch(_sk, "pt_c1", FOOT_X / 2.0, 0.0 - FOOT_Y / 2.0)
    _sk = scad.add_point_rsketch(_sk, "pt_c2", FOOT_X / 2.0, FOOT_Y / 2.0)
    _sk = scad.add_point_rsketch(_sk, "pt_c3", 0.0 - FOOT_X / 2.0, FOOT_Y / 2.0)
    _sk = scad.add_line_rsketch(_sk, "ln_bottom", "pt_c0", "pt_c1")
    _sk = scad.add_line_rsketch(_sk, "ln_right", "pt_c1", "pt_c2")
    _sk = scad.add_line_rsketch(_sk, "ln_top", "pt_c2", "pt_c3")
    _sk = scad.add_line_rsketch(_sk, "ln_left", "pt_c3", "pt_c0")
    _sk = scad.constrain_horizontal_rsketch(_sk, "ln_bottom", constraint_id="h_bottom")
    _sk = scad.constrain_vertical_rsketch(_sk, "ln_right", constraint_id="v_right")
    _sk = scad.constrain_horizontal_rsketch(_sk, "ln_top", constraint_id="h_top")
    _sk = scad.constrain_vertical_rsketch(_sk, "ln_left", constraint_id="v_left")
    _sk = scad.constrain_distance_x_rsketch(
        _sk, "pt_c0", "pt_c1", FOOT_X, constraint_id="dx_foot"
    )
    _sk = scad.constrain_distance_y_rsketch(
        _sk, "pt_c1", "pt_c2", FOOT_Y, constraint_id="dy_foot"
    )
    for _tag, _cy in (("hi", SLOT_OFFSET_Y), ("lo", 0.0 - SLOT_OFFSET_Y)):
        _yb = _cy - SLOT_STRAIGHT / 2.0
        _yt = _cy + SLOT_STRAIGHT / 2.0
        _sk = scad.add_point_rsketch(_sk, f"pt_cb_{_tag}", 0.0, _yb)
        _sk = scad.add_point_rsketch(_sk, f"pt_ct_{_tag}", 0.0, _yt)
        _sk = scad.add_point_rsketch(_sk, f"pt_lb_{_tag}", 0.0 - SLOT_RADIUS, _yb)
        _sk = scad.add_point_rsketch(_sk, f"pt_rb_{_tag}", SLOT_RADIUS, _yb)
        _sk = scad.add_point_rsketch(_sk, f"pt_lt_{_tag}", 0.0 - SLOT_RADIUS, _yt)
        _sk = scad.add_point_rsketch(_sk, f"pt_rt_{_tag}", SLOT_RADIUS, _yt)
        _sk = scad.add_line_rsketch(_sk, f"ln_left_{_tag}", f"pt_lb_{_tag}", f"pt_lt_{_tag}")
        _sk = scad.add_line_rsketch(_sk, f"ln_right_{_tag}", f"pt_rb_{_tag}", f"pt_rt_{_tag}")
        _sk = scad.add_arc_rsketch(
            _sk, f"arc_bot_{_tag}", f"pt_lb_{_tag}", f"pt_rb_{_tag}", f"pt_cb_{_tag}"
        )
        _sk = scad.add_arc_rsketch(
            _sk, f"arc_top_{_tag}", f"pt_rt_{_tag}", f"pt_lt_{_tag}", f"pt_ct_{_tag}"
        )
        _sk = scad.constrain_radius_rsketch(
            _sk, f"arc_bot_{_tag}", SLOT_RADIUS, constraint_id=f"rad_bot_{_tag}"
        )
        _sk = scad.constrain_radius_rsketch(
            _sk, f"arc_top_{_tag}", SLOT_RADIUS, constraint_id=f"rad_top_{_tag}"
        )
        _sk = scad.constrain_distance_y_rsketch(
            _sk, f"pt_cb_{_tag}", f"pt_lb_{_tag}", 0.0, constraint_id=f"dy_lb_{_tag}"
        )
        _sk = scad.constrain_distance_y_rsketch(
            _sk, f"pt_cb_{_tag}", f"pt_rb_{_tag}", 0.0, constraint_id=f"dy_rb_{_tag}"
        )
        _sk = scad.constrain_distance_y_rsketch(
            _sk, f"pt_ct_{_tag}", f"pt_lt_{_tag}", 0.0, constraint_id=f"dy_lt_{_tag}"
        )
        _sk = scad.constrain_distance_y_rsketch(
            _sk, f"pt_ct_{_tag}", f"pt_rt_{_tag}", 0.0, constraint_id=f"dy_rt_{_tag}"
        )
        _sk = scad.constrain_distance_x_rsketch(
            _sk, f"pt_cb_{_tag}", f"pt_ct_{_tag}", 0.0, constraint_id=f"dx_axis_{_tag}"
        )
        _sk = scad.constrain_distance_y_rsketch(
            _sk,
            f"pt_cb_{_tag}",
            f"pt_ct_{_tag}",
            SLOT_STRAIGHT,
            constraint_id=f"dy_straight_{_tag}",
        )
    _sk = scad.constrain_distance_x_rsketch(
        _sk, "pt_c0", "pt_cb_hi", FOOT_X / 2.0, constraint_id="dx_slot_hi"
    )
    _sk = scad.constrain_distance_x_rsketch(
        _sk, "pt_c0", "pt_cb_lo", FOOT_X / 2.0, constraint_id="dx_slot_lo"
    )
    _sk = scad.constrain_distance_y_rsketch(
        _sk,
        "pt_c0",
        "pt_cb_hi",
        FOOT_Y / 2.0 + SLOT_OFFSET_Y - SLOT_STRAIGHT / 2.0,
        constraint_id="dy_slot_hi",
    )
    _sk = scad.constrain_distance_y_rsketch(
        _sk,
        "pt_c0",
        "pt_cb_lo",
        FOOT_Y / 2.0 - SLOT_OFFSET_Y - SLOT_STRAIGHT / 2.0,
        constraint_id="dy_slot_lo",
    )
    _plate_face = scad.make_face_from_sketch_rface(_sk, profile=0, inner_profiles=[1, 2])
    base_foot = scad.extrude_rsolid(
        profile=_plate_face, direction=(0.0, 0.0, 1.0), distance=FOOT_Z
    )
    return (base_foot,)


@app.cell
def _(AXIS_Z, RING_OUTER_RADIUS, RING_WIDTH, base_foot):
    # ---- feature: ring-seat (add, profile=geometry) ----
    # Ring seat blank: solid cylinder along +X, centered on the foot mid-plane, axis at Y=0, Z=AXIS_Z.
    _ring_blank = scad.make_cylinder_rsolid(
        radius=RING_OUTER_RADIUS,
        height=RING_WIDTH,
        bottom_face_center=(0.0 - RING_WIDTH / 2.0, 0.0, AXIS_Z),
        axis=(1.0, 0.0, 0.0),
    )
    ring_seat = scad.union_rsolid(base_foot, _ring_blank)
    return (ring_seat,)


@app.cell
def _(AXIS_Z, BORE_OVERSHOOT, RING_INNER_RADIUS, RING_WIDTH, ring_seat):
    # ---- feature: ring-bore (subtract, profile=geometry) ----
    # Through bore of the ring seat, coaxial with the shaft axis.
    _bore_tool = scad.make_cylinder_rsolid(
        radius=RING_INNER_RADIUS,
        height=RING_WIDTH + 2.0 * BORE_OVERSHOOT,
        bottom_face_center=(0.0 - RING_WIDTH / 2.0 - BORE_OVERSHOOT, 0.0, AXIS_Z),
        axis=(1.0, 0.0, 0.0),
    )
    ring_bore = scad.cut_rsolid(ring_seat, _bore_tool)
    return (ring_bore,)


@app.cell
def _(ring_bore):
    housing = scad.make_part_rpart(part_id=scad.notebook_id(), body=ring_bore)
    return (housing,)


@app.cell
def _(
    AXIS_Z,
    FOOT_X,
    FOOT_Y,
    FOOT_Z,
    RING_INNER_RADIUS,
    RING_OUTER_RADIUS,
    RING_WIDTH,
    SLOT_LENGTH,
    SLOT_WIDTH,
    ring_bore,
):
    import math

    _vol = float(ring_bore.get_volume())
    _foot = float(FOOT_X) * float(FOOT_Y) * float(FOOT_Z)
    _r = float(RING_OUTER_RADIUS)
    _ring = math.pi * _r**2 * float(RING_WIDTH)
    _h = float(FOOT_Z) - (float(AXIS_Z) - _r)  # ring/foot overlap cap height above ring bottom
    _theta = math.acos((_r - _h) / _r)
    _cap = _r**2 * _theta - (_r - _h) * math.sqrt(2.0 * _r * _h - _h**2)
    _overlap = _cap * float(RING_WIDTH)
    _bore = math.pi * float(RING_INNER_RADIUS) ** 2 * float(RING_WIDTH)
    _slot_r = float(SLOT_WIDTH) / 2.0
    _slot_area = float(SLOT_WIDTH) * (
        float(SLOT_LENGTH) - float(SLOT_WIDTH)
    ) + math.pi * _slot_r**2
    _slots = 2.0 * _slot_area * float(FOOT_Z)
    _expected = _foot + _ring - _overlap - _bore - _slots
    assert abs(_vol - _expected) < 0.005 * _expected, (_vol, _expected)
    print("PASS", "housing.volume", f"{_vol:.1f} mm3 vs analytic {_expected:.1f} mm3")
    _cyls = scad.ql.faces().where(scad.ql.prop("geom.type", "==", "CYLINDER")).resolve(ring_bore)
    _slot_ends = [
        _f for _f in _cyls if abs(float(_f.get_center().z) - float(FOOT_Z) / 2.0) < 0.2
    ]
    _end_area = sum(float(_f.get_area()) for _f in _slot_ends)
    _expect_end_area = 4.0 * math.pi * _slot_r * float(FOOT_Z)  # 4 half-cylinder slot ends
    assert abs(_end_area - _expect_end_area) < 1.0, (_end_area, _expect_end_area)
    print(
        "PASS",
        "housing.slot_ends",
        f"faces={len(_slot_ends)} area={_end_area:.1f} vs 4 half-cylinders {_expect_end_area:.1f} mm2",
    )
    return


if __name__ == "__main__":
    app.run()
