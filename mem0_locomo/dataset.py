"""LOCOMO 数据集读取与分层抽样。纯函数，不碰模型。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CATEGORY_NAMES = {
    1: "multi-hop",
    2: "temporal",
    3: "open-domain",
    4: "single-hop",
    5: "adversarial",
}


def load_conversations(path: Path) -> list[dict[str, Any]]:
    """返回 [{sample_id, sessions:[(key, date, turns)], qa:[...]}]，按 sample_id 排序。"""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    items: list[dict[str, Any]] = []
    for entry in raw:
        conversation = entry.get("conversation", {})
        keys = sorted(
            (k for k in conversation if k.startswith("session_") and not k.endswith("_date_time")),
            key=lambda k: int(k.split("_")[1]),
        )
        sessions = []
        for key in keys:
            turns = conversation.get(key) or []
            date = conversation.get(f"{key}_date_time")
            sessions.append((key, date, turns))
        items.append({"sample_id": entry.get("sample_id"), "sessions": sessions, "qa": entry.get("qa", [])})
    items.sort(key=lambda item: str(item["sample_id"]))
    return items


def conversation_text(item: dict[str, Any]) -> str:
    """整段对话的纯文本（全文上下文臂用）。"""
    lines: list[str] = []
    for key, date, turns in item["sessions"]:
        header = f"[{key}]" + (f" {date}" if date else "")
        lines.append(header)
        for turn in turns:
            lines.append(f"{turn.get('speaker', '?')}: {turn.get('text', '')}")
    return "\n".join(lines)


def all_questions(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """摊平成题目列表，顺序固定，便于复现。"""
    questions: list[dict[str, Any]] = []
    for item in items:
        for index, entry in enumerate(item["qa"]):
            category = int(entry.get("category", 0))
            questions.append({
                "qid": f"{item['sample_id']}#{index:03d}",
                "sample_id": item["sample_id"],
                "category": category,
                "category_name": CATEGORY_NAMES.get(category, str(category)),
                "question": entry.get("question", ""),
                "answer": entry.get("answer"),
                "adversarial_answer": entry.get("adversarial_answer"),
                "evidence": entry.get("evidence") or [],
            })
    return questions


def stratified_sample(questions: list[dict[str, Any]], per_category: int) -> list[dict[str, Any]]:
    """每个类别等距抽 per_category 题，等距能自然铺开到不同对话上。

    完全确定性：同样的输入永远得到同样的题目集合。
    """
    by_category: dict[int, list[dict[str, Any]]] = {}
    for question in questions:
        by_category.setdefault(question["category"], []).append(question)

    picked: list[dict[str, Any]] = []
    for category in sorted(by_category):
        pool = by_category[category]
        if not pool:
            continue
        count = min(per_category, len(pool))
        step = len(pool) / count
        for i in range(count):
            picked.append(pool[int(i * step)])
    picked.sort(key=lambda q: q["qid"])
    return picked
