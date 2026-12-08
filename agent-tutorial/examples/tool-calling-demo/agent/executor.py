"""工具执行器：模拟网络延迟、结构化错误 + 可操作 hint。

对应教程 04 篇第三节「错误信息设计」：
- 错误不是终点，是给模型的纠偏机会——返回 {"error": ..., "hint": ...}
- hint 必须可操作：指出具体替代动作，而不是"请检查参数"
"""

import json
import time

CITY_DB = {
    "北京":   {"temp": 3,   "condition": "晴"},
    "上海":   {"temp": 12,  "condition": "多云"},
    "乌鲁木齐": {"temp": -8, "condition": "小雪"},
    "广州":   {"temp": 18,  "condition": "阴"},
}

LATENCY_SEC = 0.8  # 模拟真实 API 的网络延迟，用于演示并行加速


def get_weather(city: str, fast: bool = False) -> str:
    """返回 JSON 字符串；未知城市返回结构化错误 + hint。"""
    if city not in CITY_DB:
        return json.dumps({
            "error": f"城市 {city} 不在天气服务覆盖范围内",
            "hint": f"支持的城市有 {sorted(CITY_DB)}，可先调用 list_cities 确认，"
                    "或改用其他支持的城市重新查询",
        }, ensure_ascii=False)
    if not fast:
        time.sleep(LATENCY_SEC)
    return json.dumps({"city": city, **CITY_DB[city]}, ensure_ascii=False)


def list_cities(fast: bool = False) -> str:
    return json.dumps({"cities": sorted(CITY_DB)}, ensure_ascii=False)


def fetch_news(city: str, fast: bool = False) -> str:
    """返回超长结果，用于演示循环层的工具结果截断（tool_result_max_chars）。"""
    if not fast:
        time.sleep(0.3)
    body = (f"{city}今日要闻。" + "本地持续推进城市更新与民生保障工作，"
            "多个重点项目取得阶段性进展，相关部门表示将继续优化服务流程。" * 30)
    return json.dumps({"city": city, "items": [{"title": f"{city}新闻{i}", "body": body}
                                               for i in range(5)]}, ensure_ascii=False)


def make_tool_executor(fast: bool = False) -> dict:
    """工具名 -> 可调用。fast=True 时去掉模拟延迟（只测协议逻辑时用）。"""
    return {
        "get_weather": lambda city: get_weather(city, fast=fast),
        "list_cities": lambda: list_cities(fast=fast),
        "fetch_news": lambda city: fetch_news(city, fast=fast),
    }
