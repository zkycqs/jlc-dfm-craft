"""jlc-dfm-craft 全量单元测试（unittest）。

覆盖板框生成、图片对齐、二值化、Gerber 体检、电路规划与 CLI 调用，
并对 examples 内的真实 UCAS 校徽 Gerber 包做拆包断言。
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from jlc_dfm_craft import __version__  # noqa: E402
from jlc_dfm_craft.circuit_planner import (  # noqa: E402
    nearest_e24,
    plan_led_backlight_circuit,
)
from jlc_dfm_craft.cli import main as cli_main  # noqa: E402
from jlc_dfm_craft.gerber_audit import (  # noqa: E402
    audit_gerber_zip,
    format_markdown_report,
)
from jlc_dfm_craft.layer_craft import (  # noqa: E402
    binarize_for_eda,
    compute_tight_alignment,
)
from jlc_dfm_craft.outline_gen import generate_badge_outline  # noqa: E402
from PIL import Image  # noqa: E402

REAL_ZIP = ROOT / "examples" / "ucas_badge" / "Gerber_UCAS_Badge_A1.zip"


class TestOutlineGen(unittest.TestCase):
    """板框生成器的几何与 DXF 输出测试。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="jlc_outline_")
        cls.dxf = os.path.join(cls.tmp, "badge.dxf")
        cls.result = generate_badge_outline(cls.dxf)

    def test_dimensions(self) -> None:
        self.assertAlmostEqual(self.result["width_mm"], 45.0, places=5)
        self.assertAlmostEqual(self.result["height_mm"], 52.5, places=5)
        self.assertAlmostEqual(self.result["bbox_area_mm2"], 45.0 * 52.5, places=3)

    def test_area_is_plausible(self) -> None:
        self.assertGreater(self.result["board_area_mm2"], 0.65 * self.result["bbox_area_mm2"])
        self.assertLess(self.result["board_area_mm2"], self.result["bbox_area_mm2"])

    def test_single_closed_loop(self) -> None:
        self.assertEqual(self.result["closure_error_mm"], 0.0)
        self.assertGreater(self.result["vertex_count"], 1000)

    def test_npth_hole_reported_not_cut(self) -> None:
        hole = self.result["npth_hole_mm"]
        self.assertAlmostEqual(hole["x"], 0.0)
        self.assertAlmostEqual(hole["y"], 25.0)
        self.assertAlmostEqual(hole["diameter_mm"], 3.5)

    def test_dxf_structure(self) -> None:
        text = Path(self.dxf).read_text(encoding="utf-8")
        self.assertTrue(text.startswith("0\nSECTION"))
        self.assertIn("$INSUNITS", text)
        self.assertIn("BoardOutLine", text)
        self.assertIn("LWPOLYLINE", text)
        self.assertTrue(text.rstrip().endswith("EOF"))
        # 组码 90 的顶点数与返回值一致
        count = int(re.search(r"\n 90\n (\d+)\n", text).group(1)) if "\n 90\n" in text else None
        if count is None:
            m = re.search(r"90\n(\d+)\n", text)
            count = int(m.group(1)) if m else -1
        self.assertEqual(count, self.result["vertex_count"])

    def test_invalid_parameters(self) -> None:
        with self.assertRaises(ValueError):
            generate_badge_outline(os.path.join(self.tmp, "bad.dxf"), diameter_mm=0)
        with self.assertRaises(ValueError):
            generate_badge_outline(os.path.join(self.tmp, "bad2.dxf"), ear_offset_y_mm=10)


