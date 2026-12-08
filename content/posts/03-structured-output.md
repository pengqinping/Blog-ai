---
title: "03 · 结构化输出"
slug: "03-structured-output"
order: 3
level: 基础
summary: "schema 约束、strict 模式原理、校验-重试模式与适用边界"
digest: "Agent 的输出是给下一个程序看的：两级防线（解码约束 + 事后校验）、把 ValidationError 喂回给模型的重试模式、何时不该用 JSON。"
---

> 知识点：JSON Schema 约束、strict 模式原理、Pydantic 校验-重试模式、隐式 vs 显式结构化、何时该/不该用 JSON。
> Agent 系统中，模型输出不是给人看的，是给**下一个程序**看的——分类给路由、工具调用给执行器、计划给循环。输出的可解析性等于系统的可用性。

## 一、核心概念：两级防线

结构化输出的可靠性靠两级防线：

1. **生成约束（schema-guided generation）**：在解码层面约束模型只能生成合法 JSON。主流 API 的 `response_format={"type": "json_schema", strict: true}`、函数调用的 `parameters` 都属于此类——原理是在解码每一步 mask 掉不符合 schema 的 token。
2. **事后校验（validation）**：拿到输出后用 Pydantic 等校验类型、枚举、业务约束，失败则带着错误信息重试。

**只有第一级没有第二级是常见的错**：schema 合法 ≠ 语义正确（`"order_id": null` 合法但可能不符合业务），且并非所有场景都能用 strict 模式。

## 二、实现：Pydantic + Structured Outputs

```python
from pydantic import BaseModel, Field
from typing import Literal
from openai import OpenAI

client = OpenAI()

class OrderAnalysis(BaseModel):
    intent: Literal["查询", "投诉", "退换货", "其他"]   # 用 Literal 而非裸 str
    order_id: str | None = Field(description="11 位数字单号，无法提取时为 null")
    urgency: int = Field(ge=1, le=5, description="紧急程度 1-5")
    needs_human: bool = Field(description="是否需要转人工")

resp = client.chat.completions.create(
    model="gpt-4.1-mini",
    messages=[{"role": "user", "content": "我的单号 20240815 半个月了还没到！"}],
    response_format={
        "type": "json_schema",
        "json_schema": {
            "name": "order_analysis",
            "strict": True,
            "schema": OrderAnalysis.model_json_schema(),
        },
    },
)
result = OrderAnalysis.model_validate_json(resp.choices[0].message.content)
print(result.intent, result.urgency)   # 类型安全，IDE 可补全
```

### Schema 设计的细节决定成败

1. **用 `Literal`/enum，不用裸字符串**。意图分类如果 schema 只写 `intent: str`，模型可能输出 "complain"、"投诉反馈"、"user_complaint" 三种写法。枚举值是免费的下游路由稳定性。
2. **每个字段写 description**——模型靠它理解语义。描述里写清边界情况："无法提取时为 null"。
3. **可空字段显式 `| None`** 并说明何时为 null，strict 模式下每个字段都必须出现在输出里，靠 `required` 控制。
4. **避免过度嵌套**。深层嵌套 schema 生成质量下降，能用扁平结构就扁平；列表长度给上限约束（如"最多 5 条"）。
5. **strict 模式的限制**：部分 API 对 strict 有额外要求（如所有字段 required、不支持部分关键字），复杂 schema 兜不住时退回非 strict + 事后校验。

## 三、校验-重试模式：把错误喂回给模型

