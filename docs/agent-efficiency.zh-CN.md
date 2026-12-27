# 本地 Agent 工具开销与复验

## 行为和开关

工具 `api_reference` 支持一次查询 1 至 8 项，例如 `{"names":["add_component_rassembly","make_placement_rplacement"]}`。响应按名称索引，同一个名称只查一次。单项查询仍可使用 `{"name":"use"}`。两种参数不能同时提供。

查询 `{"name":"notebook"}` 可获取可运行的 marimo 文件模板，含字符串类型的 revision 和与零件匹配的 id。`{"name":"scad.cut"}` 与 `{"name":"cut"}` 指向相同的 SDK 接口。添加 `"full":true` 可按需展开文档或列出至多 100 个匹配名称，单项和批量均支持。

本地直连 Agent 默认启用以下优化。启动服务前设置 `$env:SCA_AGENT_EFFICIENCY = "0"` 可关闭这些优化。恢复默认时设置为 `"1"` 并重新启动服务。开关不改变批量 API 查询功能、单轮 32 次请求上限、真实用量统计或整机最终验收。

- **按需读取文档**。默认显示签名、用法摘要和装配示例，模糊查询优先返回 12 个匹配名称。每轮至多缓存 64 个查询的原始文档，按最近访问顺序淘汰。单项、批量和展开查询共用缓存。查阅失败时仍可重试。
- **缩短重复响应**。只压缩至少 128 个字符的成功结果。API 查询逐项比较规范化的名称和返回正文。两批查询只有一项相同时，仅将较早批次的该项替换为提示。相同的单项与批量结果也可合并，不同的摘要和详情分别保留。`read_file` 和 `list_files` 要求工具名、实参和内容都相同，文件写入或编辑会分隔前后两组文件读取。错误、运行报告和调用顺序保留。压缩仅作用于发往模型的消息副本，原始工具追踪仍按原有规则脱敏记录。
- **复用子件验证报告**。同一轮的 `LocalTools` 仅保存最近一次成功的 Docker `component_only=true` 报告，最大 256 KiB。工作区、入口、全项目 Python 摘要、验收目标、姿态、Docker 运行参数、连接配置和实际镜像 ID 均需一致。无法确认镜像时照常运行。命中时工具结果会标记 `cache_hit=true`，不生成交付文件。切换到整机验收、普通本地执行或下一轮时不复用。整机仍实际执行、导出并重开 STEP。

## 减少 Skill 文档的重复传输

每次用户请求都有独立的读页记录。首次读取和重新展开时均提供原文。路由、两份常驻规则、所选主流程的完整必读批次、`references/workflows/` 下的工作流页面、修复页和不超过 2,048 个字符的短页始终保留全文。必读批次仍需送达模型后，才会开放编辑和运行工具。

其余页面按最近一次使用的请求批次从新到旧保留，正文预算为 16,000 个字符。最近两次模型回复中请求的页面始终完整，即使单批超过预算。这个预算只控制较早的辅助文档，不是整段上下文的硬上限。过早折叠会在写代码前丢失刚读过的示例，因此不会截断新读入的批次。

在发给模型的历史副本中，`folded` 保留原页路径、标题及简短的加粗规则。重复查询已折叠页时，`summarized` 指向这个索引。确实需要原文时，用 `read_skill(pages=[路径], full=true)` 取回。仍有正文的页面列入 `already_read`，更新保留时间。第一次进入另一条工作流时，所有必读页都会完整提供，包括此前折叠过的辅助页。通过工作流名或页面路径进入同一流程共享已读记录。页面不存在时整批不生效，按项提示随包的候选路径或查询入口。通过 `SCA_AGENT_EFFICIENCY=0` 可关闭折叠和本文其他优化。

任务日志的 `provider.skill_context` 包含两个计数。`folded_pages` 是本次未保留全文的不同辅助页数，`saved_chars` 是本次发送的 `read_skill` 工具响应相对于原始历史副本缩短的字符数，已扣除标题索引。两者均为本地统计，实际 Token 用量由服务端的 `usage` 提供。相同请求的重试分别记录。

