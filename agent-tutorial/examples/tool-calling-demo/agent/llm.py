"""双后端 LLM：MockLLM（脚本化，按 assistant 消息数定位步骤）与 OpenAIClient。

Mock 脚本模拟真实模型的关键行为：
- 并行脚本：一条 assistant 消息同时发起 3 个 get_weather（演示并行调用）
- 错误恢复脚本：先发起一个不存在的城市，读到 hint 后修正重查
"""

import json
import os


def _assistant(content=None, tool_calls=None):
    return {"role": "assistant", "content": content, "tool_calls": tool_calls}


def _tc(call_id, name, **args):
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}


class OpenAIClient:
    def __init__(self, model: str = "gpt-4.1-mini"):
        from openai import OpenAI
        self.client = OpenAI()
        self.model = model

    def chat(self, messages: list, tools: list, tool_choice=None) -> dict:
        kw = {"model": self.model, "messages": messages, "tools": tools, "temperature": 0}
        if tool_choice:
            kw["tool_choice"] = tool_choice     # 第 04 篇：required/none/auto 的强制控制
        m = self.client.chat.completions.create(**kw).choices[0].message
        return {"role": "assistant", "content": m.content,
                "tool_calls": [{"id": tc.id, "type": "function",
                                "function": {"name": tc.function.name,
                                             "arguments": tc.function.arguments}}
                               for tc in (m.tool_calls or [])] or None}


class MockLLM:
    def __init__(self, script: list):
        self.script = script

    def chat(self, messages: list, tools: list, tool_choice=None) -> dict:
        step = sum(1 for m in messages if m["role"] == "assistant")
        if step >= len(self.script):
            return _assistant("[Mock] 脚本步骤已用尽。")
        return self.script[step](messages)


def build_parallel_script() -> list:
    """默认脚本：一条消息并行发起 3 个天气查询，下一轮汇总。"""

    def step_parallel(_msgs):
        return _assistant(tool_calls=[
            _tc("call-1", "get_weather", city="北京"),
            _tc("call-2", "get_weather", city="上海"),
            _tc("call-3", "get_weather", city="乌鲁木齐"),
        ])

    def step_final(msgs):
        results = _all_tool_results(msgs, "get_weather")
        temps = {r["city"]: r["temp"] for r in results if "temp" in r}
        hi, lo = max(temps.items(), key=lambda x: x[1]), min(temps.items(), key=lambda x: x[1])
        return _assistant(f"三地当前气温：{temps}。温差 {(hi[1] - lo[1])}℃："
                          f"最高 {hi[0]} {hi[1]}℃，最低 {lo[0]} {lo[1]}℃。")

    return [step_parallel, step_final]


def build_error_recovery_script() -> list:
    """错误恢复脚本：第 1 轮查不存在的城市 → 读到 hint → 第 2 轮并行查正确城市。"""

    def step_bad(_msgs):
        return _assistant(tool_calls=[_tc("call-0", "get_weather", city="火星城")])

    def step_recover(msgs):
        last = _all_tool_results(msgs, "get_weather", last_only=True)
        assert "error" in last, f"预期上一轮失败，实际: {last}"
        print("  [Mock] 读到 hint，改用支持的城市并行重查")
        return _assistant(tool_calls=[
            _tc("call-1", "get_weather", city="北京"),
            _tc("call-2", "get_weather", city="上海"),
            _tc("call-3", "get_weather", city="乌鲁木齐"),
        ])

    def step_final(msgs):
        results = _all_tool_results(msgs, "get_weather")
        temps = {r["city"]: r["temp"] for r in results if "temp" in r}
        return _assistant(f"（已从错误中恢复）三地当前气温：{temps}。")

    return [step_bad, step_recover, step_final]


def _all_tool_results(messages: list, tool_name: str, last_only: bool = False) -> list | dict:
    call_ids = {tc["id"] for m in messages if m["role"] == "assistant" and m.get("tool_calls")
                for tc in m["tool_calls"] if tc["function"]["name"] == tool_name}
    results = [json.loads(m["content"]) for m in messages
               if m["role"] == "tool" and m["tool_call_id"] in call_ids]
    return results[-1] if last_only else results


def make_client(mock: bool, model: str = "gpt-4.1-mini", error_recovery: bool = False):
    if mock:
        return MockLLM(build_error_recovery_script() if error_recovery
                       else build_parallel_script())
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("未设置 OPENAI_API_KEY。真实模式请先 export，或使用默认 Mock 模式。")
    return OpenAIClient(model)
