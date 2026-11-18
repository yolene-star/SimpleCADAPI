# 工程环境验证记录

日期：2026-11-18。平台：Windows x86_64。

| 项目 | 已验证结果 |
| --- | --- |
| 独立目录 | cad-agent-project3，自身独立 Git 历史及 .venv |
| Python | CPython 3.12.13，由 uv 安装 |
| uv | 0.11.7 |
| SimpleCADAPI | 2.3.0.post1，包含 editor，安装预编译 wheel |
| 锁文件 | `uv sync --locked` 成功，解析 57 个包 |
| Ruff | `ruff check .` 与 `ruff format --check .` 成功 |
| 几何测试 | 2 passed：10×20×30 mm 与 2.5×7×4 mm 实体 |
| 测量与往返 | 有效闭合单实体，包围盒/体积符合预期，STEP 导出重读后再次测量；测试容差 1e-6 |
| 打包 | `uv build` 成功生成源码包及 Python wheel |
| 编辑器 | 官方 u_link 示例复制到 outputs/sca-u-link；编辑器仅绑定 127.0.0.1，HTTP 200 且返回 HTML，探测结束已停止服务 |
| 忽略规则 | .env、.venv、outputs、.tools 已检查为忽略，.env.example 可提交 |

## 已处理的环境差异

机器默认 Python 3.14 不兼容 SCA，项目固定使用 3.12。
uv 缓存与项目不在同一磁盘，首次安装会提示无法硬链接并回退复制，不影响结果。
pytest 默认的系统临时目录在不同执行上下文中出现权限不一致；
测试临时目录已统一为仓库根目录的 `.pytest-tmp`，该目录被 Git 忽略。
最初使用 outputs/ 下的路径时，干净 CI 没有其父目录而失败；改为根目录直接子目录解决此问题。
该路径仅供 pytest 使用，pytest 每次运行会清理它，不存放个人文件。

## 验证范围

这是工程环境验证，不是 CAD Agent 功能验收。当前不加载 .env、不调用在线模型、
不运行模型生成的代码。SCA 编辑器验证覆盖服务启动与页面响应，未自动验证所有浏览器交互。
三类 Agent 任务及其容差见 benchmarks/README.md，尚无 Agent 实验结果。

GitHub 创建、可见性、CI 与协作设置在完成远端配置后记录。
