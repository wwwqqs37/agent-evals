"""评测用的"校园世界"：一份确定性的学生/课程/选课数据 + 14 条校园规章知识库。

所有数据都是字面量，重复构建得到完全相同的库，因此 30 道题的答案可以预先算好并冻结。
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

STUDENTS: list[tuple[int, str, str, int, float]] = [
    (1, "林晓", "计算机科学与技术", 2024, 3.82),
    (2, "周然", "计算机科学与技术", 2024, 3.45),
    (3, "陈默", "数学科学", 2023, 3.91),
    (4, "苏晴", "数学科学", 2023, 3.10),
    (5, "王一鸣", "物理", 2025, 3.67),
    (6, "赵宁", "物理", 2025, 2.95),
    (7, "许嘉", "计算机科学与技术", 2023, 3.58),
    (8, "何川", "电子信息", 2024, 3.73),
    (9, "沈悦", "电子信息", 2024, 3.21),
    (10, "唐宇", "计算机科学与技术", 2025, 3.88),
    (11, "冯雪", "数学科学", 2024, 3.36),
    (12, "陆航", "物理", 2023, 3.49),
]

COURSES: list[tuple[str, str, int, str]] = [
    ("CS101", "程序设计基础", 4, "计算机科学与技术系"),
    ("CS201", "数据结构", 4, "计算机科学与技术系"),
    ("CS202", "计算机组成原理", 4, "计算机科学与技术系"),
    ("CS301", "操作系统", 5, "计算机科学与技术系"),
    ("MA101", "数学分析", 6, "数学科学学院"),
    ("MA201", "线性代数", 4, "数学科学学院"),
    ("PH101", "力学", 4, "物理学院"),
    ("PH201", "电磁学", 4, "物理学院"),
    ("EE101", "电路基础", 3, "电子工程系"),
    ("EE201", "信号与系统", 4, "电子工程系"),
    ("ST201", "概率论与数理统计", 3, "统计与金融系"),
    ("GE101", "学术写作", 2, "公共教学部"),
]

# (student_id, course_code, semester, score)
ENROLLMENTS: list[tuple[int, str, str, int]] = [
    (1, "CS101", "2024-2025-1", 88),
    (1, "CS201", "2024-2025-2", 91),
    (1, "MA101", "2024-2025-1", 85),
    (1, "GE101", "2024-2025-1", 90),
    (1, "CS202", "2025-2026-1", 86),
    (2, "CS101", "2024-2025-1", 76),
    (2, "CS201", "2024-2025-2", 68),
    (2, "MA101", "2024-2025-1", 72),
    (2, "GE101", "2024-2025-1", 81),
    (3, "MA101", "2023-2024-1", 95),
    (3, "MA201", "2023-2024-2", 92),
    (3, "ST201", "2024-2025-1", 89),
    (3, "GE101", "2023-2024-1", 93),
    (3, "CS101", "2024-2025-1", 90),
    (4, "MA101", "2023-2024-1", 58),
    (4, "MA201", "2023-2024-2", 64),
    (4, "GE101", "2023-2024-1", 70),
    (5, "PH101", "2025-2026-1", 84),
    (5, "MA101", "2025-2026-1", 79),
    (5, "GE101", "2025-2026-1", 88),
    (5, "PH201", "2025-2026-2", 81),
    (6, "PH101", "2025-2026-1", 55),
    (6, "MA101", "2025-2026-1", 61),
    (6, "GE101", "2025-2026-1", 66),
    (7, "CS201", "2023-2024-2", 82),
    (7, "CS202", "2024-2025-1", 77),
    (7, "CS301", "2024-2025-2", 85),
    (7, "ST201", "2024-2025-1", 80),
    (8, "EE101", "2024-2025-1", 87),
    (8, "EE201", "2024-2025-2", 83),
    (8, "MA201", "2024-2025-1", 90),
    (8, "GE101", "2024-2025-1", 84),
    (8, "CS101", "2024-2025-1", 78),
    (9, "EE101", "2024-2025-1", 69),
    (9, "EE201", "2024-2025-2", 57),
    (9, "MA201", "2024-2025-1", 73),
    (10, "CS101", "2025-2026-1", 94),
    (10, "CS201", "2025-2026-1", 89),
    (10, "MA101", "2025-2026-1", 92),
    (10, "GE101", "2025-2026-1", 95),
    (10, "CS202", "2025-2026-2", 88),
    (11, "MA201", "2024-2025-1", 75),
    (11, "ST201", "2024-2025-2", 71),
    (11, "GE101", "2024-2025-1", 79),
    (12, "PH101", "2023-2024-1", 80),
    (12, "PH201", "2023-2024-2", 76),
    (12, "MA101", "2023-2024-1", 69),
    (12, "GE101", "2023-2024-1", 82),
]

KB_DOCS: list[dict[str, Any]] = [
    {
        "id": "KB01",
        "title": "选课规则",
        "tags": ["选课", "学分", "截止"],
        "content": "每学期最多选修 26 学分。必修课必须选。选课截止日期为开学后第 2 周周五。",
    },
    {
        "id": "KB02",
        "title": "退课规则",
        "tags": ["退课", "成绩单"],
        "content": "开学后第 4 周周五之前可以退课，退课记录不进入成绩单。",
    },
    {
        "id": "KB03",
        "title": "奖学金评定",
        "tags": ["奖学金", "GPA", "金额"],
        "content": "一等奖要求 GPA 不低于 3.8 且无挂科记录，奖金 5000 元；二等奖要求 GPA 不低于 3.5，奖金 3000 元；三等奖要求 GPA 不低于 3.2，奖金 1000 元。",
    },
    {
        "id": "KB04",
        "title": "挂科与补考",
        "tags": ["挂科", "补考", "成绩"],
        "content": "成绩低于 60 分记为挂科。补考安排在开学后第 3 周周末，补考通过最高记 60 分。",
    },
    {
        "id": "KB05",
        "title": "毕业学分要求",
        "tags": ["毕业", "学分"],
        "content": "毕业要求总学分 164 学分，其中专业核心课程不少于 30 学分。",
    },
    {
        "id": "KB06",
        "title": "图书馆开放时间",
        "tags": ["图书馆", "开放时间"],
        "content": "图书馆周一至周五 8:00 至 22:00 开放，周末 9:00 至 21:00 开放。",
    },
    {
        "id": "KB07",
        "title": "校园卡补办",
        "tags": ["校园卡", "补办", "费用"],
        "content": "携带身份证到东区服务大厅办理，费用 20 元，当场补办。",
    },
    {
        "id": "KB08",
        "title": "打印服务",
        "tags": ["打印", "费用", "图书馆"],
        "content": "图书馆一楼提供自助打印，A4 每页 0.2 元。",
    },
    {
        "id": "KB09",
        "title": "心理咨询预约",
        "tags": ["心理", "预约"],
        "content": "通过校园心理中心公众号预约，每次咨询 50 分钟。",
    },
    {
        "id": "KB10",
        "title": "实习申请",
        "tags": ["实习", "申请", "材料"],
        "content": "需提交实习申请表与安全承诺书，经辅导员签字后交学院教务。",
    },
    {
        "id": "KB11",
        "title": "缓考申请",
        "tags": ["缓考", "考试", "申请"],
        "content": "因病缓考需在考试前 3 天提交医院证明。",
    },
    {
        "id": "KB12",
        "title": "成绩复议",
        "tags": ["成绩", "复议", "期限"],
        "content": "成绩公布后 10 个工作日内可以申请成绩复议。",
    },
    {
        "id": "KB13",
        "title": "宿舍熄灯时间",
        "tags": ["宿舍", "熄灯"],
        "content": "周日至周四 23:30 熄灯，周五和周六 24:00 熄灯。",
    },
    {
        "id": "KB14",
        "title": "实验室开放",
        "tags": ["实验室", "机房", "开放时间"],
        "content": "计算机系机房每天 8:30 至 21:30 开放，需刷校园卡进入。",
    },
]

SCHEMA = """
CREATE TABLE students (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    major TEXT NOT NULL,
    grade INTEGER NOT NULL,
    gpa REAL NOT NULL
);
CREATE TABLE courses (
    code TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    credits INTEGER NOT NULL,
    department TEXT NOT NULL
);
CREATE TABLE enrollments (
    student_id INTEGER NOT NULL REFERENCES students(id),
    course_code TEXT NOT NULL REFERENCES courses(code),
    semester TEXT NOT NULL,
    score INTEGER NOT NULL
);
"""

_DB_PATH: str | None = None


def build_database(path: str) -> str:
    """把字面量数据写进一个全新的 SQLite 文件，返回路径。"""
    if os.path.exists(path):
        os.remove(path)
    connection = sqlite3.connect(path)
    try:
        connection.executescript(SCHEMA)
        connection.executemany("INSERT INTO students VALUES (?, ?, ?, ?, ?)", STUDENTS)
        connection.executemany("INSERT INTO courses VALUES (?, ?, ?, ?)", COURSES)
        connection.executemany("INSERT INTO enrollments VALUES (?, ?, ?, ?)", ENROLLMENTS)
        connection.commit()
    finally:
        connection.close()
    return path


def ensure_database() -> str:
    """每个进程只建一次库，放在项目内的 .cache/（已被 .gitignore 忽略）。"""
    global _DB_PATH
    if _DB_PATH is None:
        directory = Path(__file__).resolve().parent.parent / ".cache"
        directory.mkdir(parents=True, exist_ok=True)
        _DB_PATH = build_database(str(directory / "world.db"))
    return _DB_PATH


def _tokenize(text: str) -> list[str]:
    """中文按二元组切分，英文数字按空白切分，保证检索稳定可复现。"""
    cleaned = text.lower()
    tokens: list[str] = []
    buffer = ""
    for char in cleaned:
        if char.isascii() and (char.isalnum() or char in "._-"):
            buffer += char
            continue
        if buffer:
            tokens.append(buffer)
            buffer = ""
        if "\u4e00" <= char <= "\u9fff":
            tokens.append(char)
    if buffer:
        tokens.append(buffer)
    bigrams = [tokens[i] + tokens[i + 1] for i in range(len(tokens) - 1) if len(tokens[i]) == 1 and len(tokens[i + 1]) == 1]
    return tokens + bigrams


def search_kb(query: str, top_k: int = 3) -> list[dict[str, Any]]:
    """按关键词重合度给知识库排序，返回前 top_k 条。"""
    query_tokens = set(_tokenize(query))
    if not query_tokens:
        return []
    scored = []
    for doc in KB_DOCS:
        haystack = " ".join([doc["title"], " ".join(doc["tags"]), doc["content"]])
        doc_tokens = set(_tokenize(haystack))
        overlap = len(query_tokens & doc_tokens)
        if overlap:
            scored.append((overlap, doc["id"], doc))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [doc for _, _, doc in scored[: max(1, min(top_k, 5))]]
