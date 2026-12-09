# 真实整套规划 Provider

## 接口

`await RealPlanProvider().generate(data, settings)` 接收服务端构造的 `rawText`、`scenario`、`style`、`pageCount`、`candidateTemplates` 和 `outline`，返回 `{plan, missing, questions}`。候选模板提供 `id`、`scenario`、`style`、`titleMaxChars`、`bodyMaxChars`；客户端不能指定候选。

Provider 不修改数据库。规划服务须在事务外调用，写回前复查 revision，并持久化缺失信息；对接依赖角色 F 的 PR #14。当前分支尚未接入真实规划服务，不代表整套业务已完成。

单次请求返回结构化 JSON，后端检查页数、顺序、同一候选模板、类型、容量、原文事实和大纲。为降低编造风险，每页正文片段必须可在原文逐字定位；无法定位时拒绝，不自动截断。此规则较保守，可能拒绝合理润色；标题及无法可靠识别的事实仍需人工确认。

缺失必填信息时返回 `missing/questions`；不可达、超时、响应截断或校验失败返回 `PLAN_GENERATION_FAILED`，不静默使用 Mock。

## 本机模型测试

仅在明确需要真实模型时执行；默认自动测试仍使用模拟传输。启动本机 Ollama 并安装 `qwen3.5:9b-q4_K_M`，在 `backend/` 目录执行：

```sh
export LLM_MODE=real LLM_LOCAL_STRUCTURED=true
export LLM_BASE_URL=http://127.0.0.1:11434/v1
export LLM_API_KEY=ollama LLM_MODEL=qwen3.5:9b-q4_K_M
export LLM_PLAN_TIMEOUT_SECONDS=420 LLM_PLAN_MAX_RETRIES=0 LLM_PLAN_MAX_TOKENS=2048
PYTHONPATH=. uv run --frozen python ../scripts/plan_model_smoke.py
PYTHONPATH=. uv run --frozen python ../scripts/plan_model_smoke.py --missing-time
```

`ollama` 是本机服务占位值，不提供鉴权。默认规划超时为 120 秒，重试 0 次，输出上限 4096 token；上述 420 秒是本轮测试配置，不是性能保证。本地回环地址只指当前后端所在网络命名空间；服务器联调须由部署负责人配置受保护通道。

## 自动测试

```sh
cd backend
uv run --frozen pytest -q tests/test_plan_provider.py tests/test_analysis_provider.py tests/test_fact_preservation.py tests/test_plans_v2.py
uv run --frozen ruff check app/providers/plan.py app/config.py tests/test_plan_provider.py ../scripts/plan_model_smoke.py
```

本次测试详情及限制见 `docs/acceptance/plan-provider-20261209/README.md`。
