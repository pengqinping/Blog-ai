---
title: "05 · Agent 循环与状态机"
slug: "05-agent-loop"
order: 5
level: 进阶
summary: "生产级 ReAct 循环、三重安全阀、错误恢复、断点续跑（含可运行示例）"
digest: "全系列的核心：带三重安全阀的完整循环实现、停止条件与完成质量校验、分级错误恢复策略、SQLite 检查点与断点续跑。"
---

> 知识点：ReAct 循环的完整生产级实现、停止条件、错误恢复策略、状态持久化与断点续跑。
> 本篇是全系列的核心：第 04 篇讲"单步"，本篇讲"把单步串成自主行动"。
>
> **配套可运行示例**：`examples/agent-loop-demo/`（位于本仓库 agent-tutorial 目录下）——本篇所有实现都有完整可跑的代码（含 Mock 模式，无需 API Key），建议对照运行。

## 一、心智模型：Agent 是一个带环境反馈的状态机

```text
            ┌──────────────────────────────────────┐
            │                                      │
  ┌─────┐   │   ┌────────┐    ┌──────────────┐     │
  │ START│───┴──→│ LLM 决策│───→│ 有 tool_calls?│     │
  └─────┘       └────────┘    └──────┬───────┘     │
                                     │ 是           │ 否
                              ┌──────▼───────┐   完成 → 返回
                              │ 执行工具       │
                              │ 结果回填上下文 │──→ 回到 LLM 决策
                              └──────────────┘
```

每次 LLM 决策是三个选择之一：**调工具（行动）、直接回答（完成）、（隐式的）请求澄清**。循环的工程问题是三个：何时停、错了怎么办、崩了怎么续。

## 二、生产级循环完整实现

```python
import json, time
from dataclasses import dataclass, field

@dataclass
class AgentConfig:
    max_turns: int = 30                    # 硬上限
    max_tool_failures_in_row: int = 3      # 连续失败熔断
    tool_result_max_chars: int = 8000      # 工具结果截断
    max_context_tokens: int = 150_000      # 上下文预算

@dataclass
class AgentState:
    """与 messages 分离的状态——这是可持久化的最小集"""
    turns: int = 0
    consecutive_failures: int = 0
    status: str = "running"                # running | done | blocked | failed
    notes: list = field(default_factory=list)   # scratchpad（见第 06 篇）

def run_agent(messages, tools, tool_executor: dict, cfg: AgentConfig = AgentConfig()):
    state = AgentState()
    while state.status == "running":
        # ① 安全阀 1：轮数上限
        if state.turns >= cfg.max_turns:
            state.status = "blocked"
            break
        # ② 安全阀 2：上下文预算（超出则压缩，见第 06 篇）
        if est_tokens(messages) > cfg.max_context_tokens:
            messages = compact_history(messages)

        resp = client.chat.completions.create(
            model=MODEL, messages=messages, tools=tools)
        msg = resp.choices[0].message
        messages.append(msg)
        state.turns += 1

        # ③ 终止判定：无工具调用 = 完成
        if not msg.tool_calls:
            state.status = "done"
            return msg.content, messages, state

        # ④ 执行工具（可并行，见第 04 篇）
        for tc in msg.tool_calls:
            try:
                raw = tool_executor[tc.function.name](**json.loads(tc.function.arguments))
                result, failed = str(raw)[:cfg.tool_result_max_chars], False
                state.consecutive_failures = 0
            except Exception as e:
                result, failed = format_tool_error(e), True
                state.consecutive_failures += 1

            messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})

        # ⑤ 安全阀 3：连续失败熔断——把熔断本身告知模型，给它一次总结机会
        if state.consecutive_failures >= cfg.max_tool_failures_in_row:
            messages.append({"role": "user", "content":
                "系统提示：工具已连续失败 3 次。请停止重试相同操作，"
                "总结已获得的信息与阻塞原因，给出当前进展和后续建议。"})
            state.consecutive_failures = 0

    final = client.chat.completions.create(model=MODEL, messages=messages)
    return (final.choices[0].message.content or "任务未完成"), messages, state
```

### 逐条拆解设计决策

**① max_turns 为什么是 30 而不是 5 或 200**：太小的上限让复杂任务"被判死刑"，太大则失控循环烧钱。更好的实践是**软硬结合**：软限制（如第 20 轮时注入"你已运行 20 轮，请尽快收敛"）+ 硬上限兜底。

**③ 终止判定**：`tool_calls` 为空即完成——这是唯一可靠的完成信号，不要靠解析文本里的"任务完成"字样。需要强制收敛时用 `tool_choice="none"`。

**⑤ 熔断要"告知"而不是"掐断"**：直接 break 会让模型失去收尾机会，产出半截结果；注入一条系统提示让它总结现状，体验好得多。这个技巧对各种"强制中断"场景通用。

## 三、停止条件与完成质量

"循环停了" ≠ "任务完成了"。三类停止要区分：

| 停止类型 | 信号 | 处理 |
|----------|------|------|
| 正常完成 | 无 tool_calls + 内容符合验收标准 | 正常返回 |
| 提前放弃 | 模型回答"我无法完成……"却没试关键工具 | **追问一次**："你还没调用 X 工具，请尝试后再答复" |
| 触发上限 | turns/max_tokens 到限 | 标记 blocked，返回进展摘要而非最终答案 |

