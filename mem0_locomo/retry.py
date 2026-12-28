"""退避重试：端点偶发 Connection error / 5xx 时不至于让整轮评测崩掉。"""

from __future__ import annotations

import time
from typing import Any, Callable, TypeVar

T = TypeVar("T")


def with_retry(
    call: Callable[[], T],
    attempts: int = 4,
    base_delay: float = 2.0,
    label: str = "",
) -> T:
    last: Exception | None = None
    for index in range(attempts):
        try:
            return call()
        except Exception as error:  # noqa: BLE001 - 这里就是要兜住一切瞬时故障
            last = error
            if index == attempts - 1:
                break
            delay = base_delay * (2**index)
            print(f"    重试 {label or 'call'}：{type(error).__name__}，{delay:.0f}s 后第 {index + 2} 次", flush=True)
            time.sleep(delay)
    assert last is not None
    raise last
