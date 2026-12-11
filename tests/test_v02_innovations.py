# -*- coding: utf-8 -*-
"""v0.2.0 三大核心创新引擎单元测试：沉金雕花减金、Gerber 客编寻址、原理图制造自修复。"""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from jlc_dfm_craft import __version__
from jlc_dfm_craft.cli import main as cli_main
from jlc_dfm_craft.code_placer import find_safe_order_code_spots
from jlc_dfm_craft.eda_healer import diagnose_schematic_snapshot
from jlc_dfm_craft.gold_optimizer import optimize_enig_gold_layer


class TestGoldOptimizer(unittest.TestCase):
    """测试自适应雕花减金优化器。"""

    def _make_over_limit_png(self, path: Path) -> None:
        im = Image.new("L", (450, 525), 255)
        draw = ImageDraw.Draw(im)
        # 实心圆占整框约 48%，远超 20% 免费沉金红线
        draw.ellipse([35, 95, 415, 475], fill=0)
        im.save(path)

    def test_hatch_reduces_over_limit_below_20pct(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "over.png"
            dst = Path(td) / "fixed.png"
            cmp_png = Path(td) / "compare.png"
            self._make_over_limit_png(src)

            res = optimize_enig_gold_layer(
                str(src), str(dst), mode="hatch", target_pct=19.0, compare_image=str(cmp_png)
            )
            self.assertTrue(res["optimized"])
            self.assertFalse(res["before"]["enig_free_eligible"])
            self.assertTrue(res["after"]["enig_free_eligible"])
            self.assertLessEqual(res["after"]["enig_bbox_ratio_pct"], 19.2)
            self.assertEqual(res["estimated_cost_saved_cny"], 60)
            self.assertTrue(dst.exists())
            self.assertTrue(cmp_png.exists())

    def test_outline_mode_reduces_area(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "over.png"
            dst = Path(td) / "outline.png"
            self._make_over_limit_png(src)

            res = optimize_enig_gold_layer(str(src), str(dst), mode="outline", target_pct=18.0)
            self.assertTrue(res["optimized"])
            self.assertLessEqual(res["after"]["enig_bbox_ratio_pct"], 18.2)
            self.assertGreaterEqual(res["params"]["stroke_width_mm"], 0.20)

    def test_passthrough_when_already_eligible(self):
        real_gold = ROOT / "examples" / "ucas_badge" / "A1_1_TopGold_45x52.5mm.png"
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td) / "pass.png"
            res = optimize_enig_gold_layer(str(real_gold), str(dst), target_pct=19.0, force=False)
            self.assertFalse(res["optimized"])
            self.assertTrue(res["after"]["enig_free_eligible"])


class TestCodePlacer(unittest.TestCase):
    """测试 Gerber 背面最大内接空白区免费客编安全寻址器。"""

    def test_real_ucas_gerber_finds_centered_bottom_spot(self):
        real_zip = ROOT / "examples" / "ucas_badge" / "Gerber_UCAS_Badge_A1.zip"
        with tempfile.TemporaryDirectory() as td:
            preview = Path(td) / "spot.png"
            res = find_safe_order_code_spots(str(real_zip), preview_image=str(preview))
            self.assertEqual(res["status"], "FOUND")
            self.assertEqual(res["hole_count"], 1)
            self.assertGreaterEqual(res["found_count"], 2)
            best = res["candidates"][0]
            # Top-1 应位于中轴对称且下半部非核心区，远离顶部挂孔
            self.assertLess(abs(best["rel_x_mm"]), 1.0)
            self.assertLess(best["rel_y_mm"], 0.0)
            self.assertGreaterEqual(best["clearance_mm"], 2.0)
            self.assertTrue(preview.exists())
            self.assertIn("JLCJLCJLCJLC", res["lceda_cli_snippet"])

            # 校验 Top-K 框互相零重叠
            cands = res["candidates"]
            for i in range(len(cands)):
                for j in range(i + 1, len(cands)):
                    dx = abs(cands[i]["center_x_mm"] - cands[j]["center_x_mm"])
                    dy = abs(cands[i]["center_y_mm"] - cands[j]["center_y_mm"])
                    min_dx = (cands[i]["box_width_mm"] + cands[j]["box_width_mm"]) * 0.5
                    min_dy = (cands[i]["box_height_mm"] + cands[j]["box_height_mm"]) * 0.5
                    self.assertTrue(dx >= min_dx or dy >= min_dy)


class TestEdaHealer(unittest.TestCase):
    """测试原理图与 BOM 制造规则诊断引擎（离线快照全覆盖）。"""

    def test_detects_eol_extended_th_and_floating_pins(self):
        snapshot = {
            "project": {"uuid": "demo", "friendlyName": "Demo_Board"},
            "native_erc_passed": False,
            "components": [
                {
                    "primitiveId": "p1",
                    "designator": "SW1",
                    "name": "SS12D07VG5",
                    "part_name": "3脚拨动开关 停产",
                    "supplier_id": "C2681573",
                    "part_class": "Extended Part",
                    "footprint": "SW-TH_SS12D07VG4",
                    "description": "立式直插插件拨动开关",
                    "pins": [{"pinId": "p1-1", "number": "1", "name": "1", "connected": False, "noConnected": False}],
                },
                {
                    "primitiveId": "p2",
                    "designator": "R1",
                    "name": "RMC08055.1K1%N",
                    "part_name": "厚膜电阻 5.1kΩ 0805",
                    "supplier_id": "C269748",
                    "part_class": "Extended Part",
                    "footprint": "0805",
                    "description": "0805 5.1K",
                    "pins": [
                        {"pinId": "p2-1", "number": "1", "name": "1", "connected": True, "noConnected": False},
                        {"pinId": "p2-2", "number": "2", "name": "2", "connected": True, "noConnected": False},
                    ],
                },
                {
                    "primitiveId": "p3",
                    "designator": "U2",
                    "name": "NE555P",
                    "part_name": "NE555",
                    "supplier_id": "C46749",
                    "part_class": "Basic Part",
                    "footprint": "SOP-8",
                    "description": "Timer",
                    "pins": [
                        {"pinId": "p3-7", "number": "7", "name": "DISCH", "connected": False, "noConnected": False},
                        {"pinId": "p3-8", "number": "8", "name": "VCC", "connected": False, "noConnected": False},
                    ],
                },
            ],
        }
        rep = diagnose_schematic_snapshot(snapshot, badge_mode=True)
        rules = {i["rule"] for i in rep["issues"]}
        self.assertEqual(rep["status"], "FAIL")
        self.assertIn("EOL_PART", rules)
        self.assertIn("TH_PIERCE_FRONT", rules)
        self.assertIn("EXTENDED_PASSIVE_COST", rules)
        self.assertIn("UNMARKED_NC_PIN", rules)
        self.assertIn("CRITICAL_FLOATING_PIN", rules)
        self.assertEqual(rep["estimated_smt_savings_cny"], 18.0)

        # 关键引脚 VCC 绝对不能出现在自动标 NC 列表里
        nc_pin_names = {fx["pinName"] for fx in rep["auto_fixes"] if fx["action"] == "set_no_connect"}
        self.assertIn("DISCH", nc_pin_names)
        self.assertNotIn("VCC", nc_pin_names)

        # 扩展库 5.1k 电阻应生成原位替换为 C27834 基础库的自修复动作
        replaces = [fx for fx in rep["auto_fixes"] if fx["action"] == "replace_component"]
        self.assertEqual(len(replaces), 1)
        self.assertEqual(replaces[0]["to_lcsc_id"], "C27834")


class TestV02Cli(unittest.TestCase):
    """测试 v0.2.0 新增的 3 个 CLI 子命令。"""

    def test_version_bumped(self):
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")

    def test_cli_find_code_spot_and_eda_heal_snapshot(self):
        real_zip = ROOT / "examples" / "ucas_badge" / "Gerber_UCAS_Badge_A1.zip"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["find-code-spot", "--zip", str(real_zip), "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["status"], "FOUND")

        with tempfile.TemporaryDirectory() as td:
            snap_file = Path(td) / "snap.json"
            snap_file.write_text(json.dumps({"project": {"friendlyName": "Clean"}, "components": []}), encoding="utf-8")
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cli_main(["eda-heal", "--snapshot", str(snap_file), "--json"])
            self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(buf2.getvalue())["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
