# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "conveyor-shaft-assembly"
# revision = "1.0.0"
# tolerance_profile = "simplecad-default"
# kind = "assembly"
# ///
import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: placement ----
    SEAT_X = scad.var("seat_x", 80.0, unit="mm")  # ui: slider(40, 105, step=0.5, unit='mm', label="Seat centre X")
    AXIS_Z = scad.var("axis_z", 36.5, unit="mm")  # ui: slider(20, 60, step=0.5, unit='mm', label="Shaft axis height")
    assert SEAT_X > 0.0
    return AXIS_Z, SEAT_X


@app.cell
def _():
    shaft = scad.use("parts/shaft.py")
    return (shaft,)


@app.cell
def _():
    housing = scad.use("parts/housing.py")
    return (housing,)


@app.cell
def _():
    sleeve = scad.use("parts/sleeve.py")
    return (sleeve,)


@app.cell
def _(AXIS_Z, SEAT_X, housing, shaft, sleeve):
    # ---- feature: assembly-layout (build) ----
    # Five independent part instances in the product frame (mm):
    #   shaft on the X axis at Y=0, Z=AXIS_Z; two seats at X=+-SEAT_X;
    #   sleeves coaxial with the shaft, axially centered on their housing ring seat.
    _asm = scad.make_assembly_rassembly(
        scad.notebook_id(), name="Conveyor shaft with two pillow-block seats"
    )
    _asm = scad.add_component_rassembly(
        _asm,
        shaft,
        "shaft",
        scad.identity_placement_rplacement(),
        name="Transfer shaft",
    )
    _asm = scad.add_component_rassembly(
        _asm,
        housing,
        "housing_left",
        scad.make_placement_rplacement(origin=(float(0.0 - SEAT_X), 0.0, 0.0)),
        name="Pillow-block housing, left",
    )
    _asm = scad.add_component_rassembly(
        _asm,
        housing,
        "housing_right",
        scad.make_placement_rplacement(origin=(float(SEAT_X), 0.0, 0.0)),
        name="Pillow-block housing, right",
    )
    _asm = scad.add_component_rassembly(
        _asm,
        sleeve,
        "sleeve_left",
        scad.make_placement_rplacement(origin=(float(0.0 - SEAT_X), 0.0, float(AXIS_Z))),
        name="Bearing sleeve, left",
    )
    _asm = scad.add_component_rassembly(
        _asm,
        sleeve,
        "sleeve_right",
        scad.make_placement_rplacement(origin=(float(SEAT_X), 0.0, float(AXIS_Z))),
        name="Bearing sleeve, right",
    )
    # Both housings are bolted to the machine base frame, so both are grounded;
    # the shaft and sleeves carry their authored rest placements.
    _asm = scad.ground_component_rassembly(_asm, "housing_left")
    _asm = scad.ground_component_rassembly(_asm, "housing_right")
    conveyor_shaft_assembly = _asm
    return (conveyor_shaft_assembly,)


if __name__ == "__main__":
    app.run()
