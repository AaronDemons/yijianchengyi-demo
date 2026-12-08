# 规划契约对齐清单（C/D/E）

配套 `docs/PLAN.md`（角色 F 最小契约草案）。请逐项回复「同意 / 调整为…… / 暂缓」，确认后按仓库契约流程冻结。

## 〇、已确认（2026-12-09）

- 角色 D：采用方案 A，已实现 `from-plan {planId, expectedRevision}`（PR #13）；直接消费 F 的快照格式；幂等键为 `planId + confirmedRevision`；页数上限统一 **10**，超过返回 `PAGE_LIMIT`；空正文页由 F 在 `generate` 阶段置 `needs_input`。
- 角色 C：首轮按 6 页准备，不改 `PlanDocument` 对外结构；Provider 输入/输出约定见 `docs/PLAN.md` 第 7 节。
- 角色 F 已同步：`MAX_PAGES=10`、`PATCH` 支持 `rawText`、空正文 `needs_input`、`generate` 事务外构建并在写回前复查 `revision`。

## 一、给角色 C（Provider）

1. 真实模式输出是否就是 `docs/PLAN.md` 第 3 节的 `PlanDocument`（`title/theme/pages[]/facts[]/warnings[]`）？若 Provider 内部结构不同，由谁做映射？
2. `pages[].templateId` 由模型选还是由服务端按主题/容量选？若模型选，是否只允许候选模板白名单内的 ID？
3. 真实模式的超时与重试：沿用单页 `120s / 0 次重试`，还是规划请求单独配置？
4. 模型不可达/超时/非法 JSON 时，F 返回 `PLAN_GENERATION_FAILED` 并保留原稿，是否满足 C 的验收口径？
5. `facts[].value` 的定位规则：必须原样出现在 `rawText` 中；模型改写过的值由 C 还是 F 负责回退到原文？

## 二、给角色 D（多页编排与导出）

1. 批量建页入口用哪个？
   - 方案 A：D 新增 `POST /api/v2/projects/from-plan`，入参 `{planId, expectedRevision}`，服务端读 F 的确认快照；
   - 方案 B：E 先调 F 的 `snapshot`，再把快照传给 D 的现有建页接口。
   建议 A，避免前端搬运整份计划。
2. 交接格式（F 已提供，D 直接消费）：

```json
{
  "planId": "uuid",
  "revision": 3,
  "confirmedRevision": 3,
  "snapshot": {
    "title": "秋日读书会",
    "theme": {"scenario": "poster", "style": "fresh"},
    "pages": [
      {"index": 0, "kind": "cover", "title": "…", "body": "…", "templateId": "poster-fresh-v1"}
    ],
    "facts": [{"id": "time", "kind": "time", "value": "…"}],
    "warnings": []
  }
}
```

3. 幂等：同一次「确认 → 建页」重复请求，D 用 `Idempotency-Key` 保证不产生重复项目/页面；F 的 `planId + confirmedRevision` 可作为幂等键的一部分。
4. 页数上限：F 允许 1–12，默认 6；D 的 `MAX_PAGES` 是 10。是否统一为 10，或由 D 在 from-plan 时拒绝超过 10 页？
5. 单页失败：D 按现有逐页 job 处理，F 不介入；导出仍由 D 校验 `PREVIEW_STALE`。

## 三、给角色 E（向导）

1. 向导路由固定为 `/wizard`（F 已加显式入口），是否同意？
2. 状态映射：`draft` 可改大纲；`needs_input` 显示缺失事实；`needs_confirmation` 可集中确认；`confirmed` 才允许「生成整套」。
3. 确认请求体：`{expectedRevision, confirmedFactIds[]}`，`confirmedFactIds` 必须覆盖 `plan.facts` 全部 id；E 不得在前端伪造 `confirmedRevision`。
4. 修改大纲后 F 会清空计划和确认（`revision+1`），E 需提示「需重新生成并确认」。
5. 刷新/直达：`GET /api/v2/plans/{id}` 可恢复向导；`/wizard/{planId}` 是否需要 F 加前端回退入口？请 E 确认路径格式。
6. `generate` 目前同步返回；真实模型下 E 需要显示等待与超时重试，是否接受？

## 四、待定决策（需要组内拍板）

| 编号 | 问题 | 建议 |
| --- | --- | --- |
| Q1 | `generate` 同步还是 202+job | 先同步（Mock 即时）；真实模式如需异步，再扩 job kind |
| Q2 | 页数上限统一为 10 还是 12 | **已定：10**，与 D 的 `MAX_PAGES` 一致 |
| Q3 | 封面/正文/结尾是否用不同模板 | 本轮同一模板；差异化映射由 D 按 G 的视觉样例实现 |
| Q4 | 事实范围 | 本轮 time/location/organizer；金额/联系方式后续扩展 |
| Q5 | 快照版本标识 | `planId + confirmedRevision`；如需独立版本号再加字段 |
