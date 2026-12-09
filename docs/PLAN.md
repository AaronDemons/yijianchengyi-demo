# 整套规划、事实校验与统一确认（角色 F 最小契约草案）

状态：**待 C/D/E 对齐**。作者：牟弈宇，2026-12-08。基线：GitHub Demo `078dc27`。
本文件独立于 `docs/API.md`，不修改已冻结的 v1 契约；接口均为 `/api/v2` 增量。

## 1. 范围

用户一次输入整份资料，选择主题和页数，修改大纲，集中确认事实，再交给多页编排批量建页。
本契约只负责**规划与确认**：不负责模型传输（角色 C）、批量建页与导出（角色 D）、向导界面（角色 E）。

## 2. 接口

| 方法与路径 | 请求 | 说明 |
| --- | --- | --- |
| `POST /api/v2/plans` | `{rawText, scenario, style?, pageCount?}` | 201。创建草稿，`revision=1`，`status=draft` |
| `GET /api/v2/plans` | — | 当前会话最近 50 条 |
| `GET /api/v2/plans/{planId}` | — | 完整计划，含 `outline`、`plan`、`confirmedRevision` |
| `PATCH /api/v2/plans/{planId}` | `{expectedRevision, rawText?, outline?, style?, pageCount?}` | 修改原文/大纲/主题/页数；`revision+1`，清空计划与确认，回到 `draft` |
| `POST /api/v2/plans/{planId}/generate` | `{expectedRevision}` | 同步生成（Mock 即时；真实模式受 120 秒超时约束）。成功 `revision+1`，进入 `needs_input` 或 `needs_confirmation` |
| `POST /api/v2/plans/{planId}/confirm` | `{expectedRevision, confirmedFactIds[]}` | 集中确认；不递增 `revision`；`status=confirmed`，写入不可变快照 |
| `GET /api/v2/plans/{planId}/snapshot` | — | 只有 `confirmedRevision == revision` 才返回；供角色 D 消费 |

向导后端入口：`GET /wizard` 返回前端入口（角色 E 的路由名固定为 `/wizard`）。

## 3. 数据结构

```json
{
  "id": "uuid",
  "revision": 2,
  "status": "needs_confirmation",
  "rawText": "整份资料原文",
  "scenario": "poster",
  "style": "fresh",
  "pageCount": 6,
  "outline": [{"title": "封面标题", "body": "封面正文"}],
  "plan": {
    "title": "秋日读书会",
    "theme": {"scenario": "poster", "style": "fresh"},
    "pages": [
      {"index": 0, "kind": "cover", "title": "秋日读书会", "body": "……", "templateId": "poster-fresh-v1"}
    ],
    "facts": [
      {"id": "time", "kind": "time", "value": "2026年11月7日14:00"}
    ],
    "warnings": []
  },
  "analysisMode": "mock",
  "missing": ["time", "body"],
  "questions": [{"field": "time", "question": "活动或作品的时间是什么？"}],
  "confirmedRevision": null,
  "createdAt": "…",
  "updatedAt": "…",
  "lastError": null
}
```

约束：

- `pageCount` 1–10，默认 6（与角色 D 的 `MAX_PAGES` 一致）；`pages` 数量必须等于 `pageCount`，`index` 从 0 连续。
- `templateId` 必须在模板目录中存在且 `scenario` 一致；每页 `title`/`body` 不超过该模板字段 `maxChars`。
- `facts[].value` 必须能在 `rawText` 中原样定位；`id` 唯一。
- 计划 JSON 严格白名单，额外键直接拒绝；模型输出不能包含 HTML/CSS/SQL。

## 4. 版本与确认语义

