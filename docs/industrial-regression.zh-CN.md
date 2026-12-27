# 工业装配离线回归

这组测试复用三段图册改写的初建任务和三段同会话修改要求。固定回复提供手写的 SCA Notebook 和工具调用，通过 `DirectChat` 运行文件工具、几何建模和验收。无需 API 密钥，不调用外部模型。结果只衡量系统处理这些固定输入的能力，无法据此推算真实模型的首轮成功率、Token 开销或响应时间。

## 运行

从仓库根目录使用已安装开发依赖的 Python 环境。以下命令适用于 Windows PowerShell。

```powershell
$env:PYTHONPATH = "$PWD/src;$PWD;$PWD/test"
.venv/Scripts/python.exe -m pytest -q test/test_industrial_regression.py
```

默认运行三项快速解析测试，跳过九项真实建模测试。启用真实建模时共运行 12 项测试，涉及 12 轮建模，其中 9 轮应当生成正确几何，3 轮必须因预设的几何错误失败。

### 禁网 Docker 验证

使用当前检出的 SDK 与验收器构建 `sca-agent-worker:local` 镜像。构建阶段可能需要获取依赖，后续测试使用禁网容器。SDK 或验收器变更后要重新构建镜像。

```powershell
.venv/Scripts/python.exe tools/model-worker/build.py
$env:SCA_TEST_DOCKER = "1"
.venv/Scripts/python.exe -m pytest -q test/test_industrial_regression.py --tb=short
```

Docker 测试从验收记录读取正式快照，核对 STEP 文件摘要，再重开同一文件。每组修改使用首轮的同一会话，要求源码版本发生变化。三种错误样件均不得被提升为已交付 STEP。

### 复测调试失败后的交付与追问

启用上述 Docker 环境后，以下测试会用固定回复和真实 SCA 建模重现六个恢复场景。

```powershell
.venv/Scripts/python.exe -m pytest -q test/test_industrial_recovery.py --tb=short
```

| 场景 | 首轮 | 重新进入同会话后 |
|---|---|---|
| BNF 丝杠 | 独立试验 probe.py 后交付 8 件，试验脚本未进入源码快照 | 螺母和 6 个销沿 Z 进给 40 mm，丝杠不动 |
| UCP 输送轴 | 通过后改槽，只检查座体，达到请求上限 | 从 5 件快照继续，两座及轴套各外移 20 mm，轴不动 |
| HSR 双导轨 | 通过后写入无效运动目标，达到请求上限 | 从 23 件快照继续，台面、4 滑块和 16 根销沿 X 平移 40 mm，两导轨不动 |

后两组的首轮仍应标记失败。测试核对中间快照、正式交付、修改前后六个 STEP 的逐件几何和改动后的零件位移。详情见[恢复说明](isolated-drafts.zh-CN.md)。

另外两个用例从只有临时试件的失败草稿开始，均在追问的第 32 次请求首次运行整机。丝杠仍在初始位置时必须拒绝交付，再次“继续”修正后复核 8 件。工作台已按要求移动时必须当轮交付，核对 23 件和移除临时文件后的源码摘要。可用 `-k failed_initial_draft` 单独运行这两个用例。

第六个用例 `-k early_whole_run` 用第 7 次回复写入并运行偏移 10 mm 的双导轨工作台。验收必须指出台面中心偏差。第 8 次回复修复后重跑，检查交付源码和 23 件 STEP。测试固定了工具选择，验证提前试跑后的修复路径，不能用来计算真实模型成功率。

### 本地验证固定测试代码

没有 Docker 镜像时，可在本机运行仓库内的受控测试脚本。本地模式通过项目的几何检查工具另行从同一源码导出 STEP。该模式不验证 Docker 隔离及正式快照的提升过程。两个开关同时启用时优先运行 Docker。

```powershell
$env:SCA_TEST_DOCKER = "0"
$env:SCA_TEST_INDUSTRIAL = "1"
.venv/Scripts/python.exe -m pytest -q test/test_industrial_regression.py --tb=short
```

