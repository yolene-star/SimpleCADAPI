# 本地设计历史与模型验收

## 从源码启动

Windows 下在仓库根目录打开 PowerShell。已有本项目的 Python 3.12 虚拟环境和前端构建时，直接运行最后一行。在全新目录中先安装 uv 和 Node.js，再依次执行。

```powershell
uv venv --python 3.12
uv pip install "simplecadapi[editor]==2.3.0.post1"
npm.cmd --prefix editor-web ci
npm.cmd --prefix editor-web run build
.\tools\sca-local.ps1 edit examples\flange_plate
```

脚本优先使用仓库中的 Python 代码。缺少原生扩展时，它从同版本 Windows wheel 复制扩展和运行库到源码目录。若改动 C++，请按仓库构建流程重新编译。改动前端后需要重新运行 build。编辑会写入工作区，保留示例原貌时请先复制整个示例目录。

## 试一次回溯与对比

编辑器上方工具栏提供「历史」和「全屏验收」。要比较两个版本，打开「历史」并将两个节点选入对比。

1. 等法兰盘首次建模成功，在历史面板将当前版本命名为“基准”。命名时会从快照重新建模、检查几何并生成 STEP。可以下载源文件 ZIP 和已通过检查的 STEP。
2. 把 `FLANGE_T` 从 10 调到 12 mm。连续修改会合并，松开滑块并等待模型更新后再查看时间线。成功发布后约 0.8 秒开始尝试保存，输入相同会复用当前节点。失败记录不会推进分支。
3. 依次选基准为 A、加厚版为 B，打开对比。联动旋转并查看参数、文件、操作和零件变化。新增区域为 B 减 A，移除区域为 A 减 B。交换顺序会改变含义。若几何计算失败，仍可阅读参数和文件差异，无法计算的体积不能当成零。
4. 恢复基准，把 `BORE_D` 调到 34 mm。首次成功修改会自动创建 `fork-...` 分支，原来的加厚版仍在 `main`。可在版本树切回主线，或从指定节点直接创建有名字的分支。
5. 用同一启动命令打开 `examples\star_lamp`，选择 `star_lamp.py`。在模型验收中展开装配，隐藏灯罩、调整透明度或翻转剖切方向，观察底座、按钮和支杆。可用 `examples\four_bar_linkage` 检查另一套装配。观察操作仅改变视图。

下图展示交换左右后的法兰盘。左边为加厚版，右边为基准版。等待底部的几何测量完成后再读取体积变化。

![法兰盘双视图](../img/flange-comparison.png)

在「爆炸视图」中选择「自动」，拖动「爆炸程度」。底座保持固定，按钮沿座孔向上移出，支杆和灯罩按原有高度依次拉开。选择 X、Y 或 Z 后，点击「展开」或拖动滑块。切换方向会保留当前爆炸程度。若多个零件在所选轴上的中心坐标相同，按其余方向上的原装配位置分层。横向展开时，嵌入座孔的按钮会先抬起，横移到位后回到原高度。多个固定层之间的零件保持相对位置，嵌套子装配整体移动。

展开方向根据原装配的包围盒估算。原本沿某一坐标轴分离的零件会保持分离。包围盒重叠的复杂嵌套件仍需检查实际间隙，动画不能代替实体干涉检查。

![星星台灯爆炸视图](../img/star-lamp-exploded.png)

## 直连 DeepSeek 或兼容服务

若供应商支持 OpenAI Responses 协议，可在 PowerShell 中运行以下命令。先按提示输入供应商确认的 HTTPS 地址，包含版本前缀，省略末尾的 `/responses`。随后在隐藏提示中输入新密钥。

```powershell
$base = Read-Host "HTTPS Base URL"
.\tools\sca-local.ps1 edit examples\star_lamp\star_lamp.py --openai-base $base --model deepseek-flash
```

桌面工作台从左到右依次是项目与会话、Agent 对话、作品展示。在左侧新建、搜索或置顶会话。中间输入消息后按 Enter 发送，Shift+Enter 换行。同一页面内切换对话保留各自的草稿。输入框的加号会插入文件名，模型直连时不会上传文件内容。

右侧默认显示「模型预览」。切到「代码」可选择项目文件、编辑 Notebook 和运行单元，切回模型可查看结果。拖动对话与展示区的分隔线可调整宽度，双击恢复默认。右上角可切换全宽显示。窄屏下通过对话标题旁的侧栏按钮查看会话。手机上点「模型预览」进入展示区，点左上角箭头返回。

