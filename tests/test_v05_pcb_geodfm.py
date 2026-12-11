# -*- coding: utf-8 -*-
"""v0.5 单元测试：PCB 自动落图蓝图（pcb_builder）与几何级真 DFM 引擎（geo_dfm）。"""

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from jlc_dfm_craft.geo_dfm import run_geometry_dfm
from jlc_dfm_craft.mcp_server import handle_jsonrpc_message
from jlc_dfm_craft.pcb_builder import build_pcb_blueprint


def _make_adversarial_controller_zip(dst_zip: Path) -> Path:
    """构造一块 50×40mm 通用硬件控制板 Gerber，故意埋入 5 类真实工厂退单几何违规。"""
    # 坐标格式：FSLAX45Y45（单位 mm，乘 100000）
    gko = (
        "%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.10000*%\nD10*\n"
        "X0Y0D02*\nX5000000Y0D01*\nX5000000Y4000000D01*\nX0Y4000000D01*\nX0Y0D01*\nM02*\n"
    )
    # GTL：1) 走线宽 0.06mm（违反 MIN_TRACE_WIDTH < 0.10mm）；
    #      2) 在右边缘 x=49.95mm 铺铜走线（违反 COPPER_TO_EDGE_CLEARANCE < 0.25mm）
    gtl = (
        "%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.06000*%\n%ADD11R,2.00000X2.00000*%\n"
        "D10*\nX4995000Y1000000D02*\nX4995000Y3000000D01*\n"
        "D11*\nX2500000Y2000000D03*\nM02*\n"
    )
    # GTS：焊盘开窗在 (25, 20)mm
    gts = (
        "%FSLAX45Y45*%\n%MOMM*%\n%ADD11R,2.20000X2.20000*%\n"
        "D11*\nX2500000Y2000000D03*\nM02*\n"
    )
    # GTO：丝印直接横穿 (25, 20)mm 焊盘开窗（违反 SILKSCREEN_ON_OPENING）
    gto = (
        "%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.20000*%\n"
        "D10*\nX2300000Y2000000D02*\nX2700000Y2000000D01*\nM02*\n"
    )
    # DRL：T01=1.0mm 孔贴近左下板边 (0.6, 5.0) 边缘距仅 0.10mm（违反 HOLE_TO_EDGE_CLEARANCE）
    #      T02=0.12mm 微孔低于机械钻孔物理极限 0.15mm（违反 MIN_DRILL_DIAMETER）
    drl = (
        "M48\nMETRIC,TZ\nT01C1.000\nT02C0.120\n%\n"
        "T01\nX0.600Y5.000\n"
        "T02\nX15.000Y20.000\nM30\n"
    )
    dst_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dst_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Gerber_BoardOutlineLayer.GKO", gko)
        zf.writestr("Gerber_TopLayer.GTL", gtl)
        zf.writestr("Gerber_TopSolderMaskLayer.GTS", gts)
        zf.writestr("Gerber_TopSilkscreenLayer.GTO", gto)
        zf.writestr("Drill_PTH_Through.DRL", drl)
    return dst_zip


class TestPcbBuilderBlueprint(unittest.TestCase):
    """验证 PCB 自动落图蓝图生成与坐标闭合性。"""

    def test_blueprint_geometry_and_texts(self):
        bp = build_pcb_blueprint(project_name="UnitTest_PCB", diameter_mm=45.0)
        self.assertEqual(bp["board_size_mm"]["width_mm"], 45.0)
        self.assertEqual(bp["board_size_mm"]["height_mm"], 52.5)
        self.assertGreater(bp["outline_vertex_count"], 80)
        # 首尾闭合校验
        self.assertEqual(bp["outline_mil"][0], bp["outline_mil"][-1])
        self.assertEqual(bp["npth_hole"]["diameter_mm"], 3.5)
        roles = {t["role"] for t in bp["bottom_texts"]}
        self.assertIn("jlc_order_code_placeholder", roles)


class TestGeometryDfmEngine(unittest.TestCase):
    """验证几何级真 DFM 对真机正常板 PASS 与故意埋雷通用板 FAIL 的精准判定。"""

    def test_auto_built_live_pcb_gerber_passes_geo_dfm(self):
        live_zip = ROOT / "examples" / "auto_pcb_demo" / "JLC_DFM_AutoPCB_Demo_Gerber.zip"
        self.assertTrue(live_zip.exists(), "真机导出 Gerber 样本应存在")
        res = run_geometry_dfm(str(live_zip))
        self.assertEqual(res["status"], "PASS")
        self.assertEqual(res["fail_count"], 0)
        self.assertEqual(res["warn_count"], 0)
        self.assertGreaterEqual(res["metrics"]["min_trace_width_mm"], 0.10)

    def test_adversarial_controller_board_catches_all_five_rules_and_annotates(self):
        with tempfile.TemporaryDirectory(prefix="test_geodfm_") as tmpdir:
            tmp = Path(tmpdir)
            bad_zip = _make_adversarial_controller_zip(tmp / "bad_ctrl.zip")
            hot_png = tmp / "hotspots.png"
            res = run_geometry_dfm(str(bad_zip), annotate_image=str(hot_png))
            self.assertEqual(res["status"], "FAIL")
            rules = {v["rule"] for v in res["violations"]}
            expected = {
                "MIN_DRILL_DIAMETER",
                "HOLE_TO_EDGE_CLEARANCE",
                "COPPER_TO_EDGE_CLEARANCE",
                "SILKSCREEN_ON_OPENING",
                "MIN_TRACE_WIDTH",
            }
            self.assertTrue(expected.issubset(rules), f"漏检规则: {expected - rules}")
            self.assertTrue(hot_png.exists())
            self.assertGreater(hot_png.stat().st_size, 5000)

    def test_mcp_exposes_10_tools_including_pcb_and_geodfm(self):
        resp = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 10, "method": "tools/list", "params": {}})
        names = {t["name"] for t in resp["result"]["tools"]}
        self.assertGreaterEqual(len(names), 10)
        self.assertIn("jlc_pcb_build_live", names)
        self.assertIn("jlc_geo_dfm", names)


if __name__ == "__main__":
    unittest.main()
