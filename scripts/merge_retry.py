"""把重试结果并回原变体：只替换原运行里因基础设施错误失败的题。

用法：
    python scripts/merge_retry.py tuned2 tuned2-retry [--out tuned2-merged]

只替换 state 以 "error:" 开头的题（生成/网络类异常），其他题一律保留原结果，
并在输出里记下被替换的题号，方便在报告里说明。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from smolagents_bench.grading import summarize  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"


def read_raw(variant: str) -> list[dict]:
    path = RESULTS / f"{variant}.raw.jsonl"
    if not path.exists():
        raise SystemExit(f"找不到 {path}")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument("retry")
    parser.add_argument("--out", default=None)
    arguments = parser.parse_args(argv)

    base = read_raw(arguments.base)
    retry = {row["id"]: row for row in read_raw(arguments.retry)}
    out_name = arguments.out or f"{arguments.base}-merged"

    merged: list[dict] = []
    replaced: list[str] = []
    for row in base:
        if str(row.get("state", "")).startswith("error:") and row["id"] in retry:
            merged.append(retry[row["id"]])
            replaced.append(row["id"])
        else:
            merged.append(row)

    raw_path = RESULTS / f"{out_name}.raw.jsonl"
    with raw_path.open("w", encoding="utf-8") as handle:
        for row in merged:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    base_summary_path = RESULTS / f"{arguments.base}.summary.json"
    base_summary = json.loads(base_summary_path.read_text(encoding="utf-8")) if base_summary_path.exists() else {}
    summary = {
        "variant": out_name,
        "model": base_summary.get("model"),
        "max_steps": base_summary.get("max_steps"),
        "merged_from": [arguments.base, arguments.retry],
        "replaced_tasks": replaced,
        **summarize(merged),
    }
    summary_path = RESULTS / f"{out_name}.summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"替换题号：{replaced or '无'}")
    print(f"完成率：{summary['passed']}/{summary['tasks']} = {summary['completion_rate'] * 100:.1f}%")
    print(f"平均步数（全部）：{summary['mean_steps']}　（仅通过）：{summary['mean_steps_passed']}")
    print(f"还原步数：{summary['recovered_steps']}　错误类型：{summary['error_types']}")
    print(f"写出：{raw_path}\n      {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
