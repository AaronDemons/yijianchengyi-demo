# 消息与多页页面直达、刷新修复

通知页、多页项目页和项目内编辑页此前可通过前端导航进入，但直接打开链接或刷新会由后端返回 404。本次为三个已有 Vue 页面补齐 FastAPI 的显式 HTML 入口，方便后续模型联调、多页创作及编辑流程使用同一构建服务。

## 改动范围

- `/notifications`
- `/projects/{project_id}`
- `/projects/{project_id}/pages/{task_id}`

三个地址复用既有前端文件处理器，不增加全局路径回退，不修改 API、数据库、Provider、排版编辑或多页业务逻辑。HTML 页面只返回通用应用入口，项目与页面数据仍由带会话校验的 API 获取。API 不存在、跨会话资源、缺失 JS/CSS 和未知页面仍返回结构化错误；未构建前端时仍明确报错。

## 实际验证

基线：`8a8b7452208a3fc99d6c4e4cec34fd7e2893234f`。验证日期：2026-12-08，文本模型为 Mock。

| 检查 | 实际结果 |
| --- | --- |
| 修复前运行新增路由回归 | 8 项失败、16 项通过，记录了缺失入口及相关行为 |
| 修复后新增路由回归 | 24 项通过，已包含在下面的相关测试集合内 |
| 路由、健康配置、项目及通知相关后端测试 | 65 项通过 |
| 改动文件 Ruff 检查 | 通过 |
| 严格契约检查 | 16 个操作、16 个模板、2 个示例及标准校验通过 |
| 实际构建页面与 Chromium | 消息、真实项目、项目内编辑页的直达和刷新共 6 项检查通过 |

测试使用隔离数据库、测试构建目录和本地 HTTP 服务，未操作公网运行数据。浏览器检查使用基线相同前端源码的构建产物；本次没有修改前端。

## 可复现检查

先按项目开发文档准备后端锁定环境，在 `backend/` 执行：

```sh
uv run --frozen python -B -m pytest tests/test_frontend_routes.py tests/test_health.py tests/test_projects_v2.py tests/test_notifications_v2.py -q
uv run --frozen python -B -m ruff check app/main.py tests/test_frontend_routes.py
uv run --frozen python -B ../scripts/check_contracts.py --strict
```

新增测试通过临时 `dist/index.html` 独立校验后端文件服务，不要求先构建前端。浏览器复验则需要实际构建前端并启动同源服务：

1. 建立会话，新建一个多页项目并添加页面。
2. 在地址栏直接打开 `/notifications`，刷新后仍能看到“处理消息”。
3. 直接打开真实 `/projects/<项目ID>`，刷新后仍能读取该项目。
4. 直接打开 `/projects/<项目ID>/pages/<页面ID>`，刷新后仍能进入编辑页并看到“返回项目”。
5. 换一个会话，原项目及页面 API 应返回 JSON 404；页面入口能加载不代表获得他人数据访问权限。

## 后续开发衔接

新增创作向导等前端地址时，应同时登记 Vue 路由、后端构建服务入口和相应路由回归。不要通过全局 HTML 回退掩盖接口或静态资源错误。本修复可与模型、整套生成及编辑体验任务分别审阅。

本记录是实际本地实现与检查说明，不代表服务器 CI、真实模型联调、性能验收或另一位成员独立验收。公开 Demo 不包含学校 GitLab 的成员台账工具，本次不替任何成员认领、验收或计入 GitLab 模块贡献。
