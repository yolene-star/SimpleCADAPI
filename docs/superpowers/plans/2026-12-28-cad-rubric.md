# CAD 智能体评分改进执行计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 让助教从交付包独立复核模型，并让复杂装配从澄清、实测、修复到正式交付都留下可复查的记录。

**Architecture:** 保留 SimpleCADAPI、现有 Skill 路由和断网执行器。在直连入口统一确认关键约束，用实测结果驱动原有修复循环。将实验配置、尝试次数、真实模型行为、独立几何对照分开记录。

**Tech Stack:** Windows PowerShell、Python 3.12.13、SimpleCADAPI 2.3.0.post1、marimo 0.25.2、pytest、Linux Docker、STEP。

**Spec:** 助教 Project 3 两页评分表，按下表链接的 GitHub 现状和验收条件执行。基线为 `work@205a6631`，另有本机实验改动。复核时 17 个测试文件中 179 项通过、3 项需要 Docker，另有断网法兰 52 项通过。此处数据仅作起点。

## Global Constraints

- P0 先消除复核故障，再对齐预算、确认需求、补几何实测。P1 用同一候选版本组织实验与交付。图文和 Infra 加分合计最多 5 分，总评封顶 100。
- 首先执行 `git status --short --branch`，保留原有 16 个修改或新增文件。按任务只暂存本次改动，核对 `git diff --cached`；工作区已有的实验开关默认关闭，归档明确启用状态。
- 原有 32 轮上限、隔离执行 180 秒超时、正式版本与草稿分离继续生效。不以快照、候选件、未测量项充当完整验收。
- 先做离线测试。本计划不发起付费请求；真实模型实验另按当次授权限制提示、文件、请求和重试总数。不得提交密钥、聊天数据库或原始私有工作区。
- 如触及工作台交互，先读 `design.md` 与 `docs/codex-cad-workspace.html`。沿用原界面约定。
- 以下按独立可验收任务提交。每项开始时先运行给出的失败用例，完成后重跑并记录实际结果。每个 Issue 按完整原验收条件核对，未完成部分留在开放状态。

