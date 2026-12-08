# PR #11 本机复测记录

- 日期：2026-12-08；被测代码：`ce48657225352c1fb7aa57079940ca10196df3d9`。
- 环境：macOS、Apple M1、16 GB；Python 3.12，Ollama，`qwen3.5:9b-q4_K_M`。后端真实模型模式，单次超时 120 秒、重试 0 次。
- PR 提交的 193 个文件在测试前与 GitHub 文件摘要逐一核对一致。测试后新增本记录，新的 PR 头并非被测提交；该提交仅增加证据文件。

## 结果

| 检查 | 结果 |
| --- | --- |
| 完整后端 pytest | 410 项通过，1 条依赖弃用警告；渲染使用本机 Chrome |
| 实际后端接口 + 9B，完整活动 | 成功；标题、时间、地点、主办方符合输入；约 74.3 秒 |
| 实际后端接口 + 9B，时间冲突 | 成功；时间留空并提示核对；约 77.28 秒 |

完整后端测试从 `backend/` 运行：

```sh
YCY_BROWSER_CHANNEL=chrome PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider --tb=short
```

真实模型测试通过 HTTP 建立会话、创建并选择模板、提交分析任务、轮询任务和读取结果；输入为合成内容。两次耗时为本机单次观测，不是性能保证。

`full-backend-output.txt` 对原始测试输出的本机路径作了替换，其余结果保留；原始文件 SHA-256：`9d833980d10c2004035e260164fd8f92344e6b9484c07a3783ccc6292d65f8b0`。`actual-model-results.json` 为真实接口结果，原始文件 SHA-256：`07cff0f269b9e3a23145caa6509edb85cc1e34bb03cb5215fa8a5c37e3c2f598`。

本次未验证服务器到 Mac 的连接、网页端到端流程、CI 或独立验收。