```python
import json
from pydantic import ValidationError

def parse_structured(content: str, model_cls, max_retries: int = 2, **create_kw):
    """带反馈重试的结构化解析。"""
    messages = list(create_kw.pop("messages"))
    error_feedback = None
    for _ in range(max_retries + 1):
        if error_feedback:
            messages = messages + [
                {"role": "assistant", "content": content},
                {"role": "user", "content":
                    f"你的输出未通过校验，错误如下：\n{error_feedback}\n"
                    f"请修正后重新输出完整 JSON，不要输出其他内容。"},
            ]
        resp = client.chat.completions.create(messages=messages, **create_kw)
        content = resp.choices[0].message.content
        try:
            return model_cls.model_validate_json(strip_code_fence(content))
        except ValidationError as e:
            error_feedback = str(e)          # Pydantic 的错误信息对模型非常可读
        except json.JSONDecodeError as e:
            error_feedback = f"不是合法 JSON: {e}"
    raise ValueError(f"结构化输出在 {max_retries} 次重试后仍失败")

def strip_code_fence(text: str) -> str:
    """去掉 ```json 围栏——非 strict 模式下模型最爱加这个。"""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[-1].rsplit("```", 1)[0]
    return t.strip()
```

三个要点：

- **重试时把 ValidationError 原文给模型**——"urgency: Input should be less than or equal to 5" 这种信息模型一次就能修对；
- **重试次数封顶**（2~3 次），封顶后走降级路径（默认值、转人工、报错），不要无限重试；
- 记录每次解析失败到指标里，失败率突增 = prompt 或模型变更出了问题。

## 四、隐式 vs 显式结构化

| 方式 | 机制 | 适用 |
|------|------|------|
| 显式（response_format + strict） | 解码层约束 | API 支持时的首选 |
| 函数调用 parameters | 同上，绑在工具上 | 工具参数 |
| 隐式（prompt 里给 JSON 例子） | 靠模型自觉 | API 不支持 strict、或需要"半自由"输出 |
| assistant 预写（prefill `"{"`） | 强制以 `{` 开头 | 兜底手段，配合隐式使用 |

隐式方案的增强技巧：prompt 末尾放**完整的目标 JSON 骨架**（含注释说明每个字段），比"请输出 JSON"可靠得多；再配合 prefill 和 `temperature=0`。

## 五、何时不该用 JSON

1. **面向用户的正文**。流式输出给用户的回答，不要包 JSON——影响流式渲染与首字延迟。
2. **超自由度内容**。长文写作拆成 JSON 字段（"title"、"body"、"conclusion"）反而束缚质量；让模型自由写，只把**判定性字段**（标签、评分、是否通过）抽成结构化。
3. **与代码生成混搭**。让模型输出"代码 + JSON 元数据"时，用两个独立调用（或工具调用 + 正文）分离，不要要求在一段文本里同时嵌两种格式。

**混合模式（最常用）**：正文自由输出 + 结尾一行结构化判断（或并行发一次小的结构化调用），兼顾表达力与可解析性。

## 常见坑

1. **strict 模式下 schema 太复杂**：可选字段语义用 `type: [str, "null"]` 表达时，模型容易给出空串而不是 null。描述里写清"用 null 而不是空字符串"。
2. **枚举值变化没同步下游**：schema 里加了新枚举值，下游路由的 match 分支没覆盖，静默掉进 else。**枚举定义放在共享常量模块**，schema 和路由都引用它。
3. **解析成功但语义错**：`order_id` 提取成了用户输入里的电话号码。对关键字段的抽取要有业务校验（正则、长度、查库验证），不能只信 schema。
4. **把 markdown 代码围栏当 bug**：非 strict 模式下模型爱输出 ```` ```json ```` 围栏，解析前统一 strip（见上面 `strip_code_fence`）。
5. **重试时不带原始输出**：重试请求里必须把上一次的错误输出放回上下文，否则模型重新生成还是同样的错。

## 进阶话题

- **函数调用即结构化输出**：给模型一个"虚拟工具"（如 `submit_analysis`），工具参数 schema 就是输出 schema——这与 response_format 等价，但在多 provider 间兼容性更好。
- **流式结构化输出**：部分框架支持对结构化输出做流式校验（边生成边确认字段合法性），用于需要实时展示中间字段的 UI。
- **Constrained decoding 自研**：本地部署场景（vLLM、llama.cpp）可用 outlines / xgrammar 在推理引擎层做 schema 约束，效果与 API strict 模式同源。
- **评测 schema 的稳定性**：把"输出可解析率""枚举命中率"作为独立指标跟踪（见第 10 篇），它是上游变更最灵敏的哨兵。

## 自查清单

- [ ] 关键字段用 enum/Literal，共享常量被 schema 与下游同时引用
- [ ] 所有字段有 description，含边界情况说明
- [ ] 有校验-重试逻辑，错误信息喂回模型，重试封顶
- [ ] 解析失败率有监控指标
- [ ] 用户可见正文与结构化字段分离，不混在一个 JSON 里
