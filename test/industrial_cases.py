"""Fixed text and authored notebooks for the industrial regression tests."""

from test_notebook_runtime import cell, notebook_text

PREFIX = "从空项目用 SimpleCADAPI 做参数化装配体，实际运行整机并检查装配干涉。单位 mm。"
SUFFIX = "各实例独立，不做螺纹、滚道、倒角、装饰或其它零件。"
PROMPTS = {
    "bnf": (
        PREFIX
        + (
            "参考 THK BNF 2005-5，做竖直丝杠、带安装盘的螺母和六个沉入式圆头销。"
            "所有轴线平行 Z。"
            "丝杠以原点为底面中心，半径10，长240。"
            "螺母为同轴单件，底端 Z=72，长56，筒身半径22，底端并一个半径33.5厚11的圆盘。"
            "全长轴孔半径10.2。"
            "盘上从 +X 起每60度一个台阶孔，孔心半径27.5，小孔半径2.75贯穿盘，大孔半径4.75由盘底向上沉入5.5。"
            "每孔放一体销，头半径4.5、厚5，头顶贴沉孔台阶，销杆半径2.5，从台阶延伸至盘顶。"
            "共8件。"
        )
        + SUFFIX,
        "丝杠不动，螺母沿 +Z 进给8圈对应的距离，导程5 mm。六个销随螺母同步平移，保留尺寸。重新运行整机并检查装配干涉。",
    ),
    "ucp": (
        PREFIX
        + (
            "参考 SKF UCP 205 的双支点输送轴。"
            "轴沿 X，轴线 Y=0、Z=36.5。"
            "实心轴半径12.4，X 从−130到130。"
            "两座中心 X=±80，各由一件座体及一件轴套组成。"
            "每个座体将 38×140×13 的长方形底脚（按 XYZ，底面 Z=0）与沿 X 的环座并为一体，环座宽23，外半径34，内半径23，轴线同上，二者平面中点重合。"
            "底脚在局部 X=0、Y=±52.5 各开一条竖直通槽，槽沿 Y 总长18，宽14，两端半圆。"
            "各轴套沿 X 宽34，内半径12.5、外半径22.8，轴向与环座居中。"
            "共5件。"
        )
        + SUFFIX,
        "轴不变，两座间距从160改为200，关于 X=0 对称。两轴套跟随各自座体，安装槽和其余尺寸不变。重新运行并检查装配干涉。",
    ),
    "hsr": (
        PREFIX
        + (
            "参考 THK HSR25A 做双导轨四滑块工作台，含16个头销，共23件。"
            "两条实心矩形导轨长360沿 X、宽23、高22，底面 Z=0，长向中点 X=0，Y=±60。"
            "每轨沿中线从 X=−150 到150每60开一个半径3.5竖直通孔，顶面沉孔半径5.5深9。"
            "每条轨上有两个滑块，初始中点 X=±65，Y 对齐导轨。"
            "每滑块长83.1、宽70、Z=6至36，底面开沿 X 贯通全长的居中直槽，槽宽23.4深16.2。"
            "每块在局部 X=±22.5、Y=±28.5 组合处开四个半径4.5竖直通孔。"
            "共用承载台面长240宽210，XY 中点为原点，Z=36至46，开16个同轴同半径通孔。"
            "每孔一根一体头销，杆半径4、Z=6.5至46，头半径6、Z=46至51。"
        )
        + SUFFIX,
        "两导轨保持不动，台面连同四滑块及16根头销一起沿 +X 平移40 mm，原孔位相对各自零件不变。总件数不变。重新运行并检查装配干涉。",
    ),
}

ALTERNATES = {
    "bnf": PROMPTS["bnf"][0]
    .replace("带安装盘", "带法兰")
    .replace("孔心半径27.5", "分布圆直径55"),
    "ucp": PROMPTS["ucp"][0].replace("内半径12.5、外半径22.8", "内径25、外径45.6"),
    "hsr": PROMPTS["hsr"][0].replace("台面", "顶板").replace("长向中点", "长向中心"),
}

# Each edit or fault changes exactly one line of the assembly notebook.
EDITS = {
    "bnf": ("Z = 72.0", "Z = 112.0"),
    "ucp": ("S = 160.0", "S = 200.0"),
    "hsr": ("X = 0.0", "X = 40.0"),
}
FAULTS = {
    "bnf": ("range(6)", "range(5)"),
    "ucp": ("S = 160.0", "S = 100.0"),
    "hsr": ("X = 0.0", "X = 10.0"),
}


