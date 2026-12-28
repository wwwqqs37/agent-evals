from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import stats_report as sr  # noqa: E402


class TestStatsReport(unittest.TestCase):
    def test_wilson_ci_extreme_and_symmetry(self) -> None:
        lo0, hi0 = sr.wilson_ci(0, 20, 0.95)
        self.assertEqual(lo0, 0.0)
        self.assertGreater(hi0, 0.14)
        self.assertLess(hi0, 0.18)

        lo20, hi20 = sr.wilson_ci(20, 20, 0.95)
        self.assertEqual(hi20, 1.0)
        self.assertAlmostEqual(lo20, 1.0 - hi0, places=6)

        lo_mid, hi_mid = sr.wilson_ci(30, 60, 0.95)
        self.assertAlmostEqual(lo_mid + hi_mid, 1.0, places=6)

    def test_mcnemar_exact_known_values(self) -> None:
        # b=0, c=0 -> p=1
        self.assertEqual(sr.mcnemar_exact(0, 0)["p_exact"], 1.0)
        # b=2, c=0 -> 2 * (0.5^2) = 0.5
        self.assertAlmostEqual(sr.mcnemar_exact(2, 0)["p_exact"], 0.5, places=9)
        # b=6, c=0 -> 2 * (0.5^6) = 1/32 = 0.03125
        self.assertAlmostEqual(sr.mcnemar_exact(6, 0)["p_exact"], 0.03125, places=9)
        # 对称性
        self.assertAlmostEqual(
            sr.mcnemar_exact(9, 2)["p_exact"], sr.mcnemar_exact(2, 9)["p_exact"], places=9
        )

    def test_mcnemar_marginal_bounds_proves_locomo_insignificant(self) -> None:
        # 32/60 vs 30/60：即使最极端利好配对 (b=2, c=0)，精确 McNemar p 依然是 0.5
        bounds = sr.mcnemar_marginal_bounds(32, 30, 60)
        self.assertEqual(bounds["diff_count"], 2)
        self.assertEqual(bounds["min_p_b"], 2)
        self.assertEqual(bounds["min_p_c"], 0)
        self.assertAlmostEqual(bounds["min_p"], 0.5, places=9)
        self.assertGreaterEqual(bounds["max_p"], 0.7)

    def test_fisher_exact_2x2_known_value(self) -> None:
        # 经典 lady tasting tea: [[4,0],[0,4]] -> 2/70 = 0.028571...
        p = sr.fisher_exact_2x2(4, 0, 0, 4)
        self.assertAlmostEqual(p, 2 / 70, places=6)
        # 12/271 vs 1/251（smolagents 解析错误率）必须显著 < 0.01
        self.assertLess(sr.fisher_exact_2x2(12, 259, 1, 250), 0.01)

    def test_paired_bootstrap_and_raw_loader(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw_path = Path(tmp) / "fake.raw.jsonl"
            rows = []
            for i in range(10):
                rows.append({"question_id": f"q{i}", "arm": "memory", "correct": i < 8})
                rows.append({"question_id": f"q{i}", "arm": "full", "correct": i < 5})
            raw_path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
            pairs = sr.load_paired_raw(raw_path)
            self.assertEqual(len(pairs), 10)
            obs, lo, hi = sr.paired_bootstrap_ci(pairs, resamples=2000, seed=7)
            self.assertAlmostEqual(obs, 0.3, places=9)
            self.assertLessEqual(lo, obs)
            self.assertGreaterEqual(hi, obs)

    def test_sample_size_for_small_effect(self) -> None:
        # 检测 53.3% vs 50.0% 需数千题/臂
        n = sr.sample_size_two_prop(32 / 60, 30 / 60, alpha=0.05, power=0.80)
        self.assertGreater(n, 3000)
        self.assertLess(n, 4500)

    def test_analyze_real_repo_summaries(self) -> None:
        report = sr.analyze_all()
        self.assertEqual(report["mem0_arms"][1]["k"], 32)
        self.assertAlmostEqual(report["mem0_vs_full"]["mcnemar_bounds"]["min_p"], 0.5, places=9)
        self.assertLess(report["smolagents_parse"]["fisher_p"], 0.005)
        self.assertEqual(report["browser_use"]["total_k"], 80)
        md = sr.render_markdown(report)
        self.assertIn("Wilson 95% CI", md)
        self.assertIn("McNemar", md)


if __name__ == "__main__":
    unittest.main()
