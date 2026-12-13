# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "shade"
# revision = "1.0.0"
# ///

import marimo

app = marimo.App()

with app.setup:
    import math

    import simplecadapi as scad


@app.cell
def _():
    DIAMETER = 156.0
    return (DIAMETER,)


@app.cell
def _(DIAMETER):
    _radius = DIAMETER / 2
    _points = []
    for _i in range(10):
        _a = -_i * math.pi / 5
        _r = _radius * (0.52 if _i % 2 else 1.0)
        _points.append((_r * math.sin(_a), 0.0, _r * math.cos(_a)))
    _wire = scad.make_polyline_rwire(_points, closed=True)
    _face = scad.make_face_from_wire_rface(_wire, normal=(0.0, -1.0, 0.0))
    _body = scad.extrude_rsolid(
        profile=_face, direction=(0.0, -1.0, 0.0), distance=18.0
    )
    shade = scad.make_part_rpart("shade", _body)
    return (shade,)


if __name__ == "__main__":
    app.run()
