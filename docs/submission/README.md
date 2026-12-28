# Project 3 · CAD 智能体实验报告

[77 秒字幕演示](demonstration.webm) · [36 秒工作台操作](plate-workbench.webm) · [法兰源码](flange/flange.py) · [最终 STEP](flange/model.step) · [提示词及工具配置](agent.json) · [部署记录](../design-history.zh-CN.md)

## 助教快速复核

下表列出三类结构。每套文件的来源和 SHA-256 见[作品索引](../evidence/cases.json)。历史失败也保留在后文，避免把多次重试合并成一次成功。

| 作品 | 来源与要求 | 修改前后证据 |
|---|---|---|
| 法兰 | 空目录真实建模。厚度 10→12 mm，增删 Ø4 孔，PCD 84.5→82 mm，保留中心孔和八孔阵 | [初版](../evidence/cases/flange/before.step) · [最终](flange/model.step) · [五轮测量](../evidence/flange-live.json) |
| 四杆机构 | 已有装配的参数实验。销轴 Ø4→5 mm、八个孔 Ø4.1→5.1 mm，径向间隙 0.05 mm，层间隙 0.3 mm | [初版](../evidence/cases/linkage/before.step) · [修改版](../evidence/cases/linkage/after.step) · [联动测量](../evidence/linkage/README.md) |
| 双导轨工作台 | 空目录真实建模。共 23 件，沿 +X 平移 40 mm，保持 2 条导轨不动，台面、4 块滑块和 16 根销随动 | [初版](../evidence/cases/hsr/before.step) · [最终](../evidence/cases/hsr/after.step) · [测量及工具记录](../evidence/cases/hsr/measurements.json) |

在第 5 节所述环境完成准备后，从包根目录运行以下命令。运行器将每版源码发送至本机断网容器，逐件重开 STEP，比对数量和双向差体积，单件阈值 0.001 mm³。该检查用于判断文件能否重建，尺寸和需求是否满足由各自的测量表核对。在本次归档中，三组共六个版本的逐件最大差体积均为 0 mm³。

~~~powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.venv/Scripts/python.exe -m tools.check_cases
.venv/Scripts/python.exe -m tools.compare_infra
.venv/Scripts/python.exe -m tools.review_cad_pairs --batch ucp
.venv/Scripts/python.exe -m tools.review_cad_pairs --batch ucp --preflight
.venv/Scripts/python.exe -m tools.review_cad_pairs --batch ucp --recovery
.venv/Scripts/python.exe -m tools.review_cad_pairs --batch ucp --auto-delivery
.venv/Scripts/python.exe -m tools.review_cad_pairs --batch ucp --dest docs/evidence/infra/stream-retest
.venv/Scripts/python.exe -m tools.review_cad_pairs --batch plate --rebuild
~~~

