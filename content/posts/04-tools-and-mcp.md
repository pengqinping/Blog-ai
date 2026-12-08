---
title: "04 · 工具调用与 MCP"
slug: "04-tools-and-mcp"
order: 4
level: 基础
summary: "function calling 协议五步、并行调用、描述工程、错误设计、MCP 标准"
digest: "工具是 Agent 的手脚：五步协议严格对齐、写给模型的 API 文档、可恢复的错误信息、并行执行，以及 MCP 三类能力与接入决策。"
---

> 知识点：function calling 协议的完整生命周期、并行工具调用、工具描述工程、错误信息设计、MCP（Model Context Protocol）标准。
> 工具是 Agent 的手脚。**工具设计的质量是 Agent 能力上限的第一决定因素**——prompt 决定下限，工具决定上限。
>
> **配套可运行示例**：`examples/tool-calling-demo/`（位于本仓库 agent-tutorial 目录下）——协议五步、并行加速对比（`--serial`）、hint 引导的错误恢复（`--error-recovery`）、好/差描述对照实验（`--sloppy`）均可直接运行。

## 一、协议全生命周期：五步必须严格对齐

Function calling 的消息序列是一个严格协议，错一步模型就混乱：

```
① 你发送 tools 定义 + 对话历史
② 模型返回 assistant 消息，带 tool_calls（可多个）
③ 你的代码逐个执行，每个结果用 role="tool" + tool_call_id 回填
④ 再次调用 API，模型综合所有工具结果
⑤ 重复 ②-④，直到模型返回纯文本（任务完成）
```

```python
# ③ 步的严格格式——tool_call_id 必须与请求一一对应
messages.append(assistant_msg)                    # ② 的原样回填，不能省
for tc in assistant_msg.tool_calls:
    result = execute(tc)                          # 执行
    messages.append({
        "role": "tool",
        "tool_call_id": tc.id,                    # 对应关系
        "content": str(result)[:8000],            # 截断保护
    })
```

**最高频 bug 清单**：忘记把 ② 的 assistant 消息放回历史；tool_call_id 对不上号；工具结果忘了转字符串；并行 tool_calls 只回填了第一个。协议不齐时模型的表现是"幻觉工具结果"或反复重调。

## 二、工具描述工程：写给模型的 API 文档

模型的工具选择 = f(工具描述质量)。描述工程的四要素：

```python
{
    "name": "search_orders",
    "description":
        "按条件搜索订单列表。用于：用户询问订单状态、找某个订单、"
        "统计订单数量。不用于：查询单个订单详情（用 get_order 更快）。"
        "结果最多返回 20 条，需要更多时建议用户缩小筛选范围。",
    "parameters": {
        "type": "object",
        "properties": {
            "status": {
                "type": "string",
                "enum": ["pending", "shipped", "completed", "cancelled"],
                "description": "订单状态筛选。不确定时不要传。",
            },
            "keyword": {"type": "string", "description": "商品名或收件人关键词"},
        },
        "required": [],
    },
}
```

1. **"用于 X，不用于 Y"成对出现**——工具选择错误大多发生在功能相近的工具之间，边界声明是主要解药。
2. **枚举 > 自由文本**：状态、类型等字段一律 enum。
3. **可选参数写明"不确定时不要传"**：避免模型编造筛选条件。
4. **描述里写结果形态**（"最多 20 条"）：模型能预判结果、规划后续步骤。

### 工具集的宏观设计

- **数量控制在 10~20 个以内**。超过后选择准确率明显下降；更多功能应组合表达或交给子 Agent（见第 09 篇）。
- **粒度：高级别、有业务语义**。`create_refund(order_id, amount, reason)` 优于 `http_post(url, body)`——把业务校验（订单是否存在、金额上限）做进工具内部，模型只需要表达意图。
- **提供"探查类"工具**：`list_xxx` / `search_xxx` 让模型先看再动，比让它猜参数 ID 可靠得多。
- **幂等设计**：工具可能被模型重复调用，写操作要带幂等键或做去重（详见第 12 篇）。

## 三、错误信息设计：模型的可恢复性

工具报错不是终点，而是**给模型的一次纠偏机会**。错误信息的设计目标：模型读到后知道下一步怎么办。

```python
# 反例：模型读到堆栈只能瞎猜
raise Exception("KeyError: 'order_id'")

# 正例：现象 + 原因 + 补救建议
def tool_error(msg: str, hint: str) -> str:
    return json.dumps({"error": msg, "hint": hint}, ensure_ascii=False)

tool_error("订单 20240815 不存在",
           "单号格式应为 11 位数字。当前 8 位，可能不完整，"
           "可调用 search_orders(keyword=...) 确认正确单号")
```

三条设计原则：

1. **错误结构化**：`{"error": ..., "hint": ...}`，比纯文本可解析；
2. **hint 必须可操作**：指出具体替代动作，不是"请检查参数"这种废话；
3. **区分可重试与不可重试错误**：限流类（可等再试）与参数类（必须改）要能区分，供 Agent 循环决策（见第 05 篇的错误恢复策略）。

