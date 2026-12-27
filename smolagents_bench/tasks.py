"""30 道固定评测题：题面 + 出题方用来算标准答案的配方。

标准答案不写死在这里，而是由 grading.py 用 world.py 的同一份数据算出来，
再冻结进 tasks.json。这样题面、答案、数据三者永远一致，改数据不会留下过期答案。

grade 取值：
- number：答案里出现与期望值相差不超过 tolerance 的数字即算对
- string：答案里包含期望字符串即算对
- set：答案里包含期望集合的每一个元素即算对

ref 取值：
- sql：用同一份 SQLite 算出标准答案
- literal：知识库里的固定数值（知识库内容本身是冻结的）
"""

from __future__ import annotations

from typing import Any

TASKS: list[dict[str, Any]] = [
    {
        "id": "T01",
        "category": "sql-basic",
        "question": "数据库里 GPA 最高的学生叫什么名字？只回答姓名。",
        "ref": {"type": "sql", "sql": "SELECT name FROM students ORDER BY gpa DESC, id ASC LIMIT 1"},
        "grade": "string",
    },
    {
        "id": "T02",
        "category": "sql-basic",
        "question": "计算机科学与技术专业一共有多少名学生？只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT COUNT(*) FROM students WHERE major = '计算机科学与技术'"},
        "grade": "number",
    },
    {
        "id": "T03",
        "category": "sql-basic",
        "question": "学分最多的课程是哪一门？只回答课程名称。",
        "ref": {"type": "sql", "sql": "SELECT title FROM courses ORDER BY credits DESC, code ASC LIMIT 1"},
        "grade": "string",
    },
    {
        "id": "T04",
        "category": "sql-basic",
        "question": "2024 级学生的平均 GPA 是多少？保留两位小数，只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT ROUND(AVG(gpa), 2) FROM students WHERE grade = 2024"},
        "grade": "number",
    },
    {
        "id": "T05",
        "category": "sql-basic",
        "question": "有多少名学生选修过 CS201？只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT COUNT(DISTINCT student_id) FROM enrollments WHERE course_code = 'CS201'"},
        "grade": "number",
    },
    {
        "id": "T06",
        "category": "sql-basic",
        "question": "所有选课记录里的最高分是多少分？只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT MAX(score) FROM enrollments"},
        "grade": "number",
    },
    {
        "id": "T07",
        "category": "sql-basic",
        "question": "物理学院开设的课程总学分是多少？只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT SUM(credits) FROM courses WHERE department = '物理学院'"},
        "grade": "number",
    },
    {
        "id": "T08",
        "category": "sql-basic",
        "question": "林晓同学已经修了多少学分？只回答数字。",
        "ref": {
            "type": "sql",
            "sql": "SELECT SUM(c.credits) FROM enrollments e JOIN courses c ON c.code = e.course_code WHERE e.student_id = 1",
        },
        "grade": "number",
    },
    {
        "id": "T09",
        "category": "sql-basic",
        "question": "选课记录最多的课程代码是哪一个？只回答课程代码。",
        "ref": {
            "type": "sql",
            "sql": "SELECT course_code FROM enrollments GROUP BY course_code ORDER BY COUNT(*) DESC, course_code ASC LIMIT 1",
        },
        "grade": "string",
    },
    {
        "id": "T10",
        "category": "sql-basic",
        "question": "有多少名学生有挂科（成绩低于 60 分）记录？只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT COUNT(DISTINCT student_id) FROM enrollments WHERE score < 60"},
        "grade": "number",
    },
    {
        "id": "T11",
        "category": "sql-agg",
        "question": "数学科学专业学生的平均 GPA 是多少？保留两位小数，只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT ROUND(AVG(gpa), 2) FROM students WHERE major = '数学科学'"},
        "grade": "number",
    },
    {
        "id": "T12",
        "category": "sql-agg",
        "question": "2025-2026-1 学期一共有多少条选课记录？只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT COUNT(*) FROM enrollments WHERE semester = '2025-2026-1'"},
        "grade": "number",
    },
    {
        "id": "T13",
        "category": "sql-agg",
        "question": "所有选课记录的平均分是多少？保留两位小数，只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT ROUND(AVG(score), 2) FROM enrollments"},
        "grade": "number",
    },
    {
        "id": "T14",
        "category": "sql-agg",
        "question": "陈默同学一共选修了多少门课程？只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT COUNT(*) FROM enrollments WHERE student_id = 3"},
        "grade": "number",
    },
    {
        "id": "T15",
        "category": "sql-agg",
        "question": "电子信息专业学生取得的最高分是多少？只回答数字。",
        "ref": {
            "type": "sql",
            "sql": "SELECT MAX(e.score) FROM enrollments e JOIN students s ON s.id = e.student_id WHERE s.major = '电子信息'",
        },
        "grade": "number",
    },
    {
        "id": "T16",
        "category": "sql-agg",
        "question": "成绩在 90 分及以上的选课记录有多少条？只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT COUNT(*) FROM enrollments WHERE score >= 90"},
        "grade": "number",
    },
    {
        "id": "T17",
        "category": "sql-agg",
        "question": "唐宇同学的平均分是多少？保留两位小数，只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT ROUND(AVG(score), 2) FROM enrollments WHERE student_id = 10"},
        "grade": "number",
    },
    {
        "id": "T18",
        "category": "sql-agg",
        "question": "2023 级学生一共产生了多少条选课记录？只回答数字。",
        "ref": {
            "type": "sql",
            "sql": "SELECT COUNT(*) FROM enrollments e JOIN students s ON s.id = e.student_id WHERE s.grade = 2023",
        },
        "grade": "number",
    },
    {
        "id": "T19",
        "category": "kb",
        "question": "根据奖学金评定规则，一等奖要求 GPA 不低于多少？只回答数字。",
        "ref": {"type": "literal", "value": 3.8},
        "grade": "number",
    },
    {
        "id": "T20",
        "category": "kb",
        "question": "毕业要求的总学分是多少？只回答数字。",
        "ref": {"type": "literal", "value": 164},
        "grade": "number",
    },
    {
        "id": "T21",
        "category": "kb",
        "question": "补办校园卡需要多少元？只回答数字。",
        "ref": {"type": "literal", "value": 20},
        "grade": "number",
    },
    {
        "id": "T22",
        "category": "kb",
        "question": "成绩公布后多少个工作日内可以申请成绩复议？只回答数字。",
        "ref": {"type": "literal", "value": 10},
        "grade": "number",
    },
    {
        "id": "T23",
        "category": "multi",
        "question": "图书馆打印 A4 每页 0.2 元，打印 150 页需要多少钱？只回答数字。",
        "ref": {"type": "literal", "value": 30},
        "grade": "number",
    },
    {
        "id": "T24",
        "category": "multi",
        "question": "根据奖学金规则，满足一等奖条件（GPA 不低于 3.8 且没有挂科记录）的学生有哪些？只回答姓名，多个姓名用顿号分隔。",
        "ref": {
            "type": "sql",
            "sql": "SELECT name FROM students WHERE gpa >= 3.8 AND id NOT IN (SELECT student_id FROM enrollments WHERE score < 60) ORDER BY id",
        },
        "grade": "set",
    },
    {
        "id": "T25",
        "category": "multi",
        "question": "林晓同学距离毕业要求的总学分还差多少学分？只回答数字。",
        "ref": {
            "type": "sql",
            "sql": "SELECT 164 - SUM(c.credits) FROM enrollments e JOIN courses c ON c.code = e.course_code WHERE e.student_id = 1",
        },
        "grade": "number",
    },
    {
        "id": "T26",
        "category": "multi",
        "question": "唐宇同学在 2025-2026-1 学期修了多少学分？只回答数字。",
        "ref": {
            "type": "sql",
            "sql": "SELECT SUM(c.credits) FROM enrollments e JOIN courses c ON c.code = e.course_code WHERE e.student_id = 10 AND e.semester = '2025-2026-1'",
        },
        "grade": "number",
    },
    {
        "id": "T27",
        "category": "multi",
        "question": "苏晴同学的 MA101 成绩是 58 分，按补考规则补考通过最高记 60 分。若 MA101 按 60 分计，她所有课程的平均分是多少？保留两位小数，只回答数字。",
        "ref": {
            "type": "sql",
            "sql": "SELECT ROUND(AVG(CASE WHEN course_code = 'MA101' THEN 60 ELSE score END), 2) FROM enrollments WHERE student_id = 4",
        },
        "grade": "number",
    },
    {
        "id": "T28",
        "category": "multi",
        "question": "王一鸣同学的平均分是多少？保留两位小数，只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT ROUND(AVG(score), 2) FROM enrollments WHERE student_id = 5"},
        "grade": "number",
    },
    {
        "id": "T29",
        "category": "multi",
        "question": "平均每名学生有多少条选课记录？保留两位小数，只回答数字。",
        "ref": {
            "type": "sql",
            "sql": "SELECT ROUND(COUNT(*) * 1.0 / (SELECT COUNT(*) FROM students), 2) FROM enrollments",
        },
        "grade": "number",
    },
    {
        "id": "T30",
        "category": "multi",
        "question": "2024-2025-2 学期一共有多少条选课记录？只回答数字。",
        "ref": {"type": "sql", "sql": "SELECT COUNT(*) FROM enrollments WHERE semester = '2024-2025-2'"},
        "grade": "number",
    },
]
