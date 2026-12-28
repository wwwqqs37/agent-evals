"""运行配置：端点、路径、隐私开关。"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
CACHE = ROOT / ".cache"
RESULTS = ROOT / "results"
BROWSER_USE_CONFIG_DIR = CACHE / "browseruse"
HARNESS_HOME = CACHE / "browser-harness"
AGENT_WORKSPACE = CACHE / "browser-harness" / "agent-workspace"

# 本机装了 Chrome，但 browser-harness 默认靠 PATH 猜可执行文件，显式指给它更稳。
CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)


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
    """关掉遥测，并把 browser-use 的配置目录指到项目内。

    ANONYMIZED_TELEMETRY 必须在 import browser_use 之前设好：配置是每次访问都读环境变量，
    但遥测服务在首次使用时就把 device id 写进配置目录了。

    browser-harness 默认写 ~/.config/browser-harness，这台机器上家目录拒绝写入，
    所以 BH_HOME / BH_AGENT_WORKSPACE 都要指到项目内的 .cache/。
    """
    RESULTS.mkdir(parents=True, exist_ok=True)
    BROWSER_USE_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    HARNESS_HOME.mkdir(parents=True, exist_ok=True)
    AGENT_WORKSPACE.mkdir(parents=True, exist_ok=True)
    os.environ["ANONYMIZED_TELEMETRY"] = "false"
    os.environ["BROWSER_USE_CONFIG_DIR"] = str(BROWSER_USE_CONFIG_DIR)
    os.environ.setdefault("BROWSER_USE_LOGGING_LEVEL", "warning")
    os.environ["BH_HOME"] = str(HARNESS_HOME)
    os.environ["BH_AGENT_WORKSPACE"] = str(AGENT_WORKSPACE)
    os.environ["BH_UPDATE_CHECK"] = "0"
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).exists():
            os.environ["BH_CHROME_PATH"] = candidate
            break
