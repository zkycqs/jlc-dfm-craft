# -*- coding: utf-8 -*-
"""v0.4 单元测试：多模型评测套件（benchmark.py）与大连海事大学跨校真实校徽案例。"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from jlc_dfm_craft.badge_crafter import craft_universal_badge
from jlc_dfm_craft.benchmark import _extract_json_block, format_benchmark_markdown


class TestBenchmarkModule(unittest.TestCase):
    """验证 benchmark.py 的 JSON 提取、厂商去重计数与 Markdown 报告渲染。"""

    def test_extract_json_block_from_fenced_code(self):
        text = '前置日志\n```json\n{"e2e_passed": 11, "e2e_failed": 0, "all_passed": true}\n```\n结束'
        obj = _extract_json_block(text)
        self.assertIsNotNone(obj)
        self.assertEqual(obj["e2e_passed"], 11)
        self.assertTrue(obj["all_passed"])

    def test_extract_json_block_fallback_braces(self):
        text = '执行完成，结论如下：{"unit_passed": 45, "unit_failed": 0, "all_passed": true}'
        obj = _extract_json_block(text)
        self.assertIsNotNone(obj)
        self.assertEqual(obj["unit_passed"], 45)

    def test_extract_json_block_invalid_returns_none(self):
        self.assertIsNone(_extract_json_block("无 JSON 输出"))
        self.assertIsNone(_extract_json_block(""))

    def test_format_markdown_deduplicates_vendors(self):
        mock_results = [
            {
                "vendor": "Google", "model": "Gemini-4", "host": "Antigravity",
                "command": "cmd1", "e2e_passed": 11, "e2e_failed": 0,
                "unit_passed": 45, "unit_failed": 0, "duration_s": 5.2,
                "passed": True, "summary": "OK",
            },
            {
                "vendor": "DeepSeek", "model": "deepseek-v4.1-flash", "host": "CodeBuddy CLI",
                "command": "cmd2", "e2e_passed": 11, "e2e_failed": 0,
                "unit_passed": 45, "unit_failed": 0, "duration_s": 12.0,
                "passed": True, "summary": "OK",
            },
            {
                "vendor": "DeepSeek", "model": "deepseek-other", "host": "CodeBuddy CLI",
                "command": "cmd3", "e2e_passed": 11, "e2e_failed": 0,
                "unit_passed": 45, "unit_failed": 0, "duration_s": 10.0,
                "passed": True, "summary": "同厂商重复不重复计数",
            },
            {
                "vendor": "MockFail", "model": "fail-1", "host": "Test",
                "command": "cmd4", "e2e_passed": 0, "e2e_failed": 1,
                "unit_passed": 0, "unit_failed": 1, "duration_s": 3.0,
                "passed": False, "summary": "失败不计入",
            },
        ]
        md = format_benchmark_markdown(mock_results, version="0.4.0")
        self.assertIn("**`2` 家**", md)
        self.assertIn("`jlc-dfm-craft v0.4.0`", md)
        self.assertIn("✅ 通过", md)
        self.assertIn("❌ 未通过", md)


class TestDMUCrossSchoolBadge(unittest.TestCase):
    """验证大连海事大学（DMU）真实校徽的跨校通用生成与自动雕花减金闭环。"""

    def test_dmu_badge_auto_blue_and_gold_reduction(self):
        dmu_logo = ROOT / "examples" / "dmu_badge" / "dmu_logo.png"
        self.assertTrue(dmu_logo.exists(), "DMU 校徽素材应已收录至 examples/dmu_badge/dmu_logo.png")
        with tempfile.TemporaryDirectory(prefix="test_dmu_") as tmpdir:
            res = craft_universal_badge(
                logo_path=str(dmu_logo),
                out_dir=tmpdir,
                title="大连海事大学 PCB 校徽挂件",
                motto="学汇百川,德济四海",
                subtitle="DMU · 1909",
                soldermask="auto",
                gold_mode="hatch",
                target_gold_pct=19.0,
            )
            self.assertEqual(res["soldermask"]["key"], "blue")
            self.assertGreater(res["gold_optimization"]["before"]["enig_bbox_ratio_pct"], 25.0)
            self.assertLessEqual(res["gold_optimization"]["after"]["enig_bbox_ratio_pct"], 20.0)
            self.assertTrue(res["gold_optimization"]["after"]["enig_free_eligible"])
            self.assertGreaterEqual(res["gold_optimization"]["estimated_cost_saved_cny"], 60)
            self.assertTrue(Path(res["html_report"]).exists())


if __name__ == "__main__":
    unittest.main()
