#!/usr/bin/env python3
"""工具调用协议示例的 CLI 入口（教程 04 篇配套）。

用法：
    python main.py                     # 默认：3 个城市并行查询（观察并行加速）
    python main.py --serial            # 串行执行，对比总耗时（约 3 倍）
    python main.py --error-recovery    # 演示：查错城市 → 读 hint → 修正重查
    python main.py --sloppy --real     # 真实模型下对比差描述的工具选择准确率
    python main.py --real --tool-choice required  # 强制模型必须调工具
    python main.py --real --task "查北京新闻再查北京天气"  # 观察结果截断
"""

import argparse
import time

from agent.api_defs import build_tools
from agent.executor import make_tool_executor
from agent.llm import make_client
from agent.runner import run_tool_chat

DEFAULT_TASK = "对比北京、上海、乌鲁木齐三地当前的气温，告诉我温差是多少。"

SYSTEM_PROMPT = """你是天气查询助手。回答前先用工具查询真实数据，不要凭记忆编造气温。
相互独立的查询（不同城市）应在同一次回复中并行发起，以减少等待时间。"""


def main():
    parser = argparse.ArgumentParser(description="工具调用协议示例（教程 04 篇配套）")
    parser.add_argument("--task", default=DEFAULT_TASK)
    parser.add_argument("--real", action="store_true", help="使用真实模型（需 OPENAI_API_KEY）")
    parser.add_argument("--model", default="gpt-4.1-mini")
    parser.add_argument("--serial", action="store_true", help="串行执行工具（对比并行加速）")
    parser.add_argument("--fast", action="store_true", help="去掉模拟延迟（只看协议不看耗时）")
    parser.add_argument("--error-recovery", action="store_true",
                        help="Mock 脚本：先查错城市，读 hint 后修正")
    parser.add_argument("--sloppy", action="store_true",
                        help="使用差版工具描述（真实模式下对比工具选择准确率）")
    parser.add_argument("--tool-choice", choices=["auto", "required", "none"], default=None)
    args = parser.parse_args()

    mock = not args.real
    llm_client = make_client(mock=mock, model=args.model, error_recovery=args.error_recovery)
    tools_api = build_tools(sloppy=args.sloppy)
    executor = make_tool_executor(fast=args.fast)

    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": args.task}]
    mode = "Mock" if mock else f"Real:{args.model}"
    print(f"[启动] 模式={mode}  执行={'串行' if args.serial else '并行'}"
          f"{'  [差描述工具]' if args.sloppy else ''}")
    print(f"[任务] {args.task}\n")

    t0 = time.perf_counter()
    answer, messages, tool_time = run_tool_chat(
        messages, tools_api, executor, llm_client,
        parallel=not args.serial, tool_choice=args.tool_choice, on_event=print)

    wall = time.perf_counter() - t0
    n_tool_msgs = sum(1 for m in messages if m["role"] == "tool")
    print(f"\n[结束] 工具执行总耗时 {tool_time:.2f}s ｜ 端到端 {wall:.2f}s ｜ 工具消息数 {n_tool_msgs}")
    if not args.serial and not args.fast:
        print("提示：试试 python main.py --serial 对比——并行让 3 次 0.8s 调用 ≈ 1 次的耗时。")
    print(f"[最终回答]\n{answer}")


if __name__ == "__main__":
    main()
