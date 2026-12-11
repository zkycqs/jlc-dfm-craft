# -*- coding: utf-8 -*-
"""
通用任意校徽 / Logo 一键 PCB 挂件全自动生成流水线（Universal Badge Crafter）。

不绑定任何特定学校：支持任意 PNG / JPG / SVG 校徽、社团徽标或文创图案，全自动完成：
1. 自动识别白底或透明底，提取前景主色调并智能推荐最搭嘉立创阻焊油墨颜色；
2. 自动生成单环零缝隙闭合异形板框 DXF（圆盘 + 平滑圆角挂耳）与精确 NPTH 挂孔坐标；
3. 自动检测任意图形有效边界，居中缩放至安全工艺边内并合成顶部挂孔装饰金环；
4. 自动检测沉金露铜占比，若超过 20% 嘉立创免费沉金红线，自动触发 45° 雕花减金优化并输出对比图；
5. 根据用户自定义的背面校训/文字（如“自强不息,厚德载物”等）自动生成底层白丝印图；
6. 精确输出所有图层导入嘉立创 EDA 专业版的去白边紧包围盒宽高与坐标清单，以及一页式 HTML 预览与报价看板。
"""

from __future__ import annotations

import colorsys
import json
import math
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .gold_optimizer import optimize_enig_gold_layer
from .html_report import generate_badge_html_report
from .layer_craft import compute_tight_alignment
from .outline_gen import generate_badge_outline


# 嘉立创常规阻焊颜色库（用于主色自动匹配与预览模拟）
JLC_SOLDERMASK_PALETTE: Dict[str, Dict[str, Any]] = {
    "blue":   {"cn": "蓝色",   "hex": "#14346B", "rgb": (20, 52, 107), "free_2_4_layer": True},
    "red":    {"cn": "红色",   "hex": "#8B1A1A", "rgb": (139, 26, 26), "free_2_4_layer": True},
    "purple": {"cn": "嘉立创紫", "hex": "#4B1D6B", "rgb": (75, 29, 107), "free_2_4_layer": True},
    "green":  {"cn": "绿色",   "hex": "#14532D", "rgb": (20, 83, 45),  "free_2_4_layer": True},
    "black":  {"cn": "哑黑色", "hex": "#18181B", "rgb": (24, 24, 27),  "free_2_4_layer": True},
    "white":  {"cn": "白色",   "hex": "#F8FAFC", "rgb": (248, 250, 252), "free_2_4_layer": True},
}


def _find_headless_browser() -> Optional[str]:
    """查找本机可用于高精度光栅化 SVG 的 Edge / Chrome 浏览器。"""
    for p in [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]:
        if Path(p).exists():
            return p
    return None


def _rasterize_svg_to_png(svg_path: Path, dst_png: Path, size_px: int = 1200) -> None:
    """将任意 SVG 矢量校徽高精度光栅化为白底 PNG（无额外 Cairo 依赖）。"""
    browser = _find_headless_browser()
    if not browser:
        raise RuntimeError("处理 SVG 输入需要本机 Edge/Chrome 浏览器，请改用 PNG/JPG 输入或安装 Edge")

    svg_content = svg_path.read_text(encoding="utf-8", errors="ignore")
    html = (
        f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>'
        f'html,body{{margin:0;padding:0;width:{size_px}px;height:{size_px}px;overflow:hidden;background:#ffffff;'
        f'display:flex;align-items:center;justify-content:center;}}'
        f'svg{{width:92%;height:92%;display:block;}}</style></head><body>{svg_content}</body></html>'
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".html", encoding="utf-8", delete=False) as tf:
        tf.write(html)
        tmp_html = tf.name
    try:
        url = "file:///" + tmp_html.replace("\\", "/")
        subprocess.run(
            [
                browser,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                f"--window-size={size_px},{size_px}",
                f"--screenshot={str(dst_png)}",
                url,
            ],
            check=True,
            capture_output=True,
            timeout=30,
        )
    finally:
        try:
            os.remove(tmp_html)
        except OSError:
            pass


