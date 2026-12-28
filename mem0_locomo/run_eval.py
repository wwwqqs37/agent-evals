"""mem0 + LOCOMO 三臂评测：写入记忆 → 逐题作答 → 裁判 → 汇总。

用法：
    python -m mem0_locomo.run_eval --variant locomo-v1
    python -m mem0_locomo.run_eval --variant smoke --smoke      # 1 段对话、每类 1 题
    python -m mem0_locomo.run_eval --variant locomo-v1 --resume  # 断点续跑

三臂：none（无记忆）/ memory（mem0 检索 top-k）/ full（整段对话塞进提示词）。
提示词完全一致，只换上下文，所以准确率差异只来自"上下文里有没有答案"。
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from . import settings
from .arms import ARMS, answer, build_context
from .dataset import all_questions, conversation_text, load_conversations, stratified_sample
from .judge import gold_text, judge, looks_unknown, token_f1
from .memory_store import build_memory, ingest, search_memories
from .retry import with_retry


def read_done(raw_path: Path) -> set[tuple[str, str]]:
    done: set[tuple[str, str]] = set()
    if not raw_path.exists():
        return done
    for line in raw_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        done.add((str(row.get("qid")), str(row.get("arm"))))
    return done


def summarize(rows: list[dict[str, Any]], ingest_usage: dict[str, int], meta: dict[str, Any]) -> dict[str, Any]:
    arms: dict[str, dict[str, Any]] = {}
    for arm in ARMS:
        subset = [row for row in rows if row["arm"] == arm]
        if not subset:
            continue
        by_category: dict[str, dict[str, Any]] = {}
        for row in subset:
            bucket = by_category.setdefault(row["category_name"], {"total": 0, "correct": 0})
            bucket["total"] += 1
            bucket["correct"] += 1 if row["correct"] else 0
        for bucket in by_category.values():
            bucket["accuracy"] = round(bucket["correct"] / bucket["total"], 4) if bucket["total"] else 0.0
        arms[arm] = {
            "questions": len(subset),
            "correct": sum(1 for row in subset if row["correct"]),
            "accuracy": round(sum(1 for row in subset if row["correct"]) / len(subset), 4),
            "mean_f1": round(sum(row["f1"] for row in subset) / len(subset), 4),
            "unknown_rate": round(sum(1 for row in subset if row["unknown"]) / len(subset), 4),
            "mean_prompt_tokens": round(sum(row["prompt_tokens"] for row in subset) / len(subset), 1),
            "total_prompt_tokens": sum(row["prompt_tokens"] for row in subset),
            "judge_fallbacks": sum(1 for row in subset if str(row["judge_reason"]).startswith("fallback")),
            "by_category": by_category,
        }
    return {
        **meta,
        "arms": arms,
        "ingest": ingest_usage,
        "judge_prompt_tokens": sum(row["judge_prompt_tokens"] for row in rows),
        "answer_completion_tokens": sum(row["completion_tokens"] for row in rows),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="mem0 LOCOMO 三臂评测")
    parser.add_argument("--variant", default="locomo-v1")
    parser.add_argument("--per-category", type=int, default=12)
    parser.add_argument("--conversations", type=int, default=10)
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--chunk-chars", type=int, default=8000)
    parser.add_argument("--arms", default=",".join(ARMS))
    parser.add_argument("--smoke", action="store_true", help="1 段对话、每类 1 题，用来验证流程")
    parser.add_argument("--resume", action="store_true", help="跳过 raw 文件里已经跑过的 (题, 臂)")
    parser.add_argument("--skip-ingest", action="store_true", help="假定记忆已写好，只跑作答与判分")
    parser.add_argument("--ingest-only", action="store_true", help="只写入记忆，不跑作答与判分")
    parser.add_argument("--ingest-file", default="", help="复用另一个变体的写入统计，例如 locomo-v1.ingest.json")
    arguments = parser.parse_args(argv)

    settings.apply_runtime_env()
    base_url, api_key, model_id = settings.require_settings()

    items = load_conversations(settings.LOCOMO_PATH)
    if arguments.smoke:
        items = items[:1]
        per_category = 1
    else:
        items = items[: arguments.conversations]
        per_category = arguments.per_category

    questions = stratified_sample(all_questions(items), per_category)
    arms = [arm.strip() for arm in arguments.arms.split(",") if arm.strip()]
    by_sample = {item["sample_id"]: item for item in items}

    print(f"对话 {len(items)} 段，题目 {len(questions)} 道，臂 {arms}，top_k={arguments.top_k}")
    for category in sorted({q["category_name"] for q in questions}):
        count = sum(1 for q in questions if q["category_name"] == category)
        print(f"  {category}: {count}")

    from openai import OpenAI

    client = OpenAI(base_url=base_url, api_key=api_key)

    memory = None
    ingest_usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "truncated": 0}
    if "memory" in arms or not arguments.skip_ingest:
        memory, ingest_usage = build_memory()

    ingest_report: dict[str, Any] = {}
    if memory is not None and not arguments.skip_ingest:
        print("\n=== 写入记忆 ===")
        for item in items:
            started = time.time()
            report = ingest(memory, item, chunk_chars=arguments.chunk_chars)
            ingest_report[str(item["sample_id"])] = report
            print(
                f"  {item['sample_id']}: 批次 {report['chunks']}，本次新增 {report['added']}"
                f"（断点 {report['resumed_from']}）  {time.time() - started:.1f}s"
                f"  累计 token {ingest_usage['prompt_tokens']}",
                flush=True,
            )
        if arguments.ingest_only:
            ingest_path = settings.RESULTS / f"{arguments.variant}.ingest.json"
            ingest_path.write_text(json.dumps(ingest_usage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(
                f"\n写入完成：{ingest_usage['calls']} 次调用，{ingest_usage['prompt_tokens']} prompt token，"
                f"截断 {ingest_usage['truncated']} 次"
            )
            print(f"写入统计已保存：{ingest_path}")
            return 0

    raw_path = settings.RESULTS / f"{arguments.variant}.raw.jsonl"
    summary_path = settings.RESULTS / f"{arguments.variant}.summary.json"
    if arguments.skip_ingest:
        # 写入阶段单独跑过（--ingest-only），把当时的统计读回来，汇总里才不会全是 0。
        ingest_path = (
            settings.RESULTS / arguments.ingest_file
            if arguments.ingest_file
            else settings.RESULTS / f"{arguments.variant}.ingest.json"
        )
        if ingest_path.exists():
            # utf-8-sig：手写的 sidecar 可能带 BOM（PowerShell 的 Set-Content 会加）。
            ingest_usage = {**ingest_usage, **json.loads(ingest_path.read_text(encoding="utf-8-sig"))}
    done = read_done(raw_path) if arguments.resume else set()
    if not arguments.resume and raw_path.exists():
        raw_path.unlink()

    full_text_cache: dict[str, str] = {}
    rows: list[dict[str, Any]] = []
    if arguments.resume and raw_path.exists():
        for line in raw_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))

    print("\n=== 作答与判分 ===")
    with raw_path.open("a", encoding="utf-8") as handle:
        for index, question in enumerate(questions, start=1):
            sample_id = question["sample_id"]
            for arm in arms:
                if (question["qid"], arm) in done:
                    continue
                memories: list[str] = []
                if arm == "memory":
                    memories = search_memories(memory, question["question"], sample_id, top_k=arguments.top_k)
                if arm == "full" and sample_id not in full_text_cache:
                    full_text_cache[sample_id] = conversation_text(by_sample[sample_id])
                context = build_context(arm, memories, full_text_cache.get(sample_id, ""))

                started = time.time()
                try:
                    text, usage = with_retry(
                        lambda: answer(client, model_id, question["question"], context),
                        label=f"answer {question['qid']} {arm}",
                    )
                except Exception as error:  # 单题失败不中断整轮
                    text, usage = "", {"prompt_tokens": 0, "completion_tokens": 0}
                    print(f"    作答失败 {question['qid']} {arm}: {type(error).__name__}", flush=True)
                try:
                    correct, reason, judge_usage = with_retry(
                        lambda: judge(client, model_id, question, text),
                        label=f"judge {question['qid']} {arm}",
                    )
                except Exception as error:
                    correct, reason, judge_usage = False, f"judge-error:{type(error).__name__}", {"prompt_tokens": 0, "completion_tokens": 0}

                row = {
                    "qid": question["qid"],
                    "sample_id": sample_id,
                    "arm": arm,
                    "category": question["category"],
                    "category_name": question["category_name"],
                    "question": question["question"],
                    "gold": gold_text(question),
                    "answer": text,
                    "correct": bool(correct),
                    "judge_reason": reason,
                    "f1": round(token_f1(gold_text(question), text), 4),
                    "unknown": looks_unknown(text),
                    "memories_used": len(memories),
                    "prompt_tokens": usage["prompt_tokens"],
                    "completion_tokens": usage["completion_tokens"],
                    "judge_prompt_tokens": judge_usage["prompt_tokens"],
                    "seconds": round(time.time() - started, 2),
                }
                rows.append(row)
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                handle.flush()
                print(
                    f"  [{index}/{len(questions)}] {question['qid']} {arm:<6} "
                    f"{'OK ' if correct else 'MISS'} f1={row['f1']:.2f} ctx_tok={row['prompt_tokens']} "
                    f"mem={row['memories_used']} {row['seconds']}s",
                    flush=True,
                )

    meta = {
        "variant": arguments.variant,
        "model": model_id,
        "embedder": settings.EMBED_MODEL,
        "top_k": arguments.top_k,
        "chunk_chars": arguments.chunk_chars,
        "conversations": len(items),
        "questions": len(questions),
        "ingest_report": ingest_report,
    }
    summary = summarize(rows, ingest_usage, meta)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("\n=== 汇总 ===")
    for arm, stats in summary["arms"].items():
        print(
            f"  {arm:<6} 准确率 {stats['correct']}/{stats['questions']} = {stats['accuracy'] * 100:.1f}%"
            f"　F1 {stats['mean_f1']:.3f}　拒答率 {stats['unknown_rate'] * 100:.0f}%"
            f"　平均上下文 {stats['mean_prompt_tokens']:.0f} token"
        )
    print(f"  写入记忆 token：{ingest_usage['prompt_tokens']}（{ingest_usage['calls']} 次调用）")
    print(f"  抽取被 max_tokens 截断：{ingest_usage['truncated']} 次")
    print(f"\n逐题结果：{raw_path}\n汇总：{summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
