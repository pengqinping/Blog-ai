---
title: "09 · 多 Agent 系统"
slug: "09-multi-agent"
order: 9
level: 高级
summary: "上下文隔离原理、四种拓扑、handoff 机制与拆分决策框架"
digest: "多 Agent 的本质是上下文隔离 + 职责分工：什么时候值得拆、Orchestrator-Workers 实现、通信协议、失败冒泡与成本护栏。"
---

> 知识点：多 Agent 的本质、四种拓扑、handoff 机制、Agent 间通信协议、拆分决策框架。
> 多 Agent 的本质不是"更多智能"，而是**上下文隔离 + 职责分工**。它同时是复杂度的指数放大器——先想清楚要不要，再想怎么拆。

## 一、拆分决策框架：什么时候值得拆

单 Agent 的三个天花板，对应多 Agent 的三个动机：

| 单 Agent 的痛点 | 多 Agent 的解法 |
|----------------|----------------|
| 工具超过 20 个，选择准确率下降 | 按职能拆分，每个 Agent 只带 5~10 个专属工具 |
| 上下文被污染（检索垃圾堆满了窗口） | 子 Agent 用干净上下文执行脏活，只回传结论 |
| 一种 prompt 无法同时优化所有子任务 | 每个 Agent 有专属 system prompt（调研 prompt vs 编码 prompt） |

**反方信号（出现任何一条，先别拆）**：

- 任务总时长 < 5 步工具调用；
- 单 Agent 评测准确率已 > 90%；
- 团队还没有单 Agent 的评测与追踪基建（多 Agent 出问题你连是哪个环节都定位不了）。

**经验法则**：多 Agent 至少带来 2~5 倍工程复杂度。Anthropic 在其多 Agent 研究系统的复盘中的数据值得记住：多 Agent 架构 token 消耗约为单 Agent 聊天的 15 倍，因此只在"价值足够高、可并行化、需要超越单上下文窗口"的任务上使用。

## 二、四种拓扑：结构决定行为

### 2.1 Orchestrator–Workers（主管模式）——默认首选

```python
ORCHESTRATOR_TOOLS = [{
    "type": "function",
    "function": {
        "name": "delegate",
        "description": "把子任务委派给专职 Agent。子任务描述要自包含："
                       "目标、背景、期望产出格式。",
        "parameters": {"type": "object", "properties": {
            "agent": {"type": "string", "enum": ["researcher", "coder", "writer"]},
            "task": {"type": "string"},
        }, "required": ["agent", "task"]},
    },
}]

WORKERS = {
    "researcher": {"prompt": RESEARCH_PROMPT, "tools": [web_search, fetch_page, read_file]},
    "coder":      {"prompt": CODER_PROMPT,    "tools": [read_file, write_file, run_tests]},
    "writer":     {"prompt": WRITER_PROMPT,   "tools": []},
}

def delegate(agent: str, task: str) -> str:
    w = WORKERS[agent]
    answer, _, state = run_agent(            # 第 05 篇的循环直接复用
        [{"role": "system", "content": w["prompt"]},
         {"role": "user", "content": task}],
        tools=to_api_tools(w["tools"]),
        tool_executor=w["tools"])
    return answer[:4000]                     # 只回传结论，历史留在子 Agent 内部
```

关键细节：**delegate 的执行器就是"启动一个子 run_agent"**——主管循环（第 05 篇）里的一个工具调用，展开为一个完整的子 Agent 生命周期。子 Agent 的全部中间过程（几十轮工具调用）留在自己的上下文里，主管只看到最终结论。这就是上下文隔离的实现方式。

适用：深度研究、复杂编码、可分解的分析任务。

### 2.2 流水线（Pipeline）

固定顺序的处理链：初稿 Agent → 审校 Agent → 排版 Agent。每级有明确的输入输出契约。**确定性高、易调试**，适合内容生产、数据加工。本质是工作流而非自主 Agent——能用流水线解决就不要用主管模式。

### 2.3 辩论/评审（Debate）

两个 Agent 独立给出方案 → 互批一轮 → 仲裁者裁决。用于高风险决策（安全审查、方案取舍）。成本 ×3 以上，慎用；收益在于两个独立上下文能产生真正不同的视角（这正是同上下文 self-critique 做不到的）。

### 2.4 群聊（Group Chat / 总线）

多个 Agent 在共享消息板发言，管理者决定下一个发言者。最灵活（Agent 可以互相直接交流），也最难控制（发言失控、轮次爆炸）。适合头脑风暴类场景，生产系统慎用。

## 三、通信协议：Agent 间传什么、怎么传

### 3.1 传递结论，不传历史

```python
# 反例：把子 Agent 的全部 messages 塞回主管 —— 上下文隔离失效
return json.dumps(sub_messages)

# 正例：结构化结论
def worker_report(answer, key_findings, blockers):
    return json.dumps({
        "answer": answer,                    # 直接可用的结论
        "key_findings": key_findings[:5],    # 关键发现（含数据来源）
        "blockers": blockers,                # 受阻项与原因
    }, ensure_ascii=False)
```

