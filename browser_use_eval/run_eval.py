"""browser-use 评测：同一个真实网页任务跑 N 次，记成功率与失败原因。

用法：
    python -m browser_use_eval.run_eval --variant bu-v1 --runs 20
    python -m browser_use_eval.run_eval --variant bu-smoke --runs 1
    python -m browser_use_eval.run_eval --variant bu-v1 --runs 20 --resume

每一轮都新建 Browser + Agent（browser-use 会在 run 结束后自己关掉浏览器），
判分用 task.grade() 的确定性规则，browser-use 自带的 judge 结论只作为旁证记录。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

from . import settings
from .task import DEFAULT_TASK, TASKS, grade


def read_done(raw_path: Path) -> set[int]:
    done: set[int] = set()
    if not raw_path.exists():
        return done
    for line in raw_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            done.add(int(json.loads(line).get("run", -1)))
        except (json.JSONDecodeError, TypeError, ValueError):
            continue
    return done


def reset_tabs(cdp_url: str) -> int:
    """关掉 CDP 浏览器里所有页面标签。

    `keep_alive=True` 的浏览器不会自己清场，几十轮下来会堆出几十个标签页，
    某一轮就会卡在选错标签上（实测 46 个标签页时第 3 轮卡死）。
    """
    import json as _json
    import urllib.request

    base = cdp_url.rstrip("/")
    try:
        with urllib.request.urlopen(f"{base}/json/list", timeout=10) as response:
            targets = _json.loads(response.read().decode("utf-8", "replace"))
    except Exception as error:  # noqa: BLE001
        print(f"    读取标签页失败：{type(error).__name__}", flush=True)
        return 0
    closed = 0
    for target in targets:
        if target.get("type") != "page" or not target.get("id"):
            continue
        try:
            urllib.request.urlopen(f"{base}/json/close/{target['id']}", timeout=10).read()
            closed += 1
        except Exception:  # noqa: BLE001
            continue
    return closed


def read_rows(raw_path: Path) -> list[dict[str, Any]]:
    if not raw_path.exists():
        return []
    return [json.loads(line) for line in raw_path.read_text(encoding="utf-8").splitlines() if line.strip()]


def judgement_fields(result: Any) -> dict[str, Any]:
    judgement = getattr(result, "judgement", None)
    if judgement is None:
        return {"judge_success": None, "judge_failure_reason": None, "judge_description": None, "judge_gotchas": []}
    return {
        "judge_success": getattr(judgement, "success", None),
        "judge_failure_reason": getattr(judgement, "failure_reason", None),
        "judge_description": getattr(judgement, "description", None),
        "judge_gotchas": list(getattr(judgement, "gotchas", []) or [])[:5],
    }


def usage_fields(result: Any) -> dict[str, Any]:
    usage = getattr(result, "usage", None)
    cost = getattr(result, "cost_usd", None)
    out: dict[str, Any] = {"cost_usd": float(cost) if isinstance(cost, (int, float)) else None}
    if isinstance(usage, dict):
        out["usage"] = {key: value for key, value in usage.items() if isinstance(value, (int, float, str))}
    elif usage is not None:
        out["usage"] = str(usage)[:300]
    return out


async def one_run(
    run_index: int,
    model_id: str,
    api_key: str,
    base_url: str,
    max_steps: int,
    timeout: float,
    headless: bool,
    vision: bool,
    cdp_url: str | None = None,
    spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from browser_use import Agent, Browser, ChatOpenAI

    spec = spec or TASKS[DEFAULT_TASK]
    allowed_domains = spec["allowed_domains"]
    task_text = spec["task"]
    llm = ChatOpenAI(model_id, api_key=api_key, base_url=base_url)
    if cdp_url:
        # 这台机器上从 Python 进程直接拉起的 Chrome 会立刻退出（0xC0000003），
        # 所以改由外部脚本起 Chrome，agent 通过 CDP 接管它；keep_alive 保证 run 结束不会把浏览器关掉。
        browser = Browser(cdp_url=cdp_url, allowed_domains=allowed_domains, keep_alive=True)
    else:
        browser = Browser("chromium", headless=headless, allowed_domains=allowed_domains)
    kwargs: dict[str, Any] = {"browser": browser, "judge": True}
    if not vision:
        kwargs["use_vision"] = False
    agent = Agent(task_text, llm=llm, **kwargs)

    started = time.time()
    row: dict[str, Any] = {
        "run": run_index,
        "task_id": spec["name"],
        "task": task_text,
        "ground_truth": spec["ground_truth"],
    }
    try:
        result = await agent.run(max_steps=max_steps, timeout=timeout)
        answer = result.final_result()
        success, category = grade(answer, spec)
        row.update({
            "answer": answer,
            "success": success,
            "category": category,
            "steps": int(result.number_of_steps()),
            "agent_seconds": round(float(result.total_duration_seconds()), 2),
            "errors": [str(item)[:300] for item in (result.errors() or [])][:5],
            "is_done": bool(result.is_done()),
            **judgement_fields(result),
            **usage_fields(result),
        })
    except Exception as error:  # 单轮失败不能中断整批评测
        row.update({
            "answer": None,
            "success": False,
            "category": f"exception:{type(error).__name__}",
            "error": f"{type(error).__name__}: {error}"[:500],
            "steps": 0,
            "agent_seconds": None,
            "errors": [],
            "is_done": False,
            "judge_success": None,
            "judge_failure_reason": None,
            "judge_description": None,
            "judge_gotchas": [],
        })
    row["seconds"] = round(time.time() - started, 2)
    return row


def summarize(rows: list[dict[str, Any]], meta: dict[str, Any]) -> dict[str, Any]:
    total = len(rows)
    passed = [row for row in rows if row["success"]]
    categories = Counter(row["category"] for row in rows)
    judge_values = [row.get("judge_success") for row in rows if row.get("judge_success") is not None]
    agree = sum(
        1 for row in rows
        if row.get("judge_success") is not None and bool(row["judge_success"]) == bool(row["success"])
    )
    judged = len(judge_values)
    durations = [row["seconds"] for row in rows if isinstance(row.get("seconds"), (int, float))]
    steps = [row["steps"] for row in rows if isinstance(row.get("steps"), int)]
    return {
        **meta,
        "runs": total,
        "passed": len(passed),
        "success_rate": round(len(passed) / total, 4) if total else 0.0,
        "categories": dict(sorted(categories.items())),
        "mean_steps": round(sum(steps) / len(steps), 2) if steps else 0.0,
        "mean_seconds": round(sum(durations) / len(durations), 2) if durations else 0.0,
        "judged_runs": judged,
        "judge_agreement": round(agree / judged, 4) if judged else None,
        "judge_false_positives": sum(
            1 for row in rows if row.get("judge_success") is True and row["success"] is False
        ),
        "judge_false_negatives": sum(
            1 for row in rows if row.get("judge_success") is False and row["success"] is True
        ),
        "failure_reasons": [
            {"run": row["run"], "category": row["category"], "judge": row.get("judge_failure_reason"), "answer": row.get("answer")}
            for row in rows
            if not row["success"]
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="browser-use 真实网页任务评测")
    parser.add_argument("--variant", default="bu-v1")
    parser.add_argument("--task", default=DEFAULT_TASK, choices=sorted(TASKS), help="任务 A（简单）/ B（跨页比价）")
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--max-steps", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=300.0, help="单轮 agent 循环超时（秒）")
    parser.add_argument("--headless", action="store_true", default=True)
    parser.add_argument("--headed", dest="headless", action="store_false")
    parser.add_argument("--vision", action="store_true", help="把截图也发给模型（默认关闭）")
    parser.add_argument("--cdp-url", default="", help="接管一个已经在跑的 Chrome，例如 http://127.0.0.1:9335")
    parser.add_argument("--resume", action="store_true")
    arguments = parser.parse_args(argv)

    settings.apply_runtime_env()
    base_url, api_key, model_id = settings.require_settings()
    spec = TASKS[arguments.task]

    raw_path = settings.RESULTS / f"{arguments.variant}.raw.jsonl"
    summary_path = settings.RESULTS / f"{arguments.variant}.summary.json"
    done = read_done(raw_path) if arguments.resume else set()
    rows = read_rows(raw_path) if arguments.resume else []
    if not arguments.resume and raw_path.exists():
        raw_path.unlink()

    print(f"任务 {arguments.task}（{spec['name']}）：{spec['task']}")
    print(f"标准答案：{spec['ground_truth']}　模型：{model_id}　轮数：{arguments.runs}　max_steps={arguments.max_steps}")

    with raw_path.open("a", encoding="utf-8") as handle:
        for index in range(1, arguments.runs + 1):
            if index in done:
                continue
            if arguments.cdp_url:
                closed = reset_tabs(arguments.cdp_url)
                if closed:
                    print(f"    已清理 {closed} 个残留标签页", flush=True)
            row = asyncio.run(
                one_run(
                    index,
                    model_id,
                    api_key,
                    base_url,
                    arguments.max_steps,
                    arguments.timeout,
                    arguments.headless,
                    arguments.vision,
                    arguments.cdp_url or None,
                    spec,
                )
            )
            rows.append(row)
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            print(
                f"  [{index}/{arguments.runs}] {'OK ' if row['success'] else 'MISS'} "
                f"{row['category']:<22} steps={row['steps']} {row['seconds']}s "
                f"judge={row.get('judge_success')} answer={str(row.get('answer'))[:60]!r}",
                flush=True,
            )

    meta = {
        "variant": arguments.variant,
        "model": model_id,
        "task_id": spec["name"],
        "task": spec["task"],
        "ground_truth": spec["ground_truth"],
        "allowed_domains": spec["allowed_domains"],
        "max_steps": arguments.max_steps,
        "timeout": arguments.timeout,
        "vision": arguments.vision,
        "headless": arguments.headless,
        "cdp_url": arguments.cdp_url or None,
    }
    summary = summarize(rows, meta)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("\n=== 汇总 ===")
    print(f"成功率：{summary['passed']}/{summary['runs']} = {summary['success_rate'] * 100:.1f}%")
    print(f"平均步数 {summary['mean_steps']}　平均耗时 {summary['mean_seconds']}s")
    print(f"类别分布：{summary['categories']}")
    if summary["judged_runs"]:
        print(
            f"browser-use 自带 judge：{summary['judged_runs']} 轮有结论，"
            f"与确定性判分一致 {summary['judge_agreement'] * 100:.0f}%"
            f"（误报 {summary['judge_false_positives']}，漏报 {summary['judge_false_negatives']}）"
        )
    print(f"\n逐轮结果：{raw_path}\n汇总：{summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
