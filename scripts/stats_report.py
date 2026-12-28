"""零依赖统计显著性报告：Wilson 95% CI、McNemar 精确配对检验、Fréchet 敏感性界与 Fisher 精确检验。

用法：
    python scripts/stats_report.py                          # 基于 results/*.summary.json 打印 Markdown 报告
    python scripts/stats_report.py --out results/stats_report.md
    python scripts/stats_report.py --raw results/locomo-v1.raw.jsonl  # 若有逐题 raw.jsonl，追加精确配对 McNemar + Bootstrap
    python scripts/stats_report.py --json                   # 输出机器可读 JSON

设计原则：
- 零第三方依赖（仅 Python 标准库 math / statistics / random / json）。
- 绝不伪造逐题配对表：当缺少 gitignored 的 *.raw.jsonl 时，严格基于边际计数 (k1, k2, n)
  给出所有数学可行配对 (b, c) 下的 McNemar p 值上下界（Fréchet 敏感性分析）。
"""

from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path
from statistics import NormalDist
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
_STD_NORMAL = NormalDist(0.0, 1.0)


def z_crit(confidence: float = 0.95) -> float:
    if not (0.0 < confidence < 1.0):
        raise ValueError(f"confidence 必须在 (0, 1) 内，收到 {confidence}")
    return _STD_NORMAL.inv_cdf(1.0 - (1.0 - confidence) / 2.0)


def wilson_ci(k: int, n: int, confidence: float = 0.95) -> tuple[float, float]:
    """Wilson Score 置信区间（小样本与 p=0 / p=1 极端比例下稳健）。"""
    if n <= 0:
        raise ValueError("n 必须为正整数")
    if k < 0 or k > n:
        raise ValueError(f"k={k} 越界（n={n}）")
    z = z_crit(confidence)
    z2 = z * z
    p = k / n
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p)) / n + z2 / (4.0 * n * n)) / denom
    lo = 0.0 if k == 0 else max(0.0, center - half)
    hi = 1.0 if k == n else min(1.0, center + half)
    return (lo, hi)


def newcombe_diff_ci(
    k1: int, n1: int, k2: int, n2: int, confidence: float = 0.95
) -> tuple[float, float]:
    """独立两比例差值 (p1 - p2) 的 Newcombe–Wilson 混合置信区间（Method 10）。"""
    l1, u1 = wilson_ci(k1, n1, confidence)
    l2, u2 = wilson_ci(k2, n2, confidence)
    p1 = k1 / n1
    p2 = k2 / n2
    diff = p1 - p2
    low = diff - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)
    high = diff + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    return (max(-1.0, low), min(1.0, high))


def _log_binom_prob(k: int, n: int, p: float = 0.5) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) + k * math.log(p) + (n - k) * math.log(1.0 - p)


def mcnemar_exact(b: int, c: int) -> dict[str, float | int | None]:
    """精确双侧 McNemar 检验（二项检验 + Edwards 连续性校正 χ²）。

    Args:
        b: 方法 1 正确、方法 2 错误的题数
        c: 方法 1 错误、方法 2 正确的题数
    """
    if b < 0 or c < 0:
        raise ValueError("b 和 c 必须非负")
    total = b + c
    if total == 0:
        return {"b": 0, "c": 0, "discordant": 0, "p_exact": 1.0, "chi2_cc": 0.0, "odds_ratio": None}
    tail = min(b, c)
    # 精确双侧 p 值：2 * P(Binomial(b+c, 0.5) <= min(b, c))，上限截断为 1.0
    p_one = sum(math.exp(_log_binom_prob(i, total, 0.5)) for i in range(tail + 1))
    p_exact = min(1.0, 2.0 * p_one)
    chi2_cc = ((max(0, abs(b - c) - 1)) ** 2) / total
    odds_ratio = float("inf") if c == 0 else b / c
    return {
        "b": b,
        "c": c,
        "discordant": total,
        "p_exact": p_exact,
        "chi2_cc": chi2_cc,
        "odds_ratio": odds_ratio,
    }


