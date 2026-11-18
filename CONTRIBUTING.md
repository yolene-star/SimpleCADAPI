# 协作规范

## 每个任务的基本流程

1. 用功能任务 Issue 写清目标、输入输出、验收条件和依赖，由一名负责人推进。
2. 从最新 `main` 建短期分支：`feat/12-session-state`、`fix/18-step-export`、`docs/7-report`。
3. 小步提交，推荐 `feat:`、`fix:`、`test:`、`docs:`、`chore:` 前缀。
4. 本地运行以下检查，PR 中描述改动和验证证据，并用 `Closes #编号` 关联 Issue。
5. 另一名组员评审，CI 通过后 squash merge；删除合并后的分支。

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
```

自动格式化：`uv run ruff format .`。自动修复静态检查：`uv run ruff check --fix .`，修复后检查差异。
Windows/Linux 均使用相同命令。CI 的几何测试不调用在线模型，不消耗 API 额度。

## 评审要求

- 接口改动先同步消费者，并同步样例与文档。
- 测试覆盖实际行为；不能以“没抛异常”代替几何或需求验收。
- 模型测试明确单位、几何测量方式、容差、随机性和运行版本。
- 尺寸修改不得丢失未改变的要求；失败也需保留可复现证据。
- 不提交密钥、个人环境、下载数据集、大视频或批量运行结果。
- 使用 AI 或外部代码时核对正确性，记录来源和自主实现范围。

## 完成定义

代码可复现、测试和 CI 通过、文档更新、评审完成，且关联 Issue 的验收条件有证据。
若私有仓库套餐不支持强制分支保护，由组长按此约定执行，不视为已经配置强制保护。

## Git 操作示例

```sh
git switch main
git pull --ff-only
git switch -c feat/12-session-state
# 完成修改和验证
git add src tests docs
git commit -m "feat: retain session requirements"
git push -u origin feat/12-session-state
```

在 GitHub 创建 PR；不要将示例文件路径或 Issue 编号原样用于无关修改。
