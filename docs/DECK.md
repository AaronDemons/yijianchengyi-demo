# 整套演示：批量建页与图片式 PPTX 导出（角色 D）

状态：已实现，待 C/E/F 联调；作者：许铷恩。依赖角色 F 的 `docs/PLAN.md` 确认快照。
项目结构、逐页生成、重试、过期保护和 PDF 沿用 [多页项目](MULTIPAGE.md)；本文件只写新增部分。

## 接口

| 方法与路径 | 请求 | 说明 |
| --- | --- | --- |
| `POST /api/v2/projects/from-plan` | `{planId, expectedRevision}` | 读取 F 的确认快照，在**一个事务**内建项目和全部页面，提交后逐页排队生成。首次 201，`created=true`；同一计划同一确认版本重复请求返回 200、`created=false`、同一项目和同一批生成任务 |
| `GET /api/v2/projects/{projectId}/export?expectedRevision=&format=pptx` | — | 图片式 PPTX；`format` 省略或为 `pdf` 时仍是多页 PDF |

`from-plan` 响应：`{created, project, render}`。`project` 与 `GET /projects/{id}` 相同并新增 `source: {planId, planRevision, analysisMode}`（手动建的项目为 `null`）；`render` 与 `POST /projects/{id}/render` 相同（`queued/skipped/failed`）。排队失败（如 `QUEUE_FULL`）的页面可稍后用 `/render` 重试。

错误：

| HTTP | code | 触发 |
| --- | --- | --- |
| 404 | `NOT_FOUND` | 计划不存在或不属于当前会话 |
| 409 | `PLAN_REVISION_CONFLICT` | `expectedRevision` 不是计划当前版本 |
| 409 | `CONFIRMATION_STALE` | 计划未确认或确认后又被修改 |
| 409 | `PAGE_LIMIT` | 计划页数超过 `MAX_PAGES`（10） |
| 422 | `PAGE_CONTENT_INVALID` | 某些页缺必填内容或超出模板容量；`details.pages[]` 给出 `index/kind/missingFields/overflow`，**不建任何页面** |
| 409 | `MIXED_PAGE_SIZE` | PPTX 导出时页面尺寸不一致（PDF 不受影响） |
| 409 | `PREVIEW_STALE` | 与 PDF 相同：有页面没有当前版本预览，`details.taskIds` 列出 |

## 页面映射与容量规则

模板：每页使用快照中的 `templateId`（F 已按类型、风格和容量校验）。16:9 演示用 `scenario=article_image`，全部为 1200×675 模板。封面/正文/结尾的差异化模板等 G 的视觉样例确定后在此补映射表，字段规则不变。

| 页面类型 | 标题/正文 | 时间/地点/主办方字段 |
| --- | --- | --- |
| `cover` 封面 | 计划的 `title`/`body` | 填入已确认事实；若 `body` 为空，改为把事实写成正文（不重复填字段） |
| `content` 正文 | 计划的 `title`/`body` | 留空；`body` 为空直接拒绝 |
| `closing` 结尾 | 同封面 | 同封面 |

- 事实按 `id`（`time/location/organizer`）对应字段，`id` 不匹配时按 `kind`（`time/location`）对应。
- 不截断、不补写：任何字段超出模板 `maxChars` 或必填为空，整套拒绝并返回页码，回到大纲修改。
- 每页 task 记录：`confirmedRevision=1`、`analysisMode` 继承计划、`analysis.facts` 只含本页实际显示的事实。用户之后改这一页，按单页规则重新确认、重新生成。

## 图片式 PPTX

- 每页一张幻灯片，图片为当前版本的服务器预览 PNG（透明处用模板背景色铺底），按项目页序。
- 幻灯片尺寸 = 页面像素 × 9525 EMU（96 dpi），1200×675 即 16:9；竖版海报保持 3:4，不拉伸、不裁切。
- 图片铺满整页；备注写明页码、标题和“内容修改请回网站重新生成后再导出”；图片替代文字为页标题。
- 文字不可在 PPT 中编辑，这是本轮约定（不做原生 PPT 对象）。

## 依赖

新增 `python-pptx==1.0.2`（含 `lxml`、`XlsxWriter`）。拉取本分支后在 `backend` 运行 `uv lock` 更新锁文件，部署镜像需重新构建。

## 验证

`backend/tests/test_deck_v2.py`：映射与幂等、确认失效/越权、空页拒绝且不建项目、PPTX 16:9 铺满且按排序、改页后 PPTX/PDF 都被拦截。
