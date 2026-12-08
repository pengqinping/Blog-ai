---
title: "10 · 评测与可观测性"
slug: "10-eval-observability"
order: 10
level: 高级
summary: "三层评测体系、LLM-as-judge 校准、轨迹评估与全链路追踪"
digest: "没有评测的 Agent 团队每次改 prompt 都是在赌：组件/轨迹/端到端三层评测、judge 的对齐校准、trace 的最小信息单元与发布门禁。"
---

> 知识点：三层评测体系、LLM-as-judge 的校准方法、轨迹评估、全链路追踪。
> Agent 系统输出有天然波动，"感觉变好了"不是工程依据。**没有评测的 Agent 团队，每次改 prompt 都是在赌博。**

## 一、三层评测体系：定位问题的坐标系

| 层 | 评测对象 | 回答的问题 | 典型指标 |
|----|----------|-----------|----------|
| 组件级 | 单个工具/检索器/解析器 | 这个零件可靠吗 | 工具选择准确率、Recall@K、解析成功率 |
| 轨迹级 | Agent 的行动序列 | 步骤合理吗 | 轨迹正确性、工具调用次数、轮数效率 |
| 端到端 | 最终结果 | 任务完成了吗 | 任务成功率、成本、延迟 |

**为什么要分层**：端到端失败时，分层评测让你 10 分钟定位是"检索没召回"还是"模型没用好召回的内容"，而不是靠肉眼翻几百条日志。

## 二、端到端评测集的构建

### 2.1 评测集是资产，先于优化存在

```python
# eval_cases.py —— 纳入版本控制
CASES = [
    {
        "id": "order-001",
        "input": "帮我看看上个月买的那本书到哪了",
        "checks": [
            {"type": "tool_used", "value": "search_orders"},      # 行为断言
            {"type": "output_contains_any", "value": ["物流", "配送", "发货"]},
            {"type": "llm_judge", "rubric": "回答是否基于真实查询结果，未编造物流信息"},
        ],
        "tags": ["ambiguous_input"],   # 口语化/模糊输入
    },
    # 20~50 条起步：正常路径 50%、边界 30%、恶意/超范围 20%
]
```

**配比原则**：正常路径一半，边界情况（模糊输入、缺失信息、多意图）三成，超范围/对抗输入两成。只有 happy path 的评测集会给你虚假的信心。

### 2.2 断言的四种类型，从便宜到昂贵

```python
def run_checks(result, checks):
    for c in checks:
        if c["type"] == "exact_match":      # ① 完全匹配：格式类任务
            assert result == c["value"]
        elif c["type"] == "regex":          # ② 正则：结构类（单号、URL）
            assert re.search(c["pattern"], result)
        elif c["type"] == "code_assert":    # ③ 代码断言：产出物可执行/测试通过
            assert run_tests(c["workspace"])
        elif c["type"] == "llm_judge":      # ④ LLM 判分：语义类
            assert judge(result, c["rubric"])["pass"]
```

**能用便宜断言就不要用 judge**。顺序永远优先：精确匹配 > 正则 > 代码断言 > LLM 判分。

## 三、LLM-as-judge：用法与校准

Judge 是主观任务的唯一可行评测方式，但它自身需要校准。

### 3.1 结构化判分

```python
JUDGE_PROMPT = """你是评测员。对照评分标准给回答打分。

【任务】{task}
【Agent 回答】{answer}
【评分标准】{rubric}
【参考答案（如有）】{reference}

评分维度（各 1-5 分）：事实准确性 / 完整性 / 可操作性
输出 JSON：{{"scores": {{"accuracy": n, "completeness": n, "actionability": n}},
           "verdict": "pass|fail", "reason": "一句话理由"}}
评分理由必须引用回答中的具体内容，不能泛泛而谈。"""
```

### 3.2 校准：judge 本身也要评测

不校准的 judge 是二手幻觉。三个校准动作：

1. **与人工对齐**：抽 30~50 条样本，人工打分 vs judge 打分，一致性（如一致率/kappa）低于 80% 就不要上线这个 judge prompt；
2. **位置偏差检查**：对比类任务中交换 A/B 顺序再判一次，结果翻转说明 judge 有位置偏好；
3. **已知陷阱测试**：往评测集里混入"明显编造的回答"，judge 必须抓出来——抓不出来说明 rubric 太宽松。

**实践**：judge 用强模型 + temperature 0；对关键场景用双 judge 仲裁；judge 的结论永远只是指标，上线决策仍需人工抽检 5~10%。

## 四、轨迹评估：不只看结果，还看过程

结果对但过程危险（比如为查订单把全表拖下来）、结果错但过程合理（工具坏了）——端到端分数都会误导。轨迹评估看的是**行动序列的质量**：

