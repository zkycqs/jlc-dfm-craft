# -*- coding: utf-8 -*-
"""v0.6 单元测试：WebGL 3D PCB 物理仿真器 (`preview_3d.py`) 与 4 层免费物理浮雕模式。"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from jlc_dfm_craft.mcp_server import handle_jsonrpc_message
from jlc_dfm_craft.preview_3d import generate_interactive_3d_preview


class TestPreview3DEngine(unittest.TestCase):
    """验证交互式 3D PCB 仿真 HTML 生成、4 层浮雕拆解与 11 工具 MCP 暴露。"""

    def test_generate_standard_3d_preview_html(self):
        src_png = ROOT / "examples" / "ucas_badge" / "A1_1_TopGold_45x52.5mm.png"
        with tempfile.TemporaryDirectory(prefix="test_3d_") as tmpdir:
            out_html = Path(tmpdir) / "ucas_3d.html"
            res = generate_interactive_3d_preview(
                top_gold_png=str(src_png),
                out_html=str(out_html),
                soldermask="blue",
                ear_radius_mm=3.8,
                relief_mode=False,
            )
            self.assertTrue(out_html.exists())
            self.assertGreater(res["html_bytes"], 30000)
            self.assertTrue(res["enig_free_eligible"])
            self.assertEqual(res["relief_copper_pct"], 0.0)
            txt = out_html.read_text(encoding="utf-8")
            self.assertIn("ExtrudeGeometry", txt)
            self.assertIn("setExplode", txt)

    def test_relief_mode_reduces_gold_and_adds_covered_copper_relief(self):
        src_png = ROOT / "examples" / "ucas_badge" / "A1_1_TopGold_45x52.5mm.png"
        with tempfile.TemporaryDirectory(prefix="test_3d_rel_") as tmpdir:
            out_html = Path(tmpdir) / "ucas_3d_relief.html"
            res = generate_interactive_3d_preview(
                top_gold_png=str(src_png),
                out_html=str(out_html),
                soldermask="blue",
                ear_radius_mm=3.8,
                relief_mode=True,
            )
            self.assertTrue(res["relief_mode"])
            self.assertTrue(res["enig_free_eligible"])
            self.assertLess(res["gold_ratio_pct"], 12.0)
            self.assertGreater(res["relief_copper_pct"], 5.0)

    def test_deluxe_style_stays_safely_under_20pct_free_limit(self):
        src_png = ROOT / "examples" / "ucas_badge" / "A1_1_TopGold_45x52.5mm.png"
        with tempfile.TemporaryDirectory(prefix="test_3d_dlx_") as tmpdir:
            out_html = Path(tmpdir) / "ucas_deluxe.html"
            res = generate_interactive_3d_preview(
                top_gold_png=str(src_png),
                out_html=str(out_html),
                soldermask="blue",
                ear_radius_mm=3.8,
                style="deluxe",
            )
            self.assertEqual(res["style"], "deluxe")
            self.assertTrue(res["enig_free_eligible"])
            self.assertLessEqual(res["gold_ratio_pct"], 19.5)
            self.assertGreater(res["top_silk_pct"], 0.05)

    def test_mcp_exposes_11_tools_including_preview_3d(self):
        resp = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 11, "method": "tools/list", "params": {}})
        names = {t["name"] for t in resp["result"]["tools"]}
        self.assertGreaterEqual(len(names), 11)
        self.assertIn("jlc_preview_3d", names)


if __name__ == "__main__":
    unittest.main()
