# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "sleeve"
# revision = "1.0.0"
# tolerance_profile = "simplecad-default"
# kind = "part"
# ///
import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: sleeve ----
    SLEEVE_BORE_RADIUS = scad.var("sleeve_bore_radius", 12.5, unit="mm")  # ui: slider(5, 25, step=0.1, unit='mm', label="Sleeve bore radius")
    SLEEVE_OUTER_RADIUS = scad.var("sleeve_outer_radius", 22.8, unit="mm")  # ui: slider(15, 40, step=0.1, unit='mm', label="Sleeve outer radius")
    SLEEVE_LENGTH = scad.var("sleeve_length", 34.0, unit="mm")  # ui: slider(20, 60, step=0.5, unit='mm', label="Sleeve axial width")
    BORE_OVERSHOOT = 1.0  # boolean cut margin, not a design dimension
    assert SLEEVE_OUTER_RADIUS > SLEEVE_BORE_RADIUS
    return BORE_OVERSHOOT, SLEEVE_BORE_RADIUS, SLEEVE_LENGTH, SLEEVE_OUTER_RADIUS


@app.cell
def _(SLEEVE_LENGTH, SLEEVE_OUTER_RADIUS):
    # ---- feature: sleeve-body (build, profile=geometry) ----
    # Plain cylindrical sleeve blank along +X, centered on the local origin (local axis = X).
    sleeve_body = scad.make_cylinder_rsolid(
        radius=SLEEVE_OUTER_RADIUS,
        height=SLEEVE_LENGTH,
        bottom_face_center=(0.0 - SLEEVE_LENGTH / 2.0, 0.0, 0.0),
        axis=(1.0, 0.0, 0.0),
    )
    return (sleeve_body,)


@app.cell
def _(BORE_OVERSHOOT, SLEEVE_BORE_RADIUS, SLEEVE_LENGTH, sleeve_body):
    # ---- feature: sleeve-bore (subtract, profile=geometry) ----
    _bore_tool = scad.make_cylinder_rsolid(
        radius=SLEEVE_BORE_RADIUS,
        height=SLEEVE_LENGTH + 2.0 * BORE_OVERSHOOT,
        bottom_face_center=(0.0 - SLEEVE_LENGTH / 2.0 - BORE_OVERSHOOT, 0.0, 0.0),
        axis=(1.0, 0.0, 0.0),
    )
    sleeve_bore = scad.cut_rsolid(sleeve_body, _bore_tool)
    return (sleeve_bore,)


@app.cell
def _(sleeve_bore):
    sleeve = scad.make_part_rpart(part_id=scad.notebook_id(), body=sleeve_bore)
    return (sleeve,)


@app.cell
def _(SLEEVE_BORE_RADIUS, SLEEVE_LENGTH, SLEEVE_OUTER_RADIUS, sleeve_bore):
    import math

    _vol = float(sleeve_bore.get_volume())
    _expected = (
        math.pi
        * (float(SLEEVE_OUTER_RADIUS) ** 2 - float(SLEEVE_BORE_RADIUS) ** 2)
        * float(SLEEVE_LENGTH)
    )
    assert abs(_vol - _expected) < 1e-3 * _expected, (_vol, _expected)
    print("PASS", "sleeve.volume", f"{_vol:.2f} mm3 == analytic {_expected:.2f} mm3")
    return


if __name__ == "__main__":
    app.run()