| 顺序 | 任务与追踪 | 前置 | 交付判据 |
|---|---|---|---|
| 1 · P0 | [#45 复核](https://github.com/yolene-star/cad-agent-project3/issues/45) | 无 | 空目录可重建，错配置、错文件能检出 |
| 2 · P0 | [#46 预算](https://github.com/yolene-star/cad-agent-project3/issues/46) | 无 | 真实额度封顶，能交付的末轮不丢失 |
| 3 · P0 | [#2 澄清](https://github.com/yolene-star/cad-agent-project3/issues/2#issuecomment-8138213465) | 无 | 缺失与冲突先问，补答后续建 |
| 4 · P0 | [#4 几何](https://github.com/yolene-star/cad-agent-project3/issues/4#issuecomment-8138214627) | 3 | 错件触发修复，按原要求复验 |
| 5 · P1 | [#5 四杆自然语言改径](https://github.com/yolene-star/cad-agent-project3/issues/5#issuecomment-8138215662)，[已有 #20](https://github.com/yolene-star/cad-agent-project3/issues/20#issuecomment-8138216847) | 2、4 | 模型改动与公式联动分别取证 |
| 6 · P1 | [#5 三组作品](https://github.com/yolene-star/cad-agent-project3/issues/5#issuecomment-8138215662) | 1、4、5 | 三组源码、STEP 和原始测量可追溯 |
| 7 · P1 | [#23 Infra](https://github.com/yolene-star/cad-agent-project3/issues/23#issuecomment-8138222619) | 2、4 | 按相同预算和质量复算配对结果 |
| 8 · P1 | [#24 课程包](https://github.com/yolene-star/cad-agent-project3/issues/24#issuecomment-8138223843) | 1、6，纳入 7 已完成的结果 | 解压后按说明复现，报告、视频与提交版本一致 |
| 9 · P2 | [#25 图文](https://github.com/yolene-star/cad-agent-project3/issues/25#issuecomment-8138225231) | 3、4，可独立安排 | 同一文字换图改变实测几何，不阻断基础交付 |

### 运行环境

从仓库根目录执行。仅当修改 SDK 或验收代码后重建测试镜像；首次构建需准备依赖。

```powershell
$env:PYTHONPATH = "src;test;."
$env:PYTHONUTF8 = "1"
$env:Path = (Resolve-Path .venv/Lib/site-packages/simplecadapi.libs).Path + ';' + $env:Path
$py = (Resolve-Path .venv/Scripts/python.exe).Path
.\tools\sca-local.ps1 doctor
```

### 1. 先恢复无密钥课程复核

**文件与接口**　修改 `tools/check_submission.py`、`tools/package_course.py`、`src/simplecadapi/editor/local_agent.py` 和 `docs/submission/README.md`。新增 `docs/submission/agent-manifest.json`、`test/test_submission_config.py`。历史 `docs/submission/agent.json` 保持原样。

- [x] 用 `& $py tools/check_submission.py` 确认原故障为配置比对中止。核对归档提示在 `83226dd6`、`5f45b749` 一致，在 `205a6631` 已改变。工具列表另行逐项比对，保留来源和无法核实项。
- [x] 在测试文件写下差异用例。新增的检查函数输入为归档字节与清单中的 SHA-256 字符串，返回空值或抛出异常。

```python
import hashlib
import pytest
from tools.check_submission import verify_archive

def test_archive_rejects_edit():
    raw = b'{"tools":[]}'
    digest = hashlib.sha256(raw).hexdigest()
    verify_archive(raw, digest)
    with pytest.raises(ValueError, match="archive"):
        verify_archive(raw + b" ", digest)
```

- [x] 先跑 `& $py -m pytest -q test/test_submission_config.py`。在复核脚本实现以下历史完整性检查，配合清单内独立记录的生成版本和文件摘要。

```python
def verify_archive(raw: bytes, expected: str) -> None:
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("archive configuration digest mismatch")
```

- [x] 从 `local_agent.generate` 提取系统指令和初始、选路后工具构造逻辑，复用同一函数生成当前配置清单。对比实际模拟请求中的系统消息、可用工具和 `read_skill`；动态暂停单独从逐轮事件核对。不要将新构造的当前清单声明为历史模型收到的内容。变更系统提示、替换旧 STEP、修改源码分别应失败。
- [x] 运行 `& $py -m pytest -q test/test_submission_config.py test/test_live_flange_archive.py test/test_modeling_skill.py`，再跑复核命令。预期 52 项、一个有效实体、体积偏差 ≤0.001 mm³、双向差体积 ≤0.000001 mm³。提交说明用 `fix: verify historical and current agent configurations separately`。任务 8 在最终包复验后再关闭 #45。

### 2. 将调用预算传递到试跑和收尾

**文件与接口**　修改 `src/simplecadapi/editor/local_agent.py`、`direct_chat.py`、`assembly_progress.py`、`probe_budget.py`（同目录）、`test/test_agent_final_turn.py`、`test/test_assembly_progress.py`。运行器提供“下一次尝试前剩余次数”的只读回调，保留外层硬上限。无回调时沿用原有 32 轮行为。

- [x] 将下列参数化测试加入末轮测试文件，先跑 `& $py -m pytest -q test/test_agent_final_turn.py`。同文件现有 `_finish` 使用 32 次固定回复，另将序列长度改为按可用轮数构造，0 次时不调用供应商。

```python
from simplecadapi.editor.local_agent import remaining_requests

@pytest.mark.parametrize("step,left,want", [
    (1, None, 32), (1, 31, 31), (31, 1, 1), (32, 8, 1), (3, 0, 0)
])
def test_effective_budget(step, left, want):
    assert remaining_requests(step, left) == want
```

- [x] 在 `generate` 进入每轮和每次真实重试前重新读取额度。只由外层计数器扣减一次。把有效截止轮传给进度、试探限额和末轮提示，拦截未发送的请求不计入模型用量。

```python
def remaining_requests(step: int, left: int | None) -> int:
    internal = max(0, MAX_ROUNDS - step + 1)
    return internal if left is None else max(0, min(internal, left))
```

- [x] 请求前为 0 则停止。最后一次工具结果先经 `ModelOutcome._can_finish_at_limit`，要求整机、完整覆盖、检查全过、STEP 与源码一致，之后才推进正式指针。静态目标通过优先交付；用户要求的运动仍需验证。模拟中途连接重试、局部覆盖、改后未验证、中断和余额 0；部分覆盖的原输送轴不应因预算修复而自动成功。
- [x] 执行 `& $py -m pytest -q test/test_agent_final_turn.py test/test_assembly_progress.py test/test_probe_budget.py test/test_agent_usage.py test/test_provider_stream.py`。对照 trace 逐项确认“尝试、已发、收到用量、本地拦截”。提交说明用 `fix: honor remaining provider attempts during assembly delivery`。

### 3. 先澄清轴套配合，再进入建模

**文件与接口**　新增 `src/simplecadapi/editor/fit_requirements.py`、`test/test_fit_requirements.py`。在 `local_agent.generate` 复用 `plate_requirements.py` 的同会话事件机制，将确认后的毫米值交给 `assembly_requirements.py`。保留非配合请求和原有孔板、法兰路径。

- [x] 写入以下离线测试，运行 `& $py -m pytest -q test/test_fit_requirements.py`。初始失败应能看到模型被过早调用。

```python
from test_plate_requirements import setup, send

def test_fit_conflict_waits(tmp_path):
    client, thread = setup(tmp_path)
    parts = send(client, thread, "轴径20 mm，轴套内径18 mm，要求径向间隙0.1 mm", "a")
    client._agent_request.assert_not_called()
    assert "20.2" in parts[0]["content"]["text"]
    assert not list(tmp_path.rglob("*.py"))
```

- [x] 仅对明确轴孔配合识别直径、间隙类型、单位与来源。缺值、类型歧义或冲突时发出 `fit_requirements` 事件并返回；建议与已确认字段分开。径向间隙及直径间隙的候选公式分别为：

```python
def suggested_bore(shaft_mm: float, gap_mm: float, kind: str) -> float:
    return shaft_mm + {"radial": 2, "diametral": 1}[kind] * gap_mm
```

- [x] 将“轴长 100 mm，轴径待定，套长 40 mm，要求间隙配合”分两轮补全。验证旧长度保留、20.2 必须确认、拒绝建议后以新回复为准、跨线程不串值、单位换算及完整请求直通。对过盈和多组配合不套用单组间隙公式。
- [x] 跑 `& $py -m pytest -q test/test_fit_requirements.py test/test_plate_requirements.py test/test_flange_edits.py test/test_assembly_wording.py`。提交说明用 `feat: clarify conflicting shaft and sleeve requirements before modeling`。

### 4. 把装配局部特征纳入原条件复验

**文件与接口**　修改 `src/simplecadapi/editor/assembly_requirements.py`、`assembly_geometry.py`、`model_acceptance.py`（同目录）及 `test/test_assembly_acceptance.py`、`test/test_assembly_coverage.py`、`test/industrial_oracle.py`。沿用现有 `check`、`emit` 和 coverage 格式，独立对照不得调用运行时被测函数。

- [x] 先用以下测试验证实测轴孔间隙及偏心，运行 `& $py -m pytest -q test/test_assembly_acceptance.py -k measured_fit`。两条轴向平行时，圆心输入必须投影到同一世界坐标截面；非平行先报告轴向偏差。

```python
from simplecadapi.editor.assembly_geometry import measured_fit

def test_measured_fit():
    gap, offset = measured_fit(20, 20.2, (0, 0), (0.3, 0.4))
    assert gap == pytest.approx(0.1)
    assert offset == pytest.approx(0.5)
```

- [x] 在现有放置后实体测量路径中取真实内外壁与轴线。分别报告名义径向间隙、同轴偏差和干涉。圆心偏移不可被孔径正确掩盖。

```python
def measured_fit(shaft_d: float, bore_d: float, shaft_xy: tuple[float, float],
                 bore_xy: tuple[float, float]) -> tuple[float, float]:
    return (bore_d - shaft_d) / 2, math.dist(shaft_xy, bore_xy)
```

- [x] 对沉孔保留同心内壁的轴向范围，按入口端面到台阶面测深，继续按小孔计一次孔数。对直槽用长边方向和截面定位，沿板厚检查材料残留。分别造 Ø10 深 3 实际深 2、沿 X 改成沿 Y、5 mm 厚通槽残留 0.5 mm 的错件；再各造正确件。只有相应局部测量失败才算成功拦截。
- [x] 对未识别轴向、模糊零件对应和缺少目标保留 `unverified`。错误反馈至少含实例、特征、目标、实测、偏差和容差。修复后仍用原确认目标验证；同时保留缺销、错座距、错位的旧回归。
- [x] 重建镜像并执行下列回归。记录正反例的差异、修复次数和每项覆盖状态。提交说明用 `feat: measure assembly fits, counterbores and slot openings`。

```powershell
& $py tools/model-worker/build.py
$env:SCA_TEST_DOCKER = "1"
& $py -m pytest -q test/test_assembly_acceptance.py test/test_assembly_coverage.py test/test_industrial_regression.py test/test_placement_reference.py
```

### 5. 四杆自然语言改径实验

**文件与接口**　新增 `tools/bench_linkage_chat.py` 和 `test/test_linkage_chat.py`。复用 `tools/bench_linkage.py` 的 `inspect(folder, diameter)`，它会写出 STEP 和测量文件，故输入必须为独立复验目录；保留原 Agent 交付文件供比对。

- [x] 新建一个隔离任务副本，输入仅限 `examples/four_bar_linkage` 中经核准的源码。首轮“运行当前四杆机构，检查销轴和各处间隙，保存基准”，第二轮“把四根销从 Ø4 改为 Ø5，保持径向间隙、销头外伸、轴距、层间隙及装配位置，不新增干涉”。要求同一 thread，脚本不得替模型写入改径参数。
- [x] 在测试文件中以既有数据写出检查，先故意将副本中一个孔径改为 4.1 确认失败。对两份独立复验输出复用下列函数，另断言四轴中心逐一不变、轴距分别为 40、20、50、35 mm，导出均为 8 实体且无未许可交叠。

```python
import json
from pathlib import Path

def check_after(data):
    ends = [p for link in data["links"].values() for p in link["ends"].values()]
    assert len(ends) == 8 and len(data["pins"]) == 4
    assert all(p["diameter"] == 5 for p in data["pins"].values())
    assert all((p["bore"], p["radial_gap"], p["axis_error"]) == (5.1, 0.05, 0) for p in ends)
    assert data["layer_gap"] == 0.3

def test_four_bar_reference():
    check_after(json.loads(Path("docs/evidence/linkage/after.json").read_text("utf8")))
```

- [x] 跑 `& $py -m pytest -q test/test_linkage_chat.py test/test_linkage_poses.py`。再核对脱敏日志中同线程、真实工具写入、两次整机验收和 STEP 摘要。脚本回放只验流程，缺真实授权时保留为待实测，不能替代自主修改。提交说明用 `test: separate agent linkage edits from parametric replay`。

### 6. 建立三组作品的提交索引

**文件与接口**　新增 `docs/evidence/cases.json`、`test/test_course_cases.py`。读取 `docs/evidence/flange-live.json`、`docs/evidence/linkage/` 和双导轨实验中经脱敏核准的前后文件。每组使用包根相对路径，绑定真实来源版本、任务 ID、模型、提示、容差、耗时、重试和失败原因。

- [x] 下列测试先因索引缺失失败。实现索引时为每个制品保存相对路径及 SHA-256，至少覆盖参数化源码依赖、脱敏调用、前后 STEP、视图及测量。用 `hashlib.sha256(path.read_bytes()).hexdigest()` 产生摘要，拒绝混用不同任务的文件。

```python
import hashlib, json
from pathlib import Path

def test_cases():
    root = Path.cwd().resolve()
    cases = json.loads((root / "docs/evidence/cases.json").read_text("utf8"))
    assert set(cases) == {"flange", "linkage", "hsr"}
    for case in cases.values():
        files = case["files"]
        assert {"source", "trace", "before_step", "after_step", "measurements", "view"} <= files.keys()
        for item in files.values():
            p = (root / item["path"]).resolve()
            assert p.is_relative_to(root)
            assert hashlib.sha256(p.read_bytes()).hexdigest() == item["sha256"]
```

- [x] 法兰复核改厚 10→12、增删 Ø4 通孔、PCD 82 与八孔保留；四杆区分脚本与任务 5；双导轨确认 23 件中 2 条轨道固定，另 21 件沿 +X 移动 40 mm。历史快照和失败样本列在单独的尝试记录中。
- [x] 跑 `& $py -m pytest -q test/test_course_cases.py test/test_live_flange_archive.py test/test_linkage_chat.py`。抽换一份旧 STEP，确认摘要和独立几何复查均能发现。提交说明用 `docs: index three reproducible CAD cases and their measurements`。

### 7. 复算与重复验证 Infra

**文件与接口**　新增 `tools/compare_infra.py`、`test/test_compare_infra.py`。先读本地 `output/assembly-pacing-ab/{baseline,current}.csv` 和两批 metrics，再把核准的脱敏表归入 `docs/evidence/infra/`。保留 `docs/assembly-pacing-experiment.zh-CN.md` 的预算差异说明。

- [x] 将下列离线复算保存为测试，故意重复一项任务时应被拒绝。在工具中提取按任务 ID、初始版本和轮次配对的逻辑，显式处理旧表不同列名和起点差异。

```python
import csv
from pathlib import Path

def load_rows(folder, name):
    with (folder / (name + ".csv")).open(encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len({r["任务"] for r in rows}) == 6
    return {r["任务"]: int(r["总 Token"]) for r in rows
            if (r.get("严格结果") or r.get("严格交付")) in {"交付", "达标"}}

def test_original_pair():
    folder = Path("docs/evidence/infra")
    a, b = (load_rows(folder, n) for n in ("baseline", "current"))
    common = a.keys() & b.keys()
    assert len(a) == len(b) == 5 and len(common) == 4
    assert [sum(table[k] for k in common) for table in (a, b)] == [3973552, 3957609]
```

- [x] 跑 `& $py -m pytest -q test/test_compare_infra.py`。全量总 Token 应为 7,633,029 和 7,091,675。两边均通过四项只是描述性统计，不能忽略追问起点、每题 32/31 次可用请求及失败样本差异。
- [x] 建议用双导轨初建与输送轴初建，各做三对交替顺序实验。固定镜像、模型、初始目录、缓存策略、代码及请求预算，仅切换装配提示。先明确真实请求上限与费用范围。逐次保留输入、输出、缺失 usage、修复次数、首次合格秒数、交付秒数与失败分类。仅同条件且均合格的配对计算相对节省，另报全样本成功率与离散程度。不能用离线并行计时替代整机耗时。
- [x] 将脚本与脱敏复算数据提交为 `test: reproduce matched CAD performance comparisons`。重复实验缺失或出现退化则如实记录，#23 保持开放。

### 8. 整理材料并验收最终 ZIP

**文件与接口**　修改 `docs/submission/README.md`、`tools/package_course.py`、`docs/submission/demonstration.webm`，保留历史回放或明确列出新增实操片段。新增 `test/test_course_package.py`。

- [x] 对当前旧包运行下面的完整性断言，预期新索引缺失。将任务 1、5、6、7 所需的已提交文件与工业用例、检查器和相关依赖纳入白名单。不可整目录收录本地 output。

```python
from zipfile import ZipFile

def verify_package(path):
    with ZipFile(path) as z:
        names = set(z.namelist())
        assert {"REVISION.txt", "SHA256SUMS.txt", "docs/evidence/cases.json",
                "docs/submission/agent-manifest.json", "test/industrial_cases.py",
                "test/industrial_oracle.py", "docs/submission/demonstration.webm"} <= names
        assert not any({".env", ".sca-editor", ".git"} & set(n.split("/")) for n in names)
```

- [ ] 报告明确引用、上游能力、自研三模块、实际成员分工及失败归因。视频展示新建、澄清、生成、打开本轮模型、修改和检查，避免暴露凭据。确认分工后记录，不能推断署名。更新包内链接和示例启动路径。
- [x] 提交候选版本 `docs: package verified course examples and demonstration` 后运行下方命令。打包只读取 HEAD，先核对候选提交包含预定文件。解压到新目录，按包内说明重新安装、构建前端及镜像，重新设置当前目录的 Python 路径，禁止沿用原仓库的虚拟环境。

```powershell
& $py tools/package_course.py
$revision = git rev-parse --short=8 HEAD
$zip = "output/project3-$revision.zip"
$dest = Join-Path $env:TEMP ("sca-review-" + [guid]::NewGuid().ToString("N"))
Expand-Archive -LiteralPath $zip -DestinationPath $dest
Get-Content -LiteralPath (Join-Path $dest "REVISION.txt")
```

- [x] 在原仓库用 `verify_package` 检查生成的 ZIP，在新环境按复核文档运行 doctor、`tools/check_submission.py` 和三组制品核验。保留包 SHA-256、版本、实测和启动记录；抽查报告链接、播放视频和打开最终 STEP。核对 #45、#5、#24 各自验收条件后分别处理状态。

### 9. 可选图文对照

**文件与接口**　先在 `src/simplecadapi/editor/direct_chat.py` 与 `local_agent.py` 核对供应商图片能力和附件传递，再改工作台。新增 `test/test_image_requirements.py` 和 `docs/evidence/image-pair/`。没有图片能力时明确反馈，不丢图继续建模。

- [ ] 自制两张图，只在图片中标明 Ø6 和孔中心。统一输入“制作 100×60×5 mm 矩形板，按图加工通孔”。板中心为原点，A 孔心 (±35, 0)，B 孔心 (±35, ±15)。答案只供独立验收。先跑模拟附件与冲突测试，再按授权进行真实图文调用。
- [x] 将下列断言接到独立 STEP 测量结果，输入为实测孔心、直径和贯穿标志。检查外形保持，模糊或矛盾尺寸先追问，纯文本路径无回归。

```python
def assert_image_holes(rows, expected):
    assert len(rows) == len(expected)
    assert all(abs(d - 6) <= 0.1 and through for x, y, d, through in rows)
    for cx, cy in expected:
        assert sum((x-cx)**2 + (y-cy)**2 <= 0.1**2 for x, y, d, through in rows) == 1
```

- [x] 运行 `& $py -m pytest -q test/test_image_requirements.py test/test_direct_chat.py test/test_plate_requirements.py`。归档同文两图、来源标注、回复、工具和两份 STEP，提交说明用 `feat: verify image-only CAD features across matched prompts`。若只有人工读图提示或模拟结果，不关闭 #25。

## 本轮执行记录

- 两个 work 分支均为 ddeb7ae8。已授权的付费测试全部结束，共 14 项、292 次请求、19,135,474 Token。未再调用供应商。
- 任务 1–4 完成。另在 0732f61b 修复双导轨同轴等径孔漏检、左手圆柱面内外壁误判。
- 任务 5–6 的两份真实四杆交付及六份结构样例见 dc119cea 和 c7b3486e。追问使用同一会话，独立测量与运行时覆盖分列。
- 任务 7 在 46fa31da 归档三对双导轨与三对输送轴。关闭与开启提示通过 4/6 和 5/6，三对均通过的任务合计 Token 减少 35.22%，交付耗时减少 26.37%。输送轴第三对出现退化，保留 #23。
- 任务 8 在 ddeb7ae8 打包。按用户确认先按模块说明，成员署名及个人分工待确认。 [报告](../../submission/README.md)
- 任务 9 在 88f468d3 实现 PNG 本地测量。两图仅由像素提取孔阵并真实建模。固定模型回复，未授权单独的外部视觉模型实测，保留 #25。
- [最终包复验](https://github.com/yolene-star/cad-agent-project3/issues/24#issuecomment-8141955183)显示全新目录安装、启动、镜像构建、52 项法兰检查、80 个实体重建、53 项选测和 4 项双导轨断网回归通过。#5 已关闭。
