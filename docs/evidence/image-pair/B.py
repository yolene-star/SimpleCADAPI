# /// script
# [tool.simplecadapi]
# id = "plate"
# ///
import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    _body = scad.make_box_rsolid(100.0, 60.0, 5.0)
    _holes = [scad.make_cylinder_rsolid(3.0, 7.0, bottom_face_center=(x,y,-1)) for x,y in [[-35.0, 15.0], [35.0, 15.0], [-35.0, -15.0], [35.0, -15.0]]]
    plate = scad.make_part_rpart(part_id=scad.notebook_id(),body=scad.cut_rsolid(_body,_holes))
    return (plate,)


if __name__ == "__main__":
    app.run()