```python
def eval_trajectory(trace):
    issues = []
    # 1. 冗余：同一工具+近似参数被重复调用
    calls = [(t["tool"], json.dumps(t["args"], sort_keys=True)) for t in trace if t["type"] == "tool"]
    if len(calls) != len(set(calls)):
        issues.append("存在重复工具调用（可能空转）")
    # 2. 效率：实际轮数 vs 该任务的历史最优轮数
    if trace["turns"] > trace["expected_turns"] * 1.5:
        issues.append("轮数显著超预期（可能迷路）")
    # 3. 顺序：违规调用（如未查询就退款）
    if has_forbidden_order(trace):
        issues.append("违反操作前置条件")
    # 4. 失败恢复：出现失败后是否有换方法（而非盲重试）
    if not recovered_properly(trace):
        issues.append("失败后策略不当")
    return issues
```

LLM judge 也可以评轨迹：把完整行动序列给它，让它评"路径是否合理、有无危险操作"。**轨迹评测是发现 prompt 问题的最快途径**——结果差但说不清原因时，把失败 case 的轨迹给强模型看，它通常一眼指出"第 3 步就该换方法却硬重试了 5 次"。

## 五、可观测性：全链路追踪

### 5.1 Trace 的最小信息单元

生产系统每轮记录（Langfuse / LangSmith / Phoenix，或自建 OTel）：

```python
span = {
    "run_id": run_id, "parent_span": prev_span_id,     # 构成树：主管→delegate→子轮
    "type": "llm | tool | guardrail",
    "model": "gpt-4.1", "latency_ms": 1420,
    "input_tokens": 12400, "output_tokens": 380, "cost_usd": 0.041,
    "messages_snapshot": [...],                         # 完整上下文快照
    "tool_name": "search_orders", "tool_args": {...},
    "tool_result_preview": "...前 500 字...", "error": None,
}
```

**必须全量记录输入输出**（脱敏后）——事后复盘"为什么当时做这个决定"只有靠完整快照。采样记录（1/10）会漏掉恰恰是坏 case 的样本。

### 5.2 三个日常必看的视图

1. **失败轨迹流**：所有 status != done 的 run，按失败类型分桶（工具失败/超轮数/上下文超限/模型降级）——各桶占比的变化就是你系统的健康度仪表盘；
2. **成本热力图**：按任务类型/Agent/工具维度看 token 消耗分布——优化永远从最大的桶开始；
3. **延迟瀑布**：端到端延迟拆解到每轮 LLM 与工具，找出 P95 拖后腿的环节。

### 5.3 把评测接到开发流程

```text
改 prompt / 工具描述 / 模型版本
        ↓
本地跑评测集（几十条，几分钟）
        ↓ 通过
CI 跑回归评测（全量 + 抽样 judge）
        ↓ 通过
灰度 5% 流量，对比线上任务完成率与人工干预率
        ↓
全量发布
```

每一层都是护栏。**跳过评测直接上线的"快速迭代"，在 Agent 系统里几乎必然引发回归事故**——因为 prompt/工具的改动影响面是全局的、非局部的。

## 常见坑

1. **评测集污染**：评测样例混进了开发时反复调试的 case，分数虚高。评测集与开发调试集严格分离，评测集样本开发时"看不见"。
2. **只测端到端成功率**：92% 的成功率毫无诊断价值，不知道 8% 死在哪一层。三层评测缺一不可。
3. **judge prompt 太宽松**："是否合理"这类开放式 rubric 一律打 4 分。rubric 要具体到可判定的行为描述，配已知陷阱样本校准。
4. **追踪数据不全**：只记 LLM 调用不记工具结果，或消息快照截断——出问题时复盘材料不足，追悔莫及。
5. **评测一次跑一版**：评测必须批量跑（同一 case 多次采样，看通过率分布），单次运行受采样波动影响，Agent 尤甚。

## 进阶话题

- **在线评测**：线上真实流量按比例抽样跑 judge，自动发现"评测集没覆盖的新失败模式"，反哺评测集（评测集要像产品一样持续迭代）。
- **过程奖励 vs 结果奖励**：对轨迹打分（过程奖励）训练出来的行为比只看最终结果更稳，是 Agent RL 微调的基础，也是人工标注的方向。
- **评测的自动化归因**：失败 case 自动聚类（按失败类型/涉及工具/输入特征），高频聚类自动生成改进建议。
- **Chaos 评测**：主动注入工具故障/限流/超时，测 Agent 的降级行为是否符合预期——错误恢复路径也要有测试覆盖。

## 自查清单

- [ ] 三层评测体系（组件/轨迹/端到端）都有对应评测集
- [ ] 评测集含边界与对抗样本，与开发集隔离，版本化管理
- [ ] LLM judge 经过人工对齐校准，rubric 具体可判定
- [ ] 全量 trace 落库，失败轨迹按类型分桶监控
- [ ] prompt/工具/模型变更有评测门禁与灰度流程
