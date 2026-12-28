"""mem0 记忆库：构建、按预算分批写入（带断点）、检索。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

from . import settings
from .retry import with_retry


def build_memory() -> tuple[Any, dict[str, int]]:
    """建一个本地 qdrant + fastembed + OpenAI 兼容端点的 mem0 实例。

    返回 (memory, usage)。usage 由 llm 的 response_callback 累加，
    用来统计"写入记忆"这一段真实花了多少 token。
    """
    from mem0 import Memory

    base_url, api_key, model_id = settings.require_settings()
    usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "truncated": 0}

    def callback(_llm: Any, response: Any, _params: Any) -> None:
        usage["calls"] += 1
        try:
            if response.choices[0].finish_reason == "length":
                usage["truncated"] += 1
        except (AttributeError, IndexError, TypeError):
            pass
        raw = getattr(response, "usage", None)
        if raw is None:
            return
        usage["prompt_tokens"] += int(getattr(raw, "prompt_tokens", 0) or 0)
        usage["completion_tokens"] += int(getattr(raw, "completion_tokens", 0) or 0)

    config = {
        "vector_store": {
            "provider": "qdrant",
            "config": {
                "collection_name": settings.COLLECTION,
                "path": str(settings.QDRANT_PATH),
                "embedding_model_dims": settings.EMBED_DIMS,
                "on_disk": True,
            },
        },
        "llm": {
            "provider": "openai",
            "config": {
                "model": model_id,
                "api_key": api_key,
                "openai_base_url": base_url,
                "max_tokens": settings.EXTRACT_MAX_TOKENS,
                "temperature": 0.1,
                "response_callback": callback,
            },
        },
        "embedder": {"provider": "fastembed", "config": {"model": settings.EMBED_MODEL}},
        "history_db_path": str(settings.HISTORY_DB),
    }
    return Memory.from_config(config), usage


def iter_chunks(item: dict[str, Any], chunk_chars: int) -> Iterator[list[dict[str, str]]]:
    """把整段对话按字符预算切成若干批消息。

    每个 session 开头插一条带日期的标记行，让"什么时候发生"这类题有据可依。
    """
    batch: list[dict[str, str]] = []
    size = 0
    for key, date, turns in item["sessions"]:
        marker = f"[{key}]" + (f" {date}" if date else "")
        if batch and size + len(marker) > chunk_chars:
            yield batch
            batch, size = [], 0
        batch.append({"role": "user", "content": marker})
        size += len(marker)
        for turn in turns:
            content = f"{turn.get('speaker', '?')}: {turn.get('text', '')}"
            if batch and size + len(content) > chunk_chars:
                yield batch
                batch, size = [], 0
            batch.append({"role": "user", "content": content})
            size += len(content)
    if batch:
        yield batch


def load_state(path: Path) -> dict[str, int]:
    if not path.exists():
        return {}
    try:
        return {str(k): int(v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
    except (json.JSONDecodeError, ValueError, TypeError):
        return {}


def save_state(path: Path, state: dict[str, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ingest(
    memory: Any,
    item: dict[str, Any],
    chunk_chars: int = 6000,
    state_path: Path | None = None,
) -> dict[str, int]:
    """把一段对话写进记忆库；已写完的批次会跳过，可反复重跑。"""
    state_path = state_path or settings.INGEST_STATE
    state = load_state(state_path)
    sample_id = str(item["sample_id"])
    done = int(state.get(sample_id, 0))
    chunks = list(iter_chunks(item, chunk_chars))
    added = 0
    for index, batch in enumerate(chunks):
        if index < done:
            continue
        with_retry(
            lambda batch=batch: memory.add(batch, user_id=sample_id, infer=True),
            label=f"add {sample_id}#{index}",
        )
        state[sample_id] = index + 1
        save_state(state_path, state)
        added += 1
    return {"chunks": len(chunks), "added": added, "resumed_from": done}


def search_memories(memory: Any, query: str, user_id: str, top_k: int = 10) -> list[str]:
    result = with_retry(
        lambda: memory.search(query, top_k=top_k, filters={"user_id": user_id}),
        label="search",
    )
    rows = result.get("results", []) if isinstance(result, dict) else result
    memories: list[str] = []
    for row in rows or []:
        text = row.get("memory") if isinstance(row, dict) else str(row)
        if text:
            memories.append(str(text))
    return memories
