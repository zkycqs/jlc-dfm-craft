"""命令行入口：jlc-dfm 子命令集合。

所有子命令均支持 --json，便于 AI Agent 直接解析结构化结果；
人类可读输出保持精简，Markdown 报告用于人工复核。
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from . import __version__
from .badge_crafter import craft_universal_badge
from .benchmark import PRESET_VENDORS, run_multi_model_benchmark
from .circuit_planner import plan_led_backlight_circuit
from .code_placer import find_safe_order_code_spots
from .eda_healer import diagnose_schematic_snapshot, heal_live_schematic
from .geo_dfm import run_geometry_dfm
from .gerber_audit import audit_gerber_zip, format_markdown_report
from .gold_optimizer import optimize_enig_gold_layer
from .layer_craft import binarize_for_eda, compute_tight_alignment
from .outline_gen import generate_badge_outline
from .pcb_builder import build_live_pcb_in_lceda, build_pcb_blueprint
from .preview_3d import generate_interactive_3d_preview


def _print_json(data: dict) -> None:
    """以标准 JSON 输出结果（中文不转义，缩进 2 空格）。"""
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def _build_parser() -> argparse.ArgumentParser:
    """构造 argparse 解析器与全部子命令。"""
    parser = argparse.ArgumentParser(
        prog="jlc-dfm",
        description="面向嘉立创工艺约束的 PCB 异形结构/文创 DFM 工具链",
    )
    parser.add_argument("--version", action="version", version=f"jlc-dfm {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_outline = sub.add_parser("outline", help="生成主圆+挂耳的单环闭合板框 DXF")
    p_outline.add_argument("--out", required=True, help="输出 DXF 路径")
    p_outline.add_argument("--diameter", type=float, default=45.0, help="主板圆直径 (mm)")
    p_outline.add_argument("--ear-radius", type=float, default=5.0, help="挂耳圆半径 (mm)")
    p_outline.add_argument("--ear-offset-y", type=float, default=25.0, help="挂耳圆心 Y 偏移 (mm)")
    p_outline.add_argument("--hole-diameter", type=float, default=3.5, help="挂耳钻孔直径 (mm)")
    p_outline.add_argument("--fillet-radius", type=float, default=3.0, help="外切过渡圆角半径 (mm)")
    p_outline.add_argument("--json", action="store_true", help="输出 JSON")

    p_align = sub.add_parser("align", help="计算图片紧包围盒与图层对齐坐标")
    p_align.add_argument("--image", required=True, help="图片路径")
    p_align.add_argument("--width", type=float, default=45.0, help="板框宽度 (mm)")
    p_align.add_argument("--height", type=float, default=52.5, help="板框高度 (mm)")
    p_align.add_argument("--origin-x", type=float, default=-22.5, help="板框左上角 X (mm)")
    p_align.add_argument("--origin-y", type=float, default=30.0, help="板框左上角 Y (mm)")
    p_align.add_argument("--json", action="store_true", help="输出 JSON")

    p_bin = sub.add_parser("binarize", help="按目标 DPI 缩放并二值化图片")
    p_bin.add_argument("--src", required=True, help="源图片路径")
    p_bin.add_argument("--dst", required=True, help="输出 PNG 路径")
    p_bin.add_argument("--dpi", type=int, default=305, help="目标 DPI")
    p_bin.add_argument("--width", type=float, default=45.0, help="板框宽度 (mm)")
    p_bin.add_argument("--height", type=float, default=52.5, help="板框高度 (mm)")
    p_bin.add_argument("--threshold", type=int, default=140, help="二值化阈值 (0-255)")
    p_bin.add_argument("--json", action="store_true", help="输出 JSON")

    p_audit = sub.add_parser("audit", help="Gerber ZIP 制造就绪体检")
    p_audit.add_argument("--zip", required=True, help="Gerber ZIP 路径")
    p_audit.add_argument("--format", choices=["json", "md"], default="md", help="报告格式")
    p_audit.add_argument("--max-free-size", type=float, default=100.0, help="免费打样尺寸上限 (mm)")
    p_audit.add_argument("--json", action="store_true", help="等价于 --format json")

    p_plan = sub.add_parser("plan-led", help="规划 CR2032 LED 背光电路与背面布局")
    p_plan.add_argument("--vbat", type=float, default=3.0, help="电池电压 (V)")
    p_plan.add_argument("--vf", type=float, default=2.8, help="LED 正向压降 (V)")
    p_plan.add_argument("--current", type=float, default=6.0, help="单颗 LED 目标电流 (mA)")
    p_plan.add_argument("--count", type=int, default=3, help="LED 数量")
    p_plan.add_argument("--radius", type=float, default=22.5, help="主圆半径 (mm)")
    p_plan.add_argument("--json", action="store_true", help="输出 JSON")

    p_gold = sub.add_parser("optimize-gold", help="沉金超标自适应雕花减金优化器（压入 20% 免费红线）")
    p_gold.add_argument("--src", required=True, help="源沉金图层 PNG")
    p_gold.add_argument("--dst", required=True, help="输出优化后二值 PNG")
    p_gold.add_argument("--width", type=float, default=45.0, help="板框宽度 (mm)")
    p_gold.add_argument("--height", type=float, default=52.5, help="板框高度 (mm)")
    p_gold.add_argument("--mode", choices=["hatch", "hatch_cross", "outline"], default="hatch", help="减金雕花模式")
    p_gold.add_argument("--target-pct", type=float, default=19.0, help="目标露铜占比上限 (%)")
    p_gold.add_argument("--min-trace-mm", type=float, default=0.20, help="最小铜线宽约束 (mm)")
    p_gold.add_argument("--dpi", type=int, default=305, help="输出 DPI")
    p_gold.add_argument("--force", action="store_true", help="原图未超标也强制生成雕花减金效果")
    p_gold.add_argument("--compare", default=None, help="可选：输出前后对比预览图 PNG 路径")
    p_gold.add_argument("--json", action="store_true", help="输出 JSON")

    p_code = sub.add_parser("find-code-spot", help="Gerber 背面最大内接空白区免费客编安全寻址")
    p_code.add_argument("--zip", required=True, help="Gerber ZIP 路径")
    p_code.add_argument("--code-width", type=float, default=10.0, help="客编框宽度 (mm)")
    p_code.add_argument("--code-height", type=float, default=1.8, help="客编框高度 (mm)")
    p_code.add_argument("--top-k", type=int, default=3, help="返回最佳候选数量")
    p_code.add_argument("--preview", default=None, help="可选：输出背面客编寻址标注图 PNG 路径")
    p_code.add_argument("--json", action="store_true", help="输出 JSON")

    p_heal = sub.add_parser("eda-heal", help="嘉立创 EDA V4.1 官方 CLI 原理图/BOM 制造诊断与原位自修复")
    p_heal.add_argument("--session", default=None, help="可选：指定 lceda-pro 会话 ID")
    p_heal.add_argument("--snapshot", default=None, help="可选：离线诊断 JSON 快照路径（无需启动 EDA）")
    p_heal.add_argument("--apply", action="store_true", help="真机模式：执行原位替换基础库/补标 NC 并重跑 ERC 复验")
    p_heal.add_argument("--badge-mode", action="store_true", help="启用文创挂件模式（拦截穿正面直插通孔器件）")
    p_heal.add_argument("--json", action="store_true", help="输出 JSON")

    p_badge = sub.add_parser("craft-badge", help="任意校徽/Logo 一键生成全套可打样 PCB 挂件与 HTML 报价看板")
    p_badge.add_argument("--logo", required=True, help="任意校徽/Logo 图片路径（PNG / JPG / SVG）")
    p_badge.add_argument("--out", required=True, help="输出文件夹路径")
    p_badge.add_argument("--title", default="Custom PCB Badge", help="看板与作品标题")
    p_badge.add_argument("--diameter", type=float, default=45.0, help="主板圆直径 (mm)")
    p_badge.add_argument("--motto", default="自强不息,厚德载物", help="背面校训（逗号分隔两行）")
    p_badge.add_argument("--subtitle", default="PCB CRAFT · 2026", help="背面英文/年份落款")
    p_badge.add_argument("--soldermask", default="auto", choices=["auto", "blue", "red", "purple", "green", "black", "white"], help="阻焊颜色（默认 auto 按校徽主色智能匹配）")
    p_badge.add_argument("--gold-mode", default="hatch", choices=["hatch", "hatch_cross", "outline"], help="沉金超 20% 时的自动雕花模式")
    p_badge.add_argument("--target-pct", type=float, default=19.0, help="目标免费沉金上限占比 (%)")
    p_badge.add_argument("--json", action="store_true", help="输出 JSON")

    p_bench = sub.add_parser("bench", help="多模型厂商同任务兼容性自动评测套件（生成总榜报告）")
    p_bench.add_argument("--repo-root", default=".", help="项目仓库根目录（默认当前目录）")
    p_bench.add_argument("--out-md", default=None, help="可选：输出 Markdown 实测报告路径")
    p_bench.add_argument("--out-json", default=None, help="可选：输出 JSON 原始留痕路径")
    p_bench.add_argument("--skip-google", action="store_true", help="跳过本地 Google 基准采集")
    p_bench.add_argument("--vendors", default=None, help="可选：逗号分隔过滤厂商（如 DeepSeek,Tencent）")
    p_bench.add_argument("--json", action="store_true", help="输出 JSON")

    p_pcb = sub.add_parser("pcb-build", help="嘉立创 EDA V4.1 官方 CLI 真机全自动 PCB 落图 + 原生 DRC + 导出 Gerber 闭环")
    p_pcb.add_argument("--out", required=True, help="输出目录（保存脚本与导出 Gerber ZIP）")
    p_pcb.add_argument("--name", default="JLC_DFM_AutoBadge_PCB", help="PCB 工程名称")
    p_pcb.add_argument("--diameter", type=float, default=45.0, help="主板圆直径 (mm)")
    p_pcb.add_argument("--motto", default="JLC-DFM CRAFT", help="底层丝印文字")
    p_pcb.add_argument("--subtitle", default="AUTO PCB 2026", help="底层落款文字")
    p_pcb.add_argument("--dry-run", action="store_true", help="仅离线生成蓝图（不连接嘉立创 EDA 客户端）")
    p_pcb.add_argument("--no-new-project", action="store_true", help="在当前已打开的 PCB 画布直接写入，不新建工程")
    p_pcb.add_argument("--session", default=None, help="可选：指定 lceda-pro 会话 ID")
    p_pcb.add_argument("--json", action="store_true", help="输出 JSON")

    p_geo = sub.add_parser("geo-dfm", help="几何级真 DFM 体检（铜/丝印/钻孔到板边、丝印压焊盘、最小孔/线宽 + 红圈热点图）")
    p_geo.add_argument("--zip", required=True, help="Gerber ZIP 路径")
    p_geo.add_argument("--annotate", default=None, help="可选：输出红圈违规热点标注图 PNG 路径")
    p_geo.add_argument("--px-per-mm", type=float, default=20.0, help="光栅几何网格精度（像素/mm，默认 20 即 0.05mm/px）")
    p_geo.add_argument("--json", action="store_true", help="输出 JSON")

    p_3d = sub.add_parser("preview-3d", help="生成交互式 360° WebGL 3D PCB 物理仿真器 HTML（支持 4 层爆炸拆解）")
    p_3d.add_argument("--top-gold", required=True, help="顶层沉金 1-bit PNG 路径")
    p_3d.add_argument("--out", required=True, help="输出交互式 3D HTML 路径")
    p_3d.add_argument("--title", default="JLC-DFM Craft 3D PCB Preview", help="仿真页标题")
    p_3d.add_argument("--soldermask", default="blue", choices=["blue", "red", "purple", "green", "black", "white"], help="阻焊颜色")
    p_3d.add_argument("--ear-radius", type=float, default=3.8, help="顶部挂耳半径 (mm，默认 3.8 精致小挂耳)")
    p_3d.add_argument("--style", default="standard", choices=["standard", "deluxe", "relief"], help="工艺模式：standard(经典版) / deluxe(精美版：小挂耳白环+纪念币双金环) / relief(4层物理浮雕)")
    p_3d.add_argument("--relief", action="store_true", help="等价于 --style relief（启用 4 层免费物理浮雕模式）")
    p_3d.add_argument("--top-silk", default=None, help="可选：顶层白丝印 PNG 路径")
    p_3d.add_argument("--three-js", default=None, help="可选：本地 three.min.js 路径（内联实现 100% 离线）")
    p_3d.add_argument("--json", action="store_true", help="输出 JSON")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """CLI 主函数，返回进程退出码。"""
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "outline":
            result = generate_badge_outline(
                args.out,
                diameter_mm=args.diameter,
                ear_radius_mm=args.ear_radius,
                ear_offset_y_mm=args.ear_offset_y,
                hole_diameter_mm=args.hole_diameter,
                fillet_radius_mm=args.fillet_radius,
            )
            if args.json:
                _print_json(result)
            else:
                print(f"已生成板框: {result['dxf_path']}")
                print(
                    f"尺寸 {result['width_mm']:.2f} × {result['height_mm']:.2f} mm，"
                    f"顶点 {result['vertex_count']}，闭合误差 {result['closure_error_mm']:.6f} mm"
                )

        elif args.command == "align":
            result = compute_tight_alignment(
                args.image,
                board_width_mm=args.width,
                board_height_mm=args.height,
                board_origin_x=args.origin_x,
                board_origin_y=args.origin_y,
            )
            if args.json:
                _print_json(result)
            else:
                print(
                    f"紧包围盒 {result['tight_width_mm']:.3f} × {result['tight_height_mm']:.3f} mm"
                )
                print(
                    f"顶层起点 ({result['top_layer_start_x']:.3f}, {result['top_layer_start_y']:.3f})，"
                    f"底层起点 ({result['bottom_layer_start_x']:.3f}, {result['bottom_layer_start_y']:.3f})"
                )
                print(
                    f"墨迹占比 {result['enig_bbox_ratio_pct']:.2f}%，"
                    f"ENIG 免加价资格: {'是' if result['enig_free_eligible'] else '否'}"
                )

        elif args.command == "binarize":
            result = binarize_for_eda(
                args.src,
                args.dst,
                target_dpi=args.dpi,
                board_width_mm=args.width,
                board_height_mm=args.height,
                threshold=args.threshold,
            )
            if args.json:
                _print_json(result)
            else:
                print(
                    f"已输出 {result['output_path']}（{result['pixel_width']}×{result['pixel_height']} px，"
                    f"{result['file_bytes']} 字节）"
                )

        elif args.command == "audit":
            result = audit_gerber_zip(args.zip, max_free_size_mm=args.max_free_size)
            if args.json or args.format == "json":
                _print_json(result)
            else:
                print(format_markdown_report(result))

        elif args.command == "plan-led":
            result = plan_led_backlight_circuit(
                vbat_v=args.vbat,
                led_vf_v=args.vf,
                target_current_ma=args.current,
                led_count=args.count,
                board_radius_mm=args.radius,
            )
            if args.json:
                _print_json(result)
            else:
                print(
                    f"限流电阻: 理论 {result['resistor_ohm_theoretical']:.2f}Ω，"
                    f"选用 E24 {result['resistor_ohm_e24']:g}Ω（{result['resistor_package']}）"
                )
                print(
                    f"总电流 {result['total_current_ma']:.2f} mA，"
                    f"CR2032 理论续航 {result['runtime_hours']:.1f} 小时"
                )
                for comp in result["components"]:
                    print(
                        f"  {comp['ref']:<5} {comp['type']:<18} "
                        f"({comp['x_mm']:>6.2f}, {comp['y_mm']:>6.2f}) {comp['layer']}"
                    )

        elif args.command == "optimize-gold":
            result = optimize_enig_gold_layer(
                args.src,
                args.dst,
                board_width_mm=args.width,
                board_height_mm=args.height,
                mode=args.mode,
                target_pct=args.target_pct,
                min_trace_mm=args.min_trace_mm,
                target_dpi=args.dpi,
                force=args.force,
                compare_image=args.compare,
            )
            if args.json:
                _print_json(result)
            else:
                print(result["summary"])
                print(f"已输出: {result['dst_image']}")

        elif args.command == "find-code-spot":
            result = find_safe_order_code_spots(
                args.zip,
                code_width_mm=args.code_width,
                code_height_mm=args.code_height,
                top_k=args.top_k,
                preview_image=args.preview,
            )
            if args.json:
                _print_json(result)
            else:
                print(f"客编安全寻址状态: {result['status']}（共找到 {result['found_count']} 处推荐位）")
                for i, c in enumerate(result["candidates"], 1):
                    print(
                        f"  #{i}: 中心 ({c['center_x_mm']:.2f}, {c['center_y_mm']:.2f})mm，"
                        f"旋转 {c['angle_deg']}°，安全余量 {c['clearance_mm']:.2f}mm"
                    )

        elif args.command == "eda-heal":
            if args.snapshot:
                with open(args.snapshot, "r", encoding="utf-8") as fh:
                    snap = json.load(fh)
                result = diagnose_schematic_snapshot(snap, badge_mode=args.badge_mode)
                result["mode"] = "offline_snapshot"
            else:
                result = heal_live_schematic(
                    session_id=args.session,
                    apply_fixes=args.apply,
                    badge_mode=args.badge_mode,
                )
            if args.json:
                _print_json(result)
            else:
                print(
                    f"原理图制造体检状态: {result['status']} "
                    f"(错误 {result['error_count']} / 警告 {result['warning_count']} / "
                    f"可省 SMT 换料费 ¥{result['estimated_smt_savings_cny']:.0f})"
                )
                for iss in result["issues"]:
                    print(f"  [{iss['severity']}] {iss['designator']}: {iss['message']}")

        elif args.command == "craft-badge":
            result = craft_universal_badge(
                logo_path=args.logo,
                out_dir=args.out,
                title=args.title,
                diameter_mm=args.diameter,
                motto=args.motto,
                subtitle=args.subtitle,
                soldermask=args.soldermask,
                gold_mode=args.gold_mode,
                target_gold_pct=args.target_pct,
            )
            if args.json:
                _print_json(result)
            else:
                print(f"已完成通用 PCB 挂件全套文件生成: {result['out_dir']}")
                print(
                    f"自动识别阻焊色: {result['soldermask']['name_cn']} | "
                    f"沉金占比: {result['gold_optimization']['after']['enig_bbox_ratio_pct']:.2f}% | "
                    f"HTML 看板: {result['html_report']}"
                )

        elif args.command == "bench":
            selected_vendors = None
            if args.vendors is not None:
                wanted = {v.strip().lower() for v in args.vendors.split(",") if v.strip()}
                selected_vendors = [v for v in PRESET_VENDORS if v["vendor"].lower() in wanted]
            result = run_multi_model_benchmark(
                repo_root=args.repo_root,
                vendors=selected_vendors,
                include_local_google=not args.skip_google,
                out_md=args.out_md,
                out_json=args.out_json,
            )
            if args.json:
                _print_json(result)
            else:
                print(
                    f"多模型实测完成：共测试 {result['total_tested']} 项，"
                    f"通过独立厂商 {result['passed_vendor_count']} 家（{', '.join(result['passed_vendors'])}）"
                )
                if result.get("out_md"):
                    print(f"已生成报告: {result['out_md']}")

        elif args.command == "pcb-build":
            if args.dry_run:
                result = build_pcb_blueprint(
                    project_name=args.name,
                    diameter_mm=args.diameter,
                    motto=args.motto,
                    subtitle=args.subtitle,
                )
            else:
                result = build_live_pcb_in_lceda(
                    out_dir=args.out,
                    project_name=args.name,
                    diameter_mm=args.diameter,
                    motto=args.motto,
                    subtitle=args.subtitle,
                    create_new_project=not args.no_new_project,
                    session_id=args.session,
                )
            if args.json:
                _print_json(result)
            else:
                if args.dry_run:
                    print(
                        f"已生成离线 PCB 落图蓝图: {result['project_name']} "
                        f"({result['board_size_mm']['width_mm']}×{result['board_size_mm']['height_mm']}mm, "
                        f"顶点 {result['outline_vertex_count']})"
                    )
                else:
                    drc = result.get("native_pcb_drc") or {}
                    print(
                        f"真机 PCB 落图完成: project={result.get('project_uuid')} | "
                        f"原生 PCB DRC={'PASS(0违规)' if drc.get('passed') else 'FAIL'} | "
                        f"Gerber={result.get('gerber_zip_path')}"
                    )

        elif args.command == "geo-dfm":
            result = run_geometry_dfm(
                zip_path=args.zip,
                annotate_image=args.annotate,
                px_per_mm=args.px_per_mm,
            )
            if args.json:
                _print_json(result)
            else:
                print(
                    f"几何级真 DFM 结果: {result['status']} "
                    f"(FAIL {result['fail_count']} / WARN {result['warn_count']} / "
                    f"精度 {result['grid_resolution_mm']} mm/px)"
                )
                for i, v in enumerate(result["violations"], 1):
                    print(f"  #{i} [{v['severity']}] {v['rule']} @ {v.get('location_mm')}: {v['message']}")

        elif args.command == "preview-3d":
            result = generate_interactive_3d_preview(
                top_gold_png=args.top_gold,
                out_html=args.out,
                title=args.title,
                soldermask=args.soldermask,
                ear_radius_mm=args.ear_radius,
                relief_mode=args.relief,
                style=args.style,
                top_silk_png=args.top_silk,
                three_js_path=args.three_js,
            )
            if args.json:
                _print_json(result)
            else:
                print(
                    f"已生成交互式 3D PCB 物理仿真器: {result['out_html']} "
                    f"(沉金 {result['gold_ratio_pct']:.2f}% / 盖油浮雕 {result['relief_copper_pct']:.2f}%)"
                )

        return 0
    except Exception as exc:  # noqa: BLE001 - CLI 需要把异常转为友好错误
        print(f"错误: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