class TestLayerCraft(unittest.TestCase):
    """图片紧包围盒与二值化测试。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="jlc_layer_")
        # 450x525 像素，10px = 1mm；黑色图形占 (100,120)-(350,400)
        img = Image.new("L", (450, 525), 255)
        for x in range(100, 350):
            for y in range(120, 400):
                img.putpixel((x, y), 0)
        cls.png = os.path.join(cls.tmp, "logo.png")
        img.save(cls.png, dpi=(300, 300))

        cls.hi = os.path.join(cls.tmp, "logo_hi.png")
        hi = img.resize((900, 1050), Image.Resampling.NEAREST)
        hi.save(cls.hi, dpi=(600, 600))

    def test_tight_bbox_mm(self) -> None:
        out = compute_tight_alignment(self.png, 45.0, 52.5)
        self.assertAlmostEqual(out["tight_width_mm"], 25.0, places=2)
        self.assertAlmostEqual(out["tight_height_mm"], 28.0, places=2)

    def test_alignment_origins(self) -> None:
        out = compute_tight_alignment(self.png, 45.0, 52.5)
        self.assertAlmostEqual(out["top_layer_start_x"], -12.5, places=2)
        self.assertAlmostEqual(out["top_layer_start_y"], 18.0, places=2)
        self.assertAlmostEqual(out["bottom_layer_start_x"], -2.5, places=2)
        self.assertAlmostEqual(out["bottom_layer_start_y"], 18.0, places=2)

    def test_ink_ratio(self) -> None:
        out = compute_tight_alignment(self.png, 45.0, 52.5)
        self.assertAlmostEqual(out["ink_area_mm2"], 250 * 280 / 100.0, places=1)
        self.assertAlmostEqual(
            out["enig_bbox_ratio_pct"], 250 * 280 / 100.0 / (45 * 52.5) * 100, places=2
        )
        self.assertFalse(out["enig_free_eligible"])

    def test_binarize(self) -> None:
        dst = os.path.join(self.tmp, "out.png")
        out = binarize_for_eda(self.hi, dst, target_dpi=305)
        self.assertEqual(out["pixel_width"], 540)
        self.assertEqual(out["pixel_height"], 630)
        self.assertEqual(out["file_bytes"], os.path.getsize(dst))
        with Image.open(dst) as im:
            self.assertEqual(im.size, (540, 630))
            values = {v for v in im.convert("L").getdata()}
            self.assertEqual(values, {0, 255})
        self.assertIn("alignment", out)
        self.assertAlmostEqual(out["alignment"]["tight_width_mm"], 25.0, places=1)

    def test_binarize_threshold(self) -> None:
        dst = os.path.join(self.tmp, "out2.png")
        out = binarize_for_eda(self.hi, dst, target_dpi=200, threshold=200)
        self.assertEqual(out["target_dpi"], 200)
        self.assertGreater(out["pixel_width"], 0)


def _make_clean_gerber_zip(path: str) -> None:
    """构造一个图层齐全、板框闭合的最小 Gerber 压缩包。"""
    layers = {
        "Gerber_TopLayer.GTL": (
            "%FSLAX45Y45*%\n%MOMM*%\nG01X0Y0D02*\nG01X450000Y0D01*\n"
            "G01X450000Y525000D01*\nG01X0Y525000D01*\nG01X0Y0D01*\nM02*\n"
        ),
        "Gerber_TopSolderMaskLayer.GTS": "%FSLAX45Y45*%\n%MOMM*%\nG01X0Y0D02*\nM02*\n",
        "Gerber_TopSilkscreenLayer.GTO": "%FSLAX45Y45*%\n%MOMM*%\nG01X0Y0D02*\nM02*\n",
        "Gerber_BottomSilkscreenLayer.GBO": "%FSLAX45Y45*%\n%MOMM*%\nG01X0Y0D02*\nM02*\n",
        "Gerber_BoardOutlineLayer.GKO": (
            "%FSLAX45Y45*%\n%MOMM*%\nG01X0Y0D02*\nG01X450000Y0D01*\n"
            "G01X450000Y525000D01*\nG01X0Y525000D01*\nG01X0Y0D01*\nM02*\n"
        ),
        "Drill_NPTH_Through.DRL": (
            ";TYPE=NON_PLATED\nM48\nMETRIC,LZ,0000.00000\nT01C3.50000\n%\n"
            "G05\nG90\nT01\nX0Y0\nM30\n"
        ),
    }
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in layers.items():
            zf.writestr(name, text)


class TestGerberAudit(unittest.TestCase):
    """Gerber 拆包体检测试。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="jlc_gerber_")
        cls.clean_zip = os.path.join(cls.tmp, "clean.zip")
        _make_clean_gerber_zip(cls.clean_zip)

    def test_clean_zip_passes(self) -> None:
        result = audit_gerber_zip(self.clean_zip)
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["free_coupon_eligible"])
        self.assertEqual(result["missing_layers"], [])
        self.assertTrue(result["outline"]["closed"])
        self.assertLessEqual(result["outline"]["closure_error_mm"], 0.001)
        self.assertEqual(result["drill"]["hole_count"], 1)
        self.assertEqual(result["drill"]["diameters_mm"], [3.5])

    def test_missing_layer_detected(self) -> None:
        bad = os.path.join(self.tmp, "missing.zip")
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("Gerber_TopLayer.GTL", "G01X0Y0D02*\nM02*\n")
        result = audit_gerber_zip(bad)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("GKO", result["missing_layers"])
        codes = {i["code"] for i in result["issues"]}
        self.assertIn("MISSING_LAYER", codes)

    def test_unterminated_file_detected(self) -> None:
        bad = os.path.join(self.tmp, "unterminated.zip")
        _make_clean_gerber_zip(bad)
        # 重写一个缺少 M02 的 GTO
        import shutil

        tmp_unz = os.path.join(self.tmp, "rewrite.zip")
        with zipfile.ZipFile(bad) as src, zipfile.ZipFile(tmp_unz, "w") as dst:
            for item in src.infolist():
                data = src.read(item.filename)
                if item.filename.endswith(".GTO"):
                    data = b"%FSLAX45Y45*%\nG01X0Y0D02*\n"
                dst.writestr(item.filename, data)
        shutil.move(tmp_unz, bad)
        result = audit_gerber_zip(bad)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("UNTERMINATED_FILE", {i["code"] for i in result["issues"]})

    @unittest.skipUnless(REAL_ZIP.exists(), "真实校徽 Gerber 包不存在")
    def test_real_ucas_zip(self) -> None:
        result = audit_gerber_zip(str(REAL_ZIP))
        # 必需图层齐全
        for ext in ("GTL", "GTS", "GTO", "GBO", "GKO", "DRL"):
            self.assertIn(ext, result["layers"])
            self.assertTrue(result["layers"][ext]["terminated"])

        # 钻孔数据：单孔 3.5mm，坐标与挂耳中心一致
        drill = result["drill"]
        self.assertEqual(drill["hole_count"], 1)
        self.assertEqual(drill["diameters_mm"], [3.5])
        hole = drill["holes"][0]
        self.assertAlmostEqual(hole["x"], 6.096, places=3)
        self.assertAlmostEqual(hole["y"], -3.515, places=3)
        self.assertEqual(drill["plating_type"], "NPTH")

        # 该包板框为 4 段圆弧分段绘制，端点重合，应判定为闭合
        outline = result["outline"]
        self.assertTrue(outline["closed"])
        self.assertLessEqual(outline["closure_error_mm"], 0.001)
        self.assertAlmostEqual(outline["width_mm"], 45.0, places=2)
        self.assertAlmostEqual(outline["height_mm"], 52.5, places=2)
        self.assertEqual(result["status"], "PASS")
        codes = {i["code"] for i in result["issues"]}
        self.assertNotIn("OUTLINE_OPEN", codes)
        self.assertTrue(result["free_coupon_eligible"])
        self.assertTrue(result["recommendations"])

    @unittest.skipUnless(REAL_ZIP.exists(), "真实校徽 Gerber 包不存在")
    def test_markdown_report(self) -> None:
        result = audit_gerber_zip(str(REAL_ZIP))
        md = format_markdown_report(result)
        self.assertIn("# Gerber 制造就绪体检报告", md)
        self.assertIn("## 板框 (GKO)", md)
        self.assertIn("## 钻孔 (DRL)", md)
        self.assertIn("PASS", md)
        self.assertIn("免费打样资格", md)


