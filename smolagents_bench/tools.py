"""三个自写工具：知识库检索、只读 SQL、算术计算。

刻意保持"窄接口 + 确定性"：同样的输入永远得到同样的输出，
这样 30 道题的完成率差异只反映 agent 的规划与代码能力，而不是外部服务的抖动。
"""

from __future__ import annotations

import ast
import math
import operator
import sqlite3
from typing import Any

from smolagents import tool

from .world import ensure_database, search_kb

MAX_ROWS = 50


@tool
def kb_search(query: str, top_k: int = 3) -> str:
    """在校园规章知识库里按关键词检索，返回最相关的若干条文档。

    Args:
        query: 检索关键词，例如 "奖学金 金额"。
        top_k: 返回条数，默认 3，最大 5。
    """
    documents = search_kb(query, top_k)
    if not documents:
        return "没有找到相关文档。"
    return "\n\n".join(f"[{doc['id']}] {doc['title']}\n{doc['content']}" for doc in documents)


@tool
def sql_query(sql: str) -> str:
    """对校园数据库执行一条只读 SQL 查询，返回结果表格。

    Args:
        sql: 一条 SELECT 语句，例如 "SELECT name, gpa FROM students ORDER BY gpa DESC LIMIT 3"。
    """
    statement = sql.strip().rstrip(";").strip()
    lowered = statement.lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        return "错误：只允许 SELECT 或 WITH 开头的只读查询。"
    if ";" in statement:
        return "错误：一次只能执行一条语句。"

    path = ensure_database()
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error as error:
        return f"错误：无法打开数据库（{error}）。"

    try:
        cursor = connection.execute(statement)
        rows = cursor.fetchmany(MAX_ROWS)
        columns = [description[0] for description in cursor.description or []]
    except sqlite3.Error as error:
        return f"错误：SQL 执行失败（{error}）。"
    finally:
        connection.close()

    if not columns:
        return "（无结果）"
    lines = [" | ".join(columns)]
    for row in rows:
        lines.append(" | ".join("" if value is None else str(value) for value in row))
    if len(rows) == MAX_ROWS:
        lines.append(f"（结果已截断到前 {MAX_ROWS} 行）")
    return "\n".join(lines)


_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCTIONS: dict[str, Any] = {
    "sqrt": math.sqrt,
    "round": round,
    "min": min,
    "max": max,
    "sum": sum,
    "abs": abs,
    "len": len,
}
_MAX_EXPONENT = 64


def _evaluate(node: ast.AST) -> Any:
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPS:
        left = _evaluate(node.left)
        right = _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and abs(float(right)) > _MAX_EXPONENT:
            raise ValueError("指数过大")
        return _BINARY_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_evaluate(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS:
        return _FUNCTIONS[node.func.id](*[_evaluate(argument) for argument in node.args])
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_evaluate(element) for element in node.elts]
    raise ValueError(f"不支持的语法：{type(node).__name__}")


@tool
def calc(expression: str) -> str:
    """计算一个算术表达式并返回结果，支持 + - * / // % ** 与 sqrt、round、min、max、sum、abs、len。

    Args:
        expression: 算术表达式，例如 "round(3.82 * 26 / 4, 2)"。
    """
    try:
        tree = ast.parse(expression, mode="eval")
        value = _evaluate(tree)
    except (SyntaxError, ValueError, TypeError, ZeroDivisionError, OverflowError) as error:
        return f"错误：无法计算（{error}）。"
    if isinstance(value, float):
        return f"{round(value, 6)}"
    return str(value)
