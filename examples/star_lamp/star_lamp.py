# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "star-lamp"
# revision = "1.0.0"
# ///
"""Desktop lamp study. A fixed base supports an upright and a five-point shade."""

import marimo

__generated_with = "0.25.2"
app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 星灯尺寸 ----
    BASE_D = scad.var("base_d", 120.0, unit="mm", comment="底座直径")
    SHADE_D = scad.var("shade_d", 156.0, unit="mm", comment="灯罩外接圆直径")
    STEM_H = scad.var("stem_h", 175.0, unit="mm", comment="支杆高度")
    BUTTON_D = scad.var("button_d", 18.0, unit="mm", comment="按钮直径")
    return BASE_D, BUTTON_D, SHADE_D, STEM_H


@app.cell
def _(BASE_D, BUTTON_D, SHADE_D, STEM_H):
    if not 45 <= float(SHADE_D) / 2 < float(STEM_H) - 18:
        raise ValueError("Adjust the shade diameter to clear the base")
    base = scad.use("base.py", BASE_D=float(BASE_D), BUTTON_D=float(BUTTON_D))
    button = scad.use(
        "round_part.py", id="button", RADIUS=float(BUTTON_D) / 2, HEIGHT=6.0
    )
    stem = scad.use("round_part.py", id="stem", RADIUS=6.0, HEIGHT=float(STEM_H))
    shade = scad.use("shade.py", DIAMETER=float(SHADE_D))
    return base, button, shade, stem


@app.cell
def _(STEM_H, base, button, shade, stem):
    _assembly = scad.make_assembly_rassembly("star-lamp")
    for _id, _part, _xyz in (
        ("base", base, (0.0, 0.0, 0.0)),
        ("stem", stem, (0.0, 6.0, 12.0)),
        ("shade", shade, (0.0, 0.0, float(STEM_H) + 4.0)),
        ("button", button, (0.0, -30.0, 8.0)),
    ):
        _assembly = scad.add_component_rassembly(
            _assembly, _part, _id, scad.make_placement_rplacement(_xyz)
        )
    star_lamp = scad.ground_component_rassembly(_assembly, "base")
    return


@app.cell(hide_code=True)
def _():
    # ---- selection ----
    # solid (of base, node node/star-lamp/base)
    selected_solid = scad.ql.solids().where(scad.ql.and_(
        scad.ql.prop("geom.volume", ">=", 133260.3737),
        scad.ql.prop("geom.volume", "<=", 135952.5025),
    )).exactly(1)
    selected_item = [selected_solid]
    return


if __name__ == "__main__":
    app.run()
