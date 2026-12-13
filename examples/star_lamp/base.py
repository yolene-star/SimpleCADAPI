# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "base"
# revision = "1.0.0"
# ///

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    BASE_D = 120.0
    BUTTON_D = 18.0
    return (
        BASE_D,
        BUTTON_D,
    )


@app.cell
def _(BASE_D, BUTTON_D):
    _r = float(BUTTON_D) / 2
    if not (4 <= _r <= 14 and float(BASE_D) >= 100):
        raise ValueError(
            "Button diameter must be 8–28 mm and base diameter at least 100 mm"
        )
    _disc = scad.make_cylinder_rsolid(radius=float(BASE_D) / 2, height=12.0)
    _seat = scad.make_cylinder_rsolid(
        radius=_r + 0.4, height=5.0, bottom_face_center=(0.0, -30.0, 8.0)
    )
    base = scad.make_part_rpart("base", scad.cut_rsolid(_disc, _seat))
    return (base,)


if __name__ == "__main__":
    app.run()
