#!/usr/bin/env python3
"""Agent 循环示例的 CLI 入口。

用法：
    python main.py                       # Mock 模式跑默认演示任务
    python main.py --flaky               # Mock 模式 + 注入一次性故障（演示错误恢复）
    python main.py --real                # 真实模型（需 OPENAI_API_KEY）
    python main.py --resume <run_id>     # 从检查点恢复
    python main.py --task "你的任务"     # 自定义任务（建议搭配 --real）
"""

import argparse

from agent.llm import make_client
from agent.loop import run_agent
from agent.state import AgentConfig, Checkpoint, new_run_id
from agent.tools import TOOLS_API, make_tool_executor

DEMO_TASK = ("阅读 data/sales.csv，统计总销售额，"
             "并写一份简短的 Markdown 销售报告到 report.md，"
             "报告中需包含：总销售额、最佳销售日、记录天数。")

SYSTEM_PROMPT = """你是一个文件助手 Agent，工作区为当前项目的 workspace 目录。

# 工作流程
1. 先探查（list_workspace）再行动，不要凭空猜文件名
2. 数据处理类任务：读取原始数据 → 计算 → 写出结果 → 读回验证
3. 失败处理：第一次失败检查参数并重试；第二次失败换方法；禁止用相同参数重复调用同一工具

# 约束
- 只能操作工作区内的文件
- 结果文件写完必须 read_file 验证后才算完成"""


def main():
    parser = argparse.ArgumentParser(description="Agent 循环示例（教程 05 篇配套）")
    parser.add_argument("--task", default=DEMO_TASK)
    parser.add_argument("--mock", action="store_true", help="使用脚本化 Mock 模型（默认）")
    parser.add_argument("--real", action="store_true", help="使用真实模型（需 OPENAI_API_KEY）")
    parser.add_argument("--model", default="gpt-4.1-mini")
    parser.add_argument("--flaky", action="store_true", help="让 write_file 第一次失败，演示错误恢复")
    parser.add_argument("--resume", metavar="RUN_ID", help="从检查点恢复指定 run")
    parser.add_argument("--max-turns", type=int, default=15)
    args = parser.parse_args()

    mock = not args.real
    cp = Checkpoint()
    cfg = AgentConfig(max_turns=args.max_turns)

    if args.resume:
        loaded = cp.load(args.resume)
        if not loaded:
            raise SystemExit(f"检查点不存在: {args.resume}")
        messages, state = loaded
        run_id = args.resume
        print(f"[恢复] run_id={run_id}，已完成 {state.turns} 轮，状态 {state.status}")
    else:
        run_id = new_run_id()
        state = None
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": args.task},
        ]
        print(f"[启动] run_id={run_id}  模式={'Mock' if mock else 'Real:' + args.model}")
        print(f"[任务] {args.task}\n")

    llm_client = make_client(mock=mock, model=args.model)
    tool_executor = make_tool_executor(flaky=args.flaky)

    answer, messages, state = run_agent(
        messages=messages,
        tools_api=TOOLS_API,
        tool_executor=tool_executor,
        llm_client=llm_client,
        cfg=cfg,
        checkpoint=cp,
        run_id=run_id,
        state=state,
        on_event=print,
    )

    print(f"\n[结束] 状态={state.status}  轮数={state.turns}  run_id={run_id}")
    print(f"[最终回答]\n{answer}")
    print(f"\n提示：可用  python main.py --resume {run_id}  从该检查点恢复（如模拟中断后续跑）")


if __name__ == "__main__":
    main()
