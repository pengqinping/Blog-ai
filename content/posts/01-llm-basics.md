---
title: "01 · LLM 基础与调用原理"
slug: "01-llm-basics"
order: 1
level: 基础
summary: "messages 结构、采样参数、上下文窗口机制、token 计费与 API 容错"
digest: "一切的地基：对话即状态、采样参数的分布原理、上下文窗口的物理限制、模型选型三角，以及生产级 API 容错封装。"
---

> 知识点：messages 结构、采样参数、上下文窗口机制、token 与计费、API 容错。
> 这是整个 Agent 体系的地基——不理解上下文窗口的运行机制，后面所有记忆管理和成本优化都无从谈起。

## 一、核心概念：对话即状态

LLM 是**无状态**的。所谓"多轮对话"，本质是你每次都把完整历史重新发一遍：

```python
messages = [
    {"role": "system", "content": "你是订单客服助手。"},
    {"role": "user", "content": "我的订单呢？"},
    {"role": "assistant", "content": "请提供订单号。"},
    {"role": "user", "content": "20240815"},
]
```

这带来两个根本推论：

1. **状态由你维护**。你删掉历史里的某条消息，模型就"忘了"它。这就是为什么上下文管理是代码问题而不是模型问题。
2. **成本随轮数线性增长**。第 N 轮对话要发送前 N-1 轮的全部内容。100 轮的长对话，绝大部分费用花在重复发送历史上（prompt caching 可缓解，见第 12 篇）。

三种角色消息的语义：

| 角色 | 作用 | 位置约束 |
|------|------|----------|
| `system` | 定义行为、边界、输出格式 | 通常放最前，权重最高 |
| `user` | 用户输入 / 任务指令 | 任意 |
| `assistant` | 模型历史输出，也用于**预写**（见下） | 任意 |

**冷知识：assistant 预写（prefill）。** 在 messages 末尾放一条部分写好的 assistant 消息，模型会从那里"续写"。例如末尾放 `{"role": "assistant", "content": "{"}` 可以强制模型直接输出 JSON 而跳过开场白。这是控制输出起始格式的强力手段。

## 二、采样参数：不是玄学，是分布控制

模型每一步是在词表上输出一个**概率分布**，采样参数决定如何从这个分布里挑词：

- **temperature**：缩放分布的"陡峭度"。T→0 时几乎必然取概率最高的 token（贪心），输出确定；T 越高分布越平，输出越多样。
  - **经验值**：工具调用、结构化输出、代码 → 0~0.3；日常问答 → 0.5~0.7；创意写作 → 0.8~1.0。
- **top_p**（nucleus sampling）：只从累计概率达到 p 的最小 token 集合中采样。与 temperature **不要同时大幅调整**，业界惯例二选一。
- **max_tokens**：输出上限。**必须设置**——不设的话模型幻觉失控或死循环时，账单也失控。
- **stop**：停止序列，在纯文本协议时代重要，在结构化输出时代用得少。

**确定性任务（工具选择、分类）建议直接 `temperature=0`。** 注意：T=0 不等于完全可复现，推理服务端的并发调度（如 MoE 路由、batching）仍会引入轻微不确定性，评测时要留容忍度。

## 三、上下文窗口：Agent 的物理限制

上下文窗口 = 模型一次能处理的最大 token 数（输入 + 输出共享）。2026 年主流模型在 200K~1M+ 区间，但**"窗口大"不等于"都用掉没问题"**：

1. **成本**：长上下文的每 token 单价更高（很多厂商对超 128K 输入加价）。
2. **质量衰减**：大量研究和实践表明，上下文塞得越满，模型对中间内容的注意力越弱（"lost in the middle"效应）——关键信息放在**开头或结尾**利用效率最高。
3. **延迟**：输入越长，prefill 时间越长，首 token 延迟（TTFT）越高。

**工程结论**：把上下文当作稀缺资源管理。目标不是"塞得下"，而是"每一 token 都在为当前决策服务"。具体手段（历史压缩、工具结果清洗）见第 06 篇。

### Token 是什么、怎么估

Token ≈ 词表内的子词单元。中文约 1 字 ≈ 1~2 token，英文约 1 词 ≈ 1.3 token。粗略心算：**1 个中文字符 ≈ 1.5 token**。精确计算用 `tiktoken`：

```python
import tiktoken
enc = tiktoken.encoding_for_model("gpt-4o")
print(len(enc.encode("这是一段需要计费的文本")))
```

