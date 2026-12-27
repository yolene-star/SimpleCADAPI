# 本地 Agent 工具开销与复验

## 行为和开关

工具 `api_reference` 支持一次查询 1 至 8 项，例如 `{"names":["add_component_rassembly","make_placement_rplacement"]}`。响应按名称索引，同一个名称只查一次。单项查询仍可使用 `{"name":"use"}`。两种参数不能同时提供。

查询 `{"name":"notebook"}` 可获取可运行的 marimo 文件模板，含字符串类型的 revision 和与零件匹配的 id。`{"name":"scad.cut"}` 与 `{"name":"cut"}` 指向相同的 SDK 接口。添加 `"full":true` 可按需展开文档或列出至多 100 个匹配名称，单项和批量均支持。

本地直连 Agent 默认启用以下优化。启动服务前设置 `$env:SCA_AGENT_EFFICIENCY = "0"` 可关闭这些优化。恢复默认时设置为 `"1"` 并重新启动服务。开关不改变批量 API 查询功能、单轮 32 次请求上限、真实用量统计或整机最终验收。

- **按需读取文档**。默认显示签名、用法摘要和装配示例，模糊查询优先返回 12 个匹配名称。每轮至多缓存 64 个查询的原始文档，按最近访问顺序淘汰。单项、批量和展开查询共用缓存。查阅失败时仍可重试。
- **缩短重复响应**。只压缩至少 128 个字符的成功结果。API 查询逐项比较规范化的名称和返回正文。两批查询只有一项相同时，仅将较早批次的该项替换为提示。相同的单项与批量结果也可合并，不同的摘要和详情分别保留。`read_file` 和 `list_files` 要求工具名、实参和内容都相同，文件写入或编辑会分隔前后两组文件读取。错误、运行报告和调用顺序保留。压缩仅作用于发往模型的消息副本，原始工具追踪仍按原有规则脱敏记录。
- **复用子件验证报告**。同一轮的 `LocalTools` 仅保存最近一次成功的 Docker `component_only=true` 报告，最大 256 KiB。工作区、入口、全项目 Python 摘要、验收目标、姿态、Docker 运行参数、连接配置和实际镜像 ID 均需一致。无法确认镜像时照常运行。命中时工具结果会标记 `cache_hit=true`，不生成交付文件。切换到整机验收、普通本地执行或下一轮时不复用。整机仍实际执行、导出并重开 STEP。

## 离线检查

在项目根目录运行。测试脚本模拟模型回复，既不读取模型密钥也不向模型发送请求。第一条测试命令可直接检查重复文本、调用数、失败保留和缓存失效。第二条使用已安装的 Docker 与预先构建的本地 worker 镜像。

```powershell
$env:PYTHONPATH = "$PWD/src;$PWD;$PWD/test"
.venv/Scripts/python.exe -m pytest -q -s test/test_agent_api_help.py test/test_tool_efficiency.py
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
