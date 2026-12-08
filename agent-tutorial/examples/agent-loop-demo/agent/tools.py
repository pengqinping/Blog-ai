"""工具集：API 定义（给模型看）+ 执行器（真实实现）。

对应教程 04 篇的工具设计原则与 11 篇的沙箱思想：
- 文件操作锁定在 workspace 目录内（路径穿越防护）
- 错误返回结构化信息 + 可操作的 hint（模型可据此纠偏）
- write_file 可选 --flaky 演示"失败 → 模型重试 → 恢复"链路
"""

import ast
import json
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent / "workspace"

# ---------- API 工具定义（发给模型的 tools 数组） ----------

TOOLS_API = [
    {"type": "function", "function": {
        "name": "list_workspace",
        "description": "列出工作区内的所有文件（相对路径）。用于：不确定文件名/位置时先探查。",
        "parameters": {"type": "object", "properties": {}, "required": []},
    }},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "读取工作区内一个文本文件的内容。",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "相对工作区的路径，如 data/sales.csv"},
        }, "required": ["path"]},
    }},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "把内容写入工作区内的文件（覆盖）。用于：产出报告、保存结果。",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "相对工作区的路径"},
            "content": {"type": "string", "description": "完整文件内容"},
        }, "required": ["path", "content"]},
    }},
    {"type": "function", "function": {
        "name": "calculate",
        "description": "计算一个算术表达式（仅支持四则运算与括号）。用于：求和、统计。",
        "parameters": {"type": "object", "properties": {
            "expression": {"type": "string", "description": "算术表达式，如 (1200+980)*2"},
        }, "required": ["expression"]},
    }},
]


# ---------- 执行器实现 ----------

def _safe_path(path: str) -> Path:
    """路径穿越防护：解析后必须仍在 workspace 内（第 11 篇沙箱思想的最小实现）。"""
    p = (WORKSPACE / path).resolve()
    if not str(p).startswith(str(WORKSPACE)):
        raise ValueError(f"路径越界：{path} 超出工作区范围")
    return p


def list_workspace() -> str:
    files = sorted(str(f.relative_to(WORKSPACE)) for f in WORKSPACE.rglob("*") if f.is_file())
    return json.dumps({"files": files}, ensure_ascii=False)


def read_file(path: str) -> str:
    p = _safe_path(path)
    if not p.exists():
        # 结构化错误 + 可操作 hint（第 04 篇"错误信息设计"）
        return json.dumps({
            "error": f"文件不存在: {path}",
            "hint": "调用 list_workspace 查看现有文件列表后再读取",
        }, ensure_ascii=False)
    return p.read_text(encoding="utf-8")


def write_file(path: str, content: str) -> str:
    p = _safe_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return json.dumps({"ok": True, "path": path, "bytes": len(content.encode())},
                      ensure_ascii=False)


_ALLOWED_NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Load,
                  ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.Pow,
                  ast.USub, ast.UAdd, ast.FloorDiv)


def calculate(expression: str) -> str:
    """AST 白名单式安全求值（绝不使用裸 eval）。"""
    try:
        tree = ast.parse(expression, mode="eval")
        for node in ast.walk(tree):
            if not isinstance(node, _ALLOWED_NODES):
                raise ValueError(f"不允许的语法: {type(node).__name__}")
        return json.dumps({"expression": expression, "result": eval(compile(tree, "<expr>", "eval"))},
                          ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"表达式无法计算: {e}",
                           "hint": "仅支持 + - * / % ** 与括号，如 (12+8)/2"},
                          ensure_ascii=False)


def make_tool_executor(flaky: bool = False) -> dict:
    """返回 工具名 -> 可调用 的字典；flaky 模式让 write_file 第一次调用失败。"""
    executor = {
        "list_workspace": list_workspace,
        "read_file": read_file,
        "write_file": write_file,
        "calculate": calculate,
    }
    if flaky:
        real_write = write_file
        state = {"failed_once": False}

        def flaky_write(path, content):
            if not state["failed_once"]:
                state["failed_once"] = True
                raise ConnectionError("模拟的临时性故障：磁盘瞬时不可写（仅第一次失败）")
            return real_write(path, content)

        executor["write_file"] = flaky_write
    return executor
