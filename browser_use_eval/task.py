"""任务定义与确定性判分。判分不依赖模型，避免"裁判说成功但答案其实是错的"。"""

from __future__ import annotations

import re
from typing import Any

TASKS = {
    "A": {
        "name": "quotes-page3-author",
        "task": (
            "Open https://quotes.toscrape.com/ and navigate to page 3 of the quotes. "
            "Report the author of the first quote on page 3. "
            "Answer with the author name only, no extra words."
        ),
        "allowed_domains": ["quotes.toscrape.com"],
        # 用 HTTP 直接抓页面核出来的标准答案：/page/3/ 第一条 quote 的 author。
        "ground_truth": "Pablo Neruda",
        # 第 1、2 页的第一条作者，用来识别"停在了错误的页"。
        "wrong_hints": {"albert einstein": "wrong_page(page_1)", "marilyn monroe": "wrong_page(page_2)"},
    },
    "B": {
        "name": "books-young-adult-cheapest",
        "task": (
            "Open https://books.toscrape.com/, go to the 'Young Adult' category, look at every page of that "
            "category, and report the title of the cheapest book. Answer with the book title only, no extra words."
        ),
        "allowed_domains": ["books.toscrape.com"],
        # 54 本书跨三页（20 + 20 + 14）；全局最便宜的那本在第 2 页，第 1 页最便宜的是 Wild Swans（£14.36）。
        "ground_truth": "An Abundance of Katherines",
        "wrong_hints": {
            "wild swans": "only_page_1",
            "the darkest corners": "runner_up",
            "the epidemic": "only_page_1",
            "two summers": "only_page_1",
            "obsidian": "only_page_1",
        },
    },
    "C": {
        "name": "books-mystery-count",
        "task": (
            "Open https://books.toscrape.com/, go to the 'Mystery' category, look at every page of that "
            "category, and count how many books there are in total. Answer with the number only, no extra words."
        ),
        "allowed_domains": ["books.toscrape.com"],
        # 第 1 页 20 本 + 第 2 页 12 本 = 32；只数一页是最常见的错误。
        "ground_truth": "32",
        "numeric_truth": 32,
        "wrong_hints": {"20": "only_page_1", "12": "only_page_2"},
    },
    "D": {
        "name": "books-young-adult-under-20",
        "task": (
            "Open https://books.toscrape.com/, go to the 'Young Adult' category, look at every page of that "
            "category, and count how many books cost less than £20. Answer with the number only, no extra words."
        ),
        "allowed_domains": ["books.toscrape.com"],
        # 54 本书跨三页，其中价格 < £20 的共 10 本（第 1 页 4 本、第 2 页 4 本、第 3 页 2 本）。
        # 边界干净：第 10 便宜是 £17.46，第 11 便宜是 £21.12。
        "ground_truth": "10",
        "numeric_truth": 10,
        "wrong_hints": {"4": "only_page_1", "8": "pages_1_2", "6": "pages_2_3", "2": "only_page_3"},
    },
}

DEFAULT_TASK = "A"

REFUSAL_MARKERS = (
    "not found",
    "cannot",
    "can't",
    "unable",
    "no author",
    "not available",
    "i don't know",
    "unknown",
)

_PUNCT = re.compile(r"[^a-z0-9 ]+")


def normalize(text: Any) -> str:
    return _PUNCT.sub(" ", str(text or "").lower()).strip()


def grade(answer: Any, spec: dict[str, Any] | None = None) -> tuple[bool, str]:
    """返回 (是否成功, 失败类别)。类别用于统计失败原因分布。"""
    spec = spec or TASKS[DEFAULT_TASK]
    text = normalize(answer)
    if not text:
        return False, "no_answer"

    if spec.get("numeric_truth") is not None:
        numbers = re.findall(r"\d+", text)
        if not numbers:
            return False, "no_number"
        if str(spec["numeric_truth"]) in numbers:
            return True, "correct"
        for hint, label in spec.get("wrong_hints", {}).items():
            if hint in numbers:
                return False, label
        return False, f"wrong_count({numbers[0]})"

    if normalize(spec["ground_truth"]) in text:
        return True, "correct"
    for hint, label in spec.get("wrong_hints", {}).items():
        if normalize(hint) in text:
            return False, label
    if any(marker in text for marker in REFUSAL_MARKERS):
        return False, "refused"
    return False, "wrong_answer"