# Build each reusable part in its own local coordinate system.
_PARTS = {
    "bnf": {
        "shaft": "_body = scad.make_cylinder_rsolid(10, 240)",
        "nut": """
_blank = scad.union(scad.make_cylinder_rsolid(22, 56), scad.make_cylinder_rsolid(33.5, 11))
_cuts = [scad.make_cylinder_rsolid(10.2, 58, bottom_face_center=(0, 0, -1))]
for _j in range(6):
    _a = _j * math.pi / 3
    _p = (27.5 * math.cos(_a), 27.5 * math.sin(_a), -1)
    _cuts.append(scad.make_cylinder_rsolid(2.75, 14, bottom_face_center=_p))
    _cuts.append(scad.make_cylinder_rsolid(4.75, 6.5, bottom_face_center=_p))
_body = scad.cut_rsolid(_blank, _cuts)
""",
        "pin": """
_body = scad.union(scad.make_cylinder_rsolid(4.5, 5), scad.make_cylinder_rsolid(2.5, 10.5))
""",
    },
    "ucp": {
        "housing": """
_body = scad.union(
    scad.make_box_rsolid(38, 140, 13),
    scad.make_cylinder_rsolid(34, 23, bottom_face_center=(-11.5, 0, 36.5), axis=(1, 0, 0)),
)
_hole = scad.make_cylinder_rsolid(23, 42, bottom_face_center=(-21, 0, 36.5), axis=(1, 0, 0))
_body = scad.cut_rsolid(_body, [_hole])
for _y in (-52.5, 52.5):
    _slot = scad.make_box_rsolid(14, 4, 16, bottom_face_center=(0, _y, -1))
    _body = scad.cut_rsolid(_body, [_slot])
    for _d in (-2, 2):
        _end = scad.make_cylinder_rsolid(7, 16, bottom_face_center=(0, _y + _d, -1))
        _body = scad.cut_rsolid(_body, [_end])
""",
        "sleeve": """
_outer = scad.make_cylinder_rsolid(22.8, 34, bottom_face_center=(-17, 0, 36.5), axis=(1, 0, 0))
_bore = scad.make_cylinder_rsolid(12.5, 36, bottom_face_center=(-18, 0, 36.5), axis=(1, 0, 0))
_body = scad.cut_rsolid(_outer, [_bore])
""",
        "axle": """
_body = scad.make_cylinder_rsolid(12.4, 260, bottom_face_center=(-130, 0, 36.5), axis=(1, 0, 0))
""",
    },
    "hsr": {
        "rail": """
_body = scad.make_box_rsolid(360, 23, 22)
for _x in range(-150, 151, 60):
    _hole = scad.make_cylinder_rsolid(3.5, 24, bottom_face_center=(_x, 0, -1))
    _recess = scad.make_cylinder_rsolid(5.5, 10, bottom_face_center=(_x, 0, 13))
    _body = scad.cut_rsolid(scad.cut_rsolid(_body, [_hole]), [_recess])
""",
        "block": """
_slot = scad.make_box_rsolid(85, 23.4, 17.2, bottom_face_center=(0, 0, -1))
_body = scad.cut_rsolid(scad.make_box_rsolid(83.1, 70, 30), [_slot])
_holes = [
    scad.make_cylinder_rsolid(4.5, 32, bottom_face_center=(_a, _b, -1))
    for _a in (-22.5, 22.5) for _b in (-28.5, 28.5)
]
_body = scad.cut_rsolid(_body, _holes)
""",
        "cap": """
_holes = [
    scad.make_cylinder_rsolid(4.5, 12, bottom_face_center=(_x + _a, _y + _b, -1))
    for _x in (-65, 65) for _y in (-60, 60)
    for _a in (-22.5, 22.5) for _b in (-28.5, 28.5)
]
_body = scad.cut_rsolid(scad.make_box_rsolid(240, 210, 10), _holes)
""",
        "pin": """
_body = scad.union(
    scad.make_cylinder_rsolid(4, 40),
    scad.make_cylinder_rsolid(6, 5, bottom_face_center=(0, 0, 39.5)),
)
""",
    },
}

_INSTANCES = {
    "bnf": """
_pin = scad.use("pin.py")
_items = [
    ("shaft", scad.use("shaft.py"), (0, 0, 0)),
    ("nut", scad.use("nut.py"), (0, 0, Z)),
]
for _i in range(6):
    _a = _i * math.pi / 3
    _p = (27.5 * math.cos(_a), 27.5 * math.sin(_a), Z + 0.5)
    _items.append((f"pin-{_i}", _pin, _p))
""",
    "ucp": """
_items = [("axle", scad.use("axle.py"), (0, 0, 0))]
_housing = scad.use("housing.py")
_sleeve = scad.use("sleeve.py")
for _i, _x in enumerate((-S / 2, S / 2)):
    _items.append((f"housing-{_i}", _housing, (_x, 0, 0)))
    _items.append((f"sleeve-{_i}", _sleeve, (_x, 0, 0)))
""",
    "hsr": """
_rail = scad.use("rail.py")
_pin = scad.use("pin.py")
_block = scad.use("block.py")
_items = [
    ("left", _rail, (0, -60, 0)),
    ("right", _rail, (0, 60, 0)),
    ("cap", scad.use("cap.py"), (X, 0, 36)),
]
for _x in (-65, 65):
    for _y in (-60, 60):
        _items.append((f"block-{len(_items)}", _block, (X + _x, _y, 6)))
        for _a in (-22.5, 22.5):
            for _b in (-28.5, 28.5):
                _p = (X + _x + _a, _y + _b, 6.5)
                _items.append((f"pin-{len(_items)}", _pin, _p))
""",
}

_ASSEMBLE = """
product = scad.make_assembly_rassembly(scad.notebook_id())
for _key, _part, _xyz in _items:
    _pose = scad.make_placement_rplacement(origin=_xyz)
    product = scad.add_component_rassembly(product, _part, _key, _pose)
product = scad.ground_component_rassembly(product, _items[0][0])
"""


def notebooks(case, *, faulty=False):
    """Return fresh input files. The failure variant mutates only main.py."""
    setup = "import simplecadapi as scad\n    import math"
    sources = {}
    for name, body in _PARTS[case].items():
        sources[f"{name}.py"] = notebook_text(
            cell(
                body + "\nproduct = scad.make_part_rpart(scad.notebook_id(), _body)",
                returns="product",
            ),
            table=f'id = "{name}"',
            setup=setup,
        )
    dimension = EDITS[case][0]
    variable = dimension.split()[0]
    main = notebook_text(
        cell(dimension, returns=variable),
        cell(_INSTANCES[case] + _ASSEMBLE, reads=variable, returns="product"),
        table=f'id = "{case}"',
        setup=setup,
    )
    if faulty:
        before, after = FAULTS[case]
        assert main.count(before) == 1
        main = main.replace(before, after)
    sources["main.py"] = main
    return sources
