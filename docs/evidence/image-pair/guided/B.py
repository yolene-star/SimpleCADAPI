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
def _():
    # ---- params: plate ----
    length = 100.0
    width = 60.0
    thickness = 5.0
    diameter = 6.0
    centers = [[-35.0, 15.0], [35.0, 15.0], [-35.0, -15.0], [35.0, -15.0]]
    return centers, diameter, length, thickness, width


@app.cell
def _(centers, diameter, length, thickness, width):
    _blank = scad.make_box_rsolid(length, width, thickness)
    _tools = [
        scad.make_cylinder_rsolid(diameter / 2, thickness + 2, bottom_face_center=(x, y, -1))
        for x, y in centers
    ]
    plate = scad.make_part_rpart(
        part_id=scad.notebook_id(), body=scad.cut_rsolid(_blank, _tools)
    )
    return (plate,)


if __name__ == "__main__":
    app.run()