### 工业装配的离线对照

使用 `60b70f74` 的丝杠、输送轴和双导轨任务各一次初建、一次追问，按历史顺序回放 188 次请求、267 个工具调用。两组使用同一版随包文档和相同的工具输入。163 次请求的消息缩短，首次发送的 182 页正文及 4 次自动补充的修复说明均完整保留。

| 可还原内容 | 原版字符数 | 启用折叠后 | 降幅 |
| --- | ---: | ---: | ---: |
| 累计消息正文和工具参数 | 40,495,448 | 22,475,911 | 44.50% |
| 其中由工具提供的 Skill 正文 | 29,391,652 | 11,460,424 | 61.01% |
| 单次请求峰值 | 321,259 | 185,699 | 42.20% |

累计量按每次发送分别计数，包含历史消息重传。脱敏日志无法完整复原逐次模型回复、原始参数排版和已隐藏片段。回放不含工具定义及传输封装，固定调用顺序也无法反映模型主动重读的变化。上述降幅不代表真实 Token 用量、费用或成功率的变化。

### 重读回归（#41）

后续付费复测中有 145 次模型请求。按原顺序回放其中 71 次 `read_skill`，比较原自动展开和显式展开两种行为。重复全文从 60 页次降至 0，首次确实发给模型的 105 页均保留全文。还有一页在最后一轮取回，没有下一次模型请求，不计入送达。6 批无效路径仍报告失败，2 次修复页注入不变。

只统计发给模型的 `read_skill` 响应字符，包含历史重传、索引及错误提示，合计从 9,704,503 降至 8,531,682（减少 12.09%）。双导轨追问的规则索引增加了 35,190 个字符，其他四个有查阅的任务均缩短。回放没有让模型重新选择工具，不能预测上线后的查询次数、Token 降幅或通过率。

## 装配建模的轮次分配（#42）

模型选定 `assembly-product-build` 且用户要求建模或继续改动时，系统会在发给模型的最后一条工具结果中提示剩余轮次、当前阶段和整机试跑目标。提示只在本次请求中有效，原始工具返回值保留在任务记录中。普通说明和其他工作流不使用这套提示。

在正式 Python 源码写入或实际模型试跑前，每累计 6 轮查阅，就在下一轮暂停 `read_skill` 和 `api_reference`，之后自动恢复。最后 12 轮内，查阅间隔缩短至 2 轮。同一条回复的多次查询只计一次，正式写入及运行会重新计数。暂停不影响列目录、读取文件、编辑、试跑和运行失败后的修复说明。临时试验另限 6 轮，最后 12 轮留给正式模型。模型仍自行选择是否建模、写入哪些文件以及何时运行。建议在第 20 轮前试跑整机，未执行或没有通过检查时不能凭提示交付。

任务日志的 `provider.assembly_progress` 记录 `phase`、包含本次在内的 `remaining` 和是否暂时收起查阅工具的 `paused`。离线用例见 `test/test_assembly_progress.py`，真实容器试跑见[工业回归](industrial-regression.zh-CN.md)。

## 在写入时检查跨单元重名（#44）

`write_file` 和 `edit_file` 保存语法有效的 marimo 笔记本后，会在返回的 `preflight.conflicts` 中列出跨单元重复赋值的公开名、首次赋值行和冲突行。一次最多列出 12 处，`more` 是其余数量。临时值可改用下划线开头的局部名，多个单元需要共享的值应由一个单元返回，供其余单元读取。

写入检查只分析当前文件的语法树，允许分步保存。它检查单元顶层的直接赋值、带值的类型标注和解包赋值，跳过禁用单元、条件分支及同一单元内的重复赋值。修正后再保存，返回结果不再包含这条提示。运行前仍会检查入口和依赖，未修正的确定冲突会阻止执行。用 `test/test_agent_preflight.py` 可复核保存和运行两处反馈。

## 离线检查