1. 创建 `revision=1`；`PATCH`、`generate` 成功后 `revision+1`。
2. `generate` 以 `expectedRevision` 校验；冲突返回 409 `PLAN_REVISION_CONFLICT`（附 `currentRevision`）。
3. `generate` 先在短事务读取不可变输入，再在事务外调用 Provider/构建计划，最后重新校验 `revision` 并只按原版本写入；生成期间用户改大纲、页数或原文会得到 409，不会覆盖新版本。
3. 任何 `PATCH` 都会清空 `plan`、`confirmedRevision` 和快照，必须重新生成、重新确认；只改 `pageCount` 而未同时提交 `outline` 时，旧大纲一并清空。
4. `confirm` 要求 `status=needs_confirmation`、`expectedRevision` 当前、且 `confirmedFactIds` 恰好覆盖全部事实；不递增 `revision`，写入 `confirmedSnapshot`。
5. 确认后计划不可变；`snapshot` 仅在 `confirmedRevision == revision` 时返回，否则 409 `CONFIRMATION_STALE`。
6. 跨会话访问一律 404；匿名会话可创建计划，但角色 D 消费前必须由同一会话确认。

## 5. 错误码

| HTTP | code | 触发 |
| --- | --- | --- |
| 401 | `SESSION_REQUIRED` | 无会话 |
| 404 | `NOT_FOUND` | 计划不存在或不属于当前会话 |
| 409 | `PLAN_REVISION_CONFLICT` | `expectedRevision` 过期 |
| 409 | `PLAN_NOT_READY` | 未生成就确认，或状态不允许 |
| 409 | `CONFIRMATION_STALE` | 确认后计划又变化 |
| 422 | `PLAN_INVALID` | 字段、页数、模板或容量不合法 |
| 422 | `FACT_MISSING` | 事实未全部确认或原文无法定位 |
| 503 | `PLAN_GENERATION_FAILED` | 真实模式模型不可用/超时，原稿保留 |

## 6. Mock 与真实模式

- 默认 `analysisMode=mock`：按 `标题：`、`时间：`、`地点：`、`主办方：` 标签确定性提取；正文按句拆分并均分到各页；模板取该类型/风格下第一个可用模板。
- Mock 不截断原文：单句超过模板容量时按容量切分；仍无法满足则返回 `PLAN_INVALID`。
- 真实模式已接入 `app/providers/plan.py`（角色 C）；本服务只做输入构造、二次校验与确认；真实失败返回 503 `PLAN_GENERATION_FAILED`，不静默回退 Mock。

## 7. Provider 对接约定（角色 C）

输入（后端构造，客户端不可覆盖）：

```json
{
  "rawText": "整份资料",
  "scenario": "article_image",
  "style": "fresh",
  "pageCount": 6,
  "candidateTemplates": [
    {"id": "article-image-fresh-v2", "scenario": "article_image", "style": "fresh",
     "titleMaxChars": 24, "bodyMaxChars": 160}
  ],
  "outline": [{"title": "封面标题", "body": "封面正文"}]
}
```

输出（严格 JSON，白名单；`plan` 即第 3 节 `PlanDocument`）：

```json
{
  "plan": {"title": "…", "theme": {}, "pages": [], "facts": [], "warnings": []},
  "missing": ["time", "body"],
  "questions": [{"field": "time", "question": "活动或作品的时间是什么？"}]
}
```

- 模板：模型只能从 `candidateTemplates` 的 ID 中选择；本轮整套使用同一模板；服务端复核存在性、类型与容量，越权或超容量直接拒绝。
- 16:9 演示固定为 `article_image` + `modern` + `article-image-modern-v2`：`scenario=article_image` 未指定风格时默认 `modern`，候选模板只给 v2；海报仍按用户选择的风格筛选。
- 事实：本轮必须覆盖 time/location/organizer；姓名、金额、联系方式如出现则一并返回，并由服务端做原文定位；遗漏由服务端按 `missing` 置 `needs_input`。
- 空正文：正文页 body 为空时服务端置 `needs_input` 并给出 `questions`，不把空页交给角色 D。
- 超时/重试：规划请求使用独立配置 `LLM_PLAN_TIMEOUT_SECONDS`（默认 120）与 `LLM_PLAN_MAX_RETRIES`（默认 0），与单页分析分开。

## 8. 已知限制

- 本轮 `generate` 为同步接口；真实模型长耗时需要角色 E 配合显示等待与重试。
- 批量建页、PPTX/PDF 导出归角色 D；本服务只输出确认快照。
- 模板映射本轮每页使用同一模板；封面/正文/结尾的差异化映射由角色 D 与角色 G 的视觉样例决定。
