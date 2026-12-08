---
title: "08 · 规划与推理策略"
slug: "08-planning"
order: 8
level: 进阶
summary: "Plan-and-Execute、ReWOO、Reflection 与规划失败模式"
digest: "把大目标变成可验证的小步骤：规划/直执行的决策框架、依赖拓扑并行调度、动态重规划、生成-批评-修正循环的成本权衡。"
---

> 知识点：何时需要显式规划、Plan-and-Execute、ReWOO、Reflection、ToT、并行子任务。
> 直接把复杂任务丢给 Agent 循环，它会"走一步看一步"——中途跑偏、遗漏步骤、在错误的路径上烧 token。显式规划是把大目标变成可验证小步骤的工程手段。

## 一、决策框架：这个任务需要规划吗？

| 特征 | 策略 |
|------|------|
| 一步可完成（单次问答、单工具调用） | 不规划，直接执行 |
| 步骤固定可枚举（ETL、固定审批流） | **代码写死工作流**，不用 LLM 规划 |
| 步骤可分解但路径不唯一（调研、排查） | Plan-and-Execute |
| 路径高度不确定、需边走边定（开放探索） | 纯 ReAct 循环 + 检查点反思 |

**反直觉但重要**：能用代码写死的流程就不要让 LLM 规划。LLM 规划的价值在于**路径不可预知**的场景；流程确定时它只引入不确定性。

## 二、Plan-and-Execute：先规划后执行

### 2.1 规划阶段

```python
PLAN_SCHEMA = {
    "type": "json_schema", "strict": True,
    "json_schema": {"name": "plan", "schema": {
        "type": "object",
        "properties": {
            "steps": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "action": {"type": "string", "description": "做什么"},
                    "tools_needed": {"type": "array", "items": {"type": "string"}},
                    "depends_on": {"type": "array", "items": {"type": "integer"},
                                   "description": "依赖的前置步骤 id，空=可并行"},
                    "done_criteria": {"type": "string", "description": "完成判定标准"},
                },
                "required": ["id", "action", "tools_needed", "depends_on", "done_criteria"],
            }},
        },
        "required": ["steps"],
    }},
}

def make_plan(task: str, tool_descs: str) -> dict:
    resp = client.chat.completions.create(
        model=PLANNER_MODEL,          # 用推理/旗舰模型，规划质量决定全局
        messages=[{"role": "user", "content":
            f"任务：{task}\n\n可用工具：\n{tool_descs}\n\n"
            "制定步骤计划：每步有完成判定标准；相互独立的步骤标注为无依赖（可并行）；"
            "步骤数量宁少勿多（≤10）。"}],
        response_format=PLAN_SCHEMA,
    )
    return json.loads(resp.choices[0].message.content)
```

计划要素中的 `depends_on` 是后文并行执行的关键；`done_criteria` 是验收依据（配合第 05 篇的完成校验）。

### 2.2 执行阶段：按依赖拓扑调度

```python
def execute_plan(plan, run_agent_fn):
    results, pending = {}, {s["id"]: s for s in plan["steps"]}

    while pending:
        # 取出所有依赖已满足的步骤 → 并行执行
        ready = [s for s in pending.values()
                 if all(dep in results for dep in s["depends_on"])]
        if not ready:
            raise RuntimeError("计划存在循环依赖")

        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            futs = {pool.submit(run_agent_fn, s, results): s["id"] for s in ready}
            for fut in concurrent.futures.as_completed(futs):
                sid = futs[fut]
                results[sid] = fut.result()
                del pending[sid]
    return results
```

每个步骤的执行可以是一个**独立的迷你 Agent 循环**（干净上下文 + 步骤专属工具），也可以是主循环内的一次行动——取决于步骤复杂度。

### 2.3 动态重规划（replanning）

计划赶不上变化。两种触发时机：

- **步骤失败时**：把失败信息 + 剩余计划交回规划器，生成替代路径；
- **里程碑检视时**：每完成 N 步注入一次"对照原计划检查是否需要调整"。

```python
REPLAN_PROMPT = """原计划：{plan}
执行情况：{progress}（步骤 {failed_id} 失败，原因：{error}）
请输出修订后的剩余计划：可以拆分、合并、替换步骤；已完成步骤不要重来。"""
```

**成本权衡**：每步都重规划成本翻倍；实践是"失败才重规划 + 固定里程碑轻量检视"。

## 三、ReWOO：把"规划"与"工具调用"解耦

经典 ReAct 每步都要过一次 LLM（推理重），ReWOO（Reasoning without Observation）改为**一次性规划出全部工具调用，再统一执行，最后一次综合**：

```text
Plan 阶段（一次 LLM 调用）：
  #E1 = search(量子计算 最新进展)
  #E2 = search(量子计算 主要公司)
  #E3 = llm(综合 #E1 和 #E2，总结行业格局)

Execute 阶段（零 LLM 调用，纯代码执行）
Solve 阶段（一次 LLM 调用）：汇总所有 #E 结果给出最终答案
```