```python
def verify_completion(answer: str, task: str) -> bool:
    """完成质量校验：轻量用规则，重度用 LLM judge（见第 10 篇）"""
    verdict = client.chat.completions.create(
        model=JUDGE_MODEL,
        messages=[{"role": "user", "content":
            f"任务：{task}\nAgent 的回答：{answer}\n"
            "回答是否真正完成了任务？只回答 JSON: {\"done\": true/false, \"reason\": \"...\"}"}],
        response_format={"type": "json_object"},
    )
    return json.loads(verdict.choices[0].message.content)["done"]
```

完成校验失败时把 `reason` 喂回去让 Agent 继续——这是"自我修正循环"的最简形态。

## 四、错误恢复策略：分级响应

工具失败后模型可能的三种反应：盲重试（最常见也最危险）、换方法（理想）、放弃。用**分级策略**引导它：

```python
FAILURE_POLICY_PROMPT = """工具执行失败的应对规则：
1. 第 1 次失败：检查参数是否正确，修正后重试一次
2. 第 2 次相同失败：改用其他工具或方法达成同一子目标
3. 第 3 次失败：标记该子目标受阻，继续其余部分，最后在结果中说明受阻项
禁止：用完全相同的参数重复调用同一工具。"""
```

把这个策略放进系统提示词（第 02 篇），并在代码层用 `consecutive_failures` 计数兜底——**模型自觉 + 代码强制，两层都要有**。

## 五、状态持久化与断点续跑

长任务（跑几分钟到几小时）必须能从崩溃中恢复。关键设计：**messages + AgentState 是可序列化的最小持久化单元**。

```python
import sqlite3, json

db = sqlite3.connect("agent_runs.db")
db.execute("""CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, status TEXT, step INT,
    messages TEXT, state TEXT, updated_at REAL)""")

def checkpoint(run_id, messages, state, step):
    db.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?)",
        (run_id, state.status, step,
         json.dumps([serialize(m) for m in messages]),   # tool_calls 等字段需自定义序列化
         json.dumps(asdict(state)), time.time()))
    db.commit()

def resume(run_id):
    row = db.execute("SELECT messages, state, step FROM runs WHERE run_id=?", (run_id,)).fetchone()
    return deserialize(row[0]), deserialize(row[1]), row[2]
```

要点：

- **每轮 checkpoint 一次**（每轮一次 LLM 调用，开销可接受）；
- **工具执行要有幂等保护**（第 12 篇）——恢复后重放同一轮可能重复执行写操作；
- 序列化 assistant 消息里的 `tool_calls` 结构需要自定义（SDK 对象不是纯 dict），或改用各框架的 checkpointer（LangGraph 的 `SqliteSaver`/`PostgresSaver` 开箱即用）；
- 恢复后先**注入一条"你从断点恢复，已完成 X"** 的消息，让模型重建任务上下文。

## 六、从手写循环到框架

手写循环（上文）约 100 行，覆盖了 80% 场景。什么时候值得换框架：

| 需求 | 手写够用 | 考虑框架 |
|------|----------|----------|
| 单 Agent + 工具循环 | ✅ | — |
| 需要分支/并行的固定流程 | 勉强 | **LangGraph**（图状态机，节点=步骤，边=流转，天然支持 checkpointer） |
| 复杂人机协作（中断-恢复-审批） | 复杂 | LangGraph 的 interrupt 机制 |
| OpenAI 生态快速起步 | — | OpenAI Agents SDK（循环+handoff+guardrails 开箱即用） |

**本质**：框架的价值是把"循环 + 状态持久化 + 分支编排"标准化，省掉你手写状态机的维护成本；但循环本身不会因为框架而更聪明。理解了本篇的手写实现，任何框架都只是"换个写法"。

## 常见坑

1. **没有轮数上限**：模型陷入"调用→失败→再调用"死循环，一晚烧掉几百美元。三个安全阀一个都不能省。
2. **max_turns 用完直接丢弃结果**：不返回进展摘要，用户看到空结果。断点处让模型总结，永远有产出。
3. **把整轮 messages 存内存**：进程重启全丢。长任务必须持久化。
4. **忽略上下文预算**：跑 50 轮后 messages 达到 300K token，API 直接报超长错误。每轮前检查预算（见 ① 处）。
5. **完成校验缺失**：模型说"已完成"就采信。关键任务加 verify_completion，至少抽样人工复核。

## 进阶话题

- **步级并行**：DAG 中无依赖的子任务并行执行（规划产出的并行子任务，见第 08 篇），asyncio.gather 一把梭。
- **中断-恢复协议**：人机协作中"暂停等待用户输入"作为一种特殊状态（LangGraph 的 `interrupt()`），审批流的标准实现。
- **多轮 self-correction 的成本权衡**：verify + 重试最多放大 2~3 倍成本，只对关键任务开启，并设重试上限。
- **流式 trace**：每轮把"模型在干什么"以 SSE 推给前端（正在调用哪个工具、进展百分比），Agent 产品的体验分水岭。

## 自查清单

- [ ] max_turns / 连续失败熔断 / 上下文预算三个安全阀齐全
- [ ] 熔断时让模型总结进展，而非静默掐断
- [ ] 有完成质量校验，"声称完成"与"真完成"区分
- [ ] 长任务每轮 checkpoint，可断点续跑
- [ ] 系统提示词含分级错误恢复策略
