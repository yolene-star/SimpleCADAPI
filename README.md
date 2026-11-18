# CAD Agent · Project 3

基于 SimpleCADAPI（SCA）的计算机图形学小组课程作业，独立于前两次作业。

当前阶段：工程环境搭建。尚未实现自然语言建模智能体；几何冒烟测试不代表完成课程任务。

私人仓库：[yolene-star/cad-agent-project3](https://github.com/yolene-star/cad-agent-project3)。
组员接受邀请后才能访问。

## 快速开始

安装 [Git](https://git-scm.com/)、[uv](https://docs.astral.sh/uv/getting-started/installation/)。
从本项目的私人仓库 Clone 后，在仓库根目录运行：

```sh
git clone https://github.com/yolene-star/cad-agent-project3.git
cd cad-agent-project3
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
```

uv 按 `.python-version` 使用 Python 3.12，并在需要时下载；首次安装需要网络。
`.venv` 为本项目专用，无需手动激活。不要使用系统 Python 3.14，也不要复用个人 Conda 环境。
依赖确切版本见 `uv.lock`；组员使用 `--locked`，不自行升级。

## 查看 SCA 模型

```sh
uv run sca --help
uv run sca example u_link
uv run sca edit u_link
```

建议在忽略提交的 `outputs/` 下运行官方示例，避免把第三方示例误当自主成果：

```sh
mkdir outputs
cd outputs
uv run --project .. sca example u_link
uv run --project .. sca edit u_link
```

编辑器只在本机使用；新建和分享前确认模型来源。课程作品需由小组自行实现流程与工具。

## 项目结构

| 路径 | 用途 |
| --- | --- |
| `src/cad_agent/` | 小组实现的 Agent 代码 |
| `tests/` | 自动化测试，包括真实 SCA/STEP 冒烟 |
| `prompts/` | 提示词、工具定义及版本说明 |
| `benchmarks/` | 任务输入、澄清/修改脚本和验收标准 |
| `examples/` | 小组维护的可复现用例 |
| `artifacts/` | 经筛选的提交证据及来源说明 |
| `outputs/` | 本地生成的模型、日志和缓存，不提交 |
| `docs/` | 环境、分工、验收和验证记录 |
| `.github/` | CI、Issue/PR 模板 |

## 小组协作

先读 [协作规范](CONTRIBUTING.md)、[分工与接口](docs/team.md) 和 [课程验收清单](docs/acceptance.md)。
任务用 Issue 分配，修改在短期分支完成，PR 关联 Issue；经过另一名组员评审和 CI 后合并。
初始任务见 [Issues](https://github.com/yolene-star/cad-agent-project3/issues)：
#1 接口约定，#2 需求与会话，#3 建模与执行，#4 检查与修复，#5 实验与交付。

API 配置示例见 `.env.example`。当前环境不加载 `.env`、不调用模型 API。
后续实现时须显式加载配置，避免在源码、日志或截图中暴露密钥。
模型生成代码必须在受限环境中执行，且有超时和修复上限；当前脚手架不提供执行沙箱。

## 依赖维护

只有维护者在专门 PR 中更新依赖：

```sh
uv lock --upgrade-package simplecadapi
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
```

提交 `pyproject.toml` 和 `uv.lock` 的相关变更，注明升级原因及几何测试结果。

## 要求与资料

- [课程 Project 3 要求](https://github.com/syby119/AICG-projects/blob/main/projects/project3/README-zh.md)
- [SCA 官方仓库与文档](https://github.com/PhySpace/SimpleCADAPI)
- [已确认的工程方案](docs/environment-design.md)
- [环境验证记录](docs/verification.md)

本仓库作为私人课程项目使用；第三方软件与引用材料遵守其原许可证，未默认为小组成果声明开源许可。
