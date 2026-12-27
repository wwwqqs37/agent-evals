"""跑 30 道固定题，输出可写进简历的数字。

用法：
    python -m smolagents_bench.run_eval --variant baseline
    python -m smolagents_bench.run_eval --variant tuned --tasks T01,T02
    python -m smolagents_bench.run_eval --variant baseline --limit 5
    python -m smolagents_bench.run_eval --variant baseline --verbose   # 打印 agent 每一步

模型端点从 .env 读（OPENAI_BASE_URL / OPENAI_API_KEY / MODEL_ID），
密钥只用于建客户端，不写进任何结果文件，也不打印。
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

from .grading import build_tasks, grade, summarize

ROOT = Path(__file__).resolve().parent.parent
TASKS_PATH = ROOT / "tasks.json"
RESULTS_DIR = ROOT / "results"
DEFAULT_MAX_STEPS = 12
UNDEFINED_NAME_MARKER = "is not defined"


def load_env(path: Path) -> dict[str, str]:
    """极简 .env 解析：KEY=VALUE，忽略空行与 # 注释。"""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def require_settings(env_path: Path) -> tuple[str, str, str]:
    values = {**load_env(env_path), **{k: v for k, v in os.environ.items() if k in {"OPENAI_BASE_URL", "OPENAI_API_KEY", "MODEL_ID"}}}
    missing = [key for key in ("OPENAI_BASE_URL", "OPENAI_API_KEY", "MODEL_ID") if not values.get(key)]
    if missing:
        raise SystemExit(f"缺少配置：{', '.join(missing)}（写进 {env_path} 或环境变量）")
    return values["OPENAI_BASE_URL"], values["OPENAI_API_KEY"], values["MODEL_ID"]


def build_agent(model_id: str, api_base: str, api_key: str, max_steps: int, verbose: bool = False):
    from smolagents import CodeAgent, LogLevel, OpenAIModel

    from .tools import calc, kb_search, sql_query

    model = OpenAIModel(model_id=model_id, api_base=api_base, api_key=api_key)
    return CodeAgent(
        tools=[kb_search, sql_query, calc],
        model=model,
        max_steps=max_steps,
        verbosity_level=LogLevel.INFO if verbose else LogLevel.ERROR,
    )


def collect_metrics(agent: Any) -> dict[str, Any]:
    """从 agent 的记忆里数步数、工具调用和错误。

    注意：RunResult.steps 是 memory.get_full_steps() 产出的 dict 列表，
    不能靠 type(step).__name__ 判断类型，所以这里读原始的 memory.steps 对象。
    """
    from smolagents.memory import ActionStep, PlanningStep

    action_steps = [step for step in agent.memory.steps if isinstance(step, ActionStep)]
    errors: list[dict[str, str]] = []
    tool_calls = 0
    undefined = 0
    recovered = 0
    for step in action_steps:
        tool_calls += len(step.tool_calls or [])
        output = step.model_output if isinstance(step.model_output, str) else ""
        if "DSML" in output and step.error is None and step.code_action:
            recovered += 1
        error = step.error
        if error is None:
            continue
        message = str(getattr(error, "message", error))
        errors.append({"type": type(error).__name__, "message": message[:2000]})
        if UNDEFINED_NAME_MARKER in message:
            undefined += 1
    return {
        "steps": len(action_steps),
        "planning_steps": sum(1 for step in agent.memory.steps if isinstance(step, PlanningStep)),
        "tool_calls": tool_calls,
        "errors": errors,
        "undefined_name_errors": undefined,
        "recovered_steps": recovered,
    }


def dump_step_outputs(agent: Any) -> list[dict[str, Any]]:
    """导出每一步的原始模型输出，用于分析解析失败的真实形态。"""
    from smolagents.memory import ActionStep

    dumps: list[dict[str, Any]] = []
    for step in agent.memory.steps:
        if not isinstance(step, ActionStep):
            continue
        error = step.error
        dumps.append({
            "step_number": step.step_number,
            "model_output": step.model_output if isinstance(step.model_output, str) else None,
            "code_action": step.code_action,
            "error_type": type(error).__name__ if error is not None else None,
            "error_message": str(getattr(error, "message", error)) if error is not None else None,
        })
    return dumps


def total_tokens(result: Any) -> int:
    usage = getattr(result, "token_usage", None)
    if usage is None:
        return 0
    for field in ("total_tokens", "total"):
        value = getattr(usage, field, None)
        if value is None and isinstance(usage, dict):
            value = usage.get(field)
        if value is not None:
            try:
                return int(value)
            except (TypeError, ValueError):
                return 0
    try:
        return int(getattr(usage, "input_tokens", 0)) + int(getattr(usage, "output_tokens", 0))
    except (TypeError, ValueError):
        return 0


