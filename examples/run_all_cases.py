# -*- coding: utf-8 -*-
"""
JLC-DFM Craft 一键端到端测试案例集（3 个正常场景 + 3 个异常拦截场景）
用于评审复现与多模型厂商同任务兼容性实测。
"""

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ENV = os.environ.copy()
ENV["PYTHONPATH"] = str(ROOT / "src")


def run_cli(args):
    """以子进程方式调用 jlc-dfm CLI，返回 (退出码, stdout, stderr)。"""
    proc = subprocess.run(
        [sys.executable, "-m", "jlc_dfm_craft.cli", *args],
        cwd=str(ROOT),
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def main():
    summary = {"passed": 0, "failed": 0, "cases": []}

    def record(case_id, name, ok, detail):
        summary["passed" if ok else "failed"] += 1
        summary["cases"].append({
            "id": case_id,
            "name": name,
            "ok": ok,
            "detail": detail,
        })

    with tempfile.TemporaryDirectory(prefix="jlc_dfm_cases_") as tmpdir:
        tmp = Path(tmpdir)

        # ---------------- 正常案例 1：45mm 异形板框闭合 DXF + 305 DPI 二值化对齐 + 沉金占比精算 ----------------
        dxf_out = tmp / "01_BoardOutLine_Closed.dxf"
        rc1, out1, err1 = run_cli(["outline", "--out", str(dxf_out), "--diameter", "45", "--json"])
        d1 = json.loads(out1) if rc1 == 0 else {"error": err1}

        lite_png = tmp / "A1_TopGold_Lite.png"
        src_png = ROOT / "examples" / "ucas_badge" / "A1_1_TopGold_45x52.5mm.png"
        rc2, out2, err2 = run_cli(["binarize", "--src", str(src_png), "--dst", str(lite_png), "--dpi", "305", "--json"])
        d2 = json.loads(out2) if rc2 == 0 else {"error": err2}

        ok_c1 = (
            rc1 == 0
            and rc2 == 0
            and d1.get("closure_error_mm") == 0.0
            and d1.get("npth_hole_mm", {}).get("diameter_mm") == 3.5
            and d2.get("alignment", {}).get("enig_free_eligible") is True
        )
        record("CASE-1", "正常场景：45mm 异形闭合 DXF 生成 + 305 DPI 二值化与沉金占比精算", ok_c1, {
            "closure_error_mm": d1.get("closure_error_mm"),
            "npth_hole_mm": d1.get("npth_hole_mm"),
            "enig_bbox_ratio_pct": d2.get("alignment", {}).get("enig_bbox_ratio_pct"),
            "enig_free_eligible": d2.get("alignment", {}).get("enig_free_eligible"),
        })

        # ---------------- 正常案例 2：真实嘉立创下单 Gerber 包拆包 DFM 体检 ----------------
        real_zip = ROOT / "examples" / "ucas_badge" / "Gerber_UCAS_Badge_A1.zip"
        rc3, out3, err3 = run_cli(["audit", "--zip", str(real_zip), "--json"])
        d3 = json.loads(out3) if rc3 == 0 else {"error": err3}
        ok_c2 = (
            rc3 == 0
            and d3.get("status") == "PASS"
            and d3.get("free_coupon_eligible") is True
            and d3.get("drill", {}).get("hole_count") == 1
        )
        record("CASE-2", "正常场景：真实 UCAS 校徽 Gerber 包 DFM 全量体检", ok_c2, {
            "status": d3.get("status"),
            "free_coupon_eligible": d3.get("free_coupon_eligible"),
            "outline_size_mm": [d3.get("outline", {}).get("width_mm"), d3.get("outline", {}).get("height_mm")],
            "drill_holes": d3.get("drill", {}).get("hole_count"),
        })

        # ---------------- 正常案例 3：背面手焊透光 LED 电路规划与底层坐标生成 ----------------
        rc4, out4, err4 = run_cli(["plan-led", "--vbat", "3.0", "--vf", "2.8", "--count", "3", "--json"])
        d4 = json.loads(out4) if rc4 == 0 else {"error": err4}
        comps = d4.get("components", [])
        all_bottom = len(comps) >= 6 and all(p.get("layer") == "BottomLayer" for p in comps)
        ok_c3 = rc4 == 0 and all_bottom and d4.get("resistor_ohm_e24", 0) > 0
        record("CASE-3", "正常场景：CR2032 + 3×LED 背面手焊透光电路规划", ok_c3, {
            "resistor_ohm_e24": d4.get("resistor_ohm_e24"),
            "total_current_ma": d4.get("total_current_ma"),
            "runtime_hours": d4.get("runtime_hours"),
            "component_count": len(comps),
            "all_bottom_layer": all_bottom,
        })

        # ---------------- 异常案例 4：超 20% 沉金面积图层自动预警 ----------------
        over_gold = tmp / "over_gold.png"
        img = Image.new("L", (450, 525), 255)
        draw = ImageDraw.Draw(img)
        draw.rectangle([50, 50, 400, 475], fill=0)  # 覆盖约 63% 面积，远超 20%
        img.save(over_gold)
        rc5, out5, err5 = run_cli(["align", "--image", str(over_gold), "--width", "45", "--height", "52.5", "--json"])
        d5 = json.loads(out5) if rc5 == 0 else {"error": err5}
        ok_c4 = rc5 == 0 and d5.get("enig_free_eligible") is False and d5.get("enig_bbox_ratio_pct", 0) > 20.0
        record("CASE-4-ERR", "异常场景：超 20% 免费沉金面积红线精准拦截预警", ok_c4, {
            "enig_bbox_ratio_pct": d5.get("enig_bbox_ratio_pct"),
            "enig_free_eligible": d5.get("enig_free_eligible"),
        })

        # ---------------- 异常案例 5：缺失图层 + 未以 M02* 结束的残缺 Gerber 包拦截 ----------------
        bad_zip = tmp / "broken_gerber.zip"
        with zipfile.ZipFile(bad_zip, "w") as z:
            z.writestr("Gerber_TopLayer.GTL", "%FSLAX45Y45*%\n%MOMM*%\nG01X0Y0D02*\n")  # 缺少 M02*，且缺 GKO/DRL/GTS 等
        rc6, out6, err6 = run_cli(["audit", "--zip", str(bad_zip), "--json"])
        d6 = json.loads(out6) if rc6 == 0 else {"error": err6}
        ok_c5 = rc6 == 0 and d6.get("status") == "FAIL" and len(d6.get("issues", [])) > 0
        record("CASE-5-ERR", "异常场景：残缺/未正常结束 Gerber 包自动判定 FAIL", ok_c5, {
            "status": d6.get("status"),
            "issue_count": len(d6.get("issues", [])),
        })

        # ---------------- 异常案例 6：非法供电电压（VBAT <= Vf）返回非零退出码 ----------------
        rc7, out7, err7 = run_cli(["plan-led", "--vbat", "2.0", "--vf", "2.8", "--count", "3", "--json"])
        ok_c6 = rc7 != 0
        record("CASE-6-ERR", "异常场景：非法电压参数（VBAT <= Vf）拒绝并返回非零退出码", ok_c6, {
            "exit_code": rc7,
            "stderr_head": (err7 or out7)[:160],
        })

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    sys.exit(0 if summary["failed"] == 0 else 1)


if __name__ == "__main__":
    main()
