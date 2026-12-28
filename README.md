# agent-evals

三个 Agent 评测项目，同一套打法：**自建工具/任务 → 量化基线 → 改一处或换配置 → 再测**。
全部用本机的 OpenAI 兼容端点（`deepseek-flash`）真实跑过，数字都来自 `results/` 下的原始记录。

| 目录 | 上游 | 做了什么 | 关键数字 |
| --- | --- | --- | --- |
| `smolagents_bench/` | [huggingface/smolagents](https://github.com/huggingface/smolagents) | 3 个自写工具 + 30 道固定题；基线 ×2 → 改 `agents.py` 一处 → 复测 ×2 | 解析错误 **6 → 0/1**，平均步数 **4.52 → 4.18**，token **−9.6%** |
| `mem0_locomo/` | [mem0ai/mem0](https://github.com/mem0ai/mem0) | LOCOMO 抽样 60 题，无记忆 / mem0 记忆 / 全文上下文 三臂对照 + `top_k` 消融 | 记忆臂 **53.3%**（447 token）vs 全文臂 **50.0%**（19,120 token） |
| `browser_use_eval/` | [browser-use/browser-use](https://github.com/browser-use/browser-use) | 4 个真实网页任务各跑 20 次（共 80 轮），确定性判分 + 自带 judge 对照 | 4 个任务全部 **20/20**；502 次模型请求、167 万输入 token |

---

## 一、smolagents_bench

### 1.1 测什么

给 `CodeAgent` 接 3 个自写工具，跑 30 道固定题，量四个数：完成率、平均步数、错误数、总 token。

| 工具 | 作用 | 关键约束 |
| --- | --- | --- |
| `kb_search` | 在 14 条校园规章知识库里按关键词检索 | 关键词重合度排序，完全确定性 |
| `sql_query` | 对校园 SQLite 库执行只读查询 | 只允许 `SELECT`/`WITH`、单条语句、最多 50 行 |
| `calc` | 算术表达式求值 | AST 白名单，不走 `eval` |

世界数据（`world.py`）是字面量：12 名学生、12 门课、48 条选课记录、14 条规章。重复构建得到完全相同的库，所以答案可以冻结。

30 道题分 4 类：`sql-basic` 10、`sql-agg` 8、`kb` 4、`multi` 8（要"查库 + 查规章 + 算数"三步串联）。题面在 `tasks.py`，标准答案由 `grading.py` 用同一份数据算出后冻结到 `tasks.json`。

### 1.2 基线暴露的真实问题

原计划是改 `local_python_executor.py` 的 `evaluate_name()`（未定义名字的近似匹配会**静默替换**成别的变量）。基线跑完发现：**30 题里 0 次未定义变量报错**，这个改动没有触发点，于是放弃。

基线里真正的浪费是另一件事——模型偶发把服务端的**原生工具调用标记**漏进消息正文，而不是按提示词给 `<code>` 块：

```
<｜DSML｜ calls>
<｜DSML｜ invoke name="sql_query">
<｜DSML｜ parameter name="sql" string="true">SELECT name, sql FROM sqlite_master …</｜DSML｜ parameter>
</｜DSML｜ invoke>
</｜DSML｜ calls>
```

`parse_code_blobs()` 找不到 `<code>(.*?)</code>`，抛 `AgentParsingError`，**整步作废**。两次基线各出现 6 次。

### 1.3 改一处

只改 `src/smolagents/agents.py` 一个文件：

- 新增模块级函数 `recover_code_from_native_tool_calls()`：把标记还原成等价代码——普通工具还原成 `sql_query(sql='…')`，`python_interpreter` 的 `code` 参数直接作为代码；`string="false"` 的参数按 JSON 字面量还原；还原不了返回 `None`。
- 在 `CodeAgent._step_stream()` 的解析失败分支里调用它：**只在原本会抛 `AgentParsingError` 的地方**生效。

配套在 `tests/test_agents.py` 加了 2 个回归测试（单元 + fake model 端到端），均通过。补丁与测试在本地克隆的分支 `fix/recover-native-tool-calls`（提交 `b710b7d`），**未推上游**——smolagents 要求先开 issue 由维护者确认。

### 1.4 结果

模型 `deepseek-flash`，`max_steps=12`，同一套 30 题。

| 指标 | baseline | baseline2 | **tuned** | **tuned2-merged** |
| --- | --- | --- | --- | --- |
| 完成率 | 29/30 (96.7%) | 29/30 (96.7%) | 29/30 (96.7%) | 30/30 (100%) |
| 平均步数 | 4.467 | 4.567 | **4.167** | **4.200** |
| 解析错误 | 6 | 6 | **0** | **1** |
| 执行错误 | 1 | 1 | 0 | 0 |
| 触发还原的步数 | – | – | 未记录 | 7（全部成功） |
| 总 token | 406,145 | 405,507 | **358,915** | **374,501** |

两次基线均值 → 两次改动后均值：**平均步数 4.517 → 4.184（−7.4%）、token 405,826 → 366,708（−9.6%）、解析错误 6 → 0/1**。

### 1.5 怎么读这张表

- **能归因于改动的**：解析错误、步数、token。`tuned2` 里 7 次标记全部被还原并成功执行；剩下那 1 次解析错误是模型只回了 `I'll search</code>`（没有代码块也没有标记），改动正确地没有误吞它。
- **不能归因于改动的**：完成率。唯一错题 T27 在两次基线和 `tuned` 都答 63.00、`tuned2` 却对了——它把"补考 60 分"当**新增一门课**平均（`(58+64+70+60)/4 = 63.00`），是推理不稳定。
- **`tuned2-merged` 的 30/30 含 3 题重试**：该轮 T28–T30 死于 `AgentGenerationError`（端点瞬时故障），单独重试 3/3 通过后并回，替换题号记在 `results/tuned2-merged.summary.json` 的 `replaced_tasks`。
- 单轮 30 题、单一模型，样本量小；0.3 步的差距需要更多轮次才能收紧。

### 1.6 复现

```bash
.venv/Scripts/python scripts/smoke_check.py                      # 不调模型的环境自检
.venv/Scripts/python -m smolagents_bench.build_tasks             # 冻结答案
.venv/Scripts/python -m smolagents_bench.run_eval --variant baseline
.venv/Scripts/python -m smolagents_bench.run_eval --variant tuned --dump-steps
.venv/Scripts/python scripts/merge_retry.py tuned2 tuned2-retry --out tuned2-merged
.venv/Scripts/python scripts/compare.py baseline baseline2 tuned tuned2-merged
```

---

## 二、mem0_locomo

### 2.1 测什么

把 mem0 接成一个"有长期记忆的问答 agent"，在 LOCOMO 上和三臂对照。**提示词完全一致，只换上下文**，所以准确率差异只来自"上下文里有没有答案"。

| 臂 | 上下文 | 说明 |
| --- | --- | --- |
| `none` | 无 | 只有系统提示 + 问题 |
| `memory` | mem0 检索出的 top-k 条记忆 | 记忆写入用 `infer=True`，检索用 `search()` |
| `full` | 整段对话全文 | 10 段对话每段 11k–24k token |

数据：LOCOMO `locomo10.json`（10 段对话、1986 题），从 hf-mirror 的 `KimmoZZZ/locomo` 取得。
抽样：每个类别等距抽 12 题（`multi-hop` / `temporal` / `open-domain` / `single-hop` / `adversarial` 各 12），共 **60 题**，完全确定性。

判分：LLM 裁判（`judge.py`）为主，token F1 作为不依赖模型的旁证；对抗题（category 5）的标准答案是"对话里没有这条信息"。

### 2.2 结果（`top_k=10`）

| 臂 | 准确率 | 答对 | F1 | 拒答率 | 平均上下文 | 上下文合计 |
| --- | --- | --- | --- | --- | --- | --- |
| 无记忆 | 20.0% | 12/60 | 0.055 | 100% | 124 token | 7,444 |
| **mem0 记忆** | **53.3%** | 32/60 | 0.363 | 40% | **447 token** | 26,805 |
| 全文上下文 | 50.0% | 30/60 | 0.418 | 17% | 19,120 token | 1,147,183 |

分类别准确率（无记忆 / mem0 / 全文）：

| 类别 | 无记忆 | mem0 记忆 | 全文 |
| --- | --- | --- | --- |
| adversarial | 12/12 | 11/12 | 7/12 |
| multi-hop | 0/12 | 5/12 | 6/12 |
| open-domain | 0/12 | 2/12 | 3/12 |
| single-hop | 0/12 | 8/12 | 8/12 |
| temporal | 0/12 | 6/12 | 6/12 |

**记忆臂用 1/43 的上下文（447 vs 19,120 token）拿到了不低于全文臂的准确率。**

### 2.3 top_k 消融（只换检索条数，记忆库不变）

| top_k | 准确率 | 平均上下文 | 拒答率 |
| --- | --- | --- | --- |
| 5 | 32/60 = 53.3% | 286 token | 38% |
| 10 | 32/60 = 53.3% | 447 token | 40% |
| 20 | 34/60 = **56.7%** | 766 token | 28% |

`top_k` 从 5 到 20 准确率只涨 3.4 个百分点（2 道题），上下文却多了 2.7 倍——这条曲线很平，说明瓶颈在抽取质量而不是检索条数。

### 2.4 成本

- 写入记忆：101 次抽取调用、**1,053,374 输入 token**、7 次被 `max_tokens` 截断。输出 token 未单独记录（写入阶段只打印了输入 token）。
- 作答：记忆臂上下文合计 26,805 token，全文臂 1,147,183 token。
- **注意**：写入了 1.05M token 才换来每次查询省 18.7k token，所以"省 token"只在**写入一次、查询多次**的场景成立；只问一两次反而更贵。

### 2.5 必须一起说的事

1. **这是自建评测**。官方 `mem0ai/memory-benchmarks`（mem0 的 `evaluation/` 子模块）拿不到（GitHub 当时连不上），所以评测循环是自己写的，**数字不能和官方 LoCoMo 92.5 直接比**。
2. **mem0 现在是 ADD-only**。`mem0/memory/main.py` 的写入路径是：检索 top-10 旧记忆当上下文 → **单次** LLM 抽取（`ADDITIVE_EXTRACTION_PROMPT`）→ 批量 embedding → MD5 哈希去重。`_update_memory` / `_delete_memory` 只服务显式 API，不参与写入判定——"新增/更新/删除"那套决策是旧版行为，现在没有这东西可分析。
3. **抽取被截断会静默丢数据**。抽取输出是 JSON，撞上 `max_tokens` 就被截断，解析失败后 mem0 只打一行日志、**返回 0 条**。第一次跑就因此出现"11 次调用花 10 万 token、向量库 0 个点"。我抓 `finish_reason=length` 定位后把 `EXTRACT_MAX_TOKENS` 提到 16000 并给这个指标加了计数——正式写入里仍有 **7/101 次被截断**，即约 7% 的批次没有产出记忆。
4. **无记忆臂的 20% 主要来自对抗题**：12 道对抗题只要拒答就算对，所以"无记忆"拿满了这 12 分，其余四类全是 0。
5. **全文臂只有 50%** 不代表"全文上下文总是更差"——这个 flash 模型在 19k token 上下文里本来就不稳（拒答率 17%，但会答错）。
6. 单模型、单轮、60 题，样本量小。

### 2.6 环境

- 端点**没有 embedding 模型**（12 个模型全是 chat/图像），所以 embedding 用本地 **fastembed + BAAI/bge-small-en-v1.5（384 维）**，模型从 hf-mirror 下载（huggingface.co 在本机解析不了）。
- 家目录下 `~/.mem0` 与 `~/.cache/huggingface` 都拒绝写入，用 `MEM0_DIR` / `HF_HOME` / `FASTEMBED_CACHE_PATH` 指到项目内 `.cache/`。
- 向量库用本地 qdrant（`path` 模式）。
- `spaCy` 未安装，mem0 启动时会报 `Failed to load spaCy lemma model`——也就是说 `search()` 里 BM25 关键词那一路目前是降级的，只剩向量 + 实体加权。这是一个值得单独做的消融。

### 2.7 复现

```bash
.venv/Scripts/python -m mem0_locomo.run_eval --variant locomo-v1 --ingest-only   # 写入记忆（可断点续跑）
.venv/Scripts/python -m mem0_locomo.run_eval --variant locomo-v1 --skip-ingest    # 60 题 × 3 臂
.venv/Scripts/python -m mem0_locomo.run_eval --variant locomo-k5 --skip-ingest --top-k 5 --arms memory \
    --ingest-file locomo-v1.ingest.json
.venv/Scripts/python scripts/mem0_report.py --variant locomo-v1
```

---

## 三、browser_use_eval

### 3.1 测什么

三个真实网页任务，每个跑 20 次，每轮新建 `Browser` + `Agent`。**主指标是确定性判分**（`task.py`，标准答案用 HTTP 直接抓页面核对），browser-use 自带的 judge（`result.judgement`）只作为旁证记录，两者一致率也一并统计。

| 任务 | 内容 | 标准答案 | 难点 |
| --- | --- | --- | --- |
| **A** `quotes-page3-author` | 打开 quotes.toscrape.com，翻到第 3 页，报第一条名言的作者 | Pablo Neruda | 需要翻两页 |
| **B** `books-young-adult-cheapest` | 在 books.toscrape.com 的 Young Adult 分类里找最便宜的书 | An Abundance of Katherines（£10.00） | **54 本书跨三页**，全局最便宜的那本在第 2 页，只看第 1 页会答成 Wild Swans（£14.36） |
| **C** `books-mystery-count` | 数 Mystery 分类一共有多少本书 | 32（第 1 页 20 + 第 2 页 12） | 跨页计数，容易数漏 |
| **D** `books-young-adult-under-20` | 数 Young Adult 分类里价格低于 £20 的书 | 10（第 1 页 4 + 第 2 页 4 + 第 3 页 2） | 跨三页 + 价格过滤 + 计数；边界干净（第 10 便宜 £17.46，第 11 便宜 £21.12） |

### 3.2 结果

| 任务 | 成功率 | 平均步数 | 平均耗时 | 失败类别 | judge 一致率 |
| --- | --- | --- | --- | --- | --- |
| A | **20/20 = 100%** | 4.55 | 38.0s | – | 100%（误报 0、漏报 0） |
| B | **20/20 = 100%** | 5.60 | 59.2s | – | 100%（误报 0、漏报 0） |
| C | **20/20 = 100%** | 5.15 | 16.8s | – | 100%（误报 0、漏报 0） |
| D | **20/20 = 100%** | 5.80 | 27.1s | – | 100%（误报 0、漏报 0） |

**80 轮全部成功，没有一次失败。** 这本身是个结论，但必须说清它**不代表什么**：

- 四个任务都跑在**静态抓取练习站**（quotes.toscrape.com / books.toscrape.com）：没有登录、没有表单、没有验证码/反爬、没有动态 JS、内容固定。
- 所以 100% 只说明"`deepseek-flash` + browser-use 能稳定完成简单的静态导航、筛选与计数"，**不能**说明它在真实网站（登录、动态渲染、反爬、多站点）上可靠。
- 想暴露真实失败，需要换成：JS 重应用、表单/登录流程、有反爬的站点、跨站任务、更弱的模型，或者打开视觉模式（本次 `use_vision=False`）。
- 过程中真正出现的失败**全在环境/工具层**（Chrome 启动方式、标签页堆积导致卡死、端点瞬时错误），都已修掉并写进下文。

### 3.3 即使全对，也值得看的东西

judge 每轮都会返回 `gotchas`（它观察到的网站/工具坑）。四个任务 20 轮里分别出现 12 / 15 / 6 / 8 条互不相同的记录，全是**被 agent 自己救回来**的失败模式——这是最接近"失败原因分析"的素材：

- A：`click_at_xy` 用展开的坐标列表会 `TypeError`；`.pager .current` 在该站返回 null；点 Next 链接时它在视口外（y≈1622），要先 `scrollIntoView`；点击后 URL 没变，agent 改为直接打开 `/page/3/` 并用 `location.href` 校验。
- B：选择器 `.pager a.next` 在该站 href 为空，**分页循环会静默停在第 1 页（只看到 20 本）**；agent 发现后改成直接翻 `page-2.html` / `page-3.html` 并核对 `.current`，最终覆盖 54 本；价格带 `£` 前缀，要先剥掉才能比大小。
- C：把带反引号的 JS 直接塞进 Python 单元格会 `SyntaxError`，要改成把 JS 作为带引号的 Python 字符串传进去；分页靠 `li.next a`，第 2 页没有 next 即确认只有两页。
- D：分页循环从"已访问过的 URL"起步，导致第 2 页被数了两遍、计数虚高；agent 用分类页上的总数 54 交叉校验后修正。

成本（`result.usage` 汇总）：

| 任务 | 模型请求数 | 输入 token | 输出 token | 单轮平均输入 |
| --- | --- | --- | --- | --- |
| A | 111 | 331,493 | 16,646 | 16,575 |
| B | 132 | 487,941 | 26,046 | 24,397 |
| C | 123 | 381,847 | 17,924 | 19,092 |
| D | 136 | 468,587 | 27,626 | 23,429 |
| **合计** | **502** | **1,669,868** | **88,242** | – |

### 3.4 一次差点出错的标准答案（交叉验证）

我最初用脚本抓 Young Adult 分类，得出"2 页 40 本"。但 judge 的描述里反复出现"3 页 54 本"。复核发现是**我的分页正则漏了第 3 页**（`<li class="next">` 后面有换行，正则写成了 `<li class="next"><a`）。改成正确分页后重新核对：

- Young Adult = 54 本 / 3 页，全局最便宜仍是 **£10.00 的 An Abundance of Katherines（第 2 页）** → 任务 B 的标准答案不变，20/20 依然成立；
- Mystery = 32 本 / 2 页 → 任务 C 的标准答案不变。

结论：标准答案必须和 agent 实际看到的页面交叉验证，只信自己第一版脚本是危险的。

### 3.5 环境（三个坑）

1. **pip 在这台机器上对 pypi.org 慢到不可用**（单包 `--no-deps` 也要十分钟，解析器在版本间疯狂回溯），但换阿里云镜像后 2 分钟装完 browser-use 的 58 个依赖。`scripts/install_wheels.py`（自写 wheel 安装器）是为 mem0/smolagents 那两个环境准备的，browser-use 用了镜像 + 原生 pip。
2. **Chrome 不能从 Python 进程里启动**：从 Python 用 `CreateProcess` 拉起的 Chrome 会立刻以 `0xC0000003` 退出（PowerShell 的 `Start-Process` 走 ShellExecute 则正常）。所以 Chrome 由 `scripts/start_chrome.ps1` 外部起，评测用 `--cdp-url` 接管。
3. **接管来的 Chrome 会堆标签页**：`keep_alive=True` 的浏览器每轮不关页，40 轮之后堆了 46 个标签页，任务 C 的第 3 轮直接卡死。修法是每轮开始前用 CDP `/json/close` 清掉所有页面标签（`reset_tabs()`）。

### 3.6 复现

```bash
# 1) 起 Chrome（另开一个终端，保持运行）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start_chrome.ps1 -Port 9335

# 2) 跑评测
.venv-bu/Scripts/python -m browser_use_eval.run_eval --variant bu-v1    --task A --runs 20 --cdp-url http://127.0.0.1:9335
.venv-bu/Scripts/python -m browser_use_eval.run_eval --variant bu-taskB --task B --runs 20 --cdp-url http://127.0.0.1:9335
.venv-bu/Scripts/python -m browser_use_eval.run_eval --variant bu-taskC --task C --runs 20 --cdp-url http://127.0.0.1:9335
.venv-bu/Scripts/python -m browser_use_eval.run_eval --variant bu-taskD --task D --runs 20 --cdp-url http://127.0.0.1:9335

# 3) 关掉 Chrome
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start_chrome.ps1 -Port 9335 -Stop
```

### 3.7 已知限制

- 单一模型（`deepseek-flash`）、两个静态练习站、每任务 20 次；任务对该模型偏容易，所以没有失败分布可统计。
- 默认 `use_vision=False`（截图不发给模型），因为该端点的 chat 模型未必支持图片；未测视觉模式。
- 只允许 `allowed_domains` 里的域名，agent 不能乱跑到别的站。
- browser-use 自带遥测已通过 `ANONYMIZED_TELEMETRY=false` 关闭，配置目录指到项目内。

---

## 四、统计显著性分析（Wilson CI / McNemar / Fisher）

直接基于 `results/*.summary.json` 检验三大评测的统计显著性（零依赖 Python 标准库，完整报告见 [`results/stats_report.md`](results/stats_report.md)）：

```bash
python scripts/stats_report.py --out results/stats_report.md        # 基于边际汇总（含 Fréchet 敏感性界）
python scripts/stats_report.py --raw results/locomo-v1.raw.jsonl    # 若本地有 raw.jsonl，追加精确配对 McNemar + Bootstrap
python -m unittest discover -s tests -v                             # 运行统计工具单元测试
```

核心结论：
- **`mem0 (32/60 = 53.3%)` vs `全文上下文 (30/60 = 50.0%)`**：差值仅 2 题；独立差值 Newcombe 95% CI `[-14.1%, 20.5%]`，Fisher `p = 0.8552`；遍历全部可行配对（`b - c = 2`），精确 McNemar `p ∈ [0.5000, 0.8957]`（**无论如何配对都不显著**）。若要以 `α=0.05`、功效 `80%` 检出 `3.3 pp` 差距，需每臂约 **3,527 题**。
- **`smolagents_bench` 解析错误率**：`12/271 (4.4%)` → `1/251 (0.4%)`，双侧 Fisher 精确检验 **`p = 0.00333`**（**高度显著** `p < 0.01`）。
- **`browser_use_eval` 零失败下界**：单任务 `20/20` 的 Wilson 95% CI 为 `[83.9%, 100.0%]`；合计 `80/80` 为 `[95.4%, 100.0%]`（仅限静态练习站）。

---

## 五、注意

- 端点密钥只写进 `.env`（已被 `.gitignore` 忽略），不写进结果文件，也不打印；已核对所有已跟踪文件都不含密钥。
- `tasks.json` 与 `results/*.summary.json` 入库；`results/*.raw.jsonl`（含模型原始输出）默认忽略。
- `.venv/`（smolagents + mem0）与 `.venv-bu/`（browser-use）都是本地环境，不入库。