def load_tasks(path: Path) -> list[dict[str, Any]]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return build_tasks()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="smolagents 30 题评测")
    parser.add_argument("--variant", default="baseline", help="变体名，只用于给结果文件命名")
    parser.add_argument("--tasks", default="", help="只跑指定题号，逗号分隔，例如 T01,T07")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 题")
    parser.add_argument("--max-steps", type=int, default=DEFAULT_MAX_STEPS)
    parser.add_argument("--env", default=str(ROOT / ".env"))
    parser.add_argument("--tasks-file", default=str(TASKS_PATH))
    parser.add_argument("--verbose", action="store_true", help="打印 agent 的每一步")
    parser.add_argument("--dump-steps", action="store_true", help="把每一步的原始模型输出写到 results/<variant>.steps.jsonl")
    arguments = parser.parse_args(argv)

    api_base, api_key, model_id = require_settings(Path(arguments.env))
    tasks = load_tasks(Path(arguments.tasks_file))
    if arguments.tasks:
        wanted = {item.strip().upper() for item in arguments.tasks.split(",") if item.strip()}
        tasks = [task for task in tasks if task["id"].upper() in wanted]
    if arguments.limit:
        tasks = tasks[: arguments.limit]
    if not tasks:
        raise SystemExit("没有选中任何题目")

    agent = build_agent(model_id, api_base, api_key, arguments.max_steps, arguments.verbose)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    raw_path = RESULTS_DIR / f"{arguments.variant}.raw.jsonl"
    summary_path = RESULTS_DIR / f"{arguments.variant}.summary.json"

    rows: list[dict[str, Any]] = []
    steps_path = RESULTS_DIR / f"{arguments.variant}.steps.jsonl"
    steps_file = steps_path.open("w", encoding="utf-8") if arguments.dump_steps else None
    with raw_path.open("w", encoding="utf-8") as raw_file:
        for index, task in enumerate(tasks, start=1):
            started = time.time()
            answer: Any = ""
            state = "unknown"
            tokens = 0
            failure: str | None = None
            metrics = {
                "steps": 0,
                "planning_steps": 0,
                "tool_calls": 0,
                "errors": [],
                "undefined_name_errors": 0,
                "recovered_steps": 0,
            }
            try:
                result = agent.run(task["question"], return_full_result=True)
                answer = getattr(result, "output", result)
                state = getattr(result, "state", "success")
                tokens = total_tokens(result)
            except Exception as error:  # 单题失败不能中断整轮评测
                state = f"error:{type(error).__name__}"
                failure = f"{type(error).__name__}: {error}"[:500]
            metrics = collect_metrics(agent)
            if steps_file is not None:
                steps_file.write(
                    json.dumps({"id": task["id"], "steps": dump_step_outputs(agent)}, ensure_ascii=False) + "\n"
                )
                steps_file.flush()
            success = bool(grade(task, answer))
            row = {
                "id": task["id"],
                "category": task["category"],
                "question": task["question"],
                "expected": task["expected"],
                "answer": str(answer),
                "success": success,
                "steps": metrics["steps"],
                "planning_steps": metrics["planning_steps"],
                "tool_calls": metrics["tool_calls"],
                "undefined_name_errors": metrics["undefined_name_errors"],
                "recovered_steps": metrics["recovered_steps"],
                "errors": metrics["errors"],
                "state": state,
                "failure": failure,
                "total_tokens": tokens,
                "seconds": round(time.time() - started, 2),
            }
            rows.append(row)
            raw_file.write(json.dumps(row, ensure_ascii=False) + "\n")
            raw_file.flush()
            print(
                f"[{index}/{len(tasks)}] {task['id']} {'OK ' if success else 'MISS'} "
                f"steps={row['steps']} tools={row['tool_calls']} undef={row['undefined_name_errors']} "
                f"recovered={row['recovered_steps']} state={state} {row['seconds']}s",
                flush=True,
            )

    if steps_file is not None:
        steps_file.close()

    summary = {
        "variant": arguments.variant,
        "model": model_id,
        "max_steps": arguments.max_steps,
        **summarize(rows),
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("\n=== 汇总 ===")
    print(f"变体：{summary['variant']}　模型：{summary['model']}　最大步数：{summary['max_steps']}")
    print(f"完成率：{summary['passed']}/{summary['tasks']} = {summary['completion_rate'] * 100:.1f}%")
    print(f"平均步数（全部）：{summary['mean_steps']}　平均步数（仅完成）：{summary['mean_steps_passed']}")
    print(f"平均工具调用：{summary['mean_tool_calls']}　未定义变量报错总数：{summary['undefined_name_errors']}")
    print(f"原生工具调用标记被成功还原的步数：{summary['recovered_steps']}")
    print(f"总 token：{summary['total_tokens']}")
    for category, bucket in summary["by_category"].items():
        print(f"  {category:<10} {bucket['passed']}/{bucket['total']}  平均步数 {bucket['mean_steps']}")
    if summary["error_types"]:
        print("错误类型分布：" + "，".join(f"{k}×{v}" for k, v in sorted(summary["error_types"].items())))
    print(f"\n逐题结果：{raw_path}\n汇总：{summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
