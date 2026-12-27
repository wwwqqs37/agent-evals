# agent-evals

三个能写进简历的 Agent 评测项目，同一套打法：**自建工具/任务 → 量化基线 → 改一处 → 再测**。

| 目录 | 上游 | 状态 |
| --- | --- | --- |
| `smolagents_bench/` | [huggingface/smolagents](https://github.com/huggingface/smolagents) | ✅ 已完成：基线 ×2、改动后 ×2、结果表见下 |
| `mem0_locomo/` | [mem0ai/mem0](https://github.com/mem0ai/mem0) | 未开始 |
| `browser_use_eval/` | [browser-use/browser-use](https://github.com/browser-use/browser-use) | 未开始 |

---

## 一、smolagents_bench：改了什么、测出什么

### 1.1 测什么

给 `CodeAgent` 接 3 个自写工具，跑 30 道固定题，量四个数：完成率、平均步数、错误数、总 token。

| 工具 | 作用 | 关键约束 |
| --- | --- | --- |
| `kb_search` | 在 14 条校园规章知识库里按关键词检索 | 关键词重合度排序，完全确定性 |
| `sql_query` | 对校园 SQLite 库执行只读查询 | 只允许 `SELECT`/`WITH`、单条语句、最多 50 行 |
| `calc` | 算术表达式求值 | AST 白名单，不走 `eval` |

世界数据（`world.py`）是字面量：12 名学生、12 门课、48 条选课记录、14 条规章。重复构建得到完全相同的库，所以答案可以冻结。

30 道题分 4 类：`sql-basic` 10、`sql-agg` 8、`kb` 4、`multi` 8（要"查库 + 查规章 + 算数"三步串联）。

题面在 `tasks.py`，标准答案由 `grading.py` 用同一份数据算出后冻结到 `tasks.json`——题面、答案、数据三者不会不一致。

### 1.2 基线暴露的真实问题

原计划是改 `local_python_executor.py` 的 `evaluate_name()`（未定义名字的近似匹配会**静默替换**成别的变量）。基线跑完发现：**30 题里 0 次未定义变量报错**，这个改动根本没有触发点，于是放弃。

基线里真正的浪费是另一件事——模型偶发把服务端的**原生工具调用标记**漏进消息正文，而不是按提示词给 `<code>` 块：

```
<｜DSML｜ calls>
<｜DSML｜ invoke name="sql_query">
<｜DSML｜ parameter name="sql" string="true">SELECT name, sql FROM sqlite_master …</｜DSML｜ parameter>
</｜DSML｜ invoke>
</｜DSML｜ calls>
```

`parse_code_blobs()` 找不到 `<code>(.*?)</code>`，抛 `AgentParsingError`，**整步作废**，模型必须再跑一轮才能做原本该做的事。两次基线各出现 6 次。

### 1.3 改一处

只改 `src/smolagents/agents.py` 一个文件：

- 新增模块级函数 `recover_code_from_native_tool_calls()`：把上面的标记还原成等价代码——普通工具还原成 `sql_query(sql='…')`，`python_interpreter` 的 `code` 参数直接作为代码；`string="false"` 的参数按 JSON 字面量还原；还原不了就返回 `None`。
- 在 `CodeAgent._step_stream()` 的解析失败分支里调用它：**只在原本会抛 `AgentParsingError` 的地方**生效，成功则继续执行，失败则照旧抛错。

配套在 `tests/test_agents.py` 加了 2 个回归测试（单元 + 端到端 fake model）。补丁与测试都在本地克隆里，未提交上游——smolagents 要求先开 issue 由维护者确认。

### 1.4 结果

模型 `deepseek-flash`（OpenAI 兼容端点），`max_steps=12`，同一套 30 题。

| 指标 | baseline | baseline2 | **tuned** | **tuned2-merged** |
| --- | --- | --- | --- | --- |
| 完成率 | 29/30 (96.7%) | 29/30 (96.7%) | 29/30 (96.7%) | 30/30 (100%) |
| 平均步数 | 4.467 | 4.567 | **4.167** | **4.200** |
| 解析错误 | 6 | 6 | **0** | **1** |
| 执行错误 | 1 | 1 | 0 | 0 |
| 触发还原的步数 | – | – | 未记录 | 7（全部成功） |
| 总 token | 406,145 | 405,507 | **358,915** | **374,501** |

对照两次基线均值 → 两次改动后均值：

- **平均步数 4.517 → 4.184（−7.4%）**
- **总 token 405,826 → 366,708（−9.6%）**
- **解析错误 6 → 0 / 1**

### 1.5 怎么读这张表（重要）

- **能归因于改动的**：解析错误、步数、token。`tuned2` 里 7 次标记全部被还原并成功执行，没有一次变成解析错误；剩下那 1 次解析错误是模型只回了 `I'll search</code>`（没有代码块、也没有标记），改动正确地没有误吞它。
- **不能归因于改动的**：完成率。唯一错题 T27 在两次基线和 `tuned` 都错（答 63.00）、在 `tuned2` 却对了（答 64.67）。它是模型把"补考 60 分"当成**新增一门课**平均（原分 58 + 补考 60 一起算：`(58+64+70+60)/4 = 63.00`），属于推理不稳定，与解析无关。
- **`tuned2-merged` 的 30/30 含 3 题重试**：该轮 T28–T30 死于 `AgentGenerationError`（端点瞬时故障），单独重试 3/3 通过后并回，替换题号记录在 `results/tuned2-merged.summary.json` 的 `replaced_tasks` 里。
- 单轮 30 题、单一模型，样本量小；步数差 0.3 步在噪声范围内需要更多轮次才能收紧。

### 1.6 复现

```bash
# 1) 填端点（.env 已被 .gitignore 忽略）
#    OPENAI_BASE_URL / OPENAI_API_KEY / MODEL_ID

# 2) 环境自检：不调模型，确认工具、题库、判分都通
.venv/Scripts/python scripts/smoke_check.py

# 3) 冻结答案（改了 world.py 或 tasks.py 之后重跑）
.venv/Scripts/python -m smolagents_bench.build_tasks

# 4) 跑一轮
.venv/Scripts/python -m smolagents_bench.run_eval --variant baseline
.venv/Scripts/python -m smolagents_bench.run_eval --variant tuned --dump-steps

# 5) 合并重试、并排比较
.venv/Scripts/python scripts/merge_retry.py tuned2 tuned2-retry --out tuned2-merged
.venv/Scripts/python scripts/compare.py baseline baseline2 tuned tuned2-merged
```

产物：`results/<variant>.raw.jsonl`（逐题答案、步数、错误）、`results/<variant>.steps.jsonl`（每步原始模型输出，加 `--dump-steps` 才有）、`results/<variant>.summary.json`（汇总）。

### 1.7 环境说明

这台机器上 pip 的依赖解析和单包安装都慢到不可用（一次 `--no-deps` 安装也要十分钟量级），而 `urllib` 直连 PyPI 只需 0.2 秒。所以依赖用自写的 `scripts/install_wheels.py` 装：走 PyPI JSON API 挑 wheel，直接解压进 `site-packages`。

```bash
python scripts/install_wheels.py --site .venv/Lib/site-packages \
  --seed openai huggingface-hub requests rich jinja2 pillow python-dotenv
```

本地 smolagents 源码通过 `site-packages/_smolagents_local.pth` 挂载，`import smolagents` 指向 `github/smolagents/src`——**改一处改的就是这份克隆的源码**。

---

## 二、待办

- `mem0_locomo/`：读 `mem0/memory/main.py` 的增删改判定，接进自己的 Agent，用 memory-benchmarks 的 LOCOMO 抽样 60 题比较有/无记忆。
- `browser_use_eval/`：挑一个真实网页任务跑 20 次，记录成功率与失败原因。

## 三、注意

- 端点密钥只写进 `.env`，不写进结果文件，也不打印。
- `tasks.json` 与 `results/*.summary.json` 建议提交；`*.raw.jsonl` / `*.steps.jsonl` 含模型原始输出，默认忽略。
