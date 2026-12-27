"""标准答案解析与判分。纯函数 + 一次只读 SQLite 读取，可单测。"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from .tasks import TASKS
from .world import ensure_database

DEFAULT_TOLERANCE = 0.005
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _query(sql: str) -> Any:
    """执行一条出题方的参考 SQL，返回标量或第一列列表。"""
    path = ensure_database()
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = connection.execute(sql).fetchall()
    finally:
        connection.close()
    if not rows:
        raise ValueError(f"参考 SQL 没有返回任何行：{sql}")
    if len(rows) == 1 and len(rows[0]) == 1:
        return rows[0][0]
    return [row[0] for row in rows]


def resolve(task: dict[str, Any]) -> dict[str, Any]:
    """给一道题补上 expected。"""
    reference = task["ref"]
    kind = reference.get("type")
    if kind == "sql":
        expected = _query(reference["sql"])
    elif kind == "literal":
        expected = reference["value"]
    else:
        raise ValueError(f"未知的 ref 类型：{kind}")
    return {**task, "expected": expected}


def build_tasks() -> list[dict[str, Any]]:
    return [resolve(task) for task in TASKS]


def dump_tasks(path: str | Path) -> list[dict[str, Any]]:
    tasks = build_tasks()
    Path(path).write_text(json.dumps(tasks, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return tasks


def _squash(text: Any) -> str:
    return re.sub(r"\s+", "", str(text))


def _numbers(text: str) -> list[float]:
    values = []
    for token in _NUMBER.findall(text.replace(",", "")):
        try:
            values.append(float(token))
        except ValueError:
            continue
    return values


def grade(task: dict[str, Any], answer: Any) -> bool:
    """判断 agent 的最终答案是否正确。

    数字题先看答案最后一行（模型通常把结论放最后），再退回全文，
    这样可以减少"复述整张表时偶然撞上正确数字"的假阳性。
    """
    text = str(answer)
    kind = task["grade"]
    expected = task["expected"]

    if kind == "number":
        target = float(expected)
        tolerance = float(task.get("tolerance", DEFAULT_TOLERANCE))
        last_line = text.strip().splitlines()[-1] if text.strip() else ""
        for candidate in (last_line, text):
            for value in _numbers(candidate):
                if abs(value - target) <= tolerance:
                    return True
        return False

    if kind == "string":
        return _squash(expected) in _squash(text)

    if kind == "set":
        flat = _squash(text)
        return all(_squash(item) in flat for item in expected)

    raise ValueError(f"未知的判分类型：{kind}")


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """把逐题结果汇总成简历上能写的几个数字。"""
    total = len(rows)
    passed = [row for row in rows if row["success"]]
    by_category: dict[str, dict[str, Any]] = {}
    error_types: dict[str, int] = {}
    for row in rows:
        bucket = by_category.setdefault(row["category"], {"total": 0, "passed": 0, "steps": 0})
        bucket["total"] += 1
        bucket["passed"] += 1 if row["success"] else 0
        bucket["steps"] += row["steps"]
        for error in row.get("errors") or []:
            name = str(error.get("type") or "unknown")
            error_types[name] = error_types.get(name, 0) + 1
    for bucket in by_category.values():
        bucket["completion_rate"] = round(bucket["passed"] / bucket["total"], 4) if bucket["total"] else 0.0
        bucket["mean_steps"] = round(bucket["steps"] / bucket["total"], 3) if bucket["total"] else 0.0
    return {
        "tasks": total,
        "passed": len(passed),
        "completion_rate": round(len(passed) / total, 4) if total else 0.0,
        "mean_steps": round(sum(row["steps"] for row in rows) / total, 3) if total else 0.0,
        "mean_steps_passed": round(sum(row["steps"] for row in passed) / len(passed), 3) if passed else 0.0,
        "mean_tool_calls": round(sum(int(row.get("tool_calls") or 0) for row in rows) / total, 3) if total else 0.0,
        "undefined_name_errors": sum(int(row.get("undefined_name_errors") or 0) for row in rows),
        "recovered_steps": sum(int(row.get("recovered_steps") or 0) for row in rows),
        "error_types": error_types,
        "total_tokens": sum(int(row.get("total_tokens") or 0) for row in rows),
        "by_category": by_category,
    }
