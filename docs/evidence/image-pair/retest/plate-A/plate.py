# /// script
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "plate"
# revision = "r1"
# kind = "part"
# ///
import marimo

app = marimo.App()


with app.setup:
    import math

    import simplecadapi as scad
    from simplecadapi import ql


@app.cell
def _():
    # ---- params: plate ----
    # 100 x 60 x 5 mm rectangular plate, origin at the plate center.
    # Plan view: X right, Y up, holes through along Z.
    length = scad.var("plate_length", 100.0, unit="mm", comment="板长 (X)")  # ui: slider(40, 200, step=1, unit='mm')
    width = scad.var("plate_width", 60.0, unit="mm", comment="板宽 (Y)")  # ui: slider(20, 150, step=1, unit='mm')
    thickness = scad.var("plate_thickness", 5.0, unit="mm", comment="板厚 (Z)")  # ui: slider(1, 20, step=0.5, unit='mm')
    hole_diameter = scad.var("hole_diameter", 6.0, unit="mm", comment="通孔直径")  # ui: slider(1, 20, step=0.5, unit='mm')
    hole_offset = scad.var("hole_offset", 35.0, unit="mm", comment="孔心 X 偏移：两孔位于 (±offset, 0)")  # ui: slider(0, 45, step=1, unit='mm')
    centers = [[-float(hole_offset), 0.0], [float(hole_offset), 0.0]]
    return centers, hole_diameter, hole_offset, length, thickness, width


@app.cell
def _(length, thickness, width):
    # ---- feature: base-plate (build, profile=geometry) ----
    # Pure rectangular blank: the shape is completely a box primitive (geometry tier, case 3).
    # Z is centered on 0 so the origin sits at the plate center.
    base_plate = scad.make_box_rsolid(
        width=length,
        height=width,
        depth=thickness,
        bottom_face_center=(0.0, 0.0, -float(thickness) / 2.0),
    )
    return (base_plate,)


@app.cell
def _(base_plate, centers, hole_diameter, thickness):
    # ---- feature: through-holes (subtract, profile=geometry) ----
    # Two plain through holes along Z: each tool is a pure cylinder (geometry tier, case 3),
    # overshooting both plate faces so the cut is clean on top and bottom.
    _overshoot = 1.0
    _tool_height = float(thickness) + 2.0 * _overshoot
    _tool_bottom_z = -float(thickness) / 2.0 - _overshoot
    _hole_tools = [
        scad.make_cylinder_rsolid(
            radius=float(hole_diameter) / 2.0,
            height=_tool_height,
            bottom_face_center=(float(x), float(y), _tool_bottom_z),
            axis=(0.0, 0.0, 1.0),
        )
        for x, y in centers
    ]
    through_holes = scad.cut_rsolid(base_plate, _hole_tools, on_split="error")
    return (through_holes,)


