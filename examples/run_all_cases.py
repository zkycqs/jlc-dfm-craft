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

        # ---------------- 创新案例 7（v0.2）：超标 45% 沉金自动 45° 雕花减金压入 19% 免费红线 ----------------
        opt_dst = tmp / "gold_fixed.png"
        rc8, out8, err8 = run_cli([
            "optimize-gold", "--src", str(over_gold), "--dst", str(opt_dst),
            "--mode", "hatch", "--target-pct", "19.0", "--json"
        ])
        d8 = json.loads(out8) if rc8 == 0 else {"error": err8}
        ok_c7 = (
            rc8 == 0
            and d8.get("optimized") is True
            and d8.get("before", {}).get("enig_free_eligible") is False
            and d8.get("after", {}).get("enig_free_eligible") is True
            and d8.get("estimated_cost_saved_cny", 0) >= 50
        )
        record("CASE-7-V02", "创新闭环：超标沉金自动 45° 雕花减金压入 20% 免费红线并估算省费", ok_c7, {
            "before_pct": d8.get("before", {}).get("enig_bbox_ratio_pct"),
            "after_pct": d8.get("after", {}).get("enig_bbox_ratio_pct"),
            "saved_cny": d8.get("estimated_cost_saved_cny"),
        })

        # ---------------- 创新案例 8（v0.2）：真实 Gerber 背面最大内接空白区免费客编寻址 ----------------
        rc9, out9, err9 = run_cli(["find-code-spot", "--zip", str(real_zip), "--json"])
        d9 = json.loads(out9) if rc9 == 0 else {"error": err9}
        best_spot = (d9.get("candidates") or [{}])[0]
        ok_c8 = (
            rc9 == 0
            and d9.get("status") == "FOUND"
            and d9.get("found_count", 0) >= 2
            and abs(best_spot.get("rel_x_mm", 99)) < 1.0
            and best_spot.get("clearance_mm", 0) >= 2.0
        )
        record("CASE-8-V02", "创新算法：Gerber 背面二维积分图全局寻址免费客编安全居中位", ok_c8, {
            "found_count": d9.get("found_count"),
            "best_center_mm": [best_spot.get("center_x_mm"), best_spot.get("center_y_mm")],
            "clearance_mm": best_spot.get("clearance_mm"),
        })

        # ---------------- 创新案例 9（v0.2）：原理图/BOM 制造规则诊断（停产/通孔/扩展库省费/NC 安全边界） ----------------
        snap_path = tmp / "diag_snap.json"
        snap_payload = {
            "project": {"uuid": "case9", "friendlyName": "Badge_Check"},
            "components": [
                {
                    "primitiveId": "p1", "designator": "SW1", "name": "SS12D07VG5",
                    "part_name": "3脚拨动开关 停产", "supplier_id": "C2681573",
                    "part_class": "Extended Part", "footprint": "SW-TH_SS12D07VG4",
                    "description": "立式插件开关", "pins": []
                },
                {
                    "primitiveId": "p2", "designator": "R1", "name": "RMC08055.1K1%N",
                    "part_name": "厚膜电阻 5.1kΩ 0805", "supplier_id": "C269748",
                    "part_class": "Extended Part", "footprint": "0805",
                    "description": "0805 5.1K", "pins": []
                },
                {
                    "primitiveId": "p3", "designator": "U2", "name": "NE555P",
                    "part_name": "NE555", "supplier_id": "C46749",
                    "part_class": "Basic Part", "footprint": "SOP-8", "description": "Timer",
                    "pins": [
                        {"pinId": "p3-7", "number": "7", "name": "DISCH", "connected": False, "noConnected": False},
                        {"pinId": "p3-8", "number": "8", "name": "VCC", "connected": False, "noConnected": False},
                    ]
                }
            ]
        }
        snap_path.write_text(json.dumps(snap_payload, ensure_ascii=False), encoding="utf-8")
        rc10, out10, err10 = run_cli(["eda-heal", "--snapshot", str(snap_path), "--badge-mode", "--json"])
        d10 = json.loads(out10) if rc10 == 0 else {"error": err10}
        found_rules = {x.get("rule") for x in d10.get("issues", [])}
        ok_c9 = (
            rc10 == 0
            and d10.get("status") == "FAIL"
            and {"EOL_PART", "TH_PIERCE_FRONT", "EXTENDED_PASSIVE_COST", "UNMARKED_NC_PIN", "CRITICAL_FLOATING_PIN"}.issubset(found_rules)
            and d10.get("estimated_smt_savings_cny", 0) >= 18.0
        )
        record("CASE-9-V02", "创新闭环：原理图/BOM 制造体检（停产/通孔/基础库省费/悬空脚区分）", ok_c9, {
            "status": d10.get("status"),
            "rules_triggered": sorted(found_rules),
            "estimated_smt_savings_cny": d10.get("estimated_smt_savings_cny"),
            "auto_fixable_count": d10.get("auto_fixable_count"),
        })

        # ---------------- 创新案例 10（v0.3）：通用任意校徽一键流水线 + HTML 看板生成 ----------------
        red_logo = ROOT / "examples" / "demo_red_emblem.png"
        badge_out = tmp / "universal_red"
        rc11, out11, err11 = run_cli([
            "craft-badge", "--logo", str(red_logo), "--out", str(badge_out),
            "--title", "通用朱红高校徽章", "--motto", "求是创新,致知力行", "--json"
        ])
        d11 = json.loads(out11) if rc11 == 0 else {"error": err11}
        ok_c10 = (
            rc11 == 0
            and d11.get("soldermask", {}).get("key") == "red"
            and d11.get("gold_optimization", {}).get("after", {}).get("enig_free_eligible") is True
            and Path(d11.get("html_report", "")).exists()
        )
        record("CASE-10-V03", "通用流水线：任意朱红校徽自动匹配红油、45° 雕花减金并输出 HTML 看板", ok_c10, {
            "soldermask": d11.get("soldermask", {}).get("name_cn"),
            "gold_before_pct": d11.get("gold_optimization", {}).get("before", {}).get("enig_bbox_ratio_pct"),
            "gold_after_pct": d11.get("gold_optimization", {}).get("after", {}).get("enig_bbox_ratio_pct"),
            "html_generated": Path(d11.get("html_report", "")).exists(),
        })

        # ---------------- 跨校真实案例 11（v0.4）：大连海事大学（DMU）校徽零代码改写一键生成 ----------------
        dmu_logo = ROOT / "examples" / "dmu_badge" / "dmu_logo.png"
        dmu_out = tmp / "dmu_badge_out"
        rc12, out12, err12 = run_cli([
            "craft-badge", "--logo", str(dmu_logo), "--out", str(dmu_out),
            "--title", "大连海事大学 PCB 校徽挂件", "--motto", "学汇百川,德济四海",
            "--subtitle", "DMU · 1909", "--json"
        ])
        d12 = json.loads(out12) if rc12 == 0 else {"error": err12}
        d12_gold = d12.get("gold_optimization", {})
        ok_c11 = (
            rc12 == 0
            and d12.get("soldermask", {}).get("key") == "blue"
            and d12_gold.get("before", {}).get("enig_bbox_ratio_pct", 0) > 25.0
            and d12_gold.get("after", {}).get("enig_free_eligible") is True
            and d12_gold.get("estimated_cost_saved_cny", 0) >= 60
            and Path(d12.get("html_report", "")).exists()
        )
        record("CASE-11-DMU", "跨校实测：大连海事大学校徽自动识别蓝油、45° 雕花减金压入 20% 红线省 ¥60", ok_c11, {
            "soldermask": d12.get("soldermask", {}).get("name_cn"),
            "gold_before_pct": d12_gold.get("before", {}).get("enig_bbox_ratio_pct"),
            "gold_after_pct": d12_gold.get("after", {}).get("enig_bbox_ratio_pct"),
            "saved_cny": d12_gold.get("estimated_cost_saved_cny"),
            "html_generated": Path(d12.get("html_report", "")).exists(),
        })

        # ---------------- 真机 PCB 闭环案例 12（v0.5）：PCB 自动落图蓝图 + 真机导出 Gerber 几何级 0 违规 PASS ----------------
        rc13, out13, err13 = run_cli([
            "pcb-build", "--out", str(tmp / "pcb_bp"), "--dry-run", "--json"
        ])
        d13 = json.loads(out13) if rc13 == 0 else {"error": err13}
        live_pcb_zip = ROOT / "examples" / "auto_pcb_demo" / "JLC_DFM_AutoPCB_Demo_Gerber.zip"
        rc14, out14, err14 = run_cli(["geo-dfm", "--zip", str(live_pcb_zip), "--json"])
        d14 = json.loads(out14) if rc14 == 0 else {"error": err14}
        ok_c12 = (
            rc13 == 0
            and rc14 == 0
            and d13.get("outline_vertex_count", 0) > 80
            and d14.get("status") == "PASS"
            and d14.get("fail_count") == 0
        )
        record("CASE-12-PCB-V05", "PCB 双闭环：真机自动落图导出 Gerber 通过几何级真 DFM 0 违规 PASS", ok_c12, {
            "blueprint_vertices": d13.get("outline_vertex_count"),
            "geo_dfm_status": d14.get("status"),
            "fail_count": d14.get("fail_count"),
            "min_trace_width_mm": d14.get("metrics", {}).get("min_trace_width_mm"),
        })

        # ---------------- 几何级对抗埋雷案例 13（v0.5）：通用控制板 5 类工厂退单几何违规精准揪出 + 红圈标注图 ----------------
        adv_zip = ROOT / "examples" / "adversarial_dfm" / "bad_controller_pcb.zip"
        adv_png = tmp / "adv_hotspots.png"
        rc15, out15, err15 = run_cli(["geo-dfm", "--zip", str(adv_zip), "--annotate", str(adv_png), "--json"])
        d15 = json.loads(out15) if rc15 == 0 else {"error": err15}
        adv_rules = {v.get("rule") for v in d15.get("violations", [])}
        expected_adv = {
            "MIN_DRILL_DIAMETER",
            "HOLE_TO_EDGE_CLEARANCE",
            "COPPER_TO_EDGE_CLEARANCE",
            "SILKSCREEN_ON_OPENING",
            "MIN_TRACE_WIDTH",
        }
        ok_c13 = (
            rc15 == 0
            and d15.get("status") == "FAIL"
            and expected_adv.issubset(adv_rules)
            and adv_png.exists()
        )
        record("CASE-13-GEODFM-ERR", "对抗埋雷：通用控制板 5 类工厂退单几何违规全量检出并输出红圈热点图", ok_c13, {
            "status": d15.get("status"),
            "fail_count": d15.get("fail_count"),
            "rules_caught": sorted(adv_rules),
            "hotspot_image_generated": adv_png.exists(),
        })

        # ---------------- 交互式 3D 物理仿真案例 14（v0.6）：360° WebGL 3D PCB 仿真 + 4 层免费物理浮雕 ----------------
        sim_html = tmp / "ucas_3d_relief.html"
        rc16, out16, err16 = run_cli([
            "preview-3d", "--top-gold", str(src_png), "--out", str(sim_html),
            "--soldermask", "blue", "--ear-radius", "3.8", "--relief", "--json"
        ])
        d16 = json.loads(out16) if rc16 == 0 else {"error": err16}
        ok_c14 = (
            rc16 == 0
            and sim_html.exists()
            and d16.get("enig_free_eligible") is True
            and d16.get("gold_ratio_pct", 99) < 12.0
            and d16.get("relief_copper_pct", 0) > 5.0
        )
        record("CASE-14-3D-SIM", "3D 物理仿真：一键生成 360° WebGL 交互式 3D PCB 仿真与 4 层免费浮雕拆解", ok_c14, {
            "gold_ratio_pct": d16.get("gold_ratio_pct"),
            "relief_copper_pct": d16.get("relief_copper_pct"),
            "html_bytes": d16.get("html_bytes"),
            "enig_free_eligible": d16.get("enig_free_eligible"),
        })

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    sys.exit(0 if summary["failed"] == 0 else 1)


if __name__ == "__main__":
    main()