class TestCircuitPlanner(unittest.TestCase):
    """LED 背光电路与布局测试。"""

    def test_e24_rounding(self) -> None:
        self.assertEqual(nearest_e24(11.11), 11.0)
        self.assertEqual(nearest_e24(33.5), 33.0)
        self.assertEqual(nearest_e24(1000.0), 1000.0)

    def test_default_plan(self) -> None:
        plan = plan_led_backlight_circuit()
        self.assertEqual(plan["resistor_package"], "0805")
        self.assertAlmostEqual(plan["resistor_ohm_theoretical"], 11.111, places=2)
        self.assertEqual(plan["resistor_ohm_e24"], 11.0)
        self.assertAlmostEqual(plan["actual_current_ma"], 18.182, places=2)
        self.assertAlmostEqual(plan["runtime_hours"], 12.1, places=1)
        self.assertEqual(len(plan["components"]), 6)
        for comp in plan["components"]:
            self.assertEqual(comp["layer"], "BottomLayer")
            self.assertLessEqual(abs(comp["x_mm"]), 22.5)
            self.assertLessEqual(abs(comp["y_mm"]), 22.5)

    def test_led_angles(self) -> None:
        plan = plan_led_backlight_circuit()
        leds = [c for c in plan["components"] if c["ref"].startswith("LED")]
        self.assertEqual(len(leds), 3)
        angles = sorted(
            round((__import__("math").degrees(__import__("math").atan2(c["y_mm"], c["x_mm"]))) % 360)
            for c in leds
        )
        for got, want in zip(angles, [90, 210, 330]):
            self.assertLessEqual(abs(got - want), 1)

    def test_invalid_voltage(self) -> None:
        with self.assertRaises(ValueError):
            plan_led_backlight_circuit(vbat_v=2.5, led_vf_v=2.8)


