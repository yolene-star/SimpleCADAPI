# 本地 Agent 建模验收

关联课程仓库 #12、#13、#14 和 #15。验收使用现有 run_model 工具和用户确认的参数。Agent 仍可自行选择工具，最多 32 轮。没有新增规划、自动续轮或断点恢复。

## 查看结果

工具记录中的 model_acceptance 区分三种结果。

| 状态 | 含义 |
| --- | --- |
| built | 入口已运行，实体有效，没有可供核对的具体检查项。 |
| checked | 工具记录中逐项列出的检查通过。未列出的要求仍需验证。 |
| failed | 未运行、运行失败、实测不符合要求、源码版本变化或入口未覆盖本轮修改。 |

会话流的 done 仅表示回复结束。普通问答无需构建模型。修改 Python 源码后，需运行包含这些改动的入口。中间零件可以用 component_only=true 单独试跑，不能据此认定整机通过。系统按工作区内非隐藏 Python 文件计算摘要，同一工作区的其他 Python 文件发生变化也会要求重验。上次有效运行记录包含本轮的入口和版本摘要，恢复源码请使用设计历史。

## 在隔离容器内运行 Agent 建模

在 Windows 上启动 Docker Desktop 的 Linux 容器引擎，使用本仓库的 Python 3.12 虚拟环境、uv 和 Docker CLI。在仓库根目录执行以下命令。首次构建需要联网获取官方 Python 镜像和 Linux x86_64 依赖。更新验收程序或 SDK 源码后重新构建镜像。

~~~powershell
.venv\Scripts\python.exe tools/model-worker/build.py
$base = Read-Host 'API base URL'
$model = Read-Host 'Model ID'
.\tools\start-local-modeling.ps1 -Isolated -Workspace examples\flange_plate -BaseUrl $base -Model $model
~~~

`-Isolated` 为本次启动设置 `SCA_AGENT_EXECUTION=docker`。运行时缺少镜像或 Docker 不可用会报错，不会回退到宿主执行。默认本地模式保留自动打开预览，使用子进程环境变量白名单，仍有当前用户的文件和网络权限，只用于可信代码。

隔离模式只覆盖本地直连 Agent 的建模工具。模型请求仍由宿主发出。首次使用会话时复制工作区内非隐藏 Python 源码，最多 1024 个文件、合计 16 MiB。避免在工作区放入敏感源码。不会复制编辑器参数覆盖、非 Python 资源、虚拟环境或缓存。后续轮次从本会话最近验收通过的版本继续。要读取最新的外部编辑，请新建会话。

每次运行通过标准输入传递源码和验收目标，不挂载宿主目录或 Docker 套接字。容器使用 UID 65534、只读根文件系统、独立临时空间和禁用外部网络的配置。限制为 2 个 CPU、3 GiB 内存、64 个进程或线程、512 MiB 临时空间、48 MiB 合并输出和 32 MiB STEP。单次容器执行上限 180 秒，超时后强制清理命名容器。失败和重试耗尽时保留此前验收成功的交付。

验收记录的 `directory` 指向工作区内 `.sca-editor/isolated/<会话摘要>/<任务ID>/`，`entry` 和 `step` 均相对于该目录。检查 STEP 可用 `step_sha256` 复核文件摘要。容器内会重开 STEP 并比对实体数、总体积和边界。隔离模式不会让编辑器在宿主上自动重新执行模型。手动打开源码、设计历史复验及交付 ZIP 复验仍会在宿主上执行 Python，仅用于可信文件。容器限制代码的访问范围，无法保证恶意程序不会伪造其自身输出。

### 复测隔离边界

~~~powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$env:SCA_TEST_DOCKER = '1'
.venv\Scripts\python.exe -m pytest -q test/test_model_worker.py
~~~

测试由脚本提供模型回复，使用真实容器和 SCA。包括白名单、工作区快照、供应商重试耗尽、写入只读路径、宿主测试文件隔离、网络连接失败、合法建模及 STEP 回读、错误修改回滚和超时清理。未设置测试开关时跳过需要 Docker 的用例。

## 单次任务的日志与评分证据

