# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "gantry-bed"
# revision = "1.0.0"
# ///
"""工业龙门工作站 - 床身子装配（底板、台面、双立柱、木托盘、工件、螺栓）。

布局约定（全局 mm）：龙门立柱与横梁坐在底板上、沿 +Y 偏移 300；
工件随托盘放在台面上、位于滑枕腕爪正下方。
"""

import marimo

app = marimo.App()

with app.setup:
    import simplecadapi as scad


@app.cell
def _():
    # ---- params: 床身布局 ----
    # ui: slider(0,400,10,unit='mm')
    GANTRY_Y = scad.var("bed_gantry_y", 300.0, unit="mm", comment="龙门中心 Y 偏移")
    # ui: slider(-260,260,10,unit='mm')
    PICK_Y = scad.var("bed_pick_y", -131.0, unit="mm", comment="取件工位 Y")
    return GANTRY_Y, PICK_Y


@app.cell
def _(GANTRY_Y, PICK_Y):
    base_plate = scad.use("parts/base_plate.py")
    table_plate = scad.use("parts/table_plate.py")
    column = scad.use("parts/column.py")
    pallet = scad.use("parts/pallet.py")
    workpiece = scad.use("parts/workpiece.py")
    bolt = scad.use("parts/bolt.py")
    _gy = float(GANTRY_Y)
    _py = float(PICK_Y)
    _items = [
        ("base-plate", base_plate, (0.0, 0.0, 0.0)),
        ("table-plate", table_plate, (0.0, 0.0, 60.0)),
        ("column-left", column, (-700.0, _gy, 60.0)),
        ("column-right", column, (700.0, _gy, 60.0)),
        ("pallet", pallet, (0.0, _py, 100.0)),
        ("workpiece", workpiece, (0.0, _py, 145.0)),
    ]
    _n = 0
    for _sx in (-1.0, 1.0):
        for _sy in (-1.0, 1.0):
            _n += 1
            _items.append((f"bolt-base-{_n}", bolt, (_sx * 650.0, _sy * 380.0, 60.0)))
    _m = 0
    for _sx in (-1.0, 1.0):
        for _dx in (-85.0, 85.0):
            for _dy in (-110.0, 110.0):
                _m += 1
                _items.append(
                    (f"bolt-foot-{_m}", bolt, (_sx * 700.0 + _dx, _gy + _dy, 100.0))
                )
    _k = 0
    for _sx in (-1.0, 1.0):
        for _sy in (-1.0, 1.0):
            _k += 1
            _items.append((f"bolt-table-{_k}", bolt, (_sx * 400.0, _sy * 220.0, 100.0)))
    _asm = scad.make_assembly_rassembly("gantry-bed")
    for _cid, _part, _xyz in _items:
        _asm = scad.add_component_rassembly(
            _asm, _part, _cid, scad.make_placement_rplacement(_xyz)
        )
    bed = scad.ground_component_rassembly(_asm, "base-plate")
    return (bed,)


if __name__ == "__main__":
    app.run()
