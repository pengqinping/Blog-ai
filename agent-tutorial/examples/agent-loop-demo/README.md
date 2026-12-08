# agent-loop-demo：Agent 循环可运行示例

> 教程 [05 · Agent 循环与状态机](../../05-Agent循环与状态机.md) 的配套完整实现。
> **Mock 模式零依赖零配置**（不需要 API Key），真实模型只需设置 `OPENAI_API_KEY`。

## 项目结构

```
agent-loop-demo/
├── main.py              # CLI 入口：演示任务 / 故障注入 / 断点恢复
├── requirements.txt     # 仅 --real 模式需要 openai
├── agent/
│   ├── loop.py          # 核心：生产级 Agent 循环（三重安全阀 + 并行工具 + 每轮 checkpoint）
│   ├── state.py         # AgentState/AgentConfig、SQLite 检查点、上下文压缩
│   ├── llm.py           # 双后端：OpenAIClient（真实） / MockLLM（脚本化）
│   └── tools.py         # 工具定义与执行器：路径穿越防护、AST 安全求值、可注入故障
└── workspace/           # Agent 的文件沙箱（工具只能操作这里）
    └── data/sales.csv   # 演示数据
```

## 快速开始

```bash
cd agent-tutorial/examples/agent-loop-demo

# ① 基础运行（Mock 模式，无需任何配置）
python3 main.py

# ② 注入故障：write_file 第一次调用失败，观察"失败 → 重试 → 恢复"
python3 main.py --flaky

# ③ 断点续跑：先限 3 轮强制中断，再从检查点恢复
python3 main.py --max-turns 3          # 记下输出的 run_id
python3 main.py --resume run-xxxx-xxxx # 从第 3 轮继续

# ④ 真实模型
export OPENAI_API_KEY=sk-...
python3 main.py --real
python3 main.py --real --task "列出工作区所有文件并统计各文件行数"
```

## 与教程的对应关系

| 教程章节 | 代码位置 |
|----------|----------|
| 生产级循环（ReAct + 终止判定） | `agent/loop.py` 的 `run_agent()` |
| 三重安全阀（轮数/熔断/上下文预算） | `loop.py` 中的三个检查分支；参数在 `AgentConfig` |
| 熔断时"告知模型"让它总结 | `loop.py` 熔断分支注入的 user 消息 |
| 分级错误恢复策略 | `tools.py` 错误返回的 `hint` 字段 + `main.py` 的 SYSTEM_PROMPT |
| 状态持久化与断点续跑 | `agent/state.py` 的 `Checkpoint`；`--resume` 演示 |
| 工具结果截断 | `AgentConfig.tool_result_max_chars` |
| 并行工具调用 | `loop.py` 的 ThreadPoolExecutor |
| 路径沙箱（第 11 篇） | `tools.py` 的 `_safe_path()` |
| 结构化错误 + 可操作 hint（第 04 篇） | `tools.py` 各工具的 error/hint 返回 |

## 观察要点（建议按 ①→②→③ 顺序跑，对照教程）

1. **② flaky 运行**中注意第 3 轮 write 失败、第 4 轮模型重试成功——这是错误恢复策略在起作用（mock 模拟了"检查参数后重试"的真实模型行为）。
2. **③ 续跑**时注意恢复后从"第 4 轮"继续、且 mock 能从消息历史推断脚本位置——这就是"状态可恢复"的意义。
3. 运行后查看 `agent_runs.db`（`sqlite3 agent_runs.db "SELECT run_id,status,step FROM runs"`），理解 checkpoint 的数据形态。
4. 阅读源码时重点看 `run_agent()` 的注释标记 ①②③④，与教程第二节的流程图一一对应。

## 恢复语义的实现细节（教程第五节的实战印证）

开发本示例时踩到了一个真实的恢复 bug，恰好印证了教程内容：

- **现象**：`--resume` 恢复后循环直接退出，什么都没做。
- **原因**：中断时 checkpoint 里存的 `status="blocked"`，而循环条件是 `while status == "running"`，恢复后根本进不了循环。
- **修复**：`run_agent()` 入口处把恢复的 `blocked` 状态重置为 `running`（见 `loop.py` 开头的恢复语义注释）。

教训：**持久化的是"中断时的状态"，恢复时需要的是"可继续的状态"——两者之间的转换是恢复逻辑的一部分。**

## 已知简化（生产化差距）

- token 估算是字符数近似，生产用 tiktoken；
- `compact_history` 是保底版截断，生产用 LLM 摘要压缩（教程第 06 篇）；
- Mock 脚本只覆盖演示任务路径，真实模型无此限制；
- 无鉴权/多租户，工具沙箱仅路径防护（生产加容器隔离，教程第 11 篇）。
