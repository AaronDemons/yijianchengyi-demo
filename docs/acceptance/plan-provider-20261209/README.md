# 整套规划 Provider 本机验证

- 日期：2026-12-09；基线：`6ec19de741415af33b3c65523fd378276842d286`，附加本 PR 的 Provider 改动。
- 环境：macOS、Apple M1、16 GB；Ollama `0.40.19`，模型 `qwen3.5:9b-q4_K_M`；Python 3.12。
- 输入均为合成数据；本机回环地址，规划超时 420 秒、输出上限 2048 token、重试 0 次。
- 完整资料：真实模型输出 6 页，页数、内容来源、模板和明确标注的事实通过 Provider 检查；74.33 秒，见 `real-six.json`。
- 缺失时间：真实模型返回 `missing` 中的 `time` 和时间追问，未把时间写入 facts；另提示参与方式，87.21 秒，见 `real-missing.json`。
- 自动化：`test_plan_provider.py`、`test_analysis_provider.py`、`test_fact_preservation.py`、`test_plans_v2.py` 共 114 项通过，1 条依赖弃用警告；模型调用使用模拟。Ruff 检查通过。

两次真实调用后增加了标记与代码拒绝检查，已用最终校验规则重验两次实际输出。两次真实测试直接调用 Provider，不经过规划服务和网页；不代表 CI、独立审阅或服务器联调通过。模型输出可能重复内容；逐字来源检查和正则识别不能证明所有标题及事实均正确，必须由用户确认。

角色 F 的 PR #14 尚未合入，本分支尚未接入真实规划服务；事务外调用、旧 revision 拒绝、原稿保留和服务恢复的端到端测试待集成后执行。真实模型出现过虚构活动及格式错误，均被当前校验拒绝；无法保证所有输入都成功。

复现命令和配置见 `docs/PLAN-PROVIDER.md`。
