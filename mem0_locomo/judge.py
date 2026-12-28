"""判分：LLM 裁判为主，token F1 作为不依赖模型的旁证。"""

from __future__ import annotations

import json
import re
from typing import Any

JUDGE_SYSTEM = (
    "You grade question-answering outputs. Reply with a single JSON object and nothing else: "
    '{"correct": true|false, "reason": "short"}'
)

JUDGE_USER = """Question: {question}
Gold answer: {gold}
Model answer: {answer}

Rules:
- If the gold answer says the information is NOT in the conversation, the model answer is correct only if it says the answer is not available / not mentioned / cannot be determined.
- Otherwise the model answer is correct if it conveys the same information as the gold answer. Allow paraphrases, different date formats, extra harmless detail.
- It is incorrect if it contradicts the gold answer, omits the key fact, or says it does not know."""

UNKNOWN_MARKERS = (
    "not_in_context",
    "not in context",
    "not mentioned",
    "not provided",
    "not available",
    "cannot determine",
    "can't determine",
    "unknown",
    "no information",
    "not stated",
    "does not contain",
    "doesn't contain",
)

_PUNCT = re.compile(r"[^a-z0-9 ]+")
_ARTICLES = {"a", "an", "the"}


def gold_text(question: dict[str, Any]) -> str:
    if question["category"] == 5 or question.get("answer") in (None, ""):
        return "The conversation does not contain this information."
    return str(question["answer"])


def looks_unknown(answer: str) -> bool:
    lowered = answer.strip().lower()
    return any(marker in lowered for marker in UNKNOWN_MARKERS)


def _parse_json(text: str) -> dict[str, Any] | None:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def judge(client: Any, model: str, question: dict[str, Any], answer: str) -> tuple[bool, str, dict[str, int]]:
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": JUDGE_SYSTEM},
            {
                "role": "user",
                "content": JUDGE_USER.format(
                    question=question["question"], gold=gold_text(question), answer=answer or "(empty)"
                ),
            },
        ],
        temperature=0,
        max_tokens=160,
    )
    text = (response.choices[0].message.content or "").strip()
    raw_usage = getattr(response, "usage", None)
    usage = {
        "prompt_tokens": int(getattr(raw_usage, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(raw_usage, "completion_tokens", 0) or 0),
    }
    parsed = _parse_json(text)
    if parsed is not None and isinstance(parsed.get("correct"), bool):
        return bool(parsed["correct"]), str(parsed.get("reason", ""))[:200], usage
    # 解析失败时的保守回退：对抗题看是否拒答，其余看是否命中关键内容。
    if question["category"] == 5 or question.get("answer") in (None, ""):
        return looks_unknown(answer), "fallback:unknown-marker", usage
    return token_f1(gold_text(question), answer) >= 0.6, "fallback:f1", usage


def _tokens(text: str) -> list[str]:
    cleaned = _PUNCT.sub(" ", str(text).lower())
    return [token for token in cleaned.split() if token and token not in _ARTICLES]


def token_f1(gold: str, prediction: str) -> float:
    gold_tokens = _tokens(gold)
    pred_tokens = _tokens(prediction)
    if not gold_tokens or not pred_tokens:
        return 1.0 if gold_tokens == pred_tokens else 0.0
    common = 0
    remaining = list(pred_tokens)
    for token in gold_tokens:
        if token in remaining:
            remaining.remove(token)
            common += 1
    if common == 0:
        return 0.0
    precision = common / len(pred_tokens)
    recall = common / len(gold_tokens)
    return 2 * precision * recall / (precision + recall)
