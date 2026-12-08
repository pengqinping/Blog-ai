"""第 05 篇配套：AgentState 数据类 + SQLite 检查点（断点续跑）。

对应教程 05-Agent循环与状态机.md 第五节「状态持久化与断点续跑」。
messages 全程使用纯 dict 格式（而非 SDK 对象），因此可以直接 json 序列化——
这正是教程中"自定义序列化"问题的解法。
"""

import json
import sqlite3
import time
from dataclasses import dataclass, field, asdict


@dataclass
class AgentConfig:
    """循环的三个安全阀参数（对应教程第二节）。"""

    max_turns: int = 15                    # 安全阀 1：轮数硬上限
    max_tool_failures_in_row: int = 3      # 安全阀 2：连续失败熔断
    max_context_tokens: int = 30_000       # 安全阀 3：上下文预算（token 估算值）
    tool_result_max_chars: int = 4000      # 工具结果截断，保护上下文


@dataclass
class AgentState:
    """与 messages 分离的可持久化状态。

    status 取值：running | done | blocked | failed
    blocked = 触发上限等强制停止；failed = 异常退出
    """

    turns: int = 0
    consecutive_failures: int = 0
    status: str = "running"
    notes: list = field(default_factory=list)  # scratchpad（对应第 06 篇）


def est_tokens(messages: list) -> int:
    """粗略 token 估算（中文 1 字符约 1.5 token，这里统一按 2 字符/token 保守估计）。

    精确计算应使用 tiktoken，示例项目为避免依赖用此近似。
    """
    return sum(len(str(m.get("content") or "")) + len(json.dumps(m.get("tool_calls") or ""))
               for m in messages) // 2


def compact_history(messages: list, keep_recent: int = 8) -> list:
    """轻量上下文压缩：保留 system、首条 user（原始目标）与最近 N 条。

    生产实现见教程第 06 篇（LLM 摘要压缩），此处演示"保底版"。
    """
    if len(messages) <= keep_recent + 2:
        return messages
    system = [m for m in messages if m["role"] == "system"]
    first_goal = next((m for m in messages if m["role"] == "user"), None)
    recent = messages[-keep_recent:]
    marker = {"role": "user",
              "content": "[系统] 早前历史已压缩，仅保留原始目标与最近交互。"}
    return system + ([first_goal] if first_goal else []) + [marker] + recent


class Checkpoint:
    """SQLite 检查点：每轮保存一次，支持断点恢复。"""

    def __init__(self, db_path: str = "agent_runs.db"):
        self.db = sqlite3.connect(db_path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY,
            status TEXT,
            step INTEGER,
            messages TEXT,
            state TEXT,
            updated_at REAL)""")
        self.db.commit()

    def save(self, run_id: str, messages: list, state: AgentState, step: int):
        self.db.execute(
            "INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?)",
            (run_id, state.status, step, json.dumps(messages, ensure_ascii=False),
             json.dumps(asdict(state)), time.time()))
        self.db.commit()

    def load(self, run_id: str):
        """返回 (messages, AgentState) 或 None。"""
        row = self.db.execute(
            "SELECT messages, state FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if not row:
            return None
        messages = json.loads(row[0])
        data = json.loads(row[1])
        return messages, AgentState(**data)

    def latest_run_id(self):
        row = self.db.execute(
            "SELECT run_id FROM runs ORDER BY updated_at DESC LIMIT 1").fetchone()
        return row[0] if row else None


def new_run_id() -> str:
    import secrets
    return f"run-{int(time.time())}-{secrets.token_hex(3)}"