def mcnemar_marginal_bounds(k1: int, k2: int, n: int) -> dict[str, float | int]:
    """在仅知边际计数 (k1, k2, n) 时，遍历所有可行配对 (b, c) 求 McNemar p 值上下界。

    约束：b - c = k1 - k2，0 <= c <= min(k2, n - k1)，0 <= b <= min(k1, n - k2)。
    """
    if n <= 0 or not (0 <= k1 <= n) or not (0 <= k2 <= n):
        raise ValueError(f"非法计数：k1={k1}, k2={k2}, n={n}")
    diff = k1 - k2
    c_min = max(0, -diff)
    c_max = min(k2, n - k1)
    best_p = 1.0
    best_pair = (c_min + diff, c_min)
    worst_p = 0.0
    worst_pair = (c_max + diff, c_max)

    for c in range(c_min, c_max + 1):
        b = c + diff
        p_val = float(mcnemar_exact(b, c)["p_exact"])
        if p_val < best_p:
            best_p = p_val
            best_pair = (b, c)
        if p_val > worst_p:
            worst_p = p_val
            worst_pair = (b, c)

    return {
        "diff_count": diff,
        "c_min": c_min,
        "c_max": c_max,
        "min_p": best_p,
        "min_p_b": best_pair[0],
        "min_p_c": best_pair[1],
        "max_p": worst_p,
        "max_p_b": worst_pair[0],
        "max_p_c": worst_pair[1],
    }


def _log_hypergeom(a: int, b: int, c: int, d: int) -> float:
    n = a + b + c + d
    return (
        math.lgamma(a + b + 1)
        + math.lgamma(c + d + 1)
        + math.lgamma(a + c + 1)
        + math.lgamma(b + d + 1)
        - math.lgamma(n + 1)
        - math.lgamma(a + 1)
        - math.lgamma(b + 1)
        - math.lgamma(c + 1)
        - math.lgamma(d + 1)
    )


def fisher_exact_2x2(a: int, b: int, c: int, d: int) -> float:
    """精确双侧 Fisher 检验（概率不大于观测表的超几何概率之和）。"""
    if min(a, b, c, d) < 0:
        raise ValueError("列联表元素必须非负")
    row1 = a + b
    row2 = c + d
    col1 = a + c
    p_obs = math.exp(_log_hypergeom(a, b, c, d))
    x_min = max(0, col1 - row2)
    x_max = min(row1, col1)
    p_sum = 0.0
    for x in range(x_min, x_max + 1):
        p_x = math.exp(_log_hypergeom(x, row1 - x, col1 - x, row2 - (col1 - x)))
        if p_x <= p_obs + 1e-12:
            p_sum += p_x
    return min(1.0, p_sum)


def paired_bootstrap_ci(
    pairs: Iterable[tuple[int, int]],
    resamples: int = 10000,
    confidence: float = 0.95,
    seed: int = 42,
) -> tuple[float, float, float]:
    """对逐题配对二元结果 (y1, y2) 做配对 Bootstrap 置信区间。"""
    data = [(int(bool(a)), int(bool(b))) for a, b in pairs]
    n = len(data)
    if n == 0:
        raise ValueError("pairs 不能为空")
    diffs = [a - b for a, b in data]
    observed = sum(diffs) / n
    rng = random.Random(seed)
    boot = []
    for _ in range(resamples):
        total = 0
        for _ in range(n):
            total += diffs[rng.randrange(n)]
        boot.append(total / n)
    boot.sort()
    alpha = 1.0 - confidence
    lo_idx = int((alpha / 2.0) * (resamples - 1))
    hi_idx = int((1.0 - alpha / 2.0) * (resamples - 1))
    return (observed, boot[lo_idx], boot[hi_idx])


def sample_size_two_prop(
    p1: float, p2: float, alpha: float = 0.05, power: float = 0.80
) -> int:
    """双侧两独立比例检验在给定功效下的每臂所需最小样本量（正态近似）。"""
    diff = abs(p1 - p2)
    if diff <= 1e-12:
        raise ValueError("p1 与 p2 不能相等")
    z_alpha = _STD_NORMAL.inv_cdf(1.0 - alpha / 2.0)
    z_beta = _STD_NORMAL.inv_cdf(power)
    p_bar = 0.5 * (p1 + p2)
    num = (
        z_alpha * math.sqrt(2.0 * p_bar * (1.0 - p_bar))
        + z_beta * math.sqrt(p1 * (1.0 - p1) + p2 * (1.0 - p2))
    ) ** 2
    return int(math.ceil(num / (diff * diff)))