在新会话中发送“请用一句话说明将法兰盘厚度从 10 mm 改到 12 mm 会如何影响体积”。回复统一署名「Agent」，输入框底部显示请求的模型 ID。供应商自行决定别名对应的后端。需要测试 HS 条目时，单独指定 `--model DeepSeek-V4.1-Flash-HS`。

直连模式请求流式 Responses 输出。服务返回的思考摘要和正文分开显示，完成后过程区折叠。若服务只返回完整 JSON，正文会一次显示。点击「停止运行」会停止本页接收并恢复输入，服务商可能已产生费用。只有完整回复写入本地历史，后续请求只携带对话正文。云端 Agent 按平台提供的消息更新展示工具名称、状态和进度，无法展示平台未提供的过程。

成功的对话以明文保存在工作区 `.sca-editor/chat/`，按服务地址和模型区分，同一工作区换密钥后仍可见。每轮发送本会话之前的消息和新输入。请勿输入敏感信息。可以关联版本，模型没有自动执行 CAD 或修改文件的权限。切换供应商时请重新启动编辑器。远程地址必须使用 HTTPS。本机代理也需确认上游链路已加密。

## 接入 PhySpaceAI

工作台的 **Agent** 对话支持以下两种接入方式。

**网页控制台** 可以直接打开 [PhySpaceAI 登录页](https://test.aiad.physpace.tech/login)。登录由平台处理。若浏览器拦截第三方登录或会话无法保持，点击“新窗口登录”。网页中的云端文件与本地工作区相互独立。

**API 对话** 使用[团队 API](https://test.aiad.physpace.tech/docs/quickstart)。在[密钥管理页](https://test.aiad.physpace.tech/me/keys)核对团队地址和权限。读会话需要 read，发消息、停止运行和回答提问需要 run，新建会话需要 write。建议使用仅限目标项目的密钥。

在 PowerShell 中用实际团队地址替换示例地址。请核对地址归属，密钥会发送给这个域名。

```powershell
.\tools\sca-local.ps1 edit examples\star_lamp\star_lamp.py --physpace https://ORG_HOST
```

在终端隐藏输入团队密钥。不要把密钥放入命令行参数、模型源码或对话中。编辑器进程保留密钥至退出，仅允许本机启动此模式。只在可信机器和可信工作区启用，其他本地程序也可能访问正在运行的服务。

打开 Agent，选择已有会话或在默认项目中新建。会话输入区通过 `GET /v1/models` 读取可选模型。选择模型后可按该模型的选项设置思考强度。切换模型会重置强度。列表为空或加载失败时仍可使用平台默认值。团队密钥用于访问平台，第三方模型密钥只在上面的直连模式输入。确认发送后会启动云端任务，可能消耗额度。编辑器轮询消息历史更新回答，支持中途回答 Agent 的问题或停止运行。发送超时后，在同一对话框里原样重试会复用消息 ID。HTTP 401 或 403 时请检查团队地址、密钥和作用域，402 表示额度不足。

点击某条消息下的“关联当前版本”，把会话和消息 ID 保存到当前本地版本。每个版本保留一条关联，替换关联不会删除云端消息。恢复版本后，重新打开 Agent，点击“关联会话”查看该会话的最新消息。恢复不会回滚云端聊天或文件。切换设计路线后请核对所选会话，再发送新消息。

API 对话不会自动附带本地源码、参数、版本摘要或模型。云端 Agent 的修改留在云端，本地编辑器不会自动下载或运行生成的程序。网页版登录状态也不会转换成 API 密钥。

## 让外部 Agent 跟随设计路线

保持编辑器运行，另开一个 PowerShell 窗口。命令返回 JSON。使用完整版本 ID，先核对当前笔记本。已从源码安装时也可在工作区内用 `sca` 代替脚本并省略 `--workspace`。

```powershell
$w = 'examples\flange_plate'
$h = .\tools\sca-local.ps1 history --workspace $w | ConvertFrom-Json
$id = $h.current
.\tools\sca-local.ps1 history show $id --workspace $w
.\tools\sca-local.ps1 version annotate $id --summary "核对法兰盘厚度" --workspace $w
.\tools\sca-local.ps1 version check $id --workspace $w
.\tools\sca-local.ps1 branch list --workspace $w
```

`history show` 的 `context` 按当前路线提供祖先信息。Agent 可以用 `--request`、`--session`、`--message` 补充需求和对话标识。仅保存主动提供的信息，不会读取云端聊天。请勿写入凭据。

| 操作 | 命令（在工作区内） |
| --- | --- |
| 命名当前版本 | `sca version save --name baseline` |
| 比较两个版本 | `sca version compare LEFT RIGHT` |
| 恢复历史版本 | `sca version restore ID` |
| 从指定版本开分支 | `sca branch create --name wider --id ID` |
| 切回主线 | `sca branch switch main` |

## 导出并复验交付包

沿用上面的工作区和完整版本 ID。先保存调整后的参数，确认所选版本对应最终模型。以下两条命令可以在编辑器关闭后运行，输出路径需为新文件。

```powershell
.\tools\sca-local.ps1 version deliver $id --workspace $w --notebook flange_plate.py --out flange.zip
.\tools\sca-local.ps1 version verify flange.zip
```

交付包包含 `project/` 中的版本源码、已记录的依赖和参数覆盖文件，以及 `model.step` 和 `manifest.json`。清单记录版本 ID、参数、单位、文件摘要、软件版本、复验命令和几何报告。只改过编辑器参数时，请保留完整目录结构和 `__marimo__` 中的参数文件。导出前会检查重建结果与该版本预览是否一致。

复验只需要交付包和安装好依赖的项目环境。程序先核对清单及文件摘要，再从空目录启动独立进程，关闭入口笔记本缓存，检查运行参数，重开随包提供的 STEP。按实体逐一匹配世界坐标边界、体积及圆柱面。报告中的每个圆柱面依次记录直径、最小 XYZ 和最大 XYZ，单位为 mm。完整竖直圆柱孔的 XY 边界中点即孔心。线性容差为 0.05 mm，体积相对容差为 0.00001，绝对容差为 0.000001 mm³。任一项不符时命令以非零状态退出。复验覆盖这些几何特征，不保证所有曲面完全等价。

两条命令都会以当前用户权限执行 Python 源码，仅用于可信项目和可信交付包。文件摘要可发现文件混用，无法证明来源。运行环境和未记录的外部资源需单独准备。

## 存储与恢复边界

工作区的 `.sca-editor/history/` 保存 SQLite 索引、按内容去重的文件和预览、对比结果。各笔记本有独立历史。迁移时先关闭编辑器，连同隐藏目录一起备份。快照包括主文件、编辑器识别出的工作区依赖和已保存的参数文件。外部服务、Python 环境和动态加载的其他资源需自行保留。

恢复和切换会改写文件。涉及其他依赖时，先查看 `confirmFiles` 清单，确认共享文件可以覆盖后才加 `--confirm-files`。未发布的不同输入会保留为可下载的源码备份。中断后重新打开同一工作区，编辑器会根据恢复日志和数据库状态核对文件。若期间有人改过文件，先另存副本再处理冲突。

验证和比较会在临时目录的独立进程中执行笔记本，每次几何任务超时 180 秒。进程仍有当前用户权限，只打开可信项目。

## 本机验证记录

在上述 Windows 环境中可从仓库根目录复跑核心测试。先运行过一次启动脚本，让原生扩展可用。真实内核测试使用固定端口，同一时间只运行一组。

```powershell
uv pip install pytest pytest-timeout httpx==0.28.1
$env:PYTHONPATH = (Resolve-Path src).Path
$env:PYTHONUTF8 = '1'
$env:Path = "$(Resolve-Path .venv\Scripts);$env:Path"
python -m pytest -q test/test_design_history.py test/test_history_api.py test/test_version_geometry.py test/test_physpace.py test/test_direct_chat.py
npm.cmd --prefix editor-web test
$env:SCA_EDITOR_E2E = '1'
python -m pytest -q test/test_editor.py
```

- 法兰盘厚度从 10 增至 12 mm 时，布尔运算得到新增体积约 9,435.77 mm³，移除体积 0 mm³。
- 四杆机构和星星台灯均完成重建与 STEP 检查。台灯示例为本仓库独立建模，包含四个 Python 文件。
- 存储层抽测使用 100 份不同源码和同一个 245,720 字节的法兰盘预览，共写入 101 个内容对象。20 次读取的中位数为列表 3.72 ms、单版本及预览 2.41 ms。这些数据不含网络、前端渲染或几何重建。
