"""把 mem0 LOCOMO 的结果整理成可直接写进简历/报告的一张表。

用法：
    python scripts/mem0_report.py            # 默认读 results/locomo-v1.summary.json
    python scripts/mem0_report.py --variant locomo-v1
    python scripts/mem0_report.py --json     # 同时输出机器可读的 JSON

只读 results/ 下的文件，不调用任何模型。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"

ARM_LABEL = {"none": "无记忆", "memory": "mem0 记忆", "full": "全文上下文"}
ARM_ORDER = ["none", "memory", "full"]


def load_summary(variant: str) -> dict:
    path = RESULTS / f"{variant}.summary.json"
    if not path.exists():
        raise SystemExit(f"找不到 {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_raw(variant: str) -> list[dict]:
    path = RESULTS / f"{variant}.raw.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="mem0 LOCOMO 结果表")
    parser.add_argument("--variant", default="locomo-v1")
    parser.add_argument("--json", action="store_true")
    arguments = parser.parse_args(argv)

    summary = load_summary(arguments.variant)
    rows = load_raw(arguments.variant)
    arms = summary.get("arms", {})

    print(f"变体：{summary.get('variant')}　模型：{summary.get('model')}　嵌入：{summary.get('embedder')}")
    print(f"对话 {summary.get('conversations')} 段　题目 {summary.get('questions')} 道　top_k={summary.get('top_k')}　chunk_chars={summary.get('chunk_chars')}")
    print()

    header = f"{'臂':<12}{'准确率':>10}{'答对':>8}{'F1':>8}{'拒答率':>9}{'平均上下文':>12}{'上下文合计':>13}"
    print(header)
    print("-" * len(header))
    for arm in ARM_ORDER:
        stats = arms.get(arm)
        if not stats:
            continue
        print(
            f"{ARM_LABEL.get(arm, arm):<12}"
            f"{pct(stats['accuracy']):>10}"
            f"{str(stats['correct']) + '/' + str(stats['questions']):>8}"
            f"{stats['mean_f1']:>8.3f}"
            f"{pct(stats['unknown_rate']):>9}"
            f"{stats['mean_prompt_tokens']:>12.0f}"
            f"{stats['total_prompt_tokens']:>13,}"
        )

    print("\n分类别准确率：")
    categories: list[str] = []
    for stats in arms.values():
        for category in stats.get("by_category", {}):
            if category not in categories:
                categories.append(category)
    for category in sorted(categories):
        cells = []
        for arm in ARM_ORDER:
            bucket = (arms.get(arm) or {}).get("by_category", {}).get(category)
            cells.append(f"{bucket['correct']}/{bucket['total']}" if bucket else "-")
        print(f"  {category:<14}" + "".join(cell.rjust(12) for cell in cells))
    print("  " + "(列顺序：无记忆 / mem0 记忆 / 全文上下文)")

    ingest = summary.get("ingest", {})
    print("\n成本：")
    completion = ingest.get("completion_tokens")
    completion_text = f"{completion:,} 输出 token" if isinstance(completion, int) else "输出 token 未记录"
    print(
        f"  写入记忆：{ingest.get('calls', 0)} 次抽取调用，"
        f"{ingest.get('prompt_tokens', 0):,} 输入 token，"
        f"{completion_text}，"
        f"被 max_tokens 截断 {ingest.get('truncated', 0)} 次"
    )
    print(f"  作答输出合计：{summary.get('answer_completion_tokens', 0):,} token")
    print(f"  裁判输入合计：{summary.get('judge_prompt_tokens', 0):,} token")

    memory = arms.get("memory")
    full = arms.get("full")
    if memory and full and full.get("mean_prompt_tokens"):
        ratio = full["mean_prompt_tokens"] / max(memory["mean_prompt_tokens"], 1)
        print(f"\n上下文压缩比：全文臂 / 记忆臂 = {ratio:.1f}×（记忆臂只用 {100 / ratio:.1f}% 的上下文）")

    if rows:
        fallbacks = sum(1 for row in rows if str(row.get("judge_reason", "")).startswith("fallback"))
        errors = sum(1 for row in rows if str(row.get("judge_reason", "")).startswith("judge-error"))
        print(f"\n裁判回退 {fallbacks} 次，裁判报错 {errors} 次（共 {len(rows)} 条记录）")

    if arguments.json:
        print("\n" + json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