## 四、并行工具调用

模型可以在一个 assistant 消息里发起多个 tool_calls。两种执行策略：

```python
from concurrent.futures import ThreadPoolExecutor

def execute_all(tool_calls):
    # 策略 A：并行（默认）——独立工具互不依赖，延迟减半以上
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {tc.id: pool.submit(execute_one, tc) for tc in tool_calls}
        return [(tc_id, f.result()) for tc_id, f in futures.items()]
    # 策略 B：串行——工具间有依赖（如先写文件再读文件）时必须串行
```

注意：

- 并行回填时**消息顺序不影响正确性**（靠 tool_call_id 对应），但保持稳定顺序利于缓存命中；
- 模型自己也会判断依赖（"先 search 再 get_order"），prompt 里可提示"相互独立的查询请并行发起"。

## 五、MCP：工具接入的开放标准

### 5.1 解决什么问题

MCP（Model Context Protocol）把"工具/数据源接入"从**应用内的私有代码**变成**独立于应用的标准服务**。之前：每个 Agent 应用为 GitHub、数据库、飞书各写一套调用胶水代码。之后：服务方/社区提供 MCP Server，任何 MCP 客户端（Claude Desktop、你的 Agent 应用、IDE）即插即用。

```
┌──────────────┐   MCP 协议(stdio/HTTP)   ┌─────────────────┐
│  Agent 应用   │ ←──────────────────────→ │  MCP Server      │
│ (MCP Client) │   tools / resources /    │  (GitHub/DB/     │
│              │   prompts 三类能力        │   文件系统…)     │
└──────────────┘                          └─────────────────┘
```

### 5.2 三类能力

| 能力 | 语义 | Agent 中的用法 |
|------|------|----------------|
| **Tools** | 模型主动调用的动作 | 与普通工具调用无差别，执行转发给 Server |
| **Resources** | 应用读取的数据（文件、记录） | 注入上下文，不由模型决策 |
| **Prompts** | 预置的提示词模板 | 用户/应用选择使用 |

### 5.3 接入示例

```python
# 客户端侧（伪代码，SDK：mcp python-sdk / TS SDK）
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

server = StdioServerParameters(command="npx", args=["-y", "@modelcontextprotocol/server-github"])
async with stdio_client(server) as (read, write):
    async with ClientSession(read, write) as session:
        await session.initialize()
        tools = await session.list_tools()          # ① 发现工具
        result = await session.call_tool("create_issue", {"title": "...", "body": "..."})
```

拿到 `tools` 后转成 API 的 tools 格式注册进模型即可——**MCP 工具对你 Agent 循环里的模型完全透明**，它看到的仍然是普通 function calling。

### 5.4 什么时候用 MCP

- **用**：需要对接通用生态（GitHub、浏览器、数据库）、工具要在多个应用间复用、不想维护接入胶水代码。
- **慎用**：核心业务工具（带复杂鉴权、业务校验、内网依赖）——自己封装成内部工具函数更可控；MCP Server 的质量参差，生产接入前要审计其权限范围。

## 常见坑

1. **工具结果超长撑爆上下文**：网页抓取返回 80K token。**执行器层强制截断 + 摘要**，这是 Agent 长任务失控的第一大来源。
2. **description 抄文档**：把 API 文档原文贴进 description，模型并不需要"端点、鉴权方式"这些信息，它需要的是"什么时候用我"。
3. **敏感工具无确认门**：`delete_file`、`send_email` 直接暴露给模型，一次误调用就是事故。高危工具加人机确认（见第 11 篇）。
4. **忽略 tool_choice 参数**：`tool_choice="required"/"none"` 可强制/禁止模型调工具——路由节点强制选择分类工具时非常好用，别只会用默认 auto。
5. **MCP Server 版本漂移**：依赖的第三方 Server 升级后工具名/参数变了，Agent 静默失效。锁定版本 + 启动时做工具清单快照比对。

## 进阶话题

- **动态工具集**：根据对话阶段暴露不同工具子集（浏览阶段只给搜索类，写文件阶段才给 fs 类），降低选择难度并缩小攻击面。
- **工具调用缓存**：确定性工具（查配置、读静态文件）的相同参数调用做本地缓存，省真实 API 费用。
- **MCP 的 OAuth / 远程 Server**：远程 MCP（Streamable HTTP）+ OAuth 鉴权正在成为托管工具生态的主流形态。
- **工具描述的评测**：把"工具选择准确率"做成独立评测集（输入场景 → 期望选择的工具），改描述像改 prompt 一样跑评测。

## 自查清单

- [ ] 相近工具的 description 有"用于 X / 不用于 Y"边界声明
- [ ] 工具错误返回结构化信息 + 可操作的 hint
- [ ] 工具结果有长度截断，写操作有幂等保护
- [ ] 高危工具有确认门或移出模型可用集
- [ ] 独立工具调用并行执行
