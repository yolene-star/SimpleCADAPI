# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "shaft"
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
    # ---- params: shaft ----
    SHAFT_RADIUS = scad.var("shaft_radius", 12.4, unit="mm")  # ui: slider(5, 25, step=0.1, unit='mm', label="Shaft radius")
    SHAFT_LENGTH = scad.var("shaft_length", 260.0, unit="mm")  # ui: slider(180, 400, step=1, unit='mm', label="Shaft length")
    AXIS_Z = scad.var("axis_z", 36.5, unit="mm")  # ui: slider(20, 60, step=0.5, unit='mm', label="Shaft axis height (product frame)")
    return AXIS_Z, SHAFT_LENGTH, SHAFT_RADIUS


@app.cell
def _(AXIS_Z, SHAFT_LENGTH, SHAFT_RADIUS):
    # ---- feature: shaft-body (build, profile=geometry) ----
    # Solid shaft, plain cylinder along +X, centered on X=0, axis at Y=0, Z=AXIS_Z.
    shaft_body = scad.make_cylinder_rsolid(
        radius=SHAFT_RADIUS,
        height=SHAFT_LENGTH,
        bottom_face_center=(0.0 - SHAFT_LENGTH / 2.0, 0.0, AXIS_Z),
        axis=(1.0, 0.0, 0.0),
    )
    return (shaft_body,)


@app.cell
def _(shaft_body):
    shaft = scad.make_part_rpart(part_id=scad.notebook_id(), body=shaft_body)
    return (shaft,)


@app.cell
def _(AXIS_Z, SHAFT_LENGTH, SHAFT_RADIUS, shaft_body):
    import math

    _vol = float(shaft_body.get_volume())
    _expected = math.pi * float(SHAFT_RADIUS) ** 2 * float(SHAFT_LENGTH)
    assert abs(_vol - _expected) < 1e-3 * _expected, (_vol, _expected)
    print("PASS", "shaft.volume", f"{_vol:.2f} mm3 == analytic {_expected:.2f} mm3")
    return


if __name__ == "__main__":
    app.run()
