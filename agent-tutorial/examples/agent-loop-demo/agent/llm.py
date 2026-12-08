"""两种 LLM 后端，接口一致：

- OpenAIClient：真实调用（需要 OPENAI_API_KEY）
- MockLLM：脚本化的"模型行为"，无 Key 也能演示完整循环

MockLLM 的每个"步骤"根据消息历史推断自己的位置（历史里有几条 assistant
消息 = 已执行到第几步），因此断点恢复后能无缝续演。
"""

import json
import os


def _assistant(content=None, tool_calls=None):
    """统一的 assistant 消息 dict 格式（与 OpenAI API 结构对齐）。"""
    return {"role": "assistant", "content": content, "tool_calls": tool_calls}


def _tool_call(call_id, name, **args):
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}


class OpenAIClient:
    """真实模型后端。SDK 返回的对象转成 dict，保证全程可 JSON 序列化。"""

    def __init__(self, model: str = "gpt-4.1-mini"):
        from openai import OpenAI  # 延迟导入，mock 模式无需安装
        self.client = OpenAI()
        self.model = model

    def chat(self, messages: list, tools: list) -> dict:
        resp = self.client.chat.completions.create(
            model=self.model, messages=messages, tools=tools, temperature=0)
        m = resp.choices[0].message
        return {
            "role": "assistant",
            "content": m.content,
            "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in (m.tool_calls or [])
            ] or None,
        }


class MockLLM:
    """脚本化模型：按步骤执行预设行为，步骤位置从消息历史推断。"""

    def __init__(self, script: list):
        self.script = script

    def chat(self, messages: list, tools: list) -> dict:
        step = sum(1 for m in messages if m["role"] == "assistant")
        if step >= len(self.script):
            return _assistant("[Mock] 脚本步骤已用尽，模拟结束。")
        return self.script[step](messages)


def build_demo_script() -> list:
    """演示任务的脚本：查目录 → 读数据 → 写报告 → 验证 → 总结。

    步骤 2 会从消息历史中找到 read_file 的真实结果并计算——
    模拟"模型根据工具结果决策"的真实行为。
    """
    def step_list(_messages):
        return _assistant(tool_calls=[_tool_call("call-1", "list_workspace")])

    def step_read(_messages):
        return _assistant(tool_calls=[_tool_call("call-2", "read_file", path="data/sales.csv")])

    def step_write(messages):
        csv_text = _find_tool_result(messages, "read_file")
        rows = [line.split(",") for line in csv_text.strip().splitlines()[1:] if line.strip()]
        best = max(rows, key=lambda r: float(r[1]))
        report = (
            "# 销售周报\n\n"
            f"- 总销售额：{sum(float(r[1]) for r in rows):.0f} 元\n"
            f"- 最佳销售日：{best[0]}（{float(best[1]):.0f} 元）\n"
            f"- 记录天数：{len(rows)} 天\n"
        )
        return _assistant(tool_calls=[_tool_call("call-3", "write_file",
                                                 path="report.md", content=report)])

    def step_write_or_verify(messages):
        """条件步骤：上一步 write_file 失败则重试（演示错误恢复），成功则进入验证。"""
        last_write = _find_tool_result(messages, "write_file", last_only=True)
        if '"ok": true' not in last_write:
            report = last_write  # 占位，真正内容沿用上次参数重发
            csv_text = _find_tool_result(messages, "read_file")
            rows = [line.split(",") for line in csv_text.strip().splitlines()[1:] if line.strip()]
            best = max(rows, key=lambda r: float(r[1]))
            report = ("# 销售周报\n\n"
                      f"- 总销售额：{sum(float(r[1]) for r in rows):.0f} 元\n"
                      f"- 最佳销售日：{best[0]}（{float(best[1]):.0f} 元）\n"
                      f"- 记录天数：{len(rows)} 天\n")
            return _assistant(tool_calls=[_tool_call("call-3-retry", "write_file",
                                                     path="report.md", content=report)])
        return _assistant(tool_calls=[_tool_call("call-4", "read_file", path="report.md")])

    def step_verify(_messages):
        return _assistant(tool_calls=[_tool_call("call-5", "read_file", path="report.md")])

    def step_verify_or_final(messages):
        """条件步骤：最近一次 read_file 已拿到报告内容则直接总结，否则先读取验证。"""
        last_read = _find_tool_result(messages, "read_file", last_only=True)
        if last_read.startswith("# 销售周报"):
            return _assistant(f"任务完成。报告已写入 workspace/report.md，内容确认无误：\n{last_read}")
        return _assistant(tool_calls=[_tool_call("call-5", "read_file", path="report.md")])

    def step_final(messages):
        report = _find_tool_result(messages, "read_file", last_only=True)
        return _assistant(f"任务完成。报告已写入 workspace/report.md，内容确认无误：\n{report}")

    return [step_list, step_read, step_write, step_write_or_verify,
            step_verify_or_final, step_final]


def _find_tool_result(messages: list, tool_name: str, last_only: bool = False) -> str:
    """从消息历史中回找某工具的结果（模拟模型读上下文）。"""
    call_ids = [tc["id"] for m in messages if m["role"] == "assistant" and m.get("tool_calls")
                for tc in m["tool_calls"] if tc["function"]["name"] == tool_name]
    results = [m["content"] for m in messages if m["role"] == "tool" and m["tool_call_id"] in call_ids]
    return results[-1] if results else ""


def make_client(mock: bool, model: str = "gpt-4.1-mini"):
    if mock:
        return MockLLM(build_demo_script())
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("未设置 OPENAI_API_KEY。真实模式请先 export，或使用 --mock 模式。")
    return OpenAIClient(model)
