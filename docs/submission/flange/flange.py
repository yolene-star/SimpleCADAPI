# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "marimo",
#     "simplecadapi",
# ]
#
# [tool.simplecadapi]
# id = "flange"
# revision = "r5"
# ///

import marimo

__generated_with = "0.9.0"
app = marimo.App()


@app.cell
def _():
    import math

    import marimo as mo
    import simplecadapi as scad

    return math, mo, scad


@app.cell
def _(math, scad):
    # ---- params: 法兰主体 ----
    outer_diameter = 100.0  # ui: slider(60,160,1,unit='mm')
    total_height = 30.0  # ui: slider(15,80,1,unit='mm')
    flange_thickness = 12.0  # ui: slider(5,30,0.5,unit='mm')
    boss_radius = 27.5  # ui: slider(15,45,0.5,unit='mm')
    bore_diameter = 30.0  # ui: slider(10,50,1,unit='mm')

    # ---- params: 螺栓通孔 ----
    hole_count = 8  # ui: slider(4,12,1)
    hole_diameter = 11.0  # ui: slider(5,18,0.5,unit='mm')
    pcd = 82.0  # ui: slider(60,96,0.5,unit='mm')

    hole_count_int = int(round(hole_count))
    boss_height = total_height - flange_thickness

    # 法兰盘：底面中心在原点，轴向 +Z
    flange_disc = scad.make_cylinder_rsolid(
        radius=outer_diameter / 2.0,
        height=flange_thickness,
        bottom_face_center=(0.0, 0.0, 0.0),
        axis=(0.0, 0.0, 1.0),
    )
    # 凸台：位于法兰盘上方，与法兰盘同轴
    boss = scad.make_cylinder_rsolid(
        radius=boss_radius,
        height=boss_height,
        bottom_face_center=(0.0, 0.0, flange_thickness),
        axis=(0.0, 0.0, 1.0),
    )
    blank = scad.union(flange_disc, boss)

    # 中心通孔与沿 PCD 均布的螺栓通孔（首孔沿 +X）
    cutters = [
        scad.make_cylinder_rsolid(
            radius=bore_diameter / 2.0,
            height=total_height + 2.0,
            bottom_face_center=(0.0, 0.0, -1.0),
            axis=(0.0, 0.0, 1.0),
        )
    ]
    pitch_radius = pcd / 2.0
    for index in range(hole_count_int):
        theta = 2.0 * math.pi * index / hole_count_int
        hx = pitch_radius * math.cos(theta)
        hy = pitch_radius * math.sin(theta)
        cutters.append(
            scad.make_cylinder_rsolid(
                radius=hole_diameter / 2.0,
                height=total_height + 2.0,
                bottom_face_center=(hx, hy, -1.0),
                axis=(0.0, 0.0, 1.0),
            )
        )

    flange_solid = scad.cut(blank, *cutters)
    flange_part = scad.make_part_rpart(
        part_id=scad.notebook_id(),
        body=flange_solid,
        name="法兰",
    )
    return flange_part


@app.cell
def _(flange_part, mo):
    mo.md(
        f"""
        ### 参数化法兰
        - 外径 Ø100 mm，总高 30 mm，法兰盘厚 12 mm（凸台高 18 mm）
        - 凸台半径 27.5 mm，中心通孔 Ø30 mm
        - 8 × Ø11 mm 通孔，PCD 82 mm，首孔沿 +X，45° 等角均布
        - 底面中心为原点，轴向 +Z

        当前零件：`{flange_part.part_id}`（{flange_part.name}）
        """
    )
    return


if __name__ == "__main__":
    app.run()
