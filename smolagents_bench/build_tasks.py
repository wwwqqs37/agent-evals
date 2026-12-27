"""把 30 道题的标准答案算出来并冻结到 tasks.json。

用法：
    python -m smolagents_bench.build_tasks [输出路径]

默认写到 agent-evals/tasks.json。答案由 world.py 的同一份数据算出，
所以只要数据没改，重新运行得到的 tasks.json 逐字节相同。
"""

from __future__ import annotations

import sys
from pathlib import Path

from .grading import dump_tasks


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    target = Path(arguments[0]) if arguments else Path(__file__).resolve().parent.parent / "tasks.json"
    tasks = dump_tasks(target)
    for task in tasks:
        print(f"{task['id']}  {task['category']:<10} {task['grade']:<7} {task['expected']}")
    print(f"\n已写入 {target}（共 {len(tasks)} 题）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
