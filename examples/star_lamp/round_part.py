# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "round_part"
# revision = "1.0.0"
# ///

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    RADIUS = 6.0
    HEIGHT = 175.0
    return (
        HEIGHT,
        RADIUS,
    )


@app.cell
def _(HEIGHT, RADIUS):
    _body = scad.make_cylinder_rsolid(radius=RADIUS, height=HEIGHT)
    round_part = scad.make_part_rpart(scad.notebook_id(), _body)
    return (round_part,)


if __name__ == "__main__":
    app.run()