判断"能不能塞下"时，记得给输出留空间（预留 max_tokens）+ 给工具结果留空间（一轮工具调用可能带来几千 token）。

## 四、模型选型：能力、成本、速度三角

| 任务类型 | 建议 | 理由 |
|----------|------|------|
| 路由 / 分类 / 抽取 | 小模型（mini/flash 级） | 任务简单，小模型准确率已足够，成本低 10~30 倍 |
| 工具调用循环 | 中档主力模型 | 平衡能力与成本 |
| 复杂规划 / Agent 主脑 | 旗舰或推理模型 | 规划质量决定整体成败 |
| 主观判分（LLM-as-judge） | 旗舰模型 | judge 不准，评测全废 |

**推理模型**（o 系列、DeepSeek-R1 等）：先在内部生成思考链再作答，适合数学、代码、复杂规划；但每步都有大量思考 token（计费且耗时），**不适合**放进高频工具调用循环——一个 50 轮的循环里每轮都深度思考，延迟和成本都会爆炸。实践模式是"推理模型做规划，普通模型做执行"。

## 五、API 容错：生产调用的标准姿势

所有外部调用都会失败，LLM API 尤其常见（限流 429、超时、5xx、过载）。生产级封装：

```python
import time
import random
from openai import OpenAI, APIStatusError, APITimeoutError

client = OpenAI(timeout=60.0, max_retries=2)  # SDK 自带基础重试

def robust_chat(messages, model, **kw):
    """SDK 重试之外的兜底：指数退避 + 抖动 + 可选降级。"""
    models = [model, FALLBACK_MODEL]   # 主模型挂了切备用
    last_err = None
    for m in models:
        for attempt in range(4):
            try:
                return client.chat.completions.create(
                    model=m, messages=messages, **kw)
            except APIStatusError as e:
                if e.status_code == 429:          # 限流：必须退避重试
                    last_err = e
                elif e.status_code >= 500:        # 服务端错误：可重试
                    last_err = e
                else:                             # 4xx 参数错误：重试无意义
                    raise
            except APITimeoutError as e:
                last_err = e
            # 指数退避 + 随机抖动，防止雪崩式同时重试
            time.sleep((2 ** attempt) + random.uniform(0, 1))
    raise last_err
```

要点：

- **429 必须指数退避**，且加随机抖动（jitter）——否则并发 worker 会在同一瞬间集体重试，形成重试风暴。
- **4xx 参数错误不要重试**，重试只是烧钱。
- **主备模型降级**：主模型持续失败时切备用模型，并把这次降级记录到日志/告警。
- 大规模并发时，SDK 自带的重试 + 你自己的重试会**叠加**，注意总重试次数 = 两者乘积，别设置成灾难。

## 常见坑

1. **以为模型记得上一轮**——每次调用忘了带历史，或带了但顺序错乱（工具消息必须紧跟对应的 assistant tool_calls）。
2. **长上下文全量堆积**：100 轮对话 + 大块工具结果原样保留，费用翻十倍、质量还下降。历史管理见第 06 篇。
3. **温度设太高还要求严格 JSON**：输出格式漂移，解析失败率飙升。
4. **没设 max_tokens**：一次模型抽风输出几万 token，账单和延迟双爆。
5. **把推理模型塞进高频循环**：每轮都"深度思考"，50 轮任务延迟从 1 分钟变 20 分钟。

## 进阶话题

- **Prompt caching**：相同前缀（长 system prompt + few-shot）命中缓存可省 50~90% 输入费用并大幅降低 TTFT，对 Agent（system prompt 长且稳定）收益巨大，详见第 12 篇。
- **结构化输出 / logprobs / logit bias**：对输出分布做更细的控制，本系列 03 篇展开结构化输出。
- **批量 API**：离线任务（评测、数据抽取）用 batch 接口，通常半价、24 小时内返回。
- **多模态消息**：image/audio 作为 content part 传入，注意图片按分辨率计 token（一张高清图可达 1000~3000 token），Agent 读截图场景要预算这部分。

## 自查清单

- [ ] 所有调用显式设置 max_tokens 与 temperature
- [ ] 429/5xx/超时有指数退避重试 + 抖动
- [ ] 有备用模型降级路径
- [ ] 知道自己单轮对话的 token 构成（system/历史/工具结果各占多少）