### 3.2 子任务描述要自包含

主管写 delegate 的 task 时，子 Agent **看不到主管的上下文**。任务描述必须包含：目标、相关背景数据（单号、路径、代码位置）、期望产出格式。"去查一下那个订单"这种指代性描述是主管模式第一大故障源。

### 3.3 共享状态走显式存储

多 Agent 协作时的共享数据（文件、任务清单、中间产物）放文件系统/数据库/任务列表，消息里只传引用（路径、ID）：

```text
主管 → coder: "实现 src/auth.py 中的 JWT 校验，需求文档在 /tmp/spec.md"
coder 读写文件本身，而不是把文件内容在消息里传来传去
```

这同时是 token 优化和一致性保障（所有 Agent 看到同一份最新状态）。

## 四、Handoff：控制权的移交

Handoff（OpenAI Agents SDK 的核心概念）与 delegate 的区别：**delegate 是"派活"，handoff 是"交棒"**——对话控制权整体移交给另一个 Agent，之后由它直接面对用户：

```python
# OpenAI Agents SDK 风格
from agents import Agent, Runner

triage = Agent(
    name="分流客服",
    handoffs=[refund_agent, tech_agent],     # 移交目标
    instructions="判断用户问题类型，移交给对应专员。移交后不要继续回答。",
)
refund_agent = Agent(name="退款专员", tools=[query_order, create_refund], ...)

result = await Runner.run(triage, input="我要退款")
```

适用：客服分流、多轮对话场景中"专业领域交接"。delegate 更适合"干完活回来汇报"的任务型场景。两者的选择标准：**后续对话是否需要换专属人格/工具面对用户**——需要则 handoff，不需要则 delegate。

## 五、失败处理与成本控制

### 5.1 失败要冒泡，不要静默

```python
def delegate_safe(agent, task):
    try:
        answer, _, state = run_agent(...)
        if state.status == "blocked":        # 子 Agent 撞上限未完成
            return json.dumps({"status": "incomplete", "progress": answer,
                               "hint": "可拆小任务重试或换 agent"})
        return answer
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})  # 错误交回主管决策
```

主管拿到 incomplete/error 后自主决策：拆小重试、换 Agent、跳过、上报用户。**永远不要让子 Agent 的失败变成主管的异常中断**。

### 5.2 成本护栏

- 全局 token 预算：主管维护总预算，delegate 时传入"本子任务预算约 X token"，子 Agent 循环里检查；
- 并发上限：同时运行的 worker 数量封顶（防 30 个并行子 Agent 打爆 API 限流）；
- 深度限制：delegate 套 delegate 最多两层（worker 再委派孙 worker 极易失控）。

## 常见坑

1. **任务描述不自包含**：子 Agent 缺上下文瞎跑，产出与主管预期完全脱节。delegate 前主管 prompt 里强调"任务描述要含所有必要背景"。
2. **回传内容太大**：子 Agent 把整篇调研结果回传，主管上下文瞬间爆炸。强制 4K 字符内 + 要点化。
3. **worker 数量随任务规模线性膨胀**：20 个并行 worker 的编排成本超过收益。超过 5 个并行时应先分组（主管→组长→worker 的两级结构）。
4. **没有全局视角的评测**：单测每个 Agent 都正常，拼起来出错（格式不匹配、职责真空、重复劳动）。**端到端评测是多 Agent 的唯一有效评测**（第 10 篇）。
5. **拆得太细**："规划 Agent、执行 Agent、总结 Agent、反思 Agent" 四件套听起来专业，实际每层都是信息损耗与延迟。**每个 Agent 必须对应一个真实的职责边界，而不是流水线概念**。

## 进阶话题

- **A2A（Agent-to-Agent Protocol）**：跨团队/跨组织的 Agent 互操作标准（Agent Card 描述能力、任务生命周期管理），是 MCP（工具层标准）之上的协作层标准。
- **Agent 团队的组织模式**：参照人类组织——两级汇报、明确 RACI、共享文档协作——比"自由协作"的可控性高一个量级。
- **异步任务队列**：worker 作为后台任务（消息队列 + 状态回写），主管轮询收割结果，适合小时级长任务。
- **成本-收益的实证方法**：对同一任务跑单 Agent vs 多 Agent 各 N 次，对比成功率、token、延迟——很多"直觉上该拆"的任务，实测单 Agent 更优。

## 自查清单

- [ ] 拆分有明确动机（工具过载/上下文污染/prompt 无法兼得），不是跟风
- [ ] delegate 的任务描述自包含，回传结论不传历史
- [ ] 共享状态走显式存储，消息只传引用
- [ ] 子 Agent 失败结构化冒泡，主管有重试/换路/上报策略
- [ ] 全局 token 预算、并发上限、委派深度上限三道护栏
