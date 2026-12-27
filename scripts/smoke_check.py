"""环境自检：不调模型，确认工具、题库、判分器都通。

用法：
    python scripts/smoke_check.py

任何一步失败都会以非零码退出，方便在跑评测前先排除环境问题。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from smolagents_bench.grading import build_tasks, grade, summarize  # noqa: E402
from smolagents_bench.tools import calc, kb_search, sql_query  # noqa: E402


def main() -> int:
    print("== 工具：知识库检索 ==")
    print(kb_search.forward("奖学金 金额", 1))

    print("\n== 工具：只读 SQL ==")
    print(sql_query.forward("SELECT name, gpa FROM students ORDER BY gpa DESC LIMIT 3"))

    print("\n== 工具：计算器 ==")
    print(calc.forward("round(3.82 * 26 / 4, 2)"))

    print("\n== 工具：写操作必须被拒绝 ==")
    print(sql_query.forward("DROP TABLE students"))

    print("\n== 题库与判分 ==")
    tasks = {task["id"]: task for task in build_tasks()}
    print(f"题目数：{len(tasks)}")
    cases = [
        ("T01", "陈默", True),
        ("T01", "唐宇", False),
        ("T04", "平均 GPA 是 3.51", True),
        ("T04", "3.60", False),
        ("T24", "林晓、陈默、唐宇", True),
        ("T24", "林晓", False),
        ("T02", "9", False),
    ]
    failures = 0
    for task_id, answer, expected in cases:
        actual = grade(tasks[task_id], answer)
        flag = "OK " if actual == expected else "BAD"
        if actual != expected:
            failures += 1
        print(f"  {flag} {task_id} {answer!r} -> {actual}（应为 {expected}）")

    print("\n== 汇总函数 ==")
    sample = summarize([
        {"category": "sql-basic", "success": True, "steps": 2, "total_tokens": 100},
        {"category": "sql-basic", "success": False, "steps": 6, "total_tokens": 300},
    ])
    print(sample)

    if failures:
        print(f"\n判分自检失败 {failures} 项")
        return 1
    print("\n环境自检通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
