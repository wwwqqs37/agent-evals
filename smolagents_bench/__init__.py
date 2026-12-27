"""smolagents 评测：3 个自写工具 + 30 道固定题。

模块划分：
- world.py    确定性的校园数据（学生/课程/选课）与 14 条规章知识库
- tools.py    三个自写工具：kb_search / sql_query / calc
- tasks.py    30 道题的题面与出题方参考配方
- grading.py  标准答案解析、判分、汇总
- build_tasks.py  把标准答案算出来冻结成 tasks.json
- run_eval.py     跑评测并写结果

注意：这里不 import tools，避免在没装 smolagents 的环境里导入本包就报错。
"""
