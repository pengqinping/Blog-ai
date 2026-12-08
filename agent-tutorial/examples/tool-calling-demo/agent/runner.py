"""聚焦协议的极简循环：第 04 篇"五步生命周期"的可运行版。

与 05 篇的完整 Agent 循环不同，本文件刻意保持最小：
只演示 消息协议严格对齐 + 并行工具执行 + 结果截断，
不含安全阀/持久化（那是 05 篇的主题）。
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor


def _format_tool_error(e: Exception) -> str:
    return json.dumps({"error": f"{type(e).__name__}: {e}",
                       "hint": "修正参数后重试，或改用其他工具"},
                      ensure_ascii=False)


def run_tool_chat(messages: list, tools_api: list, executor: dict, llm_client,
                  parallel: bool = True, tool_choice: str | None = None,
                  max_rounds: int = 5, tool_result_max_chars: int = 800,
                  on_event=print):
    """带工具调用的多轮对话。返回 (final_text, messages, tool_time_sec)。"""

    tool_time = 0.0
    for _ in range(max_rounds):
        # ① 发送 tools 定义 + 历史，模型决策
        msg = llm_client.chat(messages, tools_api, tool_choice=tool_choice)
        messages.append(msg)

        # ② 无 tool_calls = 纯文本回答，结束
        if not msg.get("tool_calls"):
            return msg.get("content") or "", messages, tool_time

        # ③ 严格协议：assistant 原样回填（含 tool_calls），结果按 tool_call_id 对应
        def execute(tc):
            t0 = time.perf_counter()
            try:
                fn = executor[tc["function"]["name"]]
                raw = fn(**json.loads(tc["function"]["arguments"]))
                result, failed = str(raw), False
            except KeyError:
                result, failed = json.dumps(
                    {"error": f"工具 {tc['function']['name']} 不存在",
                     "hint": "可用工具: " + ", ".join(executor)}, ensure_ascii=False), True
            except Exception as e:
                result, failed = _format_tool_error(e), True
            return tc, result, failed, time.perf_counter() - t0

        calls = msg["tool_calls"]
        batch_start = time.perf_counter()
        if parallel and len(calls) > 1:
            # ④ 并行执行：3 个各 0.8s 的调用，批次墙钟时间 ≈ 0.8s 而非 2.4s
            with ThreadPoolExecutor(max_workers=4) as pool:
                outcomes = list(pool.map(execute, calls))
        else:
            outcomes = [execute(tc) for tc in calls]
        tool_time += time.perf_counter() - batch_start   # 统计批次墙钟时间，直观反映加速

        for tc, result, failed, dt in outcomes:
            on_event(f"  调用 {tc['function']['name']}({tc['function']['arguments'][:50]}) "
                     f"-> {'失败' if failed else f'成功，耗时 {dt:.2f}s'}"
                     + ("（结果已截断）" if len(result) > tool_result_max_chars else ""))
            # ⑤ 结果回填：role=tool + tool_call_id 一一对应；超长截断保护上下文
            messages.append({"role": "tool", "tool_call_id": tc["id"],
                             "content": result[:tool_result_max_chars]})

    return "[达到最大轮数]", messages, tool_time
