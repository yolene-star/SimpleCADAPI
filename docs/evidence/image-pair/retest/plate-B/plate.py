# /// script
# [tool.simplecadapi]
# id = "plate"
# revision = "r1"
# ///
import marimo

app = marimo.App()


with app.setup:
    import simplecadapi as scad


@app.cell
def _params():
    # ---- params: plate ----
    # Measured from the local top view (origin = plate centre, X right, Y up),
    # supplied as PLATE_MM. All lengths in mm.
    plate_length = 100.0  # ui: slider(40, 300, step=1, unit='mm')
    plate_width = 60.0  # ui: slider(30, 200, step=1, unit='mm')
    plate_thickness = 5.0  # ui: slider(1, 30, step=0.5, unit='mm')
    hole_diameter = 6.0  # ui: slider(2, 20, step=0.5, unit='mm')
    hole_centers = [
        [-35.0, 15.0],
        [35.0, 15.0],
        [-35.0, -15.0],
        [35.0, -15.0],
    ]
    hole_count = 4
    return (
        hole_centers,
        hole_count,
        hole_diameter,
        plate_length,
        plate_thickness,
        plate_width,
    )


@app.cell
def _blank(plate_length, plate_thickness, plate_width):
    # ---- feature: plate_blank (base) ----
    # Rectangular prism centred on the XY origin, bottom face on z = 0.
    plate_blank = scad.make_box_rsolid(
        width=plate_length,
        height=plate_width,
        depth=plate_thickness,
        # bottom_face_center is the CENTRE of the bottom face: at the XY origin
        # the plate spans x -L/2..L/2 and y -W/2..W/2.
        bottom_face_center=(0.0, 0.0, 0.0),
    )
    return (plate_blank,)


@app.cell
def _hole_tools(hole_centers, hole_diameter, plate_thickness):
    # ---- feature: hole_cut_tools (tool) ----
    # Ø6 cylinders along +Z, overshooting the plate by 1 mm on both faces so
    # each bore is fully open (through-all).
    hole_cut_tools = [
        scad.make_cylinder_rsolid(
            radius=hole_diameter / 2.0,
            height=plate_thickness + 2.0,
            bottom_face_center=(x, y, -1.0),
        )
        for x, y in hole_centers
    ]
    return (hole_cut_tools,)


@app.cell
def _through_holes(plate_blank, hole_cut_tools):
    # ---- feature: through_holes (bool) ----
    # on_split="error": the cut must return exactly one Solid (no bore may
    # split the plate).
    plate_body = scad.cut_rsolid(plate_blank, *hole_cut_tools, on_split="error")
    return (plate_body,)


@app.cell
def _plate_part(plate_body):
    # ---- feature: plate_part (part) ----
    plate = scad.make_part_rpart(
        part_id=scad.notebook_id(),
        body=plate_body,
        name="plate_100x60x5_4x_d6",
    )
    return (plate,)


