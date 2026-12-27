# 本地 Agent 工具开销与复验

## 行为和开关

工具 `api_reference` 支持一次查询 1 至 8 项，例如 `{"names":["add_component_rassembly","make_placement_rplacement"]}`。响应按名称索引，同一个名称只查一次。单项查询仍可使用 `{"name":"use"}`。两种参数不能同时提供。

本地直连 Agent 默认启用两项优化。启动服务前设置 `$env:SCA_AGENT_EFFICIENCY = "0"` 可同时关闭两项。恢复默认时设置为 `"1"` 并重新启动服务。开关不影响批量 API 查询功能、模型的工具选择、单轮 32 次请求上限、真实用量统计或整机最终验收。

- **缩短重复响应**。只处理 `api_reference`、`read_file` 和 `list_files` 中至少 128 个字符、工具名、实参和内容都相同的成功响应。发往模型的消息保留最近一份完整结果，较早的副本换成简短提示。文件写入或编辑会分隔前后两组文件读取。错误、运行报告和调用顺序保留，原始工具追踪仍按原有规则脱敏记录。
- **复用子件验证报告**。同一轮的 `LocalTools` 仅保存最近一次成功的 Docker `component_only=true` 报告，最大 256 KiB。工作区、入口、全项目 Python 摘要、验收目标、姿态、Docker 运行参数、连接配置和实际镜像 ID 均需一致。无法确认镜像时照常运行。命中时工具结果会标记 `cache_hit=true`，不生成交付文件。切换到整机验收、普通本地执行或下一轮时不复用。整机仍实际执行、导出并重开 STEP。

## 离线检查

在项目根目录运行。测试脚本模拟模型回复，既不读取模型密钥也不向模型发送请求。第一条测试命令可直接检查重复文本、调用数、失败保留和缓存失效。第二条使用已安装的 Docker 与预先构建的本地 worker 镜像。

```powershell
$env:PYTHONPATH = "$PWD/src;$PWD;$PWD/test"
.venv/Scripts/python.exe -m pytest -q -s test/test_tool_efficiency.py
$env:SCA_TEST_DOCKER = "1"
.venv/Scripts/python.exe -m pytest -q -s test/test_tool_efficiency.py -k real_image
```

真实容器用例对同一零件执行两次子件检查，再运行一次最终验收。三次工具调用应产生两次 worker 执行。计时覆盖入口预检查和镜像检查。单个样本只用于确认机制，系统负载与容器冷启动会影响时间。

## 从已有追踪估算重复文本

以三组工业装配六轮的脱敏任务追踪为例，逐次累加每个 `provider` 事件前的工具响应正文，原始为 2,007,767 个字符，按当前规则重放后为 1,957,278 个字符，减少 50,489 个字符，约 2.51%。下面的脚本可在包含多份 `trace.json` 导出文件的目录上复算。替换第一行目录后，在项目根目录执行。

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
