# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "four_bar_linkage_pin5_check"
# revision = "1.0.0"
# ///
"""Pin-diameter (Ø4 -> Ø5 mm) verification and delivery harness.

Read-only on the model under test: ``four_bar_linkage.py`` and its part
notebooks are loaded through ``scad.use``; the only edited source value is
``dimensions.PIN_DIAMETER``, which drives the four pin shanks, their hex
heads and the eight eye bores in one place. Every number below is a measured
rest-pose fact: QL circle/planar-face facts on each placed part, transformed
into world coordinates with its solved placement frame.

Measured facts: component count, total volume, placement frame
orthonormality, solved assembly positions, bar layer thickness, axial layer
gaps, same-layer crank/rocker eye gap, bar centre distances from the bores,
pin shank diameter and axis coaxiality, bore diameter, eye wall ring,
pin-to-bore radial clearance, head seat gap and head overhang above the
seated bar, pin tail protrusion and tail clearance to the layer below, loop
closure and constraint residuals. Pairwise overlap is reported by
``run_model``'s interference checker on ``four_bar_linkage.py`` (this kernel
ships without the OCP extra, so in-notebook boolean overlap and distance
queries are unavailable, and cross-graph geometry operators are refused on
products loaded with ``scad.use``).

The pin-5 product package and AP242 STEP are written under ``out/``; the
Ø4 baseline artifacts written by ``verify/four_bar_baseline_check.py`` are
left untouched.
"""

import marimo

app = marimo.App()

with app.setup:
    import math
    import pathlib
    import sys

    # Locate the project root (the folder holding dimensions.py) so the
    # harness imports the shared dimensions and writes out/ at the project
    # root, whatever the runtime's working directory is.
    _ROOT = next(
        (
            _folder
            for _folder in (pathlib.Path.cwd(), *pathlib.Path.cwd().parents)
            if (_folder / "dimensions.py").is_file()
        ),
        pathlib.Path.cwd(),
    )
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))

    import simplecadapi as scad
    import simplecadapi.exporter  # noqa: F401  (documented as scad.exporter)
    from simplecadapi import ql

    from dimensions import (
        BAR_THICKNESS,
        COUPLER_ASSEMBLED_ANGLE_DEG,
        COUPLER_LENGTH,
        COUPLER_TIP,
        CRANK_ASSEMBLED_ANGLE_DEG,
        CRANK_LENGTH,
        CRANK_PIVOT,
        CRANK_TIP,
        EYE_OUTER_RADIUS,
        GROUND_LENGTH,
        PIN_DIAMETER,
        PIVOT_BOLT_HEAD_RADIUS,
        PIVOT_BOLT_HEAD_THICKNESS,
        PIVOT_BOLT_SHAFT_RADIUS,
        PIVOT_BORE_RADIUS,
        RADIAL_CLEARANCE,
        ROCKER_ASSEMBLED_ANGLE_DEG,
        ROCKER_LENGTH,
        ROCKER_PIVOT,
    )

    # Requested drive diameter of this revision (mm).
    SPEC_PIN_DIAMETER = 5.0

    # Unchanged model constants read from the sources under test:
    # four_bar_linkage.py LAYER_PITCH (4.3) - BAR_THICKNESS (4.0) axial gap,
    # the 0.1 mm pin tail below its lower bar, link_bar.py's 0.6 mm eye rim
    # chamfer, and pivot_bolt.py's 0.6 mm shoulder boss (0.3 mm above the hex
    # head top face) on a 0.8 * head radius cylinder.
    LAYER_GAP = 0.3
    TAIL_PROTRUSION = 0.1
    EYE_CHAMFER = 0.6
    SHOULDER_HALF_HEIGHT = 0.3
    SHOULDER_RADIUS_RATIO = 0.8
    HEAD_OVERHANG = PIVOT_BOLT_HEAD_THICKNESS + SHOULDER_HALF_HEIGHT