@app.cell
def _verify_plate(
    hole_centers,
    hole_count,
    hole_diameter,
    plate_body,
    plate_length,
    plate_thickness,
    plate_width,
):
    # ---- verify: plate (checks) ----
    import math

    from simplecadapi import ql

    bore_radius = hole_diameter / 2.0
    bore_area = 2.0 * math.pi * bore_radius * plate_thickness
    top_area = plate_length * plate_width - hole_count * math.pi * bore_radius**2
    long_side_area = plate_length * plate_thickness
    short_side_area = plate_width * plate_thickness

    # --- bores: exactly hole_count cylindrical faces -----------------------
    bores = tuple(
        ql.faces().where(ql.prop("geom.type", "==", "CYLINDER")).resolve(plate_body)
    )
    assert len(bores) == hole_count, f"cylindrical faces {len(bores)} != {hole_count}"
    print("PASS", "bore_count", f"cylindrical faces={len(bores)} expected={hole_count}")

    # --- bores: each at its measured centre, full 5 mm wall height ---------
    for x0, y0 in hole_centers:
        bore_sel = (
            ql.faces()
            .where(
                ql.and_(
                    ql.prop("geom.type", "==", "CYLINDER"),
                    ql.prop("geom.center.x", ">=", x0 - 0.05),
                    ql.prop("geom.center.x", "<=", x0 + 0.05),
                    ql.prop("geom.center.y", ">=", y0 - 0.05),
                    ql.prop("geom.center.y", "<=", y0 + 0.05),
                    ql.prop("geom.center.z", ">=", plate_thickness / 2.0 - 0.05),
                    ql.prop("geom.center.z", "<=", plate_thickness / 2.0 + 0.05),
                    ql.prop("geom.area", ">=", bore_area - 0.05),
                    ql.prop("geom.area", "<=", bore_area + 0.05),
                )
            )
            .exactly(1)
        )
        bore_face = tuple(bore_sel.resolve(plate_body))[0]
        c = bore_face.get_center()
        a = bore_face.get_area()
        dia_from_area = 2.0 * (a / (2.0 * math.pi * plate_thickness))
        assert abs(dia_from_area - hole_diameter) < 0.01, dia_from_area
        print(
            "PASS",
            "bore_at",
            f"center=({c.x:.3f},{c.y:.3f}) axis_z_mid={c.z:.3f} "
            f"area={a:.3f} dia_from_area={dia_from_area:.3f}",
        )

    # --- planar faces: 6 total (2 horizontal + 4 side walls) --------------
    planar = tuple(
        ql.faces().where(ql.prop("geom.type", "==", "PLANE")).resolve(plate_body)
    )
    assert len(planar) == 6, f"planar faces {len(planar)} != 6"
    print("PASS", "planar_face_count", f"planar faces={len(planar)} expected=6")

    # --- top and bottom faces: area = 100*60 - 4*pi*3^2, centred -----------
    top_face = tuple(
        ql.faces()
        .where(
            ql.and_(
                ql.prop("geom.type", "==", "PLANE"),
                ql.prop("geom.normal.z", ">=", 0.99),
                ql.prop("geom.center.z", ">=", plate_thickness - 0.05),
            )
        )
        .exactly(1)
        .resolve(plate_body)
    )[0]
    bottom_face = tuple(
        ql.faces()
        .where(
            ql.and_(
                ql.prop("geom.type", "==", "PLANE"),
                ql.prop("geom.normal.z", "<=", -0.99),
                ql.prop("geom.center.z", "<=", 0.05),
            )
        )
        .exactly(1)
        .resolve(plate_body)
    )[0]
    for label, face in (("top_face", top_face), ("bottom_face", bottom_face)):
        c = face.get_center()
        a = face.get_area()
        assert abs(a - top_area) < 0.05, f"{label} area {a} != {top_area}"
        assert abs(c.x) < 0.01 and abs(c.y) < 0.01, (label, c.x, c.y)
        print(
            "PASS",
            label,
            f"area={a:.3f} expected={top_area:.3f} center=({c.x:.3f},{c.y:.3f}) z={c.z:.3f}",
        )

    # --- side walls: 2 x (length x thickness), 2 x (width x thickness) -----
    long_sides = tuple(
        ql.faces()
        .where(
            ql.and_(
                ql.prop("geom.type", "==", "PLANE"),
                ql.prop("geom.area", ">=", long_side_area - 0.1),
                ql.prop("geom.area", "<=", long_side_area + 0.1),
            )
        )
        .exactly(2)
        .resolve(plate_body)
    )
    short_sides = tuple(
        ql.faces()
        .where(
            ql.and_(
                ql.prop("geom.type", "==", "PLANE"),
                ql.prop("geom.area", ">=", short_side_area - 0.1),
                ql.prop("geom.area", "<=", short_side_area + 0.1),
            )
        )
        .exactly(2)
        .resolve(plate_body)
    )
    print(
        "PASS",
        "long_side_walls",
        f"count={len(long_sides)} area={long_side_area:.1f}",
    )
    print(
        "PASS",
        "short_side_walls",
        f"count={len(short_sides)} area={short_side_area:.1f}",
    )
    return ()


if __name__ == "__main__":
    app.run()
