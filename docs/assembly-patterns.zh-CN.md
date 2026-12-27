# 复用零件与定位装配实例

同形零件只建一次。给每个实例单独的标识和位姿，保留共同的零件定义。下列四个函数都返回新的 `Assembly`，调用后要保存返回值。长度单位为 mm，角度单位为度。所有位姿相对于父装配，与草图工作平面无关。

## 从一份定义生成两个支座

```python
import simplecadapi as scad

seat = scad.make_part_rpart("support", scad.make_box_rsolid(38, 140, 13))
pair = scad.make_assembly_rassembly("pair")
pair = scad.add_linear_pattern(pair, seat, "seat", 2, 200, axis="X", centered=True)
assert pair.get_component("seat_1").placement.origin == (-100, 0, 0)
assert pair.get_component("seat_2").placement.origin == (100, 0, 0)
```

在多文件 Notebook 中可把 `seat` 换成一次 `scad.use("support.py")` 的结果，文件路径相对于调用它的 Notebook。同形子装配同样适用。调整间距时改变 `spacing`，重新生成装配即可。不要为每个位置用不同的几何参数加载同一个定义标识。

## 阵列、贴合和移动

| 函数 | 位置与方向 |
| --- | --- |
| `add_linear_pattern(a, item, prefix, count, spacing, *, axis="X", frame=None, centered=False)` | 沿局部 X、Y、Z 或任意非零方向等距放置。默认从局部原点开始，`centered=True` 时中点对准原点。间距为相邻实例原点的距离，方向保持一致。 |
| `add_circular_pattern(a, item, prefix, count, radius, *, frame=None, start_degrees=0, rotate=True)` | 绕局部 +Z 均布整圈，从局部 +X 朝 +Y 量角。默认每个实例的 X 轴沿径向朝外，`rotate=False` 保持所有实例朝向相同。 |
| `mate_component(a, item, component_id, target, *, source=None, gap=0, opposed=False)` | 源基准与目标基准的 Z 轴同轴。源基准可用零件局部位姿或连接器名称，默认取零件原点。目标基准可用父装配内的位姿或已有实例的连接器引用。两端面均以外法线为 +Z 时设置 `opposed=True`，间隙沿目标 +Z 测量。 |
| `move_components(a, component_ids, offset)` | 用父装配内的位移向量平移指定的直属实例，朝向及组内相对位置不变。选中子装配时其下的所有零件随动。 |

两种阵列都从 `prefix_1` 开始编号。通过 `frame=scad.Placement(origin, x_axis, y_axis)` 指定局部坐标系，默认采用父装配坐标系。数量应为正整数，间距和半径为正数，贴合间隙不得小于零。

### 销组随安装盘移动

```python
import simplecadapi as scad

disc = scad.make_part_rpart("disc", scad.make_cylinder_rsolid(33.5, 11))
pin = scad.make_part_rpart("pin", scad.make_cylinder_rsolid(2.5, 6))
a = scad.make_assembly_rassembly("stage")
a = scad.mate_component(a, disc, "plate", scad.Placement((0, 0, 72)))
a = scad.add_circular_pattern(a, pin, "pin", 6, 27.5, frame=scad.Placement((0, 0, 83)))
moved = scad.move_components(a, ["plate", *(f"pin_{i}" for i in range(1, 7))], (0, 0, 40))
assert moved.get_component("pin_1").placement.origin == (27.5, 0, 123)
```

这些操作计算静态位姿。端面贴合依赖调用者选定的基准，复杂配合仍需检查实际几何干涉。有持久约束的装配还需重新求解并复核位置。

## 复验

在项目环境运行 `python -m pytest -q test/test_assembly_patterns.py`。测试覆盖 Notebook 复建与 STEP 重开、旋转参考系、连接器贴合、成组平移、图重放和非法输入。
