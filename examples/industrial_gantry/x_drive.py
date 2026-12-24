# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-x-drive"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 横移驱动子装配（横梁、双导轨、横向滑台、电机、联轴器、丝杠、轴承支座）。

丝杠轴线位于横梁前立面之外（y=30, z=700），通过滑台前端悬臂下方的螺母座驱动，
不穿过横梁、也不穿过前方的升降滑枕。
"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 横移驱动布局 ----
    # ui: slider(0,400,10,unit='mm')
    GANTRY_Y = scad.var("xd_gantry_y", 300.0, unit="mm", comment="龙门中心 Y 偏移")
    # ui: slider(-40,120,5,unit='mm')
    SCREW_Y = scad.var("xd_screw_y", 30.0, unit="mm", comment="丝杠轴线 Y")
    # ui: slider(600,820,10,unit='mm')
    SCREW_Z = scad.var("xd_screw_z", 700.0, unit="mm", comment="丝杠轴线 Z")
    # ui: slider(325,420,1,unit='mm')
    ARM_Y = scad.var("xd_arm_y", 330.0, unit="mm", comment="悬臂前伸量 Y")
    return ARM_Y, GANTRY_Y, SCREW_Y, SCREW_Z


@app.cell
def _(ARM_Y, GANTRY_Y, SCREW_Y, SCREW_Z):
    beam = scad.use("parts/beam.py")
    rail = scad.use("parts/linear_rail.py")
    x_carriage = scad.use("parts/x_carriage.py", ARM_Y=float(ARM_Y))
    motor = scad.use("parts/motor.py")
    motor_mount = scad.use("parts/motor_mount.py")
    coupling = scad.use("parts/coupling.py")
    screw = scad.use("parts/ballscrew.py")
    bearing_block = scad.use("parts/bearing_block.py")
    bolt = scad.use("parts/bolt.py")
    _gy = float(GANTRY_Y)
    _sy = float(SCREW_Y)
    _sz = float(SCREW_Z)
    _face = _gy - 220.0
    _items = [
        ("beam", beam, (0.0, _gy, 560.0)),
        ("rail-front", rail, (0.0, _gy - 80.0, 740.0)),
        ("rail-rear", rail, (0.0, _gy + 80.0, 740.0)),
        ("carriage", x_carriage, (0.0, _gy, 770.0)),
        ("motor", motor, (-840.0, _sy, _sz)),
        ("motor-mount", motor_mount, (-820.0, _sy, _sz - 200.0)),
        ("coupling", coupling, (-800.0, _sy, _sz)),
        ("screw", screw, (-750.0, _sy, _sz)),
        ("bearing-block-left", bearing_block, (-690.0, _face, _sz - 150.0)),
        ("bearing-block-right", bearing_block, (690.0, _face, _sz - 150.0)),
    ]
    _b = 0
    for _sx in (-1.0, 1.0):
        for _dy in (-30.0, 30.0):
            _b += 1
            _items.append(
                (f"bolt-beam-{_b}", bolt, (_sx * 700.0, _gy + _dy, 740.0))
            )
    _asm = scad.make_assembly_rassembly("gantry-x-drive")
    for _cid, _part, _xyz in _items:
        _asm = scad.add_component_rassembly(
            _asm, _part, _cid, scad.make_placement_rplacement(_xyz)
        )
    x_drive = _asm
    return (x_drive,)


if __name__ == "__main__":
    app.run()