四杆另有[同会话付费改径实测](../evidence/linkage/README.md#同会话真实模型改径复测)。两轮 50 次请求，3,699,865 Token，总计 1,262.922 秒。Agent 将销径改到 5 mm 后，运行时没有测完所有条件。另用独立参考核对 8 件，双向差体积均为零。该组基于已有四杆示例，不能算作空目录初建。

## 近期开发与验证

- 工具封装复用 SDK 工作流，另加入配合需求确认。轴径 20 mm、内径 18 mm 和径向间隙 0.1 mm 冲突时先建议内径 20.2 mm，用户确认前不写源码或调用模型。
- 执行器按实际剩余尝试数调度。模型已完成整机验证但只留下快照的历史样本单独计为未交付。最后一轮必须完整覆盖、可重开且版本一致才允许自动交付。
- 结果校验增加沉孔深度、轴孔偏心、槽方向及残留材料。双支座的通槽故意保留 0.5 mm 材料后触发错误，按原始条件修正、重建并独立比对 5 个实体通过。此项采用脚本化回复、真实 CAD 内核。未覆盖的局部约束仍保留在验收记录中。

## 摘要

本实验研究自然语言生成的 CAD 模型能否在修改后继续满足既有尺寸。三类空项目实测共七个建模轮次，首次通过 3 轮，最终通过 6 轮。新建法兰达到 32 轮上限，暴露出文件格式和几何验证问题。补充格式诊断后，另一次独立五轮法兰测试全部通过。装配实验中，模型利用求交结果修正四杆机构的层距，消除了初始 14 对体积交叠。两次法兰实验独立计分，样本量不足以推断稳定成功率。

## 1　工作范围与实现

课程仓库以 [894152e0](https://github.com/yolene-star/cad-agent-project3/commit/894152e0) 导入的 SimpleCADAPI 为基线。上游提供 CAD 内核接口、笔记本运行时、预览及 STEP 导出等能力。课程扩展集中在需求保留、工具执行、实体验收、设计版本与测试证据。下面按工作模块列出可核对的贡献。GitHub 早期任务未登记负责人，个人署名与实际分工待成员确认。

| 模块 | 课程扩展 | 源码入口 |
|---|---|---|
| A　需求与交互 | 归一化单位，追问缺失和冲突字段，保留跨轮约束 | [孔板](../../src/simplecadapi/editor/plate_requirements.py)、[法兰](../../src/simplecadapi/editor/flange_edits.py) |
| B　工具与运行 | 直连调用、限定项目文件读写、隔离执行和快照交付 | [工具](../../src/simplecadapi/editor/local_agent.py)、[容器](../../src/simplecadapi/editor/model_worker.py) |
| C　几何验证 | 测量孔径、孔位及贯穿性，区分接触和干涉，反馈失败原因 | [验收](../../src/simplecadapi/editor/model_acceptance.py)、[交付](../../src/simplecadapi/versioning/delivery.py) |
| D　实验与复现 | 每次调用留痕，独立重建，记录失败轮次与用量 | [日志](../../src/simplecadapi/editor/task_trace.py)、[基准套件](../../tools/bench_suite.py) |

最终法兰由 deepseek-flash 生成。四杆样例复用了已有杆件和闭环装配，课程扩展包括分层、销孔联动和几何验证。开发中使用 Codex 辅助编写代码、执行测试并整理证据。本文不据提交账号推断个人工作量。

## 2　运行与判定方法

Windows 11、Python 3.12.13、SimpleCADAPI 2.3.0.post1、marimo 0.25.2。模型服务返回的 ID 是 deepseek-flash，未提供可核实的底层版本。直连 Agent 使用流式 Chat Completions。模型自行选择文件读写、SDK 查询和运行工具，单次任务最多请求 32 轮。工具调用失败会把错误送回模型，代码改动后需要重新运行对应入口。

隔离实测使用 Linux amd64 Docker 容器。工作区源码经标准输入送入断网容器，单次运行限制 180 秒、2 个 CPU 和 3 GiB 内存。模型 API 请求由宿主发出。最终 STEP 在容器中重开，回传有效性、体积和边界。仅在源码版本一致且指定检查通过时报告 checked。成功执行但缺少目标证据的结果记作 built，评分时单独判定。

法兰使用 SCA 创建圆盘与同轴凸台，做布尔并集后减去中心孔和孔阵。各轮以实际 B-rep 圆柱面和实体求交验证尺寸，线性偏差限值 0.1 mm。八孔阵首孔沿 +X，每 45° 一个孔。比较增删孔前后的体积时使用 0.001 mm³ 容差。装配先筛选包围盒，再计算候选实体交集。未获准的交叠体积超过 0.000001 mm³ 即失败。

## 3　空项目实验

三类任务各自从空工作区开始。四孔板先询问缺少的尺寸，确认前不生成文件。该次澄清耗时 0.125 秒，计入总耗时，排除在建模成功率分母之外。首次判定取第一次完整要求下的运行结果，最终判定还检查结束状态和交付。完整记录见[三类测试表](../model-acceptance.zh-CN.md)。

| 任务 | 首次通过 | 最终通过 | 修正次数 | 实测结果 |
|---|---:|---:|---:|---|
| 四孔板 | 0/1 | 1/1 | 2 | 100×60×5 mm、四个 Ø6 通孔，孔心距边 10 mm，最大偏差 0 mm |
| 两件装配 | 0/1 | 1/1 | 1 | 两实例、总体积 2000 mm³，包围盒偏差 0 mm，无接触或干涉 |
| 五轮法兰 | 3/5 | 4/5 | 4 | 新建超限，其余四轮通过，已通过项最大线性偏差小于 10⁻¹² mm |

三类任务共 320.593 秒。装配检测只验证了整体边界、总体积、实例数和干涉，没有逐面证明两件的形状。法兰初轮的中心孔没有通过测量，最后一次改动也未重建，后续通过不能抵消这一轮失败。更早的法兰测试为 0/5。修复未验收目标丢失后，已能在首轮失败时继续保留原始尺寸。

## 4　修改与纠错

**法兰复测。** 使用 83226dd6 的 Agent 从空项目重新开始。首轮先纠正 revision 数据类型，再移除误用的单件装配检查。随后把盘厚 10 改为 12 mm，在 (35,14) mm 增加 Ø4 贯穿孔，删除该孔，最后将分布圆直径从 84.5 改为 82 mm。增孔体积减少 150.796447 mm³，与 π×2²×12 一致。删孔后恢复至 106683.774127 mm³。最终八个螺栓孔和中心孔均通过检查。

五轮首次通过 4/5，最终通过 5/5，共 169.047 秒。43 次请求累计输入 219876、输出 12201 Token。[逐轮数据](../evidence/flange-live.json)包含提示词、工具顺序、尺寸、用量和摘要。早期实验未记录用量，不能作为优化对照。

**四杆机构。** 在共面回归副本中，初始 STEP 的 8 个实体均有效，但机架与曲柄重叠 452.543 mm³。模型根据检查结果将层距改为杆厚加 0.3 mm。修复后与 0° 参考 STEP 比较，八件双向差集体积均为零。模型文字曾把 15 对候选写成 15 对相交，实际相交 14 对。几何验收优先采用工具记录。

[五姿态复核](../evidence/linkage/poses.zh-CN.md)在基准副本上覆盖 −30° 至 30° 的五个曲柄角，轴距为 40、20、50、35 mm，无体积交叠。未验证连续扫掠。[联动改径](../evidence/linkage/README.md)将销径 4 改为 5 mm，孔径随之从 4.1 改为 5.1 mm，八处径向间隙保持 0.05 mm。该改径实验由参数化源码驱动。

**重复对照。** [双导轨和输送轴 12 次初建](../evidence/infra/README.md)共用 242 次请求。按独立几何验收，关闭装配提示通过 4/6，开启通过 5/6。共同通过的三对，Token 合计降低 35.22%，交付耗时合计降低 26.37%。双导轨有一次误收，输送轴有一次误拒，另有一次达到上限未交付。修复验收器后，[输送轴三对复测](../evidence/infra/retest/README.md)独立重开 6 份 STEP，双方均通过 3/3。开启提示的总 Token 下降 1.05%，首次合格与交付时间分别增加 19.60% 和 18.25%。优化效果不稳定，提示默认关闭。再加入参数类型预检后，[输送轴新三对](../evidence/infra/preflight/README.md)开启组交付 3/3，关闭组 1/3。关闭组有一次连接超时、一次仅保留快照。唯一双方合格的一对总 Token 减少 56.94%，交付时间缩短 27.18%。三批实验分开报告，不能推断普遍提速。两次未交付的[诊断与离线复核](../evidence/infra/preflight/recovery.md)不计入付费实验。

**修复后再做[三对 DeepSeek 付费实验](../evidence/infra/recovery/README.md)。** 127 次请求合计 8,405,858 Token，用量记录完整。开启组 3/3、关闭组 1/3 正式交付，另有一份关闭组快照几何合格但未交付。唯一双方合格的一对总 Token 减少 41.97%，首次合格快 2.30%，交付快 4.39%。本批没有触发连接超时，无法据此估算调整超时的收益。

**[后续离线验证](../evidence/infra/recovery/closeout.md)** 可复现同版本子装配复查后保留整机、识别草图冲突与剩余自由度，以及在静态双座轴整机完全验收后本地生成摘要。四个原成功样本在首次合格后共用 9 次请求、791,267 Token。离线回放跳过这些请求，几何保持一致。这部分是历史样本的离线估计。

**[自动收尾付费对照](../evidence/infra/auto-delivery/README.md)。** 固定装配提示，开关两组均交付 2/3，四份 STEP 均通过独立验收。第三对均遇到响应不完整，99 次请求中有 2 次缺少用量，已知至少 5,469,817 Token。两对成功任务中，交付版合格后，关闭组追加 4 次请求、389,533 Token，开启组两次均本地收尾，无追加请求。两对全程合计 Token 减少 26.08%，交付时间缩短 16.92%。第二对开启组更慢且用量更高，尚不能说明稳定提速。

**[流式中断与恢复](../evidence/infra/auto-delivery/stream-recovery.md)。** 同会话发送“继续”可恢复本次中断前的原要求、草稿或已验证整机，重新验收后再交付。模拟中断后的断网 Docker 测试通过 72 项检查及五实体独立比对，未计作新增付费样本。

**[流式修复后付费复测](../evidence/infra/stream-retest/README.md)。** 三对输送轴在首次会话轮次全部交付，六份 STEP 通过独立验收。111 次请求共 7,151,257 Token，平均每项 365.57 秒。本轮没有中断，尚无付费恢复样本。自动收尾组在合格后少用 33.18% Token，但合格前开销更大，全程合计多用 9.52% Token，交付耗时增加 30.78%。

**同文换图。** [最新付费复测](../evidence/image-pair/retest/README.md)在两份独立空项目中输入相同的 100×60×5 mm 板材要求。本地从自制 PNG 提取孔数、孔位和直径，原图留在本机。deepseek-flash 收到测量值、参数化示例及工具反馈。两孔板首次整件运行通过，四孔板由模型自行修正底面中心后通过。共 29 次请求、897,478 Token，交付 2/2。两份 STEP 与按图片独立构造的目标双向差体积均为 0 mm³。[首批付费失败](../evidence/image-pair/live/README.md)和[固定调用演示](../evidence/image-pair/README.md)分开记录。

## 5　提交与复核

1. 从课程仓库 work 分支或提交包根目录开始，按[Windows 部署步骤](../design-history.zh-CN.md)安装依赖、构建前端并运行 doctor。首次构建容器需要联网，见[隔离说明](../model-acceptance.zh-CN.md)。
2. 在仓库根目录执行下方命令。脚本先按 [历史清单](agent-manifest.json) 校验原实验配置、日志、源码和 STEP，再将 [当前运行配置](agent-current.json) 与实际系统提示、Skill 路由和工具定义逐项比对。初始、选路后两组工具均包含 read_skill，临时暂停查阅时另排除 pause_excludes 中的工具。当前配置随本包 REVISION.txt 标识的代码版本交付，历史记录保留在 agent.json。脚本随后检查归档 STEP 摘要，在离线容器中重建法兰，比较两份 STEP。复核无需模型 API 密钥。
3. 使用支持 WebM 的浏览器打开演示视频。视频是依据真实工具记录与 STEP 渲染制作的 77 秒字幕回放。0–14 秒展示澄清与生成，14–49 秒展示法兰修改，49–70 秒展示四杆纠错与姿态检查，最后 7 秒展示交付。视频没有录制工作台操作或原始会话窗口。

~~~powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.venv/Scripts/python.exe tools/check_submission.py
~~~

实测通过 52 项检查，重建体积 106683.774127 mm³，双向差集体积为 0 mm³。提交包不包含密钥、用户工作区、原始对话数据库或依赖缓存。重新调用供应商可能产生费用且生成路径会变化。

### 启动和复验命令

Windows PowerShell 在包根目录运行，要求 Python 3.12、uv、Node、npm 和可运行 Linux 容器的 Docker。首次安装和准备镜像需要依赖源或本机缓存。下列步骤不调用模型。归档中的测试与开发环境统一使用分支提供的 src 及对应 wheel 的原生扩展。

~~~powershell
uv venv --python 3.12
uv pip install "simplecadapi[editor]==2.3.0.post1" "marimo==0.25.2" pytest
npm.cmd --prefix editor-web ci
npm.cmd --prefix editor-web run build
.\tools\sca-local.ps1 doctor
.venv/Scripts/python.exe tools/model-worker/build.py
$env:PYTHONPATH = "src;test;."
.venv/Scripts/python.exe tools/check_submission.py
.venv/Scripts/python.exe -m tools.check_cases
.venv/Scripts/python.exe -m tools.compare_infra
.venv/Scripts/python.exe -m tools.review_cad_pairs --batch ucp
.venv/Scripts/python.exe -m tools.review_cad_pairs --batch ucp --preflight
.venv/Scripts/python.exe -m tools.review_cad_pairs --batch ucp --recovery
.venv/Scripts/python.exe -m tools.review_cad_pairs --batch ucp --auto-delivery
.venv/Scripts/python.exe -m tools.review_cad_pairs --batch ucp --dest docs/evidence/infra/stream-retest
.venv/Scripts/python.exe -m tools.review_cad_pairs --batch plate --rebuild
.venv/Scripts/python.exe -m pytest -q test/test_course_package.py test/test_course_cases.py test/test_linkage_chat.py test/test_compare_infra.py test/test_image_requirements.py test/test_cad_pairs.py
.\tools\sca-local.ps1 edit examples\flange_plate --no-browser
~~~

最后一条命令会保持运行，按终端显示的本地地址查看法兰后用 Ctrl+C 退出。下列直连演示为可选项，会使用本机提供的密钥，发送建模请求时可能产生费用。请在工作副本操作。部署历史中的星灯对应完整 SDK 仓库，课程包使用四杆或法兰示例。

~~~powershell
.\tools\start-local-modeling.ps1 -Workspace examples\four_bar_linkage -BaseUrl https://api.deepseek.com -Model deepseek-flash -Isolated
~~~

## 参考资料

- [SimpleCADAPI 上游项目](https://github.com/PhySpace/SimpleCADAPI)及[上游许可证](../../LICENSE)，用于建模、几何内核、编辑器基础和 STEP 导出。
- [模型验收与失败记录](../model-acceptance.zh-CN.md)、[设计历史与环境复测](../design-history.zh-CN.md)，用于实验方法和限制说明。
- [四杆机构参数与连杆定义](../../examples/four_bar_linkage/dimensions.py)，用于闭环构型、轴距及改径对照。
