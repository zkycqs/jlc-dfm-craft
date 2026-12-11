# -*- coding: utf-8 -*-
"""v0.3.0 通用任意校徽流水线、HTML 看板与原生 Stdio MCP Server 自动化测试。"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from jlc_dfm_craft.badge_crafter import craft_universal_badge
from jlc_dfm_craft.cli import main as cli_main
from jlc_dfm_craft.mcp_server import TOOLS_SPEC, handle_jsonrpc_message


def _make_sample_emblem(path: Path, color_rgb, solid_center: bool = False) -> None:
    """合成通用圆形校徽测试样本（支持紫/红/绿等任意主色与高露铜实心场景）。"""
    im = Image.new("RGBA", (600, 600), (255, 255, 255, 0))
    draw = ImageDraw.Draw(im)
    # 外双环
    draw.ellipse([30, 30, 570, 570], outline=color_rgb + (255,), width=22)
    draw.ellipse([75, 75, 525, 525], outline=color_rgb + (255,), width=10)
    if solid_center:
        # 大实心内徽章（面积 > 45%，用于验证自动触发 45° 雕花减金）
        draw.ellipse([105, 105, 495, 495], fill=color_rgb + (255,))
        draw.polygon([(300, 150), (350, 260), (460, 260), (370, 330), (405, 445), (300, 375), (195, 445), (230, 330), (140, 260), (250, 260)], fill=(255, 255, 255, 255))
    else:
        # 镂空星形校徽
        draw.polygon([(300, 140), (345, 255), (465, 255), (368, 325), (405, 445), (300, 372), (195, 445), (232, 325), (135, 255), (255, 255)], outline=color_rgb + (255,), width=18)
    im.save(path)


class TestUniversalBadgeCrafter(unittest.TestCase):
    """验证不限学校、任意配色与结构的校徽均可一键生成可免费沉金打样的完整资产。"""

    def test_purple_emblem_auto_matches_jlc_purple(self):
        with tempfile.TemporaryDirectory() as td:
            logo = Path(td) / "purple_univ.png"
            out_dir = Path(td) / "out_purple"
            _make_sample_emblem(logo, (102, 8, 116), solid_center=False)

            res = craft_universal_badge(
                str(logo), str(out_dir),
                title="紫色高校校徽测试", motto="自强不息,厚德载物", subtitle="DEMO UNIV · 1911"
            )
            self.assertEqual(res["soldermask"]["key"], "purple")
            self.assertTrue(res["gold_optimization"]["after"]["enig_free_eligible"])
            self.assertTrue(Path(res["html_report"]).exists())
            self.assertTrue(Path(res["manifest_json"]).exists())
            self.assertEqual(len(res["eda_import_layers"]), 4)

    def test_red_solid_emblem_auto_matches_red_and_hatches_under_20pct(self):
        with tempfile.TemporaryDirectory() as td:
            logo = Path(td) / "red_univ.png"
            out_dir = Path(td) / "out_red"
            _make_sample_emblem(logo, (155, 20, 25), solid_center=True)

            res = craft_universal_badge(
                str(logo), str(out_dir),
                title="朱红高校校徽测试", motto="爱国进步,民主科学", subtitle="DEMO UNIV · 1898"
            )
            self.assertEqual(res["soldermask"]["key"], "red")
            # 高露铜实心徽章应自动触发 45° 雕花减金并压入 20% 免费红线
            self.assertTrue(res["gold_optimization"]["optimized"])
            self.assertFalse(res["gold_optimization"]["before"]["enig_free_eligible"])
            self.assertTrue(res["gold_optimization"]["after"]["enig_free_eligible"])
            self.assertEqual(res["gold_optimization"]["estimated_cost_saved_cny"], 60)

    def test_cli_craft_badge_json(self):
        with tempfile.TemporaryDirectory() as td:
            logo = Path(td) / "green_club.png"
            out_dir = Path(td) / "out_green"
            _make_sample_emblem(logo, (20, 120, 60), solid_center=False)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["craft-badge", "--logo", str(logo), "--out", str(out_dir), "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["soldermask"]["key"], "green")
            self.assertTrue(Path(data["html_report"]).exists())


class TestNativeMcpServer(unittest.TestCase):
    """验证零依赖原生 Stdio MCP Server 的 JSON-RPC 2.0 协议握手与工具调用。"""

    def test_initialize_and_list_tools(self):
        r_init = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(r_init["result"]["serverInfo"]["name"], "jlc-dfm-craft")

        r_list = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = r_list["result"]["tools"]
        self.assertEqual(len(tools), len(TOOLS_SPEC))
        names = {t["name"] for t in tools}
        self.assertIn("jlc_craft_badge", names)
        self.assertIn("jlc_optimize_gold", names)
        self.assertIn("jlc_find_code_spot", names)
        self.assertIn("jlc_eda_heal_live", names)

    def test_call_audit_and_unknown_tool(self):
        real_zip = ROOT / "examples" / "ucas_badge" / "Gerber_UCAS_Badge_A1.zip"
        r_call = handle_jsonrpc_message({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "jlc_audit_gerber", "arguments": {"zip_path": str(real_zip)}}
        })
        self.assertFalse(r_call["result"]["isError"])
        payload = json.loads(r_call["result"]["content"][0]["text"])
        self.assertEqual(payload["status"], "PASS")

        r_err = handle_jsonrpc_message({
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": "non_existent_tool", "arguments": {}}
        })
        self.assertTrue(r_err["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