优势：**3 次 LLM 调用代替 N 次**，token 成本和延迟大幅下降；变量占位（#E1）让计划里的依赖关系显式化。限制：路径必须预先可规划，中途无法根据观察调整——适合"查资料→综合"类任务，不适合需要环境反馈决策的任务。

## 四、Reflection：生成-批评-修正循环

```python
REFLECT_PROMPT = """你是一个严格的审稿人。对照任务要求检查以下产出：
任务：{task}
产出：{output}
检查：1. 是否满足全部要求 2. 有无事实/逻辑错误 3. 有无遗漏
输出 JSON：{{"pass": bool, "issues": ["..."], "fix_plan": "..."}}
没有实质问题就输出 pass=true，不要为了挑剔而挑剔。"""

def reflect_loop(run_fn, task, max_iters=3):
    output = run_fn(task)
    for _ in range(max_iters):
        review = judge(task, output)          # 用另一个模型实例判分
        if review["pass"]:
            return output
        output = run_fn(f"{task}\n\n上一版产出：\n{output}\n\n"
                        f"审稿意见：{review['issues']}\n修正方向：{review['fix_plan']}")
    return output
```

三个工程要点：

1. **批评者与生成者分离**（至少不同实例、最好不同模型）——同一个上下文里"自己检查自己"基本查不出问题；
2. **防止过度挑剔**：明确"没有实质问题就 pass"，否则反思永不收敛，成本爆炸；
3. **只在关键节点用**：反思使单任务成本 ×2~3。用于最终产出前的最后一道工序，不要每步都反思。

## 五、其他推理策略速览

| 策略 | 一句话原理 | 适用场景 |
|------|-----------|----------|
| **CoT** | "先逐步分析再回答" | 单次复杂推理；推理模型已内化，勿重复 |
| **Self-Consistency** | 同一问题采样 N 次，多数投票 | 数学/判断类，成本 ×N，精度 +5~15% |
| **ToT（思维树）** | 每步生成多个候选分支，评估后择优扩展 | 搜索空间大的问题（谜题、方案设计） |
| **Least-to-Most** | 把问题拆成由易到难的子问题序列递进求解 | 递归结构问题（程序合成、多跳问答） |

选择心法：**这些策略都在用"更多计算"换"更高质量"**。先跑基线，确认瓶颈是"推理质量"而非"检索/工具"后，才值得加推理计算。

## 六、规划失败的模式与对策

| 失败模式 | 症状 | 对策 |
|----------|------|------|
| 计划幻觉 | 计划引用不存在的工具/数据 | 规划 prompt 附真实工具清单；执行前校验 tools_needed 合法性 |
| 过度拆分 | 20 个碎片步骤，调度开销超收益 | 计划步数上限（≤10）+ prompt 明确"宁少勿多" |
| 死板执行 | 环境已变，仍按旧计划硬走 | 失败触发重规划 + 里程碑检视 |
| 计划与执行脱节 | 规划器不知道执行器的真实能力 | 执行结果回传规划器；规划 prompt 里写明各步骤的执行约束 |

## 常见坑

1. **用执行模型做规划**：小模型规划质量差，后面全盘皆输。"规划用强模型，执行用快模型"是标准分工。
2. **计划没有判定标准**：只有"做什么"没有"做到什么程度算完成"，执行 Agent 自己脑补。done_criteria 必填。
3. **重规划时重做已完成步骤**：修订计划 prompt 里必须显式声明已完成步骤及其结果，防止重复劳动。
4. **反思永不收敛**：没有 max_iters 上限的反思循环是最贵的死循环。任何自我修正机制都要有迭代上限。

## 进阶话题

- **计划即文档**：把计划写入文件/todo（Agent 自带 write_note 类工具），执行中每完成一步勾掉一项——Claude Code 的 TodoWrite 是此模式的标准实现，显著改善长任务的方向感。
- **MCTS 类搜索**：把 ToT + 评估 + 回溯做成蒙特卡洛树搜索，用于代码修复等可自动验证的任务（有测试通过的强信号时可大胆搜索）。
- **规划的成本分层**：简单任务跳过规划直接执行（先分类任务复杂度再路由到规划/直执行），省 30%+ token。
- **并行分支的上下文隔离**：并行子任务各自开独立 messages，只回传结论给主循环——衔接第 09 篇的多 Agent 主题。

## 自查清单

- [ ] 复杂任务先分类：写死工作流 / 规划执行 / 纯 ReAct
- [ ] 计划含 depends_on 与 done_criteria
- [ ] 失败触发重规划，且重规划不重做已完成步骤
- [ ] Reflection 有独立批评者 + 迭代上限
- [ ] 计划用强模型，执行用快模型