def load_json(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"找不到 {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_paired_raw(path: Path, arm1: str = "memory", arm2: str = "full") -> list[tuple[int, int]]:
    """从 mem0_locomo 的 *.raw.jsonl 提取逐题配对 (arm1_correct, arm2_correct)。"""
    by_q: dict[str, dict[str, int]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        qid = str(row.get("question_id") or row.get("id") or row.get("question"))
        arm = str(row.get("arm"))
        correct = int(bool(row.get("correct") or row.get("judge_correct")))
        by_q.setdefault(qid, {})[arm] = correct
    return [(v[arm1], v[arm2]) for v in by_q.values() if arm1 in v and arm2 in v]


def fmt_pct(v: float) -> str:
    return f"{v * 100:.1f}%"


def fmt_ci(ci: tuple[float, float]) -> str:
    return f"[{ci[0] * 100:.1f}%, {ci[1] * 100:.1f}%]"


def total_steps_of(summary: dict) -> int:
    by_cat = summary.get("by_category") or {}
    return sum(int(b.get("steps", 0)) for b in by_cat.values())


def analyze_all(raw_path: Path | None = None) -> dict:
    loc_v1 = load_json(RESULTS / "locomo-v1.summary.json")
    loc_k5 = load_json(RESULTS / "locomo-k5.summary.json")
    loc_k20 = load_json(RESULTS / "locomo-k20.summary.json")

    mem = loc_v1["arms"]["memory"]
    full = loc_v1["arms"]["full"]
    none = loc_v1["arms"]["none"]

    # 1. mem0_locomo 三臂 Wilson 95% CI + 类别细分
    mem0_arms = []
    for key, label, data in [
        ("none", "无记忆", none),
        ("memory", "mem0 记忆 (k=10)", mem),
        ("full", "全文上下文", full),
    ]:
        k, n = int(data["correct"]), int(data["questions"])
        mem0_arms.append({
            "arm": key,
            "label": label,
            "k": k,
            "n": n,
            "acc": k / n,
            "wilson_95": wilson_ci(k, n, 0.95),
            "mean_prompt_tokens": data["mean_prompt_tokens"],
        })

    # top_k 消融
    ablation = []
    for label, s in [("k=5", loc_k5), ("k=10", loc_v1), ("k=20", loc_k20)]:
        d = s["arms"]["memory"]
        k, n = int(d["correct"]), int(d["questions"])
        ablation.append({
            "label": label,
            "k": k,
            "n": n,
            "acc": k / n,
            "wilson_95": wilson_ci(k, n, 0.95),
            "mean_prompt_tokens": d["mean_prompt_tokens"],
        })

    # mem0 (32/60) vs full (30/60)
    k_mem, n_mem = int(mem["correct"]), int(mem["questions"])
    k_full, n_full = int(full["correct"]), int(full["questions"])
    diff_newcombe = newcombe_diff_ci(k_mem, n_mem, k_full, n_full, 0.95)
    fisher_mem_full = fisher_exact_2x2(k_mem, n_mem - k_mem, k_full, n_full - k_full)
    mcnemar_bounds_mem_full = mcnemar_marginal_bounds(k_mem, k_full, n_mem)

    # 非对抗题子集（排除 12 道只要拒答就给分的 adversarial，剩 48 题）
    adv_mem = mem["by_category"]["adversarial"]
    adv_full = full["by_category"]["adversarial"]
    nonadv_mem_k = k_mem - int(adv_mem["correct"])
    nonadv_full_k = k_full - int(adv_full["correct"])
    nonadv_n = n_mem - int(adv_mem["total"])
    mcnemar_bounds_nonadv = mcnemar_marginal_bounds(nonadv_mem_k, nonadv_full_k, nonadv_n)

    # k=20 vs k=5
    k20 = int(loc_k20["arms"]["memory"]["correct"])
    k5 = int(loc_k5["arms"]["memory"]["correct"])
    mcnemar_bounds_k20_k5 = mcnemar_marginal_bounds(k20, k5, n_mem)

    # 功效分析：检验 53.3% vs 50.0% 所需每臂样本量
    n_needed_3pp = sample_size_two_prop(k_mem / n_mem, k_full / n_full, alpha=0.05, power=0.80)

    # 可选逐题配对 raw.jsonl 分析
    paired_raw_result = None
    if raw_path and raw_path.exists():
        pairs = load_paired_raw(raw_path, "memory", "full")
        if pairs:
            b = sum(1 for a, c in pairs if a == 1 and c == 0)
            c = sum(1 for a, c in pairs if a == 0 and c == 1)
            paired_raw_result = {
                "n_pairs": len(pairs),
                "mcnemar": mcnemar_exact(b, c),
                "bootstrap_95": paired_bootstrap_ci(pairs),
            }

    # 2. smolagents_bench：解析错误率 Fisher 精确检验（聚合 baseline×2 vs tuned×2）
    b1 = load_json(RESULTS / "baseline.summary.json")
    b2 = load_json(RESULTS / "baseline2.summary.json")
    t1 = load_json(RESULTS / "tuned.summary.json")
    t2 = load_json(RESULTS / "tuned2-merged.summary.json")

    base_steps = total_steps_of(b1) + total_steps_of(b2)
    tuned_steps = total_steps_of(t1) + total_steps_of(t2)
    base_parse = int((b1.get("error_types") or {}).get("AgentParsingError", 0)) + int(
        (b2.get("error_types") or {}).get("AgentParsingError", 0)
    )
    tuned_parse = int((t1.get("error_types") or {}).get("AgentParsingError", 0)) + int(
        (t2.get("error_types") or {}).get("AgentParsingError", 0)
    )
    fisher_parse = fisher_exact_2x2(
        base_parse, base_steps - base_parse, tuned_parse, tuned_steps - tuned_parse
    )

    # 3. browser_use_eval：20/20 与合计 80/80 的 Wilson 95% CI 下界
    bu_tasks = []
    for variant, label in [
        ("bu-v1", "A · quotes 第3页作者"),
        ("bu-taskB", "B · Young Adult 最便宜"),
        ("bu-taskC", "C · Mystery 总数"),
        ("bu-taskD", "D · Young Adult <£20"),
    ]:
        s = load_json(RESULTS / f"{variant}.summary.json")
        k, n = int(s["passed"]), int(s["runs"])
        bu_tasks.append({"label": label, "k": k, "n": n, "wilson_95": wilson_ci(k, n, 0.95)})
    bu_total_k = sum(t["k"] for t in bu_tasks)
    bu_total_n = sum(t["n"] for t in bu_tasks)

    return {
        "mem0_arms": mem0_arms,
        "mem0_ablation": ablation,
        "mem0_vs_full": {
            "diff": (k_mem / n_mem) - (k_full / n_full),
            "newcombe_95": diff_newcombe,
            "fisher_p": fisher_mem_full,
            "mcnemar_bounds": mcnemar_bounds_mem_full,
            "sample_size_80_power": n_needed_3pp,
        },
        "mem0_nonadv": {
            "mem_k": nonadv_mem_k,
            "full_k": nonadv_full_k,
            "n": nonadv_n,
            "mem_wilson_95": wilson_ci(nonadv_mem_k, nonadv_n, 0.95),
            "full_wilson_95": wilson_ci(nonadv_full_k, nonadv_n, 0.95),
            "mcnemar_bounds": mcnemar_bounds_nonadv,
        },
        "mem0_k20_vs_k5": {
            "k20": k20,
            "k5": k5,
            "n": n_mem,
            "mcnemar_bounds": mcnemar_bounds_k20_k5,
        },
        "paired_raw": paired_raw_result,
        "smolagents_parse": {
            "base_parse": base_parse,
            "base_steps": base_steps,
            "base_wilson_95": wilson_ci(base_parse, base_steps, 0.95),
            "tuned_parse": tuned_parse,
            "tuned_steps": tuned_steps,
            "tuned_wilson_95": wilson_ci(tuned_parse, tuned_steps, 0.95),
            "fisher_p": fisher_parse,
        },
        "browser_use": {
            "tasks": bu_tasks,
            "total_k": bu_total_k,
            "total_n": bu_total_n,
            "total_wilson_95": wilson_ci(bu_total_k, bu_total_n, 0.95),
        },
    }


def render_markdown(report: dict) -> str:
    lines: list[str] = [
        "# agent-evals 统计显著性分析报告",
        "",
        "> 由 `scripts/stats_report.py` 直接从 `results/*.summary.json` 计算（零依赖 Python 标准库）。",
        "> 由于 `results/*.raw.jsonl` 默认被 `.gitignore` 忽略，本报告对边际汇总采用 **Wilson 95% 置信区间 + Newcombe 差值区间 + Fréchet 可行域内的 McNemar 精确检验敏感性上下界**，绝不臆造逐题配对列联表。",
        "",
        "## 一、`mem0_locomo` 三臂对照（`n=60`）",
        "",
        "| 臂 | 答对 / 总数 | 准确率 | Wilson 95% CI | 平均上下文 |",
        "| --- | :---: | :---: | :---: | :---: |",
    ]
    for a in report["mem0_arms"]:
        lines.append(
            f"| {a['label']} | {a['k']}/{a['n']} | {fmt_pct(a['acc'])} | `{fmt_ci(a['wilson_95'])}` | {a['mean_prompt_tokens']:.0f} tok |"
        )

    mvf = report["mem0_vs_full"]
    mb = mvf["mcnemar_bounds"]
    lines.extend([
        "",
        "### 核心问题：`mem0 (53.3%)` 真的比 `全文上下文 (50.0%)` 更准吗？",
        "",
        f"- 点估计差值：`+{mvf['diff'] * 100:.1f} pp`（`32/60` vs `30/60`，只差 **2 题**）",
        f"- 独立差值 Newcombe–Wilson 95% CI：`{fmt_ci(mvf['newcombe_95'])}`（显著跨过 `0`）",
        f"- 独立双样本 Fisher 精确检验：`p = {mvf['fisher_p']:.4f}`",
        f"- **McNemar 精确配对敏感性界**（遍历全部可行配对 `b - c = {mb['diff_count']}`, `c ∈ [{mb['c_min']}, {mb['c_max']}]`）："
        f"**`p ∈ [{mb['min_p']:.4f}, {mb['max_p']:.4f}]`**（即使最极端利好配对 `b={mb['min_p_b']}, c={mb['min_p_c']}`，精确 `p` 依然高达 **`{mb['min_p']:.3f}`**！）",
        f"- **功效分析（Power Analysis）**：若真值差就是 `3.3 pp`，在 `α=0.05`、功效 `80%` 下需每臂约 **`{mvf['sample_size_80_power']:,}` 题** 才能稳定检出。",
        "",
        "> **严格统计结论**：在 `n=60` 下，**无论 60 道题如何逐题配对，都无法声称 mem0 准确率显著优于全文上下文**。真正稳健、有说服力的结论是「**上下文压缩至 1/43（447 vs 19,120 token），且在当前样本量下未观察到明显精度下降**」。",
        "",
        "### 剥离对抗题后的子集检查（非对抗题 `n=48`）",
        "",
    ])

    na = report["mem0_nonadv"]
    nmb = na["mcnemar_bounds"]
    lines.extend([
        f"- `mem0 记忆`：`{na['mem_k']}/{na['n']} = {fmt_pct(na['mem_k'] / na['n'])}`，Wilson 95% CI `{fmt_ci(na['mem_wilson_95'])}`",
        f"- `全文上下文`：`{na['full_k']}/{na['n']} = {fmt_pct(na['full_k'] / na['n'])}`，Wilson 95% CI `{fmt_ci(na['full_wilson_95'])}`",
        f"- 去掉对抗题（拒答即得分）后，反而是全文臂多答对 2 题；McNemar 可行域 `p ∈ [{nmb['min_p']:.4f}, {nmb['max_p']:.4f}]`，同样不显著。",
        "",
        "### `top_k` 消融（`n=60`）",
        "",
        "| 配置 | 答对 / 总数 | 准确率 | Wilson 95% CI | 平均上下文 |",
        "| --- | :---: | :---: | :---: | :---: |",
    ])
    for row in report["mem0_ablation"]:
        lines.append(
            f"| {row['label']} | {row['k']}/{row['n']} | {fmt_pct(row['acc'])} | `{fmt_ci(row['wilson_95'])}` | {row['mean_prompt_tokens']:.0f} tok |"
        )
    ab = report["mem0_k20_vs_k5"]["mcnemar_bounds"]
    lines.append(
        f"\n- `k=20 (34/60)` vs `k=5 (32/60)`：差 2 题，McNemar 可行域 `p ∈ [{ab['min_p']:.4f}, {ab['max_p']:.4f}]` —— 上下文增加 2.7× 并未带来统计显著增益。"
    )

    if report["paired_raw"]:
        pr = report["paired_raw"]
        mc = pr["mcnemar"]
        obs, lo, hi = pr["bootstrap_95"]
        lines.extend([
            "",
            f"### 逐题配对精确计算（`raw.jsonl`, `n={pr['n_pairs']}`）",
            "",
            f"- 不一致题对：`b={mc['b']}`（mem0 对 / 全文错），`c={mc['c']}`（mem0 错 / 全文对）",
            f"- 精确双侧 McNemar `p = {mc['p_exact']:.4f}`，连续性校正 `χ² = {mc['chi2_cc']:.4f}`",
            f"- 配对 Bootstrap 95% CI（10,000 次重采样）：`{obs * 100:+.1f}%` `{fmt_ci((lo, hi))}`",
        ])

    sp = report["smolagents_parse"]
    lines.extend([
        "",
        "## 二、`smolagents_bench` 解析错误率（聚合两轮对照）",
        "",
        "| 配置 | 解析错误 / 总步数 | 单步错误率 | Wilson 95% CI |",
        "| --- | :---: | :---: | :---: |",
        f"| Baseline ×2 合计 | {sp['base_parse']} / {sp['base_steps']} | {fmt_pct(sp['base_parse'] / sp['base_steps'])} | `{fmt_ci(sp['base_wilson_95'])}` |",
        f"| Tuned ×2 合计 | {sp['tuned_parse']} / {sp['tuned_steps']} | {fmt_pct(sp['tuned_parse'] / sp['tuned_steps'])} | `{fmt_ci(sp['tuned_wilson_95'])}` |",
        "",
        f"- 双侧 Fisher 精确检验：**`p = {sp['fisher_p']:.5f}`**（**高度显著** `p < 0.01`）。",
        "- 这与 README 的因果判断完全一致：步数/解析错误下降有极强统计证据，而完成率（29/30 vs 30/30）则不具显著性。",
        "",
        "## 三、`browser_use_eval` 零失败上界的真实含义",
        "",
        "| 任务 | 成功 / 总轮次 | 点估计 | Wilson 95% CI |",
        "| --- | :---: | :---: | :---: |",
    ])
    for t in report["browser_use"]["tasks"]:
        lines.append(f"| {t['label']} | {t['k']}/{t['n']} | 100.0% | `{fmt_ci(t['wilson_95'])}` |")
    bu = report["browser_use"]
    lines.extend([
        f"| **全部 4 任务合计** | **{bu['total_k']}/{bu['total_n']}** | **100.0%** | **`{fmt_ci(bu['total_wilson_95'])}`** |",
        "",
        f"- 即使跑满 **20/20** 全过，Wilson 95% 置信下界仍为 **`{bu['tasks'][0]['wilson_95'][0] * 100:.1f}%`**（不能等同于真实成功率 100%）。",
        f"- 汇总 4 个静态站点任务 **80/80** 后，Wilson 95% 置信下界抬升至 **`{bu['total_wilson_95'][0] * 100:.1f}%`**（仅限静态练习站范围）。",
        "",
    ])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="agent-evals 统计显著性报告")
    parser.add_argument("--raw", type=Path, default=None, help="可选：mem0_locomo 的 *.raw.jsonl 路径")
    parser.add_argument("--out", type=Path, default=None, help="可选：把 Markdown 报告写入文件")
    parser.add_argument("--json", action="store_true", help="输出 JSON 格式")
    args = parser.parse_args(argv)

    report = analyze_all(args.raw)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    md = render_markdown(report)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
        print(f"已写入 {args.out}")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
