"""三个对照臂：无记忆 / mem0 记忆 / 全文上下文。提示词完全一致，只换上下文。"""

from __future__ import annotations

from typing import Any

ARMS = ("none", "memory", "full")

SYSTEM = (
    "You answer questions about a conversation between two people.\n"
    "Use only the provided context. Do not use outside knowledge or guess.\n"
    "If the context does not contain the answer, reply with exactly: NOT_IN_CONTEXT\n"
    "Otherwise reply with the specific answer only: a name, a date, a number or a short phrase. "
    "No explanation, no full sentences."
)

USER = "Context:\n{context}\n\nQuestion: {question}\nAnswer:"


def build_context(arm: str, memories: list[str], full_text: str) -> str:
    if arm == "none":
        return "(no context provided)"
    if arm == "memory":
        return "\n".join(f"- {memory}" for memory in memories) or "(no memories found)"
    if arm == "full":
        return full_text
    raise ValueError(f"未知的臂：{arm}")


def answer(client: Any, model: str, question: str, context: str) -> tuple[str, dict[str, int]]:
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": USER.format(context=context, question=question)},
        ],
        temperature=0,
        max_tokens=200,
    )
    text = (response.choices[0].message.content or "").strip()
    usage = getattr(response, "usage", None)
    return text, {
        "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
    }