开启本地 Agent 后，每次发送对应一个任务 ID。日志按事件追加到工作区的 `.sca-editor/tasks/<任务ID>.jsonl`。同一会话可以按 thread 找回多轮，每次调用按 call_id、文件相对路径和 SHA-256 摘要追溯。模型请求按实际尝试逐条计时，重试保留原失败记录。工具记录保留脱敏后的完整输入、输出，聊天展示仍有 2000 字符摘要限制。日志不保存模型思考过程或整段聊天历史。

在仓库根目录运行以下命令，选择对应任务 ID，输出文件须为新文件。

~~~powershell
$w = 'examples\flange_plate'
$tasks = (.\tools\sca-local.ps1 evidence --workspace $w | ConvertFrom-Json).tasks
$tasks | Format-Table utc, status, task, thread, message
$task = Read-Host 'Task ID'
.\tools\sca-local.ps1 evidence --workspace $w --task $task --out task.json
~~~

导出包含本次请求、工具记录、检查结果和结束状态。失败后首次成功写入或修改文件计作一次修复尝试，实际是否修好看最后的验收。中断时保留已写完的事件，缺少结束事件的任务标为 `interrupted`。普通问答模式不生成此日志。

如需把已验收的任务与[版本交付包](design-history.zh-CN.md#导出并复验交付包)对应起来，可另外执行以下命令。该命令会运行 ZIP 内的 Python 源码，仅用于可信交付包。

~~~powershell
.\tools\sca-local.ps1 evidence --workspace $w --task $task --out verified.json --delivery flange.zip
~~~

程序要求交付入口及每个已记录的源码依赖摘要都与最终运行一致，再从 ZIP 重建并检查 STEP。成功后写入版本 ID、源码摘要、STEP 摘要和复验结果。若验收后又修改了文件或新增参数覆盖文件，请重新验收。单独导出的 task.json 不代表已验证 STEP。

复测命令为 `.venv\Scripts\python.exe -m pytest -q test/test_task_trace.py`，先设置 `$env:PYTHONPATH = (Resolve-Path src).Path`。测试覆盖会话隔离、失败重试、错误孔位修复、长工具输出、文件摘要不一致及中断恢复。日志屏蔽当前服务密钥、常见凭据、URL 和绝对路径。自定义敏感信息可能出现在输入和源码中，分享前仍需检查选定任务的内容。不要直接分享整个工作区或聊天数据库。

## 孔板需求澄清

本地直连会话可识别中文的矩形四孔板与单个居中通孔。长、宽、厚分别沿 X、Y、Z，四孔按相邻两边等边距对称布置，孔轴沿 Z。使用带名称的尺寸或“100×60×5 mm”格式，单位支持 mm 和 cm。任意孔阵、盲孔和其他结构仍由模型处理。

`plate_requirements` 记录每个尺寸的原始值、单位及来源，`user` 表示用户提供，`accepted_suggestion` 表示用户明确采用建议。未采用的值单独保存在 `suggested_mm`。缺单位、尺寸或位置时先询问。孔径过大、孔与外缘相切、孔间相切或重叠时先指出原因。澄清期间不调用模型或写入建模文件。连续回复可以逐步补充，刷新后仍可在原会话继续。另开会话不会沿用待确认值。

下表为 `test/test_plate_requirements.py` 的脱敏回放。供应商回复由测试脚本给出，几何计算由 SCA 执行。

| 输入与后续回答 | 工具顺序及结果 |
|---|---|
| 做一块四孔板 → 长10 cm，宽6 cm，厚0.5 cm → 孔径6 mm，孔心距边10 mm | 前两轮只记录需求并追问。重开会话后依次记录需求、写入、运行、验收。实测 100×60×5 mm，四孔直径 6 mm，16 项通过。 |
| 宽 20 mm 的板开 Ø30 mm 的完整通孔 → 长80，厚5，孔径改为8，居中 | 首轮提示孔径大于板宽并确认位置。补齐后保留板宽 20 mm，向模型发送已确认参数。该例仅检查交接。 |
| 制作100×60×5 mm四孔板，孔径6，孔心距边10 | 直接记录需求、写入、运行、验收。故意将 X 边距写成 11 mm，检测到 1 mm 孔位偏差，验收失败。 |

## 法兰实测

示例请求为“制作法兰盘，外径100，总高30，8×Ø11通孔，PCD 84.5，中心孔 Ø30，公差0.05 mm”。该请求演示检查字段，实际建模还需提供盘厚、凸台等设计条件。

- 测量来自 SCA 实体的圆柱面和世界坐标边界。对孔轴沿 Z、孔圈与零件同心的单件，按圆柱壁核对孔径和节圆，按角间距换算弧长误差。通孔检测将贯穿零件的探测圆柱与实体求交。
- 未注明长度单位时按 mm 解释。默认线性容差 0.1 mm，数量要求完全一致。当前仅识别部分中英文标注，支持一组均布孔和一个统一公差。斜孔、复杂台阶孔、多孔圈或组合公差需单独验收。
- 碰到没有完整圆柱壁的特征，不能据此认定孔径合格。模型自报的 checks 无法覆盖用户输入提取的尺寸。
- 对已识别孔数、孔径及分布圆的法兰，同一会话中可继承最近一次验收成功的尺寸和孔位角度。修改分布圆时核对各孔的径向方向。支持按毫米坐标增删一个额外通孔，盘厚由无沉孔的直通孔圆柱壁高度测得。附件、图纸、凸台半径及任意自由文本中的约束仍需人工复核。

### 五轮法兰回放

依次新建法兰、把盘厚从 10 改为 12 mm、在 (35, 14) 增加 Ø4 通孔、删除该孔、把分布圆从 84.5 改为 82 mm。第三轮体积应减少 48π mm³，第四、五轮体积应恢复至第二轮数值。第五轮还要核对八个孔心的坐标，单靠体积无法区分分布圆变化。

~~~powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.venv\Scripts\python.exe tools/bench_flange.py
.venv\Scripts\python.exe -m pytest -q test/test_flange_edits.py
.venv\Scripts\python.exe tools/bench_flange.py --live --base <接口地址> --model <模型名>
~~~

第一条 Python 命令仅预览提示词。第二条使用脚本回复驱动真实 SCA，并测试误改中心孔时能否拒收。第三条需替换两个占位符，在终端输入密钥，会调用真实模型并执行生成的代码，请在隔离环境中运行。

每次真实测试使用独立的 `outputs/flange-benchmark/<运行编号>`。根目录的 `report.json` 记录各轮实测值、工具调用、失败次数和耗时。通过尺寸检查后，将该轮源码复制到 `v1` 至 `v5` 下各自的 `src`，由独立进程重建并重新打开 `delivery/model.step`。请查看各版 `delivery/report.json` 核对重建结果。工作区包含会话内容，分享前请检查隐私信息。

## 装配干涉

在请求中写明“检查装配干涉”，或调用 run_model 时传入 interference=true。程序先用世界坐标包围盒筛选候选对，再对候选实体求交。交叠体积超过 0.000001 mm³ 时返回零件路径和体积。接触与有间隙的零件均通过。求交不可用时不能判定合格。

默认检查静止姿态。模型已有动作声明时，可在 run_model 中传入额外的 `poses`，例如 `[{"slide": 2}, {"slide": 3}]`。每次最多 8 个采样姿态，转动关节用度，移动关节用 mm，省略的关节保持初始值。越界或未知关节会报错。按祖先到子关节的顺序应用变换，再重新计算实体边界及交叠体积。采样之间的运动未检查。

用户可在本轮明确指定一对允许过盈的实例，例如 `允许过盈(node/pair/fixed,node/pair/slide)`。只允许匹配的完整节点路径，仍报告实际体积与 allowed_fit 标记。此设置不验证过盈量是否符合制造要求。几何检查失败会反馈给模型，后续修改由模型自主决定。

## 回归测试

在已安装项目依赖的 Windows 环境中从仓库根目录运行。

~~~powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.venv\Scripts\python.exe -m pytest -q test/test_model_acceptance.py test/test_plate_requirements.py test/test_local_modeling_agent.py test/test_direct_chat.py test/test_version_geometry.py test/test_design_history.py
~~~

测试使用脚本化供应商回复和真实 SCA 运行时，不需要外部密钥。法兰和四杆机构来自仓库样例副本。将副本中的 LAYER_PITCH 设为 0 可复现四杆机构的 5 对杆件交叠及 9 对杆销交叠。默认层距 4.3 mm、杆厚 4 mm，分层后当前姿态没有体积交叠。复核了 40、20、50、35 mm 四组轴距、销轴与孔轴的位置以及 STEP 重开。四杆样例未声明联动动画，离散运动测试使用带移动关节的独立双零件装配。真实模型在新任务上的自主修复能力需单独实测。
