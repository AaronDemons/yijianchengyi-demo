# 默认模板推荐的本地模型上下文修复

## 问题与改动

在未选模板、未指定风格时，海报分析会传入六个当前候选。旧实现把每个字段的坐标、字号、字体、颜色等视觉参数也发给模型；服务器实测上游返回 HTTP 400，说明请求超过当前模型上下文容量。应用此前将其笼统显示为配置或权限问题。

模型输入现在使用新的轻量投影：模板保留 `id/scenario/style`，字段保留 `label/question/required/requiredFor/maxChars`。原始目录对象不修改，选中的旧版模板单独投影；完整模板继续用于服务端容量、事实、必填项校验和渲染。原文、显式编辑、候选集合及输出 JSON Schema 均不改变。

已知的上下文超限 HTTP 400 返回安全中文提示。公共状态码与 `MODEL_UNAVAILABLE` 保持兼容，不透传上游正文或凭据；认证等其他拒绝仍使用通用错误处理，没有新增自动重试或 Mock 回退。

## 可复现检查

在 Python 3.12、冻结安装的后端环境执行：

```sh
uv run --frozen pytest -q tests/test_provider_context.py tests/test_analysis_provider.py tests/test_fact_preservation.py
uv run --frozen ruff check app/providers/chat_completions.py tests/test_provider_context.py
```

本地已实际运行以上等价命令：90 项通过，Ruff 通过；有既有 TestClient 弃用警告。新增检查覆盖六候选默认路径、旧版选中模板、目录不变、完整模板容量校验、上下文错误及认证/其他错误不泄密。测试使用模拟传输，不是模型 token 数量或服务器真实调用的证明。

服务器复验必须包含：

1. 新会话、`style=null`、不选模板，完整合成输入直接分析并推荐。
2. 先选模板的完整信息和缺失信息两例继续通过。
3. 网页按“分析推荐 → 选模板 → 内容检查 → 事实确认 → 预览与下载”实际操作。

提交时，修复后的真实模型复验仍待执行。精简请求不保证任意长原文都能进入模型上下文；不据本地测试宣称公网已完成切换。
