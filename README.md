# Project 3 · CAD 智能体工作台

在浏览器中用自然语言创建和修改参数化模型。工作台基于 [SimpleCADAPI](https://github.com/PhySpace/SimpleCADAPI)，把建模代码、三维预览、设计历史和几何验收放在同一项目里。完成安装后，可离线查看已有模型、改参和导出。

[36 秒工作台演示](docs/submission/plate-workbench.webm) · [77 秒建模演示](docs/submission/demonstration.webm) · [实验报告](docs/submission/README.md) · [法兰 STEP](docs/submission/flange/model.step)

![法兰盘修改前后的双视图对比](img/flange-comparison.png)

## 快速启动

在 Windows x64 上安装 uv、Node.js 24 和 npm。打开 PowerShell，进入仓库根目录。首次安装需要联网，以下命令会创建 Python 3.12 环境并构建本地工作台。

```powershell
uv venv --python 3.12
uv pip install "simplecadapi[editor]==2.3.0.post1" "marimo==0.25.2"
npm.cmd --prefix editor-web ci
npm.cmd --prefix editor-web run build
.\tools\sca-local.ps1 doctor
```

自检输出中应有 `"ok": true` 和 `"provider_contacted": false`。启动脚本加载仓库里的 Python 源码，使用匹配版本的 Windows 原生扩展。前端有改动时重新执行构建命令。详见[环境配置与排错](docs/design-history.zh-CN.md)。

### 离线体验一次改参和导出

已有上述环境时，从这里开始。无需 API 密钥或 Docker。

```powershell
.\tools\sca-local.ps1 edit examples\flange_plate\flange_plate.py
```

1. 预览出现八孔法兰后，点「历史」，将当前版本命名为「基准」。
2. 点「参数」，将法兰盘厚度 `FLANGE_T` 从 10 mm 调到 12 mm。等待模型更新，在「历史」中选中两个版本对比。
3. 点击「模型预览」顶栏「参数」和「历史」之间的下载图标，选择格式。直接导出无需命名版本。首次导出几何模型会重建并回读 STEP，请等校验完成。

| 下载格式 | 用途 |
| --- | --- |
| STEP | 在其他 CAD 工具中打开静态几何 |
| SimpleCAD（`.scadpkg`） | 保存原生模型包 |
| 参数化源码 ZIP | 保留可编辑的建模文件和已记录的依赖 |

工作台会写入当前工作区。需要保留原始示例时，先复制整个示例目录并打开副本。

### 其他演示

将启动命令中的文件路径替换为下列入口即可。装配需要同目录下的零件和参数文件。

| 示例 | 入口 | 可以检查的内容 |
| --- | --- | --- |
| 四杆机构 | [four_bar_linkage.py](examples/four_bar_linkage/four_bar_linkage.py) | 杆长、销轴配合与闭环装配 |
| 星星台灯 | [star_lamp.py](examples/star_lamp/star_lamp.py) | 零件选择、隐藏与爆炸视图 |
| 工业龙门架 | [main.py](examples/industrial_gantry/main.py) | 多级装配、运动关节与零件定位 |

## 用 DeepSeek 自主建模

模型调用会消耗 API 额度。建议使用空工作区，提示词、模型读取的文件和工具结果可能发送给模型服务。已有本地凭据可跳过第一条命令。首次保存时在终端隐藏输入，密钥存入 Windows 凭据管理器。

```powershell
.\.venv\Scripts\python.exe -I -S .\src\simplecadapi\editor\deepseek_credentials.py
New-Item -ItemType Directory -Force .\examples\workspace | Out-Null
.\tools\start-local-modeling.ps1 -Workspace examples\workspace
```

打开 [本地工作台](http://127.0.0.1:60735)，在 Agent 对话中尝试两轮建模。

> 做一块长 100 mm、宽 60 mm、厚 5 mm 的矩形板。四角各开一个直径 6 mm 的通孔，孔心距相邻两边各 10 mm。请运行并检查尺寸。

> 把板厚改成 8 mm，孔径改为 8 mm，保留原来的孔心位置。重新运行并核对四个孔。

默认模式会在本机执行生成的 Python 代码，仅用于可信项目。要隔离执行，启动 Docker Desktop 的 Linux 容器引擎，构建镜像后用以下命令启动。隔离模式的交付位置和恢复方式见[模型验收说明](docs/model-acceptance.zh-CN.md)。

```powershell
.\.venv\Scripts\python.exe tools\model-worker\build.py
.\tools\start-local-modeling.ps1 -Isolated -Workspace examples\workspace
```

## 验证与交付

完成快速启动中的安装步骤后，在项目根目录运行以下离线测试。每次使用新的临时目录，避免 Windows 上共用的 pytest 目录出现权限冲突。

```powershell
uv pip install pytest pytest-timeout httpx
$env:PYTHONPATH = "$PWD\src;$PWD;$PWD\test"
$testTemp = Join-Path $env:TEMP ("cad-tests-" + [guid]::NewGuid())
.\.venv\Scripts\python.exe -m pytest -q --basetemp="$testTemp" test/test_course_package.py test/test_course_cases.py test/test_history_api.py
npm.cmd --prefix editor-web test -- --maxWorkers=2
```

- [离线工业回归](docs/industrial-regression.zh-CN.md)使用固定回复验证建模和验收逻辑。真实模型的成功率、耗时、Token 与失败案例见[实验报告](docs/submission/README.md)。
- [三类作品索引](docs/evidence/cases.json)记录了修改前后的模型文件与校验值。提交材料保存在 `docs/submission/`，复核数据保存在 `docs/evidence/`。
- 在 Git 工作区执行 `.\.venv\Scripts\python.exe tools\package_course.py`，从 **当前已提交版本** 生成 `output/project3-<提交号>.zip`。打包会核对作品和实验文件，再回读校验归档。课程包不包含本地会话和密钥。

## 代码入口

| 目录 | 内容 |
| --- | --- |
| `src/simplecadapi/editor/` | 本地服务、Agent 工具、建模执行与恢复 |
| `src/simplecadapi/versioning/` | 版本快照、几何复验和交付 |
| `src/cpp/` · `editor-web/` | 原生几何内核与 React 工作台 |
| `docs/skill/` · `examples/` | 建模工作流及可运行示例 |
| `test/` · `tests/` · `tools/` | 回归用例、启动脚本与评测工具 |

本项目基于 [PhySpace/SimpleCADAPI](https://github.com/PhySpace/SimpleCADAPI) 开发，沿用 [Apache License 2.0](LICENSE)。