def _extract_foreground_and_color(logo_path: Path) -> Tuple[Image.Image, np.ndarray, Dict[str, Any]]:
    """
    读取任意 PNG / JPG / SVG 校徽：
    1. 自动处理透明通道（合成到纯白底）或浅色底；
    2. 返回紧裁切后的前景灰度掩膜与主色推荐的嘉立创阻焊油墨色。
    """
    if not logo_path.exists():
        raise FileNotFoundError(f"输入校徽/Logo 文件不存在: {logo_path}")

    if logo_path.suffix.lower() == ".svg":
        with tempfile.TemporaryDirectory(prefix="jlc_svg_") as td:
            tmp_png = Path(td) / "raster.png"
            _rasterize_svg_to_png(logo_path, tmp_png, size_px=1200)
            rgba = Image.open(tmp_png).convert("RGBA")
    else:
        rgba = Image.open(logo_path).convert("RGBA")

    # 判断是否带有效透明背景
    alpha = np.asarray(rgba.getchannel("A"), dtype=np.uint8)
    has_alpha_bg = bool((alpha < 200).mean() > 0.05)

    # 合成到纯白背景方便统一亮度分析
    white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    comp = Image.alpha_composite(white_bg, rgba).convert("RGB")
    rgb = np.asarray(comp, dtype=np.uint8)
    gray = np.asarray(comp.convert("L"), dtype=np.uint8)

    if has_alpha_bg:
        # 透明图：不透明且非纯白区域为前景；不透明纯白区域作为候选“第3色（顶层白丝印）”
        fg = (alpha >= 128) & (gray < 238)
        white_inside = (alpha >= 128) & (gray >= 238)
    else:
        # 不透明图：按亮度阈值分离前景（自动兼容浅灰/白底扫描图）
        fg = gray < 225
        white_inside = np.zeros_like(fg, dtype=bool)

    if not fg.any():
        raise ValueError("未能从输入图片中检测到有效前景图形（可能为全白或全透明图片）")

    # 判定是否存在显著的内部第3色纯白区域（占不透明总面积 5%~65%，如剑桥盾徽白色十字）
    opaque_area = int((alpha >= 128).sum()) if has_alpha_bg else int(fg.sum())
    white_ratio = int(white_inside.sum()) / max(1, opaque_area)
    has_top_white_silk = bool(has_alpha_bg and 0.05 <= white_ratio <= 0.65)

    # 双色反差自适应分割：针对“深色底 + 亮色纹样”或对半分色纹章（如港中大紫金凤凰盾牌），
    # 自动识别两簇高对比主色，将亮色主纹样设为沉金、嵌套暗色块镂空露出阻焊油墨，同时保留独立细线与外框描边。
    fg_gray = gray[fg].astype(np.float32)
    fg_rgb_all = rgb[fg].astype(np.float32)
    t_split = float(np.median(fg_gray))
    for _ in range(5):
        low = fg_gray[fg_gray <= t_split]
        high = fg_gray[fg_gray > t_split]
        if len(low) == 0 or len(high) == 0:
            break
        t_split = 0.5 * (float(low.mean()) + float(high.mean()))

    dark_mask = fg & (gray <= t_split)
    light_mask = fg & (gray > t_split)
    total_fg = int(fg.sum())
    dark_ratio = int(dark_mask.sum()) / max(1, total_fg)
    light_ratio = int(light_mask.sum()) / max(1, total_fg)

    bicolor_split_applied = False
    if dark_ratio >= 0.22 and light_ratio >= 0.22:
        mu_dark_rgb = rgb[dark_mask].astype(np.float32).mean(axis=0)
        mu_light_rgb = rgb[light_mask].astype(np.float32).mean(axis=0)
        rgb_dist = float(np.linalg.norm(mu_light_rgb - mu_dark_rgb))
        gray_diff = float(gray[light_mask].mean() - gray[dark_mask].mean())

        # 检查两色簇是否紧密嵌套（非独立分开的两个区域）
        from PIL import ImageFilter

        light_dil = np.asarray(
            Image.fromarray((light_mask.astype(np.uint8) * 255), mode="L").filter(ImageFilter.MaxFilter(5)),
            dtype=np.uint8,
        ) > 127
        adj_ratio = int((dark_mask & light_dil).sum()) / max(1, int(dark_mask.sum()))

        if rgb_dist >= 95.0 and gray_diff >= 45.0 and adj_ratio >= 0.03:
            # 1) 保留全部亮色主纹样（沉金）
            # 2) 按原图尺寸自适应计算外轮廓描边宽度（确保缩放到 305 DPI 后铜线宽 >= 0.20mm，连续不断线）
            k_rim = max(7, int(round(max(fg.shape[0], fg.shape[1]) / 85.0)) | 1)
            if k_rim % 2 == 0:
                k_rim += 1
            silhouette = (fg | white_inside) if has_top_white_silk else fg
            pad_w = k_rim
            sil_padded = np.pad(silhouette, pad_w, mode="constant", constant_values=False)
            sil_erode_pad = np.asarray(
                Image.fromarray((sil_padded.astype(np.uint8) * 255), mode="L").filter(ImageFilter.MinFilter(k_rim)),
                dtype=np.uint8,
            ) > 127
            sil_erode = sil_erode_pad[pad_w:-pad_w, pad_w:-pad_w]
            outer_rim = silhouette & (~sil_erode)
            # 3) 按原图尺寸自适应确定嵌套半径（用 4x 下采样快速膨胀，毫秒级完成）：
            #    紧邻亮色簇的嵌套暗色区（如红底/紫底）镂空露出阻焊，独立暗色细线及外轮廓描边保留为沉金
            ds = 4
            sh = max(16, fg.shape[0] // ds)
            sw = max(16, fg.shape[1] // ds)
            k_zone = max(9, int(min(sh, sw) * 0.22) | 1)
            if k_zone % 2 == 0:
                k_zone += 1
            light_small = Image.fromarray((light_mask.astype(np.uint8) * 255), mode="L").resize(
                (sw, sh), Image.Resampling.NEAREST
            )
            light_zone_im = light_small.filter(ImageFilter.MaxFilter(k_zone)).resize(
                (fg.shape[1], fg.shape[0]), Image.Resampling.NEAREST
            )
            light_zone = np.asarray(light_zone_im, dtype=np.uint8) > 127
            fg_refined = light_mask | outer_rim | (dark_mask & (~light_zone))
            if fg_refined.any():
                fg = fg_refined
                bicolor_split_applied = True

    # 提取前景主色（按高饱和度彩色像素中位数估算，自动匹配嘉立创阻焊色）
    # 注意：双色纹章仍使用原始高饱和度像素（如港中大深紫）推荐阻焊色，使阻焊色=原图暗色底！
    fg_pixels = rgb[dark_mask] if bicolor_split_applied else rgb[fg]
    max_c = fg_pixels.max(axis=1).astype(np.float32)
    min_c = fg_pixels.min(axis=1).astype(np.float32)
    sat = np.where(max_c > 0, (max_c - min_c) / np.maximum(max_c, 1.0), 0.0)
    colorful = fg_pixels[sat > 0.22]

    if len(colorful) >= 20:
        med_rgb = tuple(int(round(x)) for x in np.median(colorful, axis=0))
    else:
        med_rgb = tuple(int(round(x)) for x in np.median(fg_pixels, axis=0))

    r, g, b = [c / 255.0 for c in med_rgb]
    h_val, s_val, v_val = colorsys.rgb_to_hsv(r, g, b)
    h_deg = h_val * 360.0

    if s_val < 0.18:
        rec_color = "black" if v_val < 0.5 else "blue"
    elif h_deg < 22 or h_deg >= 330:
        rec_color = "red"
    elif 22 <= h_deg < 75:
        rec_color = "black"  # 金/黄主色配黑油沉金最显质感
    elif 75 <= h_deg < 168:
        rec_color = "green"
    elif 168 <= h_deg < 258:
        rec_color = "blue"
    else:
        rec_color = "purple"

    # 紧裁切前景区域（若有第3色纯白区域，联合求包围盒保证三色层坐标 100% 对齐）
    union_mask = fg | white_inside if has_top_white_silk else fg
    ys, xs = np.where(union_mask)
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    cropped_fg = fg[y0:y1, x0:x1]
    cropped_white = white_inside[y0:y1, x0:x1] if has_top_white_silk else None
    cropped_rgb = comp.crop((x0, y0, x1, y1))

    color_info = {
        "dominant_rgb": list(med_rgb),
        "dominant_hex": "#{:02X}{:02X}{:02X}".format(*med_rgb),
        "recommended_soldermask": rec_color,
        "recommended_soldermask_cn": JLC_SOLDERMASK_PALETTE[rec_color]["cn"],
        "bicolor_split_applied": bicolor_split_applied,
        "tricolor_top_white_silk": has_top_white_silk,
    }
    return cropped_rgb, cropped_fg, color_info, cropped_white


def _load_cjk_font(size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for fp in [
        r"C:\Windows\Fonts\simkai.ttf",
        r"C:\Windows\Fonts\STKAITI.TTF",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simsun.ttc",
    ]:
        if Path(fp).exists():
            return ImageFont.truetype(fp, size_px)
    return ImageFont.load_default()


def _load_serif_font(size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for fp in [
        r"C:\Windows\Fonts\timesbd.ttf",
        r"C:\Windows\Fonts\georgiab.ttf",
        r"C:\Windows\Fonts\msyhbd.ttc",
    ]:
        if Path(fp).exists():
            return ImageFont.truetype(fp, size_px)
    return ImageFont.load_default()


def _render_bottom_motto_png(
    dst_path: Path,
    board_w_mm: float,
    board_h_mm: float,
    diameter_mm: float,
    ear_offset_y_mm: float,
    dpi: int,
    motto_lines: List[str],
    subtitle: str,
) -> None:
    """根据任意自定义校训/署名动态生成背面底层白丝印 1-bit 纯黑白 PNG。"""
    w_px = int(round(board_w_mm / 25.4 * dpi))
    h_px = int(round(board_h_mm / 25.4 * dpi))
    px_per_mm = w_px / board_w_mm

    im = Image.new("L", (w_px, h_px), 255)
    draw = ImageDraw.Draw(im)

    r_main = diameter_mm * 0.5
    cx = w_px * 0.5
    # 主圆圆心在画布坐标 Y：板顶距主圆圆心为 board_h_mm - r_main
    cy = (board_h_mm - r_main) * px_per_mm
    ear_cy = cy - ear_offset_y_mm * px_per_mm

    # 背面双细装饰圆环（距主圆板边留 2.0mm 安全边）
    r_outer = (r_main - 2.0) * px_per_mm
    r_inner = (r_main - 3.2) * px_per_mm
    draw.ellipse([cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer], outline=0, width=max(2, int(round(0.45 * px_per_mm))))
    draw.ellipse([cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner], outline=0, width=max(1, int(round(0.22 * px_per_mm))))

    # 顶部挂孔装饰白环
    r_ear_ring = 2.75 * px_per_mm
    draw.ellipse(
        [cx - r_ear_ring, ear_cy - r_ear_ring, cx + r_ear_ring, ear_cy + r_ear_ring],
        outline=0,
        width=max(2, int(round(0.45 * px_per_mm))),
    )

    # 居中排布校训文字（支持 1~2 行主校训 + 1 行英文/年份副标题）
    font_main = _load_cjk_font(max(18, int(round(3.6 * px_per_mm))))
    font_sub = _load_serif_font(max(14, int(round(2.5 * px_per_mm))))

    lines = [ln.strip() for ln in motto_lines if ln.strip()][:2]
    if len(lines) == 1:
        draw.text((cx, cy - 2.5 * px_per_mm), lines[0], fill=0, font=font_main, anchor="mm")
    elif len(lines) >= 2:
        draw.text((cx, cy - 6.2 * px_per_mm), lines[0], fill=0, font=font_main, anchor="mm")
        line_half = 10.5 * px_per_mm
        draw.line(
            [(cx - line_half, cy - 1.5 * px_per_mm), (cx + line_half, cy - 1.5 * px_per_mm)],
            fill=0,
            width=max(2, int(round(0.38 * px_per_mm))),
        )
        draw.text((cx, cy + 3.4 * px_per_mm), lines[1], fill=0, font=font_main, anchor="mm")

    if subtitle.strip():
        draw.text((cx, cy + 10.2 * px_per_mm), subtitle.strip(), fill=0, font=font_sub, anchor="mm")

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    im.point(lambda p: 0 if p < 160 else 255, mode="1").save(dst_path)


def craft_universal_badge(
    logo_path: str,
    out_dir: str,
    title: str = "Custom PCB Badge",
    diameter_mm: float = 45.0,
    ear_radius_mm: float = 5.0,
    ear_offset_y_mm: float = 25.0,
    hole_diameter_mm: float = 3.5,
    motto: str = "自强不息,厚德载物",
    subtitle: str = "PCB CRAFT · 2026",
    soldermask: str = "auto",
    gold_mode: str = "hatch",
    target_gold_pct: float = 19.0,
    dpi: int = 305,
) -> Dict[str, Any]:
    """
    通用任意校徽 / Logo 一键 PCB 挂件全自动生成流水线。
    """
    src_p = Path(logo_path)
    out_p = Path(out_dir)
    out_p.mkdir(parents=True, exist_ok=True)

    # 1. 生成单环零缝隙闭合异形板框 DXF
    dxf_path = out_p / f"01_BoardOutLine_{int(round(diameter_mm))}mm_Closed.dxf"
    outline_info = generate_badge_outline(
        str(dxf_path),
        diameter_mm=diameter_mm,
        ear_radius_mm=ear_radius_mm,
        ear_offset_y_mm=ear_offset_y_mm,
        hole_diameter_mm=hole_diameter_mm,
    )
    board_w = float(outline_info["width_mm"])
    board_h = float(outline_info["height_mm"])
    r_main = diameter_mm * 0.5
    board_origin_x = -r_main
    board_origin_y = board_h - r_main  # DXF 坐标系顶边 Y

    # 2. 读取任意校徽并提取前景 + 主色推荐阻焊颜色 + 可选第3色（顶层白丝印）
    cropped_rgb, cropped_fg, color_info, cropped_white = _extract_foreground_and_color(src_p)
    chosen_mask = color_info["recommended_soldermask"] if soldermask == "auto" else soldermask
    if chosen_mask not in JLC_SOLDERMASK_PALETTE:
        chosen_mask = "blue"

    # 3. 按 305 DPI 构建满幅正面原始沉金图（留 1.8mm 安全工艺边 + 顶部挂孔沉金装饰环）
    w_px = int(round(board_w / 25.4 * dpi))
    h_px = int(round(board_h / 25.4 * dpi))
    px_per_mm = w_px / board_w
    cx_px = w_px * 0.5
    cy_px = board_origin_y * px_per_mm
    ear_cy_px = cy_px - ear_offset_y_mm * px_per_mm

    raw_gold = Image.new("L", (w_px, h_px), 255)
    gdraw = ImageDraw.Draw(raw_gold)

    # 顶部挂孔沉金环（外径 6.2mm，内径 4.4mm，与 3.5mm 机械孔间距 0.45mm >= 0.3mm 工厂红线）
    r_ear_out = 3.1 * px_per_mm
    r_ear_in = 2.2 * px_per_mm
    gdraw.ellipse([cx_px - r_ear_out, ear_cy_px - r_ear_out, cx_px + r_ear_out, ear_cy_px + r_ear_out], fill=0)
    gdraw.ellipse([cx_px - r_ear_in, ear_cy_px - r_ear_in, cx_px + r_ear_in, ear_cy_px + r_ear_in], fill=255)

    # 计算前景像素点集到几何中心的最大欧氏半径 r_max，确保圆形/盾形/方形/不规则校徽
    # 所有角点严格落在主圆安全半径 (r_main - 1.8mm) 内，绝不被圆形板框切角或触碰锣边安全区
    safe_radius_px = (r_main - 1.8) * px_per_mm
    fg_ys, fg_xs = np.nonzero(cropped_fg)
    if len(fg_xs) > 0:
        f_cx = (cropped_fg.shape[1] - 1) * 0.5
        f_cy = (cropped_fg.shape[0] - 1) * 0.5
        r_max_px = float(np.sqrt((fg_xs - f_cx) ** 2 + (fg_ys - f_cy) ** 2).max())
    else:
        r_max_px = max(cropped_fg.shape[1], cropped_fg.shape[0]) * 0.5
    fg_img = Image.fromarray(np.where(cropped_fg, 0, 255).astype(np.uint8), mode="L")
    scale = min(
        (2.0 * safe_radius_px) / max(1, fg_img.width),
        (2.0 * safe_radius_px) / max(1, fg_img.height),
        safe_radius_px / max(1.0, r_max_px),
    )
    new_w = max(16, int(round(fg_img.width * scale)))
    new_h = max(16, int(round(fg_img.height * scale)))
    fg_resized = fg_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    paste_x = int(round(cx_px - new_w * 0.5))
    paste_y = int(round(cy_px - new_h * 0.5))
    raw_gold.paste(fg_resized, (paste_x, paste_y))

    raw_gold_path = out_p / "_raw_top_gold.png"
    raw_gold.save(raw_gold_path)

    # 4. 自动检测沉金面积占比：若 > target_gold_pct 自动触发 45° 雕花减金优化！
    final_gold_path = out_p / "02_TopGold_Lite.png"
    compare_path = out_p / "04_Gold_Optimize_Compare.png"
    gold_opt = optimize_enig_gold_layer(
        str(raw_gold_path),
        str(final_gold_path),
        board_width_mm=board_w,
        board_height_mm=board_h,
        mode=gold_mode,
        target_pct=target_gold_pct,
        target_dpi=dpi,
        force=False,
        compare_image=str(compare_path),
    )
    try:
        os.remove(raw_gold_path)
    except OSError:
        pass

    top_gold_align = compute_tight_alignment(
        str(final_gold_path),
        board_width_mm=board_w,
        board_height_mm=board_h,
        board_origin_x=board_origin_x,
        board_origin_y=board_origin_y,
    )

    # 4.5 可选免费第3色（顶层白丝印层）：如原图存在独立内部纯白区域（如剑桥白十字），
    # 自动扣除沉金区 0.20mm 安全隔离带（防丝印压焊盘/露铜），输出 02b_TopSilk_White.png
    top_silk_path: Optional[Path] = None
    top_silk_align: Optional[Dict[str, Any]] = None
    if cropped_white is not None:
        from PIL import ImageFilter

        w_img = Image.fromarray(np.where(cropped_white, 0, 255).astype(np.uint8), mode="L")
        w_resized = w_img.resize((new_w, new_h), Image.Resampling.NEAREST)
        raw_white = Image.new("L", (w_px, h_px), 255)
        raw_white.paste(w_resized, (paste_x, paste_y))
        white_mask_full = np.asarray(raw_white, dtype=np.uint8) < 128

        # 读取最终沉金图并膨胀 0.20mm 作为丝印禁区，严格遵守 DFM 丝印不压沉金规则
        gold_final_mask = np.asarray(Image.open(final_gold_path).convert("L"), dtype=np.uint8) < 128
        pad_px = max(3, int(round(0.20 * px_per_mm)) * 2 + 1)
        if pad_px % 2 == 0:
            pad_px += 1
        gold_keepout = np.asarray(
            Image.fromarray((gold_final_mask.astype(np.uint8) * 255), mode="L").filter(ImageFilter.MaxFilter(pad_px)),
            dtype=np.uint8,
        ) > 127
        safe_white = white_mask_full & (~gold_keepout)
        if int(safe_white.sum()) >= 50:
            top_silk_path = out_p / "02b_TopSilk_White.png"
            Image.fromarray(np.where(safe_white, 0, 255).astype(np.uint8), mode="L").point(
                lambda p: 0 if p < 128 else 255, mode="1"
            ).save(top_silk_path)
            top_silk_align = compute_tight_alignment(
                str(top_silk_path),
                board_width_mm=board_w,
                board_height_mm=board_h,
                board_origin_x=board_origin_x,
                board_origin_y=board_origin_y,
            )

    # 5. 动态生成背面校训底层白丝印图并计算底层精确对齐坐标
    bottom_motto_path = out_p / "03_BottomMotto_Lite.png"
    motto_lines = [s.strip() for s in motto.replace("，", ",").split(",") if s.strip()]
    _render_bottom_motto_png(
        bottom_motto_path,
        board_w_mm=board_w,
        board_h_mm=board_h,
        diameter_mm=diameter_mm,
        ear_offset_y_mm=ear_offset_y_mm,
        dpi=dpi,
        motto_lines=motto_lines,
        subtitle=subtitle,
    )
    bottom_align = compute_tight_alignment(
        str(bottom_motto_path),
        board_width_mm=board_w,
        board_height_mm=board_h,
        board_origin_x=board_origin_x,
        board_origin_y=board_origin_y,
    )

    # 6. 汇总嘉立创工艺报价建议与 EDA 一键导入坐标清单
    mask_meta = JLC_SOLDERMASK_PALETTE[chosen_mask]
    free_size_ok = (board_w <= 100.0) and (board_h <= 100.0)
    enig_free_ok = bool(gold_opt["after"]["enig_free_eligible"])

    manifest: Dict[str, Any] = {
        "title": title,
        "source_logo": str(src_p.resolve()),
        "out_dir": str(out_p.resolve()),
        "color_analysis": color_info,
        "soldermask": {
            "key": chosen_mask,
            "name_cn": mask_meta["cn"],
            "hex": mask_meta["hex"],
            "rgb": list(mask_meta["rgb"]),
        },
        "outline": outline_info,
        "gold_optimization": gold_opt,
        "eda_import_layers": [
            {
                "step": 1,
                "layer": "边框层 (BoardOutLine)",
                "file": str(dxf_path.resolve()),
                "action": "导入 DXF（单位 mm，参考点：图形原点 0,0）",
            },
            {
                "step": 2,
                "layer": "多层非金属化焊盘 (NPTH 挂孔)",
                "file": "原生焊盘",
                "action": f"放置圆形焊盘：直径 {hole_diameter_mm}mm、金属化=否、中心 (0, {ear_offset_y_mm})mm",
            },
            {
                "step": 3,
                "layer": "顶层 (TopLayer) + 顶层阻焊层 (TopSolderMaskLayer)",
                "file": str(final_gold_path.resolve()),
                "width_mm": top_gold_align["tight_width_mm"],
                "height_mm": top_gold_align["tight_height_mm"],
                "start_x_mm": top_gold_align["top_layer_start_x"],
                "start_y_mm": top_gold_align["top_layer_start_y"],
                "action": "导入图片（勾选白色作为背景色、取消反相），原位复制到顶层阻焊层实现露铜沉金",
            },
            {
                "step": 4,
                "layer": "底层丝印层 (BottomSilkLayer)",
                "file": str(bottom_motto_path.resolve()),
                "width_mm": bottom_align["tight_width_mm"],
                "height_mm": bottom_align["tight_height_mm"],
                "start_x_mm": bottom_align["bottom_layer_start_x"],
                "start_y_mm": bottom_align["bottom_layer_start_y"],
                "action": "导入图片到底层丝印层（底层起点 X 已按右边界自动换算，背面正向可读）",
            },
        ],
        "jlc_quote_decision": {
            "free_size_eligible": free_size_ok,
            "enig_free_eligible": enig_free_ok,
            "recommended_order_params": {
                "layers": 2,
                "thickness_mm": 1.6,
                "quantity": 5,
                "delivery": "单片出货",
                "soldermask": mask_meta["cn"],
                "silkscreen": "白色",
                "finish": "沉金 (ENIG 1u\")",
                "order_code": "加嘉立创客编（免费，放背面底部居中）",
                "coupon": "2-4层沉金EDA专用券（板费 ¥0）" if (free_size_ok and enig_free_ok) else "常规付费或改用 OSP 免费券",
            },
            "estimated_cost_cny": {
                "with_enig_coupon_5pcs": "¥0 板费 + 运费（约 ¥6~12）" if (free_size_ok and enig_free_ok) else "约 ¥70~90 + 运费",
                "without_coupon_5pcs": "约 ¥70~90 + 运费",
                "saved_by_auto_hatch_cny": gold_opt["estimated_cost_saved_cny"],
            },
        },
    }

    if top_silk_path is not None and top_silk_align is not None:
        manifest["eda_import_layers"].insert(
            3,
            {
                "step": 3.5,
                "layer": "顶层丝印层 (TopSilkLayer · 免费第3色白丝印)",
                "file": str(top_silk_path.resolve()),
                "width_mm": top_silk_align["tight_width_mm"],
                "height_mm": top_silk_align["tight_height_mm"],
                "start_x_mm": top_silk_align["top_layer_start_x"],
                "start_y_mm": top_silk_align["top_layer_start_y"],
                "action": "导入顶层白丝印层（已自动避让沉金 0.20mm 隔离带，零加价实现 3 色物理工艺）",
            },
        )

    manifest_path = out_p / "05_Manifest_EDA_Coords.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # 7. 生成一页式自包含可视化 HTML 预览与报价决策看板
    report_path = out_p / "06_Report_Dashboard.html"
    generate_badge_html_report(
        manifest=manifest,
        top_gold_png=str(final_gold_path),
        bottom_motto_png=str(bottom_motto_path),
        compare_png=str(compare_path) if compare_path.exists() else None,
        out_html=str(report_path),
        top_silk_png=str(top_silk_path) if top_silk_path is not None else None,
    )
    manifest["manifest_json"] = str(manifest_path.resolve())
    manifest["html_report"] = str(report_path.resolve())
    return manifest