在项目根目录运行。测试脚本模拟模型回复，既不读取模型密钥也不向模型发送请求。第一条测试命令可直接检查重复文本、调用数、失败保留和缓存失效。第二条使用已安装的 Docker 与预先构建的本地 worker 镜像。

```powershell
$env:PYTHONPATH = "$PWD/src;$PWD;$PWD/test"
.venv/Scripts/python.exe -m pytest -q -s test/test_agent_api_help.py test/test_tool_efficiency.py test/test_skill_context.py test/test_modeling_skill.py
$env:SCA_TEST_DOCKER = "1"
.venv/Scripts/python.exe -m pytest -q -s test/test_tool_efficiency.py -k real_image
```

真实容器用例对同一零件执行两次子件检查，再运行一次最终验收。三次工具调用应产生两次 worker 执行。计时覆盖入口预检查和镜像检查。单个样本只用于确认机制，系统负载与容器冷启动会影响时间。

## 从已有追踪估算重复文本

首批三组工业装配六轮的脱敏任务追踪中，逐次累加每个 `provider` 事件前的工具响应正文，原始为 2,007,767 个字符，按当时整条去重的规则重放后为 1,957,278 个字符，减少 50,489 个字符，约 2.51%。下面的脚本可在包含多份 `trace.json` 导出文件的目录上复算当前去重效果。替换第一行目录后，在项目根目录执行。

```powershell
$traces = "path/to/exported/turns"
$env:PYTHONPATH = "$PWD/src;$PWD"
@'
import json, sys
from pathlib import Path
from simplecadapi.editor.tool_efficiency import compact_messages

def size(messages):
    return sum(len(m["content"]) for m in messages if m["role"] == "tool")

before = after = 0
for path in Path(sys.argv[1]).rglob("trace.json"):
    history = []
    for event in json.loads(path.read_text(encoding="utf8"))["events"]:
        if event["event"] == "provider":
            before += size(history)
            after += size(compact_messages(history))
        elif event["event"] == "tool":
            call = {"id": str(len(history)), "function": {
                "name": event["name"],
                "arguments": json.dumps(event["arguments"], ensure_ascii=False),
            }}
            history.append({"role": "assistant", "tool_calls": [call]})
            history.append({"role": "tool", "tool_call_id": call["id"],
                            "content": json.dumps(event["result"], ensure_ascii=False)})
print(before, after, before - after)
'@ | .venv/Scripts/python.exe - $traces
```

这里按脱敏后重新序列化的响应正文估算，不含用户输入、模型输出、系统提示或协议字段。原始参数的空格、脱敏路径和异常详情也可能影响长度。对比服务实际 Token 和端到端耗时仍需相同环境、模型、提示词和验收标准的多次独立试验。报告应分别统计已执行的验证和命中缓存的工具响应。

## 固定 API 查询序列的离线对照

用 `aa7b4185` 上第二次工业压测的六份追踪固定查询顺序，分别在该版和改进后的版本重新执行文档查询。97 次调用共提交 450 个名字，6 次批量查询超出 8 项上限，两版均拒绝并保留报错。395 个合规输入中，新版实际读取 SDK 文档 363 次，其余 32 次复用本轮缓存。

| 文档响应指标 | aa7b4185 | 改进后 | 降幅 |
|---|---:|---:|---:|
| 每次工具响应只计一次的字符数 | 116,951 | 71,739 | 38.66% |
| 按每次模型请求累计发送的字符数 | 2,581,423 | 1,300,888 | 49.61% |

复算时，沿用上段脚本的 `size` 和 `compact_messages`，对每份追踪使用独立的 `LocalTools`。仅在 `event["name"] == "api_reference"` 时构建工具消息，正文改用 `tools.execute("api_reference", event["arguments"])` 的 JSON 序列化结果，异常按 `{"ok":False,"error":str(error)}` 记录。其他工具一律不执行、不计入正文。该对照固定历史请求次数和查询参数，不能据此推断在线调用的 Token、成本或耗时变化。
