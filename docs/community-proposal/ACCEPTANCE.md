# 第二阶段社区范围与联调清单

## 范围记录

2026 年 12 月 7 日，基于已合入的社区[前端](https://github.com/zmxcv294/yijianchengyi-demo/pull/3)、[后端](https://github.com/zmxcv294/yijianchengyi-demo/pull/4)和[原型确认清单](README.md)记录当前组内实现口径。已有资料可追溯到组内用于开发和联调的方案。甲方书面确认仍待归档。

| 范围 | 当前实现口径 |
| --- | --- |
| 展示 | 浏览已审核发布的社区模板，内置模板可从创作页和工作台选择 |
| 权限 | 游客可浏览，登录成员可复制允许复制的发布版本，仅浏览模板显示只读提示 |
| 筛选及详情 | 按模板名称或公开发布者、作品类型与设计风格查找，查看来源及发布版本 |
| 复制去向 | 创建私有模板草稿并进入工作台；重试沿用同一个幂等键 |
| 验收 | 发布、筛选、详情与权限、复制、草稿打开和切换；另复验内置模板建稿 |

## 集成与复验

本轮以 GitHub `main` 的 `c1e893c` 为基线，该版本包含[审核发布修复](https://github.com/zmxcv294/yijianchengyi-demo/pull/7)。社区前端的回归来自[12 月 3 日验收证据](../acceptance/2026-12-03-d522608/tests/frontend/community-audit.spec.ts)，现在随前端测试套件运行。

| 事项 | 当前证据与后续动作 |
| --- | --- |
| 草稿切换 | 从复制链接打开草稿甲，再选草稿乙并刷新列表，编辑器和 URL 均指向草稿乙；首次加载失败可以重试。 |
| 页面直达 | 本地构建版直接访问 `/community` 返回页面；复制后刷新工作台链接可重新打开同一草稿。 |
| 403 分类 | `ACCOUNT_BANNED` 显示账号停用信息。只有 `COPY_FORBIDDEN` 将当前模板显示为仅浏览。复制重试保留请求体和幂等键。 |
| 社区前端独立复验 | 在修复 PR 当前提交复跑社区前端测试，并核对草稿刷新和两种 403 的界面。 |
| 统一版本 | 合入后记录统一提交 SHA，部署后核对测试环境使用同一版本。真实模型回归需使用已集成的 Provider 版本单独记录。 |
| 部署交叉复验 | 需部署负责人提供目标环境、部署版本和连接、备份恢复记录，再在隔离数据或测试环境复验。 |
| 学校 GitLab | 本次网络连接中断。恢复连接后核对共享分支、社区提案及 CI 当前状态，再按项目规则更新。M26 启动前核实 M08、M22、M23 是否已验收。 |

前端运行方式见[联调说明](INTEGRATION.md)。本地执行 `npm run lint`、`npm run test:unit -- --run`、`npm run build` 均通过，单元测试共 31 项，其中社区与工作台回归 5 项。

在 `backend` 目录执行下列命令，本地 13 项通过。真实渲染使用本机 Edge，文本模型为 Mock。

```powershell
$env:YCY_BROWSER_CHANNEL = 'msedge'
uv run --frozen python -B -m pytest -q tests/test_community_backend.py tests/test_template_workbench_v2.py::test_only_other_reviewer_can_approve_immutable_publication
```

另用本机 Edge、构建后的前端、实际 HTTP 服务及隔离 SQLite 复验。以两个测试账号完成审核发布，直接访问社区页，按署名和类型筛选，从详情复制并在工作台刷新。首次复制返回 201，同键重试返回 200 和相同草稿 ID，另一账号读取草稿返回 404。复验可按相同步骤使用[联调说明](INTEGRATION.md)启动本地 Demo。部署环境及真实模型由集成人员在统一版本另行复验。
