# tool-calling-demo：工具调用协议可运行示例

> 教程 [04 · 工具调用与 MCP](../../04-工具调用与MCP.md) 的配套实现。
> **Mock 模式零依赖零配置**，真实模型设置 `OPENAI_API_KEY` 即可。
> 与 [05 篇示例](../agent-loop-demo/) 的分工：本项目只聚焦**协议、并行、错误信息**三件事，刻意不包含安全阀与持久化（那是 05 篇的主题）。

## 项目结构

```
tool-calling-demo/
├── main.py              # CLI 入口
├── requirements.txt
└── agent/
    ├── runner.py        # 极简工具循环：五步协议 + 并行执行 + 结果截断
    ├── api_defs.py      # 好描述 vs 差描述工具定义（--sloppy 对照实验）
    ├── executor.py      # 模拟延迟工具、结构化错误 + 可操作 hint
    └── llm.py           # MockLLM（并行/错误恢复两套脚本）与 OpenAIClient
```

## 快速开始

```bash
cd agent-tutorial/examples/tool-calling-demo

# ① 并行调用：3 个城市各 0.8s，批次总耗时 ≈ 0.8s
python3 main.py

# ② 串行对比：同样的 3 个调用变成 2.4s——并行化的直观证据
python3 main.py --serial

# ③ 错误恢复：查"火星城"失败 → 读 hint → 修正为支持的城市重查
python3 main.py --error-recovery

# ④ 真实模型实验（需 OPENAI_API_KEY）
export OPENAI_API_KEY=sk-...
python3 main.py --real --sloppy      # 差描述版工具，观察工具选择准确率下降
python3 main.py --real               # 好描述版对照
python3 main.py --real --tool-choice required  # 强制模型必须发起工具调用
python3 main.py --real --task "查一下北京今天的新闻"   # 观察超长结果被截断到 800 字符
```

## 与教程的对应关系

| 教程知识点 | 代码位置 |
|-----------|----------|
| 五步协议生命周期（①tools ②tool_calls ③回填 ④再调用 ⑤循环） | `runner.py` 中标注 ①-⑤ 的注释 |
| assistant 消息原样回填、tool_call_id 一一对应 | `runner.py` 第 ③⑤ 步 |
| 并行工具调用与线程池 | `runner.py` 第 ④ 步（`--serial` 对照） |
| 工具结果截断保护上下文 | `runner.py` 的 `tool_result_max_chars=800` |
| 工具描述工程（用于X/不用于Y、结果形态说明） | `api_defs.py` 两个版本对照 |
| 差描述对选择准确率的影响 | `--sloppy` 标志（真实模型下实测） |
| 结构化错误 + 可操作 hint | `executor.py` 的 get_weather 错误分支 |
| hint 引导的模型自纠偏 | `--error-recovery` 的 Mock 脚本 |
| tool_choice 强制控制 | `--tool-choice` 标志透传给 API |
| 模型侧提示"独立查询应并行发起" | `main.py` 的 SYSTEM_PROMPT |

## 建议的观察顺序

1. **① → ②**：对比输出末尾的"工具执行总耗时"——并行 0.8s vs 串行 2.4s。注意并行模式下同一轮的 3 次调用是在**同一条 assistant 消息**里发起的（Mock 脚本复现了真实模型的并行 tool_calls 行为）。
2. **③**：第一轮返回的不是异常而是 `{"error": ..., "hint": ...}`——模型读到 hint 后自行改用支持的城市。这就是"错误信息是给模型的纠偏机会"。
3. **真实模式 ④**：同一任务分别用 `--sloppy` 与默认好描述跑 10 次，统计"是否选对了 get_weather 而不是 fetch_news"——这是教程说的"工具选择准确率"最简实验。
4. 打开 `runner.py` 对照教程第一节的五步图，注意第 ③ 步"忘记回填 assistant 消息"是最高频 bug——本项目的 Mock 依赖回填的消息数定位脚本步骤，删掉那行代码 Mock 会立刻错乱（可以动手验证）。

## 已知简化

- Mock 脚本固定，不模拟"工具选择错误"（那需要真实模型的不可预测性，用 ④ 的对照实验观察）；
- 协议循环没有轮数上限（`max_rounds=5` 兜底），完整安全阀见 05 篇示例；
- 模拟延迟用 `time.sleep`，真实 IO 场景应改用 async 并发（教程第 12 篇）。
