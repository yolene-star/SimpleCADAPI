# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "four_bar_linkage_baseline_check"
# revision = "1.0.0"
# ///
"""Baseline verification harness for the unmodified four-bar linkage assembly.

Read-only: ``four_bar_linkage.py`` and its parts are loaded through
``scad.use``; no source file is edited. Each component's part-local geometry is
measured with SDK queries (``body.get_volume()``, QL face/edge facts) and put in
world coordinates with its solved placement frame, so every number below is a
measured rest-pose fact. The baseline product package and AP242 STEP are then
written under ``out/``.

Measured facts: component count, total volume, placement frame orthonormality,
bar layer thickness, axial layer gaps, same-layer crank/rocker eye gap, pin
axis coaxiality, pin shank and bore radii, pin-to-bore radial clearance,
hex-head seat height, shank tail protrusion and tail clearance to the layer
below, loop-closure error, constraint residuals, package capture and STEP
export.

Pairwise overlap volumes are reported by ``run_model``'s interference checker:
this kernel ships without the OCP extra, so in-notebook boolean overlap and
distance measurements are unavailable, and cross-graph geometry operators
(``rotate_shape`` / ``translate_shape``) are refused on products loaded with
``scad.use`` - hence the analytic placement transform above.
"""

import marimo

app = marimo.App()

with app.setup:
    import math
    import pathlib
    import sys

    # Locate the project root (the folder holding dimensions.py) so the harness
    # imports the shared dimensions and writes out/ at the project root,
    # whatever the runtime's working directory is.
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
        COUPLER_LENGTH,
        COUPLER_TIP,
        CRANK_LENGTH,
        CRANK_PIVOT,
        CRANK_TIP,
        PIVOT_BOLT_HEAD_THICKNESS,
        PIVOT_BOLT_SHAFT_RADIUS,
        PIVOT_BORE_RADIUS,
        RADIAL_CLEARANCE,
        ROCKER_LENGTH,
        ROCKER_PIVOT,
    )

    # Spec constants read from the sources under test:
    # four_bar_linkage.py LAYER_PITCH (4.3) - BAR_THICKNESS (4.0) axial gap,
    # the 0.1 mm pin tail below its lower bar, and pivot_bolt.py's 0.6 mm
    # shoulder boss (0.3 mm above the hex head top face).
    LAYER_GAP = 0.3
    TAIL_PROTRUSION = 0.1
    SHOULDER_HALF_HEIGHT = 0.3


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
    # ---- check: load the unmodified linkage product ----
    linkage = scad.use("../four_bar_linkage.py")
    _ids = tuple(component.component_id for component in linkage.components)
    print("PASS load_assembly", f"components={len(_ids)} ids={','.join(_ids)}")
    return (linkage,)


