"""生产级 Agent 循环（教程 05 篇第二节实现的完整可运行版）。

核心要素：
1. ReAct 循环：LLM 决策 → 执行工具 → 结果回填 → 再决策
2. 三重安全阀：max_turns / 连续失败熔断 / 上下文预算
3. 并行工具执行：同一 assistant 消息中的多个 tool_calls 并发跑
4. 每轮 checkpoint：崩溃后可 --resume 断点续跑
5. 熔断时"告知模型"让它总结，而非静默掐断
"""

import json
from concurrent.futures import ThreadPoolExecutor

from .state import AgentConfig, AgentState, compact_history, est_tokens


def _format_tool_error(e: Exception) -> str:
    """把异常转成模型可读、可据此纠偏的信息（第 04 篇错误信息设计）。"""
    return json.dumps({"error": f"{type(e).__name__}: {e}",
                       "hint": "若为瞬时故障可重试一次；连续失败请换方法"},
                      ensure_ascii=False)


def run_agent(messages: list, tools_api: list, tool_executor: dict,
              llm_client, cfg: AgentConfig = None, checkpoint=None,
              run_id: str = "", state: AgentState = None, on_event=print):
    """运行 Agent 直到任务完成或触发安全阀。

    返回 (final_answer, messages, state)。
    """
    cfg = cfg or AgentConfig()
    state = state or AgentState()
    # 恢复语义：从检查点续跑时，blocked 状态要重置为 running，否则循环直接退出
    if state.status == "blocked":
        state.status = "running"

    while state.status == "running":
        # ── 安全阀 1：轮数上限（blocked 而非 failed：还有可回收的进展） ──
        if state.turns >= cfg.max_turns:
            state.status = "blocked"
            break

        # ── 安全阀 3：上下文预算，超限先轻量压缩（第 06 篇） ──
        if est_tokens(messages) > cfg.max_context_tokens:
            messages = compact_history(messages)
            on_event("  [循环] 上下文超预算，已压缩历史")

        # ── ① LLM 决策 ──
        msg = llm_client.chat(messages, tools_api)
        messages.append(msg)
        state.turns += 1
        on_event(f"—— 第 {state.turns} 轮 ——")

        # ── ② 终止判定：无工具调用 = 任务完成 ──
        if not msg.get("tool_calls"):
            state.status = "done"
            if checkpoint:
                checkpoint.save(run_id, messages, state, state.turns)
            return msg.get("content") or "", messages, state

        # ── ③ 并行执行本消息中的所有工具调用 ──
        def execute(tc):
            try:
                fn = tool_executor[tc["function"]["name"]]
                raw = fn(**json.loads(tc["function"]["arguments"]))
                return tc, str(raw)[:cfg.tool_result_max_chars], False
            except KeyError:
                return tc, json.dumps({"error": f"工具 {tc['function']['name']} 不存在",
                                       "hint": "可用工具: " + ", ".join(tool_executor)},
                                      ensure_ascii=False), True
            except Exception as e:
                return tc, _format_tool_error(e), True

        with ThreadPoolExecutor(max_workers=4) as pool:
            for tc, result, failed in pool.map(execute, msg["tool_calls"]):
                on_event(f"  工具 {tc['function']['name']}({tc['function']['arguments'][:60]})"
                         f" -> {'失败' if failed else '成功'}")
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result})
                if failed:
                    state.consecutive_failures += 1
                else:
                    state.consecutive_failures = 0

        # ── 安全阀 2：连续失败熔断——注入系统提示让模型总结，而非直接掐断 ──
        if state.consecutive_failures >= cfg.max_tool_failures_in_row:
            messages.append({"role": "user", "content":
                "系统提示：工具已连续失败多次。请停止重试相同操作，"
                "总结已获得的信息、受阻原因与后续建议。"})
            on_event("  [熔断] 连续失败达到上限，已要求模型总结")
            state.consecutive_failures = 0

        # ── ④ 每轮 checkpoint（崩溃后可恢复） ──
        if checkpoint:
            checkpoint.save(run_id, messages, state, state.turns)

    # 走到这里说明 blocked：给模型（或 mock）最后一次收尾机会
    try:
        final = llm_client.chat(messages, tools_api)
        answer = final.get("content") or ""
    except Exception:
        answer = ""
    if not answer:
        answer = "任务未能在上限内完成，以上为部分进展。"
    state.status = "blocked"
    if checkpoint:
        checkpoint.save(run_id, messages, state, state.turns)
    return answer, messages, state
