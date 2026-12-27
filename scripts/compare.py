"""把多个变体的汇总并排打印，用于写报告和简历数字。

用法：
    python scripts/compare.py baseline baseline2 tuned
    python scripts/compare.py            # 默认读取 results/ 下所有 *.summary.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"

FIELDS = [
    ("完成率", "completion_rate", "pct"),
    ("通过题数", "passed", "int"),
    ("平均步数(全部)", "mean_steps", "num"),
    ("平均步数(仅通过)", "mean_steps_passed", "num"),
    ("平均工具调用", "mean_tool_calls", "num"),
    ("解析错误数", None, "parse_errors"),
    ("执行错误数", None, "exec_errors"),
    ("还原的步数", "recovered_steps", "int"),
    ("未定义变量报错", "undefined_name_errors", "int"),
    ("总 token", "total_tokens", "int"),
]


def load(variant: str) -> dict:
    path = RESULTS / f"{variant}.summary.json"
    if not path.exists():
        raise SystemExit(f"找不到 {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def error_count(summary: dict, name: str) -> int:
    return int((summary.get("error_types") or {}).get(name, 0))


def format_value(summary: dict, key: str | None, kind: str) -> str:
    if kind == "parse_errors":
        return str(error_count(summary, "AgentParsingError"))
    if kind == "exec_errors":
        return str(error_count(summary, "AgentExecutionError"))
    value = summary.get(key)
    if kind == "pct":
        return f"{float(value or 0) * 100:.1f}%"
    if kind == "int":
        return str(int(value or 0))
    return f"{float(value or 0):.3f}"


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    variants = arguments or sorted(p.name[: -len(".summary.json")] for p in RESULTS.glob("*.summary.json"))
    if not variants:
        raise SystemExit("results/ 下没有汇总文件")
    summaries = {variant: load(variant) for variant in variants}

    width = max(len(label) for label, _, _ in FIELDS) + 2
    header = "指标".ljust(width) + "".join(variant.rjust(14) for variant in variants)
    print(header)
    print("-" * len(header))
    for label, key, kind in FIELDS:
        row = label.ljust(width)
        for variant in variants:
            row += format_value(summaries[variant], key, kind).rjust(14)
        print(row)

    print("\n分类别完成率 / 平均步数：")
    categories: list[str] = []
    for summary in summaries.values():
        for category in (summary.get("by_category") or {}):
            if category not in categories:
                categories.append(category)
    for category in categories:
        row = f"  {category}".ljust(width)
        for variant in variants:
            bucket = (summaries[variant].get("by_category") or {}).get(category) or {}
            cell = f"{bucket.get('passed', 0)}/{bucket.get('total', 0)} · {bucket.get('mean_steps', 0)}"
            row += cell.rjust(14)
        print(row)

    print("\n模型：" + "，".join(f"{variant}={summaries[variant].get('model')}" for variant in variants))
    print("最大步数：" + "，".join(f"{variant}={summaries[variant].get('max_steps')}" for variant in variants))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
