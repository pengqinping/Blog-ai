"""工具 API 定义：好描述 vs 差描述的可对照版本。

对应教程 04 篇第二节「工具描述工程」。--sloppy 标志可切换差描述版本，
在真实模型下对比工具选择准确率（Mock 模式下无感知，脚本固定）。
"""

import json


def get_weather_desc(sloppy: bool) -> dict:
    if sloppy:
        return {"type": "function", "function": {
            "name": "get_weather",
            "description": "weather tool. Get weather data of a place.",
            "parameters": {"type": "object", "properties": {
                "city": {"type": "string"},
            }, "required": ["city"]},
        }}
    # 好描述：用于/不用于成对出现 + 结果形态说明 + 边界声明
    return {"type": "function", "function": {
        "name": "get_weather",
        "description": (
            "查询指定城市当前的气温与天气状况。"
            "用于：用户问某地现在天气、需要气温做对比时。"
            "不用于：查询天气预报（未来几天，本工具不支持）。"
            "结果包含 temp（摄氏度）与 condition 字段。"
        ),
        "parameters": {"type": "object", "properties": {
            "city": {"type": "string",
                     "description": "中文城市名，如 北京。不确定城市是否支持时先调 list_cities"},
        }, "required": ["city"]},
    }}


def get_list_cities_desc(sloppy: bool) -> dict:
    if sloppy:
        return {"type": "function", "function": {
            "name": "list_cities",
            "description": "list cities",
            "parameters": {"type": "object", "properties": {}},
        }}
    return {"type": "function", "function": {
        "name": "list_cities",
        "description": "列出天气服务支持的所有城市。用于：不确定某城市是否支持时先探查。",
        "parameters": {"type": "object", "properties": {}, "required": []},
    }}


def get_fetch_news_desc(sloppy: bool) -> dict:
    if sloppy:
        return {"type": "function", "function": {
            "name": "fetch_news",
            "description": "get news",
            "parameters": {"type": "object", "properties": {
                "city": {"type": "string"},
            }},
        }}
    return {"type": "function", "function": {
        "name": "fetch_news",
        "description": (
            "获取某城市的当日新闻全文列表（结果很长，通常超过 3000 字）。"
            "用于：用户明确要求某地新闻时。"
            "不用于：气温查询（用 get_weather，本工具结果冗长且低效）。"
        ),
        "parameters": {"type": "object", "properties": {
            "city": {"type": "string", "description": "中文城市名"},
        }, "required": ["city"]},
    }}


def build_tools(sloppy: bool = False) -> list:
    return [get_weather_desc(sloppy), get_list_cities_desc(sloppy), get_fetch_news_desc(sloppy)]


def _j(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