如只排查某个案例，可在 pytest 命令后加 `-k bnf`、`-k ucp` 或 `-k hsr`。两个环境变量均设为 `"0"` 后恢复快速测试模式。

## 验收矩阵

| 案例 | 初建 | 追问 | 等价措辞 | 无干涉的错件 |
| --- | --- | --- | --- | --- |
| BNF | 丝杠、螺母、六根销，共 8 件 | 丝杠固定，螺母与销沿 +Z 平移 40 mm | 安装盘改写为法兰，孔心半径 27.5 改为分布圆直径 55 | 少一根销，检测到 7 件 |
| UCP | 双支点输送轴，共 5 件 | 两座间距从 160 改为 200 mm，轴套跟随 | 内外半径改写为内外径 | 座距改错为 100 mm |
| HSR | 双导轨、四滑块、台面、16 根头销，共 23 件 | 轨道固定，另外 21 件沿 +X 平移 40 mm | 台面改写为顶板，中点改写为中心 | 初始台面中心 X 从 0 偏至 10 mm |

- [固定输入与建模模板](../test/industrial_cases.py) 保留原始提示词。每个错件只改变主装配脚本的一处参数或实例数量。BNF 追问按静态末态验收。
- [流程断言](../test/test_industrial_regression.py) 要求同义词仍进入整机流程。错件必须有明确的失败特征、实测值和目标值，同时实际干涉检查通过。语法错误、超时或容器失败均不能代替几何检出。
- [独立实测](../test/industrial_oracle.py) 直接在世界坐标中构造预期实体，逐个匹配 STEP 内的实体。这三组样件的包围盒互不相同，每一个实测实体只允许使用一次。每个包围盒坐标最大偏差为 0.01 mm，两方向布尔差体积之和不得超过 0.001 mm³。该项补充系统目前未覆盖的形状细节。

## 本次验证结果

使用包含新版验收程序的 `sca-agent-worker:local` 镜像运行完整套件，12 项全部通过。初建和同义表述各执行一次，两个版本的几何实测数量相同。下表按每次运行记录检查项数，包含干涉项。

| 案例 | 初建和同义表述各自的检查 | 追问检查 | 错件的实测结果 |
| --- | --- | --- | --- |
| BNF | 29 项几何，7 项干涉 | 8 件位置，7 项干涉 | 7 件，要求 8 件 |
| UCP | 13 项几何，6 项干涉 | 5 件位置，6 项干涉 | 座体和轴套间距 100 mm，要求 160 mm |
| HSR | 61 项几何，40 项干涉 | 23 件位置，40 项干涉 | 台面及四个滑块沿 X 多移 10 mm |

所有正确初建任务均报告 `coverage.status = partial`，未实测的形状细节由本测试独立重开 STEP 核对。三个错误版本的干涉项全部通过，几何检查均拒绝交付。修改前的同三种错件在 `5f45b749` 上均只检查干涉并被放行。

## 图册来源与简化

[THK BNF 产品图](https://www.thk.com/us/en/products/ball_screw/unfinished_shaft_end/bnf/bnf/)与[尺寸表](https://tech.thk.com/en/products/pdf/en_a15_102.pdf#page=111)提供螺母外形、导程和孔阵参考。[Timken UCP205 安装图](https://cad.timken.com/item/u-series---pillow-block-mounted-bearings--ucp-200-/ucp-pillow-block-units/ucp205)与[SKF UCP 205](https://www.skf.com/group/products/mounted-bearings/ball-bearing-units/pillow-block-ball-bearing-units/productid-UCP%20205)用于参考轴线高度与安装尺寸。[THK HSR 产品图](https://www.thk.com/us/en/products/lm_guide/full_ball/hsr/)与[尺寸表](https://tech.thk.com/en/products/pdf/en_a01_180.pdf#page=13)提供滑块外形和孔距参考。示例采用光轴、简化轴套、矩形轨道和自定的装配间距，省略螺纹、滚道及装饰特征，仅用于软件测试。