@app.function
def z_extent(solid):
    """Measured z range from the +Z and -Z planar faces of a solid."""
    levels = []
    for sign, limit in ((">=", 0.999), ("<=", -0.999)):
        faces = ql.faces().where(
            ql.and_(
                ql.prop("geom.type", "==", "PLANE"),
                ql.prop("geom.normal.z", sign, limit),
            )
        ).resolve(solid)
        levels.extend(float(face.get_center().z) for face in faces)
    return min(levels), max(levels)


@app.function
def circle_facts(solid):
    """(centre x, centre y, centre z, radius) for every CIRCLE edge."""
    facts = []
    for edge in ql.edges().where(ql.prop("geom.type", "==", "CIRCLE")).resolve(solid):
        centre = edge.get_center()
        facts.append(
            (
                float(centre.x),
                float(centre.y),
                float(centre.z),
                float(edge.get_length()) / (2.0 * math.pi),
            )
        )
    return tuple(facts)


@app.function
def to_world(facts, origin, x_axis, y_axis):
    """Map part-local circle facts into world coordinates with a placement."""
    mapped = []
    for local_x, local_y, local_z, radius in facts:
        mapped.append(
            (
                origin[0] + x_axis[0] * local_x + y_axis[0] * local_y,
                origin[1] + x_axis[1] * local_x + y_axis[1] * local_y,
                origin[2] + local_z,
                radius,
            )
        )
    return tuple(mapped)


@app.function
def bore_centres(local_facts):
    """Sorted unique (x, y) centres of the circles at the bore radius."""
    seen = {}
    for local_x, local_y, _local_z, radius in local_facts:
        if abs(radius - PIVOT_BORE_RADIUS) > 1e-6:
            continue
        seen[(round(local_x, 6), round(local_y, 6))] = None
    return tuple(sorted(seen))


