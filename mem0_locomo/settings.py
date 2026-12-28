"""运行配置：端点、路径、模型。所有可写目录都放在项目内的 .cache/ 下。"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
CACHE = ROOT / ".cache"
RESULTS = ROOT / "results"

MEM0_DIR = CACHE / "mem0"
HF_HOME = CACHE / "hf"
FASTEMBED_CACHE = CACHE / "fastembed"
QDRANT_PATH = CACHE / "qdrant"
HISTORY_DB = MEM0_DIR / "history.db"
LOCOMO_PATH = CACHE / "locomo" / "locomo10.json"
INGEST_STATE = CACHE / "locomo" / "ingest-state.json"

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
EMBED_DIMS = 384
COLLECTION = "locomo"

# 抽取输出是 JSON，事实一多就容易撞上 max_tokens；被截断时 mem0 只会打日志、
# 静默返回 0 条，所以这里给足余量，并把截断次数记进指标。
EXTRACT_MAX_TOKENS = 16000


def load_env(path: Path = ENV_PATH) -> dict[str, str]:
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


def require_settings() -> tuple[str, str, str]:
    values = {
        **load_env(),
        **{k: v for k, v in os.environ.items() if k in {"OPENAI_BASE_URL", "OPENAI_API_KEY", "MODEL_ID"}},
    }
    missing = [key for key in ("OPENAI_BASE_URL", "OPENAI_API_KEY", "MODEL_ID") if not values.get(key)]
    if missing:
        raise SystemExit(f"缺少配置：{', '.join(missing)}（写进 {ENV_PATH} 或环境变量）")
    return values["OPENAI_BASE_URL"], values["OPENAI_API_KEY"], values["MODEL_ID"]


def apply_runtime_env() -> None:
    """把 mem0 / huggingface 的可写目录全部指到项目内，并走 hf-mirror。

    这台机器上家目录下的 ~/.mem0 与 ~/.cache/huggingface 都拒绝写入，
    huggingface.co 也解析不了，所以这两件事必须在这里显式处理。
    """
    for directory in (MEM0_DIR, HF_HOME, FASTEMBED_CACHE, QDRANT_PATH, RESULTS):
        directory.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MEM0_DIR", str(MEM0_DIR))
    os.environ.setdefault("HF_HOME", str(HF_HOME))
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("FASTEMBED_CACHE_PATH", str(FASTEMBED_CACHE))