class TestCli(unittest.TestCase):
    """CLI 子命令与 JSON 输出测试。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="jlc_cli_")
        cls.dxf = os.path.join(cls.tmp, "cli.dxf")
        cls.png = os.path.join(cls.tmp, "cli.png")
        img = Image.new("L", (300, 350), 255)
        for x in range(50, 250):
            for y in range(40, 310):
                img.putpixel((x, y), 0)
        img.save(cls.png)
        cls.out_png = os.path.join(cls.tmp, "cli_bin.png")

    def _run(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(io.StringIO()):
            code = cli_main(argv)
        return code, buf.getvalue()

    def test_version_constant(self) -> None:
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")

    def test_outline_json(self) -> None:
        code, out = self._run(["outline", "--out", self.dxf, "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["width_mm"], 45.0)
        self.assertTrue(os.path.exists(self.dxf))

    def test_align_json(self) -> None:
        code, out = self._run(["align", "--image", self.png, "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertIn("tight_width_mm", data)
        self.assertIn("bottom_layer_start_x", data)

    def test_binarize_json(self) -> None:
        code, out = self._run(
            ["binarize", "--src", self.png, "--dst", self.out_png, "--json"]
        )
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertTrue(os.path.exists(data["output_path"]))

    def test_audit_json(self) -> None:
        clean = os.path.join(self.tmp, "clean.zip")
        _make_clean_gerber_zip(clean)
        code, out = self._run(["audit", "--zip", clean, "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["status"], "PASS")

    def test_audit_markdown(self) -> None:
        clean = os.path.join(self.tmp, "clean2.zip")
        _make_clean_gerber_zip(clean)
        code, out = self._run(["audit", "--zip", clean, "--format", "md"])
        self.assertEqual(code, 0)
        self.assertIn("# Gerber 制造就绪体检报告", out)

    def test_plan_led_json(self) -> None:
        code, out = self._run(["plan-led", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["resistor_ohm_e24"], 11.0)

    def test_error_exit_code(self) -> None:
        code, _ = self._run(["align", "--image", os.path.join(self.tmp, "nope.png")])
        self.assertEqual(code, 1)

    def test_module_execution(self) -> None:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.run(
            [sys.executable, "-m", "jlc_dfm_craft.cli", "plan-led", "--json"],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["led_count"], 3)


if __name__ == "__main__":
    unittest.main()