@app.function
def residual_of(result):
    """Largest absolute residual field of a ConstraintResidual (or a number)."""
    if isinstance(result, (int, float)):
        return abs(float(result))
    preferred = []
    numeric = []
    for name in dir(result):
        if name.startswith("_"):
            continue
        value = getattr(result, name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        numeric.append(abs(float(value)))
        if "residual" in name or "error" in name or "gap" in name:
            preferred.append(abs(float(value)))
    numbers = preferred or numeric
    if not numbers:
        raise ValueError(f"no numeric residual field on {type(result).__name__}")
    return max(numbers)


@app.cell
def _():
    # ---- check: load the linkage product ----
    linkage = scad.use("../four_bar_linkage.py")
    _ids = tuple(component.component_id for component in linkage.components)
    print("PASS load_assembly", f"components={len(_ids)} ids={','.join(_ids)}")
    return (linkage,)


@app.cell
def _(linkage):
    # ---- check: component geometry, volumes and placement frames ----
    frames = {}
    local_circles = {}
    world_circles = {}
    world_z = {}
    _worst_frame_error = 0.0
    _total_volume = 0.0
    for _component in linkage.components:
        _placement = _component.placement
        _origin = tuple(float(_value) for _value in _placement.origin)
        _x_axis = tuple(float(_value) for _value in _placement.x_axis)
        _y_axis = tuple(float(_value) for _value in _placement.y_axis)
        _z_axis = (
            _x_axis[1] * _y_axis[2] - _x_axis[2] * _y_axis[1],
            _x_axis[2] * _y_axis[0] - _x_axis[0] * _y_axis[2],
            _x_axis[0] * _y_axis[1] - _x_axis[1] * _y_axis[0],
        )
        _frame_error = max(
            abs(_z_axis[0]),
            abs(_z_axis[1]),
            abs(_z_axis[2] - 1.0),
            abs(sum(_x_axis[_i] * _y_axis[_i] for _i in range(3))),
            abs(math.sqrt(sum(_value * _value for _value in _x_axis)) - 1.0),
            abs(math.sqrt(sum(_value * _value for _value in _y_axis)) - 1.0),
        )
        _worst_frame_error = max(_worst_frame_error, _frame_error)
        _body = _component.item.body
        _total_volume += float(_body.get_volume())
        _local_z = z_extent(_body)
        world_z[_component.component_id] = (
            _local_z[0] + _origin[2],
            _local_z[1] + _origin[2],
        )
        local_circles[_component.component_id] = circle_facts(_body)
        world_circles[_component.component_id] = to_world(
            local_circles[_component.component_id], _origin, _x_axis, _y_axis
        )
        frames[_component.component_id] = (_origin, _x_axis, _y_axis)
    if _worst_frame_error > 1e-6:
        print("FAIL placement_frames", f"max_error={_worst_frame_error:.9f}")
    else:
        print(
            "PASS placed_solids",
            f"components={len(frames)} total_volume_mm3={_total_volume:.3f} "
            f"max_frame_error={_worst_frame_error:.9f}",
        )
    return frames, local_circles, world_circles, world_z


@app.cell
def _(world_circles, world_z):
    # ---- check: bar layer thickness, axial gaps and same-layer eye gap ----
    _bars = ("ground", "crank", "rocker", "coupler")
    _thickness = {_name: world_z[_name][1] - world_z[_name][0] for _name in _bars}
    _gaps = {
        "ground-crank": world_z["crank"][0] - world_z["ground"][1],
        "ground-rocker": world_z["rocker"][0] - world_z["ground"][1],
        "crank-coupler": world_z["coupler"][0] - world_z["crank"][1],
        "rocker-coupler": world_z["coupler"][0] - world_z["rocker"][1],
    }
    _crank_x_max = max(_x + _radius for _x, _y, _z, _radius in world_circles["crank"])
    _rocker_x_min = min(_x - _radius for _x, _y, _z, _radius in world_circles["rocker"])
    _eye_gap = _rocker_x_min - _crank_x_max

    _worst_thickness = max(abs(_value - BAR_THICKNESS) for _value in _thickness.values())
    _worst_gap = max(abs(_value - LAYER_GAP) for _value in _gaps.values())
    print(
        "PASS bar_stack" if max(_worst_thickness, _worst_gap) <= 1e-6 else "FAIL bar_stack",
        f"bars={len(_bars)} thickness_mm={min(_thickness.values()):.3f} "
        f"max_thickness_dev_mm={_worst_thickness:.9f} "
        f"layer_gaps_mm={tuple(round(_value, 3) for _value in _gaps.values())} "
        f"max_gap_dev_mm={_worst_gap:.9f}",
    )
    print(
        "PASS same_layer_eye_gap" if _eye_gap > 0.0 else "FAIL same_layer_eye_gap",
        f"crank_rocker_mm={_eye_gap:.3f} crank_x_max={_crank_x_max:.3f} "
        f"rocker_x_min={_rocker_x_min:.3f}",
    )
    return


@app.cell
def _(local_circles):
    # ---- check: bar centre distances measured between the two eye bores ----
    _expected = {
        "ground": GROUND_LENGTH,
        "crank": CRANK_LENGTH,
        "coupler": COUPLER_LENGTH,
        "rocker": ROCKER_LENGTH,
    }
    _measured = {}
    _origins = {}
    for _bar_id, _target in _expected.items():
        _centres = bore_centres(local_circles[_bar_id])
        if len(_centres) != 2:
            _measured[_bar_id] = float("nan")
            _origins[_bar_id] = None
            continue
        _measured[_bar_id] = math.hypot(
            _centres[1][0] - _centres[0][0], _centres[1][1] - _centres[0][1]
        )
        _origins[_bar_id] = _centres
    _worst = max(abs(_measured[_bar_id] - _target) for _bar_id, _target in _expected.items())
    _origin_ok = all(
        _origins[_bar_id] is not None
        and abs(_origins[_bar_id][0][0]) <= 1e-6
        and abs(_origins[_bar_id][0][1]) <= 1e-6
        and abs(_origins[_bar_id][1][0] - _expected[_bar_id]) <= 1e-6
        and abs(_origins[_bar_id][1][1]) <= 1e-6
        for _bar_id in _expected
    )
    print(
        "PASS center_distances"
        if (_worst <= 1e-6 and _origin_ok and not math.isnan(_worst))
        else "FAIL center_distances",
        " ".join(f"{_bar_id}={_measured[_bar_id]:.3f}" for _bar_id in _expected)
        + f" max_dev_mm={_worst:.9f} bore_x_origins_ok={_origin_ok}",
    )
    return


@app.cell
def _(frames):
    # ---- check: solved assembly positions match the authored joint datum ----
    # Each bolt is fixed to its host bar's pivot connector, so its solved
    # frame is that host connector frame: bolt_c rides the rocker tip
    # (pivot_b), which turns with the rocker angle. This is unchanged from
    # the Ø4 baseline and only rotates the round pin about its own axis.
    _expected_frames = (
        ("ground", (0.0, 0.0, 0.0), 0.0),
        ("crank", (CRANK_PIVOT[0], CRANK_PIVOT[1], 0.0), CRANK_ASSEMBLED_ANGLE_DEG),
        ("rocker", (ROCKER_PIVOT[0], ROCKER_PIVOT[1], 0.0), ROCKER_ASSEMBLED_ANGLE_DEG),
        ("coupler", (CRANK_TIP[0], CRANK_TIP[1], 0.0), COUPLER_ASSEMBLED_ANGLE_DEG),
        ("bolt_a", (CRANK_PIVOT[0], CRANK_PIVOT[1], 0.0), 0.0),
        ("bolt_d", (ROCKER_PIVOT[0], ROCKER_PIVOT[1], 0.0), 0.0),
        ("bolt_b", (CRANK_TIP[0], CRANK_TIP[1], 0.0), 0.0),
        ("bolt_c", (COUPLER_TIP[0], COUPLER_TIP[1], 0.0), ROCKER_ASSEMBLED_ANGLE_DEG),
    )
    _worst_origin = 0.0
    _worst_angle = 0.0
    _offenders = []
    for _component_id, _expected_origin, _expected_angle in _expected_frames:
        _origin, _x_axis, _y_axis = frames[_component_id]
        _origin_dev = max(
            abs(_origin[_i] - _expected_origin[_i]) for _i in range(3)
        )
        _angle = math.degrees(math.atan2(_x_axis[1], _x_axis[0]))
        _delta = (_angle - _expected_angle + 180.0) % 360.0 - 180.0
        _worst_origin = max(_worst_origin, _origin_dev)
        _worst_angle = max(_worst_angle, abs(_delta))
        if _origin_dev > 1e-6 or abs(_delta) > 1e-6:
            _offenders.append(
                f"{_component_id}(origin_dev={_origin_dev:.6f},"
                f"angle={_angle:.6f},expected={_expected_angle:.6f})"
            )
    print(
        "PASS assembly_positions"
        if (_worst_origin <= 1e-6 and _worst_angle <= 1e-6)
        else "FAIL assembly_positions",
        f"components={len(_expected_frames)} max_origin_dev_mm={_worst_origin:.9f} "
        f"max_angle_dev_deg={_worst_angle:.9f}"
        + (f" offenders={';'.join(_offenders)}" if _offenders else ""),
    )
    return


@app.cell
def _(world_circles, world_z):
    # ---- check: pivot pins, bores, clearance, head seat and shank tail ----
    # (bolt id, bar under the head, bar the hex head seats on, pivot XY)
    _joints = (
        ("bolt_a", "ground", "crank", CRANK_PIVOT),
        ("bolt_d", "ground", "rocker", ROCKER_PIVOT),
        ("bolt_b", "crank", "coupler", CRANK_TIP),
        ("bolt_c", "rocker", "coupler", COUPLER_TIP),
    )
    _axis_offsets = {}
    _shank_radii = {}
    _shoulder_radii = {}
    _bore_radii = {}
    _clearances = {}
    _seat_gaps = {}
    _overhangs = {}
    _tails = {}
    _tail_clearances = {}
    _ground_top = world_z["ground"][1]
    for _bolt_id, _lower_id, _seat_id, _pivot in _joints:
        _pin_circles = world_circles[_bolt_id]
        _shank_radius = min(_radius for _x, _y, _z, _radius in _pin_circles)
        _shank_radii[_bolt_id] = _shank_radius
        _shoulder_radii[_bolt_id] = max(
            _radius for _x, _y, _z, _radius in _pin_circles
        )
        _shank_centres = [
            (_x, _y)
            for _x, _y, _z, _radius in _pin_circles
            if abs(_radius - _shank_radius) < 1e-9
        ]
        _axis_offsets[_bolt_id] = max(
            math.hypot(_x - _pivot[0], _y - _pivot[1]) for _x, _y in _shank_centres
        )
        _pin_zmin, _pin_zmax = world_z[_bolt_id]
        _seat_top = world_z[_seat_id][1]
        _head_bottom = _pin_zmax - SHOULDER_HALF_HEIGHT - PIVOT_BOLT_HEAD_THICKNESS
        _seat_gaps[_bolt_id] = _head_bottom - _seat_top
        _overhangs[_bolt_id] = _pin_zmax - _seat_top
        _tails[_bolt_id] = world_z[_lower_id][0] - _pin_zmin
        _tail_clearances[_bolt_id] = _pin_zmin - _ground_top
        for _bar_id in (_lower_id, _seat_id):
            _pivot_radii = [
                _radius
                for _x, _y, _z, _radius in world_circles[_bar_id]
                if abs(_x - _pivot[0]) < 1e-6 and abs(_y - _pivot[1]) < 1e-6
            ]
            _bore_radius = min(_pivot_radii) if _pivot_radii else float("nan")
            _bore_radii[f"{_bar_id}@{_bolt_id}"] = _bore_radius
            _clearances[f"{_bolt_id}-{_bar_id}"] = _bore_radius - _shank_radius

    _worst_axis = max(_axis_offsets.values())
    _shank_diameters = {_key: 2.0 * _value for _key, _value in _shank_radii.items()}
    _worst_shank_d = max(
        abs(_value - PIN_DIAMETER) for _value in _shank_diameters.values()
    )
    _driver_dev = abs(PIN_DIAMETER - SPEC_PIN_DIAMETER)
    _missing = sorted(_name for _name, _value in _bore_radii.items() if math.isnan(_value))
    _bore_diameters = {_key: 2.0 * _value for _key, _value in _bore_radii.items()}
    _expected_bore_d = 2.0 * (SPEC_PIN_DIAMETER / 2.0 + RADIAL_CLEARANCE)
    _worst_bore_d = (
        float("nan")
        if _missing
        else max(abs(_value - _expected_bore_d) for _value in _bore_diameters.values())
    )
    _clearance_dev = (
        float("nan")
        if _missing
        else max(abs(_value - RADIAL_CLEARANCE) for _value in _clearances.values())
    )
    # Ring left around each enlarged bore. The bore radius is the measured
    # full-circle fact above; the eye outer radius and rim chamfer are the
    # model drivers (dimensions.EYE_OUTER_RADIUS, link_bar.py EYE_CHAMFER -
    # the bar's outer eye circles are split by the tangent web, so their arc
    # length does not give a radius).
    _measured_bore_r = min(
        _value for _value in _bore_radii.values() if not math.isnan(_value)
    ) if not _missing else float("nan")
    _measured_wall = EYE_OUTER_RADIUS - _measured_bore_r
    _top_face_ring = EYE_OUTER_RADIUS - EYE_CHAMFER - _measured_bore_r
    _worst_seat_gap = max(abs(_value) for _value in _seat_gaps.values())
    _worst_overhang = max(
        abs(_value - HEAD_OVERHANG) for _value in _overhangs.values()
    )
    _expected_shoulder = SHOULDER_RADIUS_RATIO * PIVOT_BOLT_HEAD_RADIUS
    _worst_shoulder = max(
        abs(_value - _expected_shoulder) for _value in _shoulder_radii.values()
    )
    _worst_tail = max(abs(_value - TAIL_PROTRUSION) for _value in _tails.values())
    _upper_tail_clearance = min(
        _tail_clearances[_bolt_id] for _bolt_id in ("bolt_b", "bolt_c")
    )

    print(
        "PASS pin_shank_diameter"
        if (_worst_shank_d <= 1e-6 and _worst_axis <= 1e-6 and _driver_dev <= 1e-9)
        else "FAIL pin_shank_diameter",
        f"pins={len(_joints)} driver_mm={PIN_DIAMETER:.3f} spec_mm={SPEC_PIN_DIAMETER:.3f} "
        f"shank_d_mm={min(_shank_diameters.values()):.3f} "
        f"max_d_dev_mm={_worst_shank_d:.9f} max_axis_offset_mm={_worst_axis:.9f}",
    )
    if _missing:
        print("FAIL bore_diameter", f"missing_bores={','.join(_missing)}")
        print("FAIL pin_radial_clearance", "bore radii missing")
        print("FAIL eye_bore_ring", "bore radii missing")
    else:
        print(
            "PASS bore_diameter" if _worst_bore_d <= 1e-6 else "FAIL bore_diameter",
            f"bores={len(_bore_diameters)} bore_d_mm={min(_bore_diameters.values()):.3f} "
            f"expected_mm={_expected_bore_d:.3f} max_dev_mm={_worst_bore_d:.9f}",
        )
        print(
            "PASS pin_radial_clearance"
            if _clearance_dev <= 1e-6
            else "FAIL pin_radial_clearance",
            f"junctions={len(_clearances)} clearance_mm={min(_clearances.values()):.3f} "
            f"expected_mm={RADIAL_CLEARANCE:.3f} max_dev_mm={_clearance_dev:.9f}",
        )
        print(
            "PASS eye_bore_ring"
            if (_worst_bore_d <= 1e-6 and _top_face_ring > 0.0 and _measured_wall > 0.0)
            else "FAIL eye_bore_ring",
            f"bores={len(_bore_diameters)} bore_r_mm={_measured_bore_r:.3f} "
            f"eye_outer_r_mm={EYE_OUTER_RADIUS:.3f} chamfer_mm={EYE_CHAMFER:.3f} "
            f"wall_mm={_measured_wall:.3f} top_face_ring_mm={_top_face_ring:.3f}",
        )
    print(
        "PASS pin_head_overhang"
        if (
            _worst_seat_gap <= 1e-6
            and _worst_overhang <= 1e-6
            and _worst_shoulder <= 1e-6
            and PIVOT_BOLT_SHAFT_RADIUS == PIN_DIAMETER / 2.0
            and PIVOT_BORE_RADIUS == PIN_DIAMETER / 2.0 + RADIAL_CLEARANCE
        )
        else "FAIL pin_head_overhang",
        f"bolts={len(_joints)} seat_gap_mm={_worst_seat_gap:.9f} "
        f"head_overhang_mm={min(_overhangs.values()):.3f} expected_mm={HEAD_OVERHANG:.3f} "
        f"head_r_mm={PIVOT_BOLT_HEAD_RADIUS:.3f} shoulder_r_mm={min(_shoulder_radii.values()):.3f} "
        f"diameter_drives_radius={PIVOT_BOLT_SHAFT_RADIUS == PIN_DIAMETER / 2.0}",
    )
    print(
        "PASS pin_tail"
        if (_worst_tail <= 1e-6 and _upper_tail_clearance >= 0.05)
        else "FAIL pin_tail",
        f"bolts={len(_joints)} protrusion_mm={min(_tails.values()):.3f} "
        f"expected_mm={TAIL_PROTRUSION:.3f} max_dev_mm={_worst_tail:.9f} "
        f"bolt_b/bolt_c_above_ground_mm={_upper_tail_clearance:.3f}",
    )
    return


@app.cell
def _(frames, linkage):
    # ---- check: kinematic loop closure and constraint residuals ----
    def _tip(_bar_id, _reach):
        _origin, _x_axis, _y_axis = frames[_bar_id]
        return (_origin[0] + _reach * _x_axis[0], _origin[1] + _reach * _x_axis[1])

    _crank_tip = _tip("crank", CRANK_LENGTH)
    _coupler_tip = _tip("coupler", COUPLER_LENGTH)
    _rocker_tip = _tip("rocker", ROCKER_LENGTH)
    _closure_error = math.hypot(
        _rocker_tip[0] - _coupler_tip[0], _rocker_tip[1] - _coupler_tip[1]
    )
    _crank_error = math.hypot(_crank_tip[0] - CRANK_TIP[0], _crank_tip[1] - CRANK_TIP[1])
    _coupler_error = math.hypot(
        _coupler_tip[0] - COUPLER_TIP[0], _coupler_tip[1] - COUPLER_TIP[1]
    )
    _worst_graph = max(_closure_error, _crank_error, _coupler_error)

    _constraint_ids = (
        "crank_to_ground",
        "rocker_to_ground",
        "coupler_to_crank",
        "coupler_to_rocker",
        "bolt_a_pin",
        "bolt_d_pin",
        "bolt_b_pin",
        "bolt_c_pin",
    )
    _residuals = {
        _cid: residual_of(
            scad.measure_constraint_residual_rconstraintresidual(
                assembly=linkage, constraint_id=_cid
            )
        )
        for _cid in _constraint_ids
    }
    _worst_residual = max(_residuals.values())

    print(
        "PASS loop_closure" if _worst_graph <= 1e-6 else "FAIL loop_closure",
        f"coupler_rocker_gap_mm={_closure_error:.9f} "
        f"crank_tip_err_mm={_crank_error:.9f} "
        f"coupler_tip_err_mm={_coupler_error:.9f}",
    )
    print(
        "PASS constraint_residuals"
        if _worst_residual <= 1e-6
        else "FAIL constraint_residuals",
        f"constraints={len(_residuals)} max_residual={_worst_residual:.3e}",
    )
    return


@app.cell
def _():
    # ---- deliverable: pin-5 product package and AP242 STEP ----
    _root = next(
        (
            _folder
            for _folder in (pathlib.Path.cwd(), *pathlib.Path.cwd().parents)
            if (_folder / "dimensions.py").is_file()
        ),
        pathlib.Path.cwd(),
    )
    _out = _root / "out"
    _out.mkdir(parents=True, exist_ok=True)
    package_path = str(_out / "four_bar_linkage_pin5.scadpkg")
    step_path = str(_out / "four_bar_linkage_pin5.step")
    # capture needs the durable definition, so run the notebook under test.
    from simplecadapi.runtime import run_notebook

    _run = run_notebook(str(_root / "four_bar_linkage.py"))
    scad.capture(_run.definition, package_path)
    _package_bytes = pathlib.Path(package_path).stat().st_size
    _reloaded = scad.load_product_package(package_path) is not None
    print(
        "PASS package_capture"
        if (_package_bytes > 0 and _reloaded)
        else "FAIL package_capture",
        f"path={package_path} bytes={_package_bytes} reloaded={_reloaded}",
    )
    _step_report = scad.exporter.export_product_package_to_step(package_path, step_path)
    _step_bytes = pathlib.Path(step_path).stat().st_size
    print(
        "PASS step_export" if _step_bytes > 0 else "FAIL step_export",
        f"path={step_path} bytes={_step_bytes} "
        f"definitions={len(getattr(_step_report, 'definition_ids', ()))} "
        f"occurrences={getattr(_step_report, 'occurrence_count', -1)}",
    )
    return


@app.cell
def _(linkage):
    # ---- harness product: run_model needs a product carrying this notebook id ----
    pin5_check = scad.add_component_rassembly(
        assembly=scad.make_assembly_rassembly(
            assembly_id=scad.notebook_id(),
            name="Four-bar linkage Ø5 pin verification harness",
        ),
        item=linkage,
        component_id="four_bar_linkage",
        placement=scad.identity_placement_rplacement(),
        name="Four-bar linkage",
    )
    return (pin5_check,)


if __name__ == "__main__":
    app.run()