@app.cell
def _(linkage):
    # ---- check: component geometry, volumes and placement frames ----
    frames = {}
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
        world_circles[_component.component_id] = to_world(
            circle_facts(_body), _origin, _x_axis, _y_axis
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
    return (frames, world_circles, world_z)


@app.cell
def _(world_circles, world_z):
    # ---- check: bar layer thickness, axial gaps and same-layer eye gap ----
    _bars = ("ground", "crank", "rocker", "coupler")
    _thickness = {
        _name: world_z[_name][1] - world_z[_name][0] for _name in _bars
    }
    _gaps = {
        "ground-crank": world_z["crank"][0] - world_z["ground"][1],
        "ground-rocker": world_z["rocker"][0] - world_z["ground"][1],
        "crank-coupler": world_z["coupler"][0] - world_z["crank"][1],
        "rocker-coupler": world_z["coupler"][0] - world_z["rocker"][1],
    }
    _crank_x_max = max(_x + _radius for _x, _y, _z, _radius in world_circles["crank"])
    _rocker_x_min = min(_x - _radius for _x, _y, _z, _radius in world_circles["rocker"])
    _eye_gap = _rocker_x_min - _crank_x_max

    _bad_thickness = sorted(
        _name for _name, _value in _thickness.items() if abs(_value - BAR_THICKNESS) > 1e-6
    )
    _bad_gaps = sorted(
        _name for _name, _value in _gaps.items() if abs(_value - LAYER_GAP) > 1e-6
    )
    print(
        "PASS bar_thickness" if not _bad_thickness else "FAIL bar_thickness",
        f"bars={len(_bars)} thickness_mm={min(_thickness.values()):.3f} "
        f"layers_z={tuple((round(world_z[_name][0], 3), round(world_z[_name][1], 3)) for _name in _bars)}",
    )
    print(
        "PASS axial_layer_gap" if not _bad_gaps else "FAIL axial_layer_gap",
        " ".join(f"{_name}={_value:.3f}mm" for _name, _value in _gaps.items()),
    )
    print(
        "PASS same_layer_eye_gap" if _eye_gap > 0.0 else "FAIL same_layer_eye_gap",
        f"crank_rocker_mm={_eye_gap:.3f} crank_x_max={_crank_x_max:.3f} "
        f"rocker_x_min={_rocker_x_min:.3f}",
    )
    return


@app.cell
def _(world_circles, world_z):
    # ---- check: pivot pins, bores, head seat and shank tail ----
    # (bolt id, bar under the head, bar the hex head seats on, pivot XY)
    _joints = (
        ("bolt_a", "ground", "crank", CRANK_PIVOT),
        ("bolt_d", "ground", "rocker", ROCKER_PIVOT),
        ("bolt_b", "crank", "coupler", CRANK_TIP),
        ("bolt_c", "rocker", "coupler", COUPLER_TIP),
    )
    _axis_offsets = {}
    _shank_radii = {}
    _bore_radii = {}
    _clearances = {}
    _seat_errors = {}
    _tails = {}
    _tail_clearances = {}
    _ground_top = world_z["ground"][1]
    for _bolt_id, _lower_id, _seat_id, _pivot in _joints:
        _pin_circles = world_circles[_bolt_id]
        _shank_radius = min(_radius for _x, _y, _z, _radius in _pin_circles)
        _shank_centres = [
            (_x, _y)
            for _x, _y, _z, _radius in _pin_circles
            if abs(_radius - _shank_radius) < 1e-9
        ]
        _shank_radii[_bolt_id] = _shank_radius
        _axis_offsets[_bolt_id] = max(
            math.hypot(_x - _pivot[0], _y - _pivot[1]) for _x, _y in _shank_centres
        )
        _pin_zmin, _pin_zmax = world_z[_bolt_id]
        _seat_top = world_z[_seat_id][1]
        _head_bottom = _pin_zmax - SHOULDER_HALF_HEIGHT - PIVOT_BOLT_HEAD_THICKNESS
        _seat_errors[_bolt_id] = abs(_head_bottom - _seat_top)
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
    _worst_shank = max(
        abs(_value - PIVOT_BOLT_SHAFT_RADIUS) for _value in _shank_radii.values()
    )
    _missing_bores = sorted(
        _name for _name, _value in _bore_radii.items() if math.isnan(_value)
    )
    _bore_deviation = (
        float("nan")
        if _missing_bores
        else max(abs(_value - PIVOT_BORE_RADIUS) for _value in _bore_radii.values())
    )
    _clearance_deviation = (
        float("nan")
        if _missing_bores
        else max(abs(_value - RADIAL_CLEARANCE) for _value in _clearances.values())
    )
    _worst_seat = max(_seat_errors.values())
    _worst_tail = max(abs(_value - TAIL_PROTRUSION) for _value in _tails.values())
    _upper_tail_clearance = min(
        _tail_clearances[_bolt_id] for _bolt_id in ("bolt_b", "bolt_c")
    )

    print(
        "PASS pin_axis_coaxial" if _worst_axis <= 1e-6 else "FAIL pin_axis_coaxial",
        f"pins={len(_joints)} max_offset_mm={_worst_axis:.9f}",
    )
    print(
        "PASS pin_shank_radius" if _worst_shank <= 1e-6 else "FAIL pin_shank_radius",
        f"pins={len(_joints)} shank_r_mm={min(_shank_radii.values()):.3f} "
        f"expected_mm={PIVOT_BOLT_SHAFT_RADIUS:.3f}",
    )
    if _missing_bores:
        print("FAIL bore_radius", f"missing_bores={','.join(_missing_bores)}")
        print("FAIL pin_radial_clearance", "bore radii missing")
    else:
        print(
            "PASS bore_radius" if _bore_deviation <= 1e-6 else "FAIL bore_radius",
            f"bores={len(_bore_radii)} bore_r_mm={min(_bore_radii.values()):.3f} "
            f"expected_mm={PIVOT_BORE_RADIUS:.3f}",
        )
        print(
            "PASS pin_radial_clearance"
            if _clearance_deviation <= 1e-6
            else "FAIL pin_radial_clearance",
            f"junctions={len(_clearances)} clearance_mm={min(_clearances.values()):.3f} "
            f"expected_mm={RADIAL_CLEARANCE:.3f}",
        )
    print(
        "PASS pin_head_seat" if _worst_seat <= 1e-6 else "FAIL pin_head_seat",
        f"bolts={len(_joints)} max_head_gap_mm={_worst_seat:.9f}",
    )
    print(
        "PASS pin_tail_protrusion"
        if _worst_tail <= 1e-6
        else "FAIL pin_tail_protrusion",
        f"bolts={len(_joints)} protrusion_mm={min(_tails.values()):.3f} "
        f"expected_mm={TAIL_PROTRUSION:.3f}",
    )
    print(
        "PASS pin_tail_layer_clearance"
        if _upper_tail_clearance >= 0.05
        else "FAIL pin_tail_layer_clearance",
        f"bolt_b/bolt_c above ground_mm={_upper_tail_clearance:.3f}",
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
    # ---- deliverable: baseline product package and AP242 STEP ----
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
    package_path = str(_out / "four_bar_linkage.scadpkg")
    step_path = str(_out / "four_bar_linkage_baseline.step")
    # capture needs the durable definition, so run the unmodified notebook.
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
    baseline_check = scad.add_component_rassembly(
        assembly=scad.make_assembly_rassembly(
            assembly_id=scad.notebook_id(),
            name="Four-bar linkage baseline verification harness",
        ),
        item=linkage,
        component_id="four_bar_linkage",
        placement=scad.identity_placement_rplacement(),
        name="Four-bar linkage",
    )
    return (baseline_check,)


if __name__ == "__main__":
    app.run()