@app.cell
def _(centers, hole_diameter, length, thickness, through_holes, width):
    # ---- verify: plate (measured on the final solid through QL) ----
    _L, _W, _T, _D = float(length), float(width), float(thickness), float(hole_diameter)
    _R = _D / 2.0

    # 1. volume: both holes fully through, outline as stated
    _expected_volume = _L * _W * _T - 2.0 * math.pi * _R**2 * _T
    _volume = through_holes.get_volume()
    assert abs(_volume - _expected_volume) < 1e-3, f"volume {_volume:.4f} != {_expected_volume:.4f}"
    print("PASS plate.volume", f"{_volume:.3f} mm^3 (expected {_expected_volume:.3f})")

    # 2. face inventory: 6 planar + 2 cylindrical bore walls
    _faces = ql.faces().resolve(through_holes)
    assert len(_faces) == 8, f"face count {len(_faces)}"
    print("PASS plate.face_count", f"{len(_faces)} faces = 6 planar + 2 cylindrical bore walls")

    # 3. top / bottom faces: both holes open on both faces
    _top = ql.faces().where(ql.and_(ql.prop("geom.type", "==", "PLANE"), ql.prop("geom.normal.z", ">=", 0.999))).resolve(through_holes)
    _bottom = ql.faces().where(ql.and_(ql.prop("geom.type", "==", "PLANE"), ql.prop("geom.normal.z", "<=", -0.999))).resolve(through_holes)
    assert len(_top) == 1 and len(_bottom) == 1, f"top {len(_top)} bottom {len(_bottom)}"
    _face_z_expected = _L * _W - 2.0 * math.pi * _R**2
    for _f in (_top[0], _bottom[0]):
        assert abs(_f.get_area() - _face_z_expected) < 1e-3, f"face z area {_f.get_area():.4f}"
    print("PASS plate.faces_z", f"2 faces normal ±Z, area {_top[0].get_area():.3f} mm^2 = L*W - 2*pi*r^2")

    # 4. outer side faces: 100 x 5 and 60 x 5 -> outline and thickness
    _side_y_pos = ql.faces().where(ql.and_(ql.prop("geom.type", "==", "PLANE"), ql.prop("geom.normal.y", ">=", 0.999))).resolve(through_holes)
    _side_y_neg = ql.faces().where(ql.and_(ql.prop("geom.type", "==", "PLANE"), ql.prop("geom.normal.y", "<=", -0.999))).resolve(through_holes)
    _side_x_pos = ql.faces().where(ql.and_(ql.prop("geom.type", "==", "PLANE"), ql.prop("geom.normal.x", ">=", 0.999))).resolve(through_holes)
    _side_x_neg = ql.faces().where(ql.and_(ql.prop("geom.type", "==", "PLANE"), ql.prop("geom.normal.x", "<=", -0.999))).resolve(through_holes)
    assert len(_side_y_pos) == 1 and len(_side_y_neg) == 1, "Y side faces"
    assert len(_side_x_pos) == 1 and len(_side_x_neg) == 1, "X side faces"
    _area_y = _side_y_pos[0].get_area()
    _area_x = _side_x_pos[0].get_area()
    assert abs(_area_y - _L * _T) < 1e-3, f"Y face area {_area_y:.4f}"
    assert abs(_area_x - _W * _T) < 1e-3, f"X face area {_area_x:.4f}"
    print("PASS plate.outer_side_faces", f"Y-faces {_area_y:.3f} = L*t, X-faces {_area_x:.3f} = W*t")

    # 5. bore walls: cylindrical faces, area -> radius
    _bores = ql.faces().where(ql.prop("geom.type", "==", "CYLINDER")).resolve(through_holes)
    assert len(_bores) == 2, f"bore faces {len(_bores)}"
    _bore_area_expected = 2.0 * math.pi * _R * _T
    for _f in _bores:
        assert abs(_f.get_area() - _bore_area_expected) < 1e-3, f"bore area {_f.get_area():.4f}"
    _measured_d = 2.0 * (_bores[0].get_area() / (2.0 * math.pi * _T))
    assert abs(_measured_d - _D) < 1e-6, f"measured diameter {_measured_d:.6f}"
    print("PASS plate.hole_diameter", f"bore area {_bores[0].get_area():.3f} mm^2 -> d = {_measured_d:.3f} mm (x2)")

    # 6. hole centers: centroid of each bore wall equals the stated center
    _measured_centers = sorted((_f.get_center().x, _f.get_center().y) for _f in _bores)
    _expected_centers = sorted((float(x), float(y)) for x, y in centers)
    assert len(_measured_centers) == len(_expected_centers)
    for (_mx, _my), (_ex, _ey) in zip(_measured_centers, _expected_centers):
        assert abs(_mx - _ex) < 1e-6 and abs(_my - _ey) < 1e-6, f"center ({_mx:.6f}, {_my:.6f}) != ({_ex}, {_ey})"
    _center_text = ", ".join(f"({_mx:.3f}, {_my:.3f})" for _mx, _my in _measured_centers)
    print("PASS plate.hole_centers", f"{_center_text} mm from QL cylinder face centroids")

    # 7. hole rims: 4 circle edges in the planes z = +-t/2, two at each hole
    _half_t = _T / 2.0
    _circle = ql.prop("geom.type", "==", "CIRCLE")
    _rims_top = ql.edges().where(ql.and_(_circle, ql.prop("geom.center.z", ">=", _half_t - 1e-4))).resolve(through_holes)
    _rims_bot = ql.edges().where(ql.and_(_circle, ql.prop("geom.center.z", "<=", -_half_t + 1e-4))).resolve(through_holes)
    assert len(_rims_top) == 2 and len(_rims_bot) == 2, f"rims top {len(_rims_top)} bottom {len(_rims_bot)}"
    _circ_expected = 2.0 * math.pi * _R
    for _e in _rims_top + _rims_bot:
        assert abs(_e.get_length() - _circ_expected) < 1e-3, f"rim circumference {_e.get_length():.4f}"
    _x_off = abs(float(centers[0][0]))
    _rims_pos = ql.edges().where(ql.and_(_circle, ql.prop("geom.center.x", ">=", _x_off - 1e-4))).resolve(through_holes)
    _rims_neg = ql.edges().where(ql.and_(_circle, ql.prop("geom.center.x", "<=", -(_x_off - 1e-4)))).resolve(through_holes)
    assert len(_rims_pos) == 2 and len(_rims_neg) == 2, f"rims +x {len(_rims_pos)} -x {len(_rims_neg)}"
    print("PASS plate.hole_rims", f"4 circle rims, circumference {_rims_top[0].get_length():.3f} mm, in planes z = ±{_half_t} mm, 2 per hole")


@app.cell
def _(through_holes):
    # ---- product: plate ----
    plate = scad.make_part_rpart(part_id=scad.notebook_id(), body=through_holes)
    return (plate,)


if __name__ == "__main__":
    app.run()
