# -*- coding: utf-8 -*-
"""
面向嘉立创免费客编的「最大内接空白区寻址算法」（JLC Order Code Safe Placer）。

直接解析 Gerber ZIP 中的板框 (GKO)、钻孔 (DRL)、底层丝印 (GBO) 与底层铜皮/焊盘 (GBL)，
在 0.1mm 精度栅格上构建背面占有率地图并施加严格工艺安全膨胀
（避开板边 >= 1.5mm、避开钻孔 >= 1.5mm、避开丝印与焊盘 >= 0.8mm），
利用二维积分图 (Summed-Area Table) 在 O(W*H) 时间内全局搜索能完整容纳
嘉立创最小免费客编框（默认 10.0mm x 1.8mm）的 Top-3 安全居中落点，
并输出高清背面寻址标注图与可直接执行的 lceda-pro 占位脚本。
"""

from __future__ import annotations

import math
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .gold_optimizer import _chamfer_distance_px


def _parse_gerber_format(text: str) -> Tuple[int, float]:
    """解析 Gerber 坐标小数位数与单位换算因子（转换为 mm）。"""
    dec = 5
    m_fs = re.search(r"%FS[LT][AI]X\d(\d)Y\d(\d)\*%", text)
    if m_fs:
        dec = int(m_fs.group(1))
    unit_scale = 25.4 if "%MOIN*%" in text else 1.0
    return dec, unit_scale


def _parse_coord(raw: str, dec: int, unit_scale: float) -> float:
    return (int(raw) / (10**dec)) * unit_scale


def _sample_gerber_arc(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    i_off: float,
    j_off: float,
    ccw: bool,
    step_mm: float = 0.25,
) -> List[Tuple[float, float]]:
    """将 Gerber G02/G03 圆弧精确采样为点列。"""
    cx = x1 + i_off
    cy = y1 + j_off
    r = math.hypot(i_off, j_off)
    if r < 1e-6:
        return [(x1, y1), (x2, y2)]

    a1 = math.atan2(y1 - cy, x1 - cx)
    a2 = math.atan2(y2 - cy, x2 - cx)
    if ccw:
        while a2 <= a1 + 1e-9:
            a2 += 2.0 * math.pi
    else:
        while a2 >= a1 - 1e-9:
            a2 -= 2.0 * math.pi

    arc_len = abs(a2 - a1) * r
    steps = max(8, int(math.ceil(arc_len / step_mm)))
    pts: List[Tuple[float, float]] = []
    for k in range(steps + 1):
        a = a1 + (a2 - a1) * (k / steps)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _extract_gko_polygon(gko_text: str) -> List[Tuple[float, float]]:
    """
    从 GKO 文件提取所有直线与圆弧段，并按端点最近邻串联成一条闭合外框多边形（mm）。
    完美兼容 EasyEDA 导出的乱序圆弧段（如 4 段独立 G03 圆弧）。
    """
    dec, scale = _parse_gerber_format(gko_text)
    segments: List[List[Tuple[float, float]]] = []
    cur_x, cur_y = 0.0, 0.0
    mode = "G01"

    cmd_re = re.compile(
        r"(?:(G0[123]))?"
        r"(?:X([+-]?\d+))?"
        r"(?:Y([+-]?\d+))?"
        r"(?:I([+-]?\d+))?"
        r"(?:J([+-]?\d+))?"
        r"(D0[123])\*"
    )

    for raw_line in gko_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("G04") or line.startswith("%"):
            continue
        m = cmd_re.search(line)
        if not m:
            continue
        g_code, xs, ys, is_, js, d_code = m.groups()
        if g_code:
            mode = g_code
        nx = _parse_coord(xs, dec, scale) if xs is not None else cur_x
        ny = _parse_coord(ys, dec, scale) if ys is not None else cur_y
        if d_code == "D02":
            cur_x, cur_y = nx, ny
        elif d_code == "D01":
            if mode in ("G02", "G03") and (is_ is not None or js is not None):
                io = _parse_coord(is_, dec, scale) if is_ is not None else 0.0
                jo = _parse_coord(js, dec, scale) if js is not None else 0.0
                seg = _sample_gerber_arc(cur_x, cur_y, nx, ny, io, jo, ccw=(mode == "G03"))
            else:
                seg = [(cur_x, cur_y), (nx, ny)]
            segments.append(seg)
            cur_x, cur_y = nx, ny

    if not segments:
        return []

    # 贪心按端点最近邻串联成连续环
    used = [False] * len(segments)
    chain: List[Tuple[float, float]] = list(segments[0])
    used[0] = True

    for _ in range(len(segments) - 1):
        tail = chain[-1]
        best_idx = -1
        best_dist = float("inf")
        best_rev = False
        for i, seg in enumerate(segments):
            if used[i]:
                continue
            d_start = math.hypot(seg[0][0] - tail[0], seg[0][1] - tail[1])
            d_end = math.hypot(seg[-1][0] - tail[0], seg[-1][1] - tail[1])
            if d_start < best_dist:
                best_dist = d_start
                best_idx = i
                best_rev = False
            if d_end < best_dist:
                best_dist = d_end
                best_idx = i
                best_rev = True
        if best_idx < 0:
            break
        used[best_idx] = True
        nxt_seg = list(reversed(segments[best_idx])) if best_rev else segments[best_idx]
        chain.extend(nxt_seg[1:])

    return chain


def _extract_drl_holes(drl_texts: List[str]) -> List[Tuple[float, float, float]]:
    """从全部 DRL 钻孔文件提取 (x_mm, y_mm, diameter_mm) 列表。"""
    holes: List[Tuple[float, float, float]] = []
    for text in drl_texts:
        unit_scale = 25.4 if "INCH" in text.upper() else 1.0
        tools: Dict[str, float] = {}
        cur_tool: Optional[str] = None
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith(";"):
                continue
            m_tdef = re.match(r"^(T\d+)C([0-9.]+)", line)
            if m_tdef:
                tools[m_tdef.group(1)] = float(m_tdef.group(2)) * unit_scale
                continue
            m_tsel = re.match(r"^(T\d+)$", line)
            if m_tsel:
                cur_tool = m_tsel.group(1)
                continue
            m_xy = re.match(r"^X([+-]?[0-9.]+)Y([+-]?[0-9.]+)", line)
            if m_xy and cur_tool in tools:
                holes.append((
                    float(m_xy.group(1)) * unit_scale,
                    float(m_xy.group(2)) * unit_scale,
                    tools[cur_tool],
                ))
    return holes


def _rasterize_gerber_layer(
    text: str,
    min_x: float,
    max_y: float,
    res_mm: float,
    w_px: int,
    h_px: int,
) -> np.ndarray:
    """将 Gerber 丝印/铜皮层（G36/G37 填充区、D01 线段、D03 焊盘）栅格化为布尔掩膜。"""
    dec, scale = _parse_gerber_format(text)
    im = Image.new("L", (w_px, h_px), 0)
    draw = ImageDraw.Draw(im)

    def to_px(x_mm: float, y_mm: float) -> Tuple[float, float]:
        return ((x_mm - min_x) / res_mm, (max_y - y_mm) / res_mm)

    # 解析简单圆形光圈尺寸
    apertures: Dict[str, float] = {}
    for m_ad in re.finditer(r"%ADD(\d+)[CR],([0-9.]+)", text):
        apertures["D" + m_ad.group(1)] = float(m_ad.group(2)) * scale

    cur_x, cur_y = 0.0, 0.0
    cur_d = "D10"
    in_region = False
    region_pts: List[Tuple[float, float]] = []

    cmd_re = re.compile(r"(?:G0[123])?(?:X([+-]?\d+))?(?:Y([+-]?\d+))?(D0[123])\*")
    ap_re = re.compile(r"(?:G54)?(D\d+)\*")

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("G04") or line.startswith("%"):
            continue
        if line == "G36*":
            in_region = True
            region_pts = []
            continue
        if line == "G37*":
            if len(region_pts) >= 3:
                draw.polygon(region_pts, fill=255)
            in_region = False
            region_pts = []
            continue

        m = cmd_re.search(line)
        if m:
            xs, ys, d_code = m.groups()
            nx = _parse_coord(xs, dec, scale) if xs is not None else cur_x
            ny = _parse_coord(ys, dec, scale) if ys is not None else cur_y
            if in_region:
                if d_code == "D02":
                    if len(region_pts) >= 3:
                        draw.polygon(region_pts, fill=255)
                    region_pts = [to_px(nx, ny)]
                elif d_code == "D01":
                    region_pts.append(to_px(nx, ny))
            else:
                dia_mm = apertures.get(cur_d, 0.2)
                w_line = max(1, int(round(dia_mm / res_mm)))
                if d_code == "D01":
                    draw.line([to_px(cur_x, cur_y), to_px(nx, ny)], fill=255, width=w_line)
                elif d_code == "D03":
                    px, py = to_px(nx, ny)
                    r_px = max(1.0, (dia_mm * 0.5) / res_mm)
                    draw.ellipse([px - r_px, py - r_px, px + r_px, py + r_px], fill=255)
            cur_x, cur_y = nx, ny
            continue

        m_ap = ap_re.match(line)
        if m_ap and m_ap.group(1) not in ("D01", "D02", "D03"):
            cur_d = m_ap.group(1)

    return np.asarray(im, dtype=np.uint8) > 0


def _dilate_mask(mask: np.ndarray, radius_mm: float, res_mm: float) -> np.ndarray:
    """利用精确 Chamfer 距离变换对布尔禁区掩膜施加欧氏半径膨胀。"""
    if radius_mm <= 0 or not mask.any():
        return mask.copy()
    # 对取反后的背景算距离变换，背景到禁区的距离 <= radius_mm 即膨胀区域
    bg_dist_mm = _chamfer_distance_px(~mask) * res_mm
    return mask | (bg_dist_mm <= radius_mm)


def _erode_mask(mask: np.ndarray, radius_mm: float, res_mm: float) -> np.ndarray:
    """对板内区域掩膜施加精确向内腐蚀。"""
    if radius_mm <= 0 or not mask.any():
        return mask.copy()
    dist_mm = _chamfer_distance_px(mask) * res_mm
    return mask & (dist_mm > radius_mm)


def _render_spot_preview(
    board_mask: np.ndarray,
    hole_mask: np.ndarray,
    silk_mask: np.ndarray,
    copper_mask: np.ndarray,
    candidates: List[Dict[str, Any]],
    min_x: float,
    max_y: float,
    res_mm: float,
    preview_path: Path,
) -> None:
    """生成背面客编安全寻址可视化预览图（含板框、丝印、钻孔禁区与绿色 Top-3 推荐落点）。"""
    h, w = board_mask.shape
    scale_vis = 2
    img = Image.new("RGB", (w * scale_vis, h * scale_vis), (15, 23, 42))

    # 渲染底层底板 + 丝印 + 铜皮 + 钻孔
    rgb = np.full((h, w, 3), (15, 23, 42), dtype=np.uint8)
    rgb[board_mask] = (20, 56, 114)       # 蓝油背面
    rgb[copper_mask] = (212, 175, 55)     # 底层焊盘/铜皮（金色）
    rgb[silk_mask] = (241, 245, 249)      # 底层白丝印
    rgb[hole_mask] = (239, 68, 68)        # 钻孔及孔边禁区标红示意

    base = (
        Image.fromarray(rgb, mode="RGB")
        .transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        .resize((w * scale_vis, h * scale_vis), Image.Resampling.NEAREST)
    )
    pad = 24
    header_h = 64
    canvas = Image.new("RGB", (w * scale_vis + pad * 2, h * scale_vis + header_h + pad), (15, 23, 42))
    canvas.paste(base, (pad, header_h))
    draw = ImageDraw.Draw(canvas)

    font_title = font_sub = None
    for fp in [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\msyh.ttc"]:
        if Path(fp).exists():
            font_title = ImageFont.truetype(fp, 18)
            font_sub = ImageFont.truetype(fp, 13)
            break
    if font_title is None:
        font_title = ImageFont.load_default()
        font_sub = ImageFont.load_default()

    draw.text((pad, 12), "JLC-DFM Craft | 嘉立创免费客编背面实视安全寻址 (Top-3)", fill=(248, 250, 252), font=font_title)
    if candidates:
        c0 = candidates[0]
        draw.text(
            (pad, 38),
            f"最佳推荐 #1: ({c0['center_x_mm']:.2f}, {c0['center_y_mm']:.2f})mm | 旋转 {c0['angle_deg']}° | 最小安全余量 {c0['clearance_mm']:.2f}mm",
            fill=(74, 222, 128),
            font=font_sub,
        )

    # 在水平翻转后的背面实视画布上标出 Top-3 候选客编框
    colors = [(34, 197, 94), (56, 189, 248), (250, 204, 21)]
    for idx, c in enumerate(candidates):
        col = colors[idx % len(colors)]
        bw = c["box_width_mm"]
        bh = c["box_height_mm"]
        cx_orig_px = (c["center_x_mm"] - min_x) / res_mm
        cx_px = pad + ((w - 1 - cx_orig_px)) * scale_vis
        cy_px = header_h + ((max_y - c["center_y_mm"]) / res_mm) * scale_vis
        hw_px = (bw * 0.5 / res_mm) * scale_vis
        hh_px = (bh * 0.5 / res_mm) * scale_vis
        draw.rectangle([cx_px - hw_px, cy_px - hh_px, cx_px + hw_px, cy_px + hh_px], outline=col, width=3)
        label = f"#{idx + 1} JLCJLCJLC" if idx == 0 else f"#{idx + 1}"
        draw.text((cx_px - hw_px + 4, cy_px - hh_px - 17), label, fill=col, font=font_sub)

    preview_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(preview_path)


def find_safe_order_code_spots(
    zip_path: str,
    code_width_mm: float = 10.0,
    code_height_mm: float = 1.8,
    edge_clearance_mm: float = 1.5,
    hole_clearance_mm: float = 1.5,
    feature_clearance_mm: float = 0.8,
    resolution_mm: float = 0.1,
    top_k: int = 3,
    preview_image: Optional[str] = None,
) -> Dict[str, Any]:
    """
    在 Gerber ZIP 的底层自由空白区中，通过二维积分图全局搜索嘉立创免费客编（JLCJLCJLCJLC）的最佳安全落点。
    """
    zp = Path(zip_path)
    if not zp.exists():
        raise FileNotFoundError(f"Gerber 压缩包不存在: {zp}")

    gko_text = ""
    gbo_text = ""
    gbl_text = ""
    drl_texts: List[str] = []

    with zipfile.ZipFile(zp, "r") as zf:
        for name in zf.namelist():
            up = name.upper()
            if up.endswith(".GKO") or "OUTLINE" in up:
                gko_text = zf.read(name).decode("utf-8", errors="ignore")
            elif up.endswith(".GBO") or "BOTTOMSILK" in up:
                gbo_text = zf.read(name).decode("utf-8", errors="ignore")
            elif up.endswith(".GBL") or "BOTTOMLAYER" in up:
                gbl_text = zf.read(name).decode("utf-8", errors="ignore")
            elif up.endswith(".DRL"):
                drl_texts.append(zf.read(name).decode("utf-8", errors="ignore"))

    if not gko_text:
        raise ValueError("Gerber 压缩包中未找到板框层 (GKO)，无法执行客编安全寻址")

    poly = _extract_gko_polygon(gko_text)
    if len(poly) < 3:
        raise ValueError("无法从 GKO 板框层解析有效闭合多边形")

    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    board_w = max_x - min_x
    board_h = max_y - min_y
    board_cx = (min_x + max_x) * 0.5
    board_cy = (min_y + max_y) * 0.5

    # 为栅格增加 1mm 外边距，避免边界裁剪
    pad_mm = 1.0
    g_min_x = min_x - pad_mm
    g_max_y = max_y + pad_mm
    w_px = int(math.ceil((board_w + 2.0 * pad_mm) / resolution_mm)) + 1
    h_px = int(math.ceil((board_h + 2.0 * pad_mm) / resolution_mm)) + 1

    # 1. 栅格化板内区域
    board_im = Image.new("L", (w_px, h_px), 0)
    poly_px = [((x - g_min_x) / resolution_mm, (g_max_y - y) / resolution_mm) for x, y in poly]
    ImageDraw.Draw(board_im).polygon(poly_px, fill=255)
    board_mask = np.asarray(board_im, dtype=np.uint8) > 0

    # 2. 栅格化钻孔并膨胀
    holes = _extract_drl_holes(drl_texts)
    hole_im = Image.new("L", (w_px, h_px), 0)
    hdraw = ImageDraw.Draw(hole_im)
    for hx, hy, hdia in holes:
        px = (hx - g_min_x) / resolution_mm
        py = (g_max_y - hy) / resolution_mm
        r_px = (hdia * 0.5) / resolution_mm
        hdraw.ellipse([px - r_px, py - r_px, px + r_px, py + r_px], fill=255)
    hole_raw = np.asarray(hole_im, dtype=np.uint8) > 0
    hole_forbidden = _dilate_mask(hole_raw, hole_clearance_mm, resolution_mm)

    # 3. 栅格化底层丝印与底层铜皮并膨胀
    silk_raw = _rasterize_gerber_layer(gbo_text, g_min_x, g_max_y, resolution_mm, w_px, h_px) if gbo_text else np.zeros((h_px, w_px), dtype=bool)
    copper_raw = _rasterize_gerber_layer(gbl_text, g_min_x, g_max_y, resolution_mm, w_px, h_px) if gbl_text else np.zeros((h_px, w_px), dtype=bool)
    feature_forbidden = _dilate_mask(silk_raw | copper_raw, feature_clearance_mm, resolution_mm)

    # 4. 组合严格自由空间
    safe_interior = _erode_mask(board_mask, edge_clearance_mm, resolution_mm)
    free_mask = safe_interior & (~hole_forbidden) & (~feature_forbidden)

    # 计算自由空间内部到最近禁区的真实距离裕度
    margin_map_mm = _chamfer_distance_px(free_mask) * resolution_mm

    # 5. 二维积分图 O(W*H) 全局扫描 0° 与 90° 候选客编框
    blocked = (~free_mask).astype(np.int32)
    sat = np.zeros((h_px + 1, w_px + 1), dtype=np.int32)
    sat[1:, 1:] = blocked.cumsum(axis=0).cumsum(axis=1)

    raw_candidates: List[Dict[str, Any]] = []
    orientations = [
        (0, code_width_mm, code_height_mm),
        (90, code_height_mm, code_width_mm),
    ]

    for angle, bw_mm, bh_mm in orientations:
        bw_px = max(2, int(math.ceil(bw_mm / resolution_mm)))
        bh_px = max(2, int(math.ceil(bh_mm / resolution_mm)))
        if bw_px >= w_px or bh_px >= h_px:
            continue

        # 向量化 O(1) 窗口求和：0 表示整块客编框完全零碰撞
        sums = (
            sat[bh_px:, bw_px:]
            - sat[:-bh_px, bw_px:]
            - sat[bh_px:, :-bw_px]
            + sat[:-bh_px, :-bw_px]
        )
        valid_ys, valid_xs = np.where(sums == 0)
        if len(valid_ys) == 0:
            continue

        # 按 0.4mm 步长降采样候选点，兼顾精度与速度
        stride = max(1, int(round(0.4 / resolution_mm)))
        keep = (valid_ys % stride == 0) & (valid_xs % stride == 0)
        if not keep.any():
            keep = np.ones_like(valid_ys, dtype=bool)

        for y0, x0 in zip(valid_ys[keep], valid_xs[keep]):
            cy_px = y0 + bh_px * 0.5
            cx_px = x0 + bw_px * 0.5
            cx_mm = g_min_x + cx_px * resolution_mm
            cy_mm = g_max_y - cy_px * resolution_mm

            # 取框内最小裕度作为真实安全间距
            min_clear = float(margin_map_mm[y0 : y0 + bh_px, x0 : x0 + bw_px].min())
            # 综合美学与工程评分：
            # 1) 0° 水平优先 (+3.0)；2) 水平越居中越好；3) 离障碍裕度越大越好；4) 优先板面下半部边缘落款区
            sym_penalty = abs(cx_mm - board_cx) / max(board_w * 0.5, 1.0)
            lower_bonus = 3.2 if cy_mm < board_cy else 0.0
            horiz_bonus = 3.0 if angle == 0 else 0.0
            score = horiz_bonus + min_clear * 2.0 - sym_penalty * 5.0 + lower_bonus

            raw_candidates.append({
                "center_x_mm": round(cx_mm, 3),
                "center_y_mm": round(cy_mm, 3),
                "rel_x_mm": round(cx_mm - board_cx, 3),
                "rel_y_mm": round(cy_mm - board_cy, 3),
                "angle_deg": angle,
                "box_width_mm": bw_mm,
                "box_height_mm": bh_mm,
                "clearance_mm": round(min_clear + feature_clearance_mm, 3),
                "score": round(score, 4),
            })

    # 严格矩形零重叠互斥（NMS）：选出互不交叠的 Top-K 最佳位置
    raw_candidates.sort(key=lambda item: item["score"], reverse=True)
    selected: List[Dict[str, Any]] = []
    for cand in raw_candidates:
        no_overlap = True
        for s in selected:
            dx = abs(cand["center_x_mm"] - s["center_x_mm"])
            dy = abs(cand["center_y_mm"] - s["center_y_mm"])
            min_dx = (cand["box_width_mm"] + s["box_width_mm"]) * 0.5 + 1.0
            min_dy = (cand["box_height_mm"] + s["box_height_mm"]) * 0.5 + 1.0
            if dx < min_dx and dy < min_dy:
                no_overlap = False
                break
        if no_overlap:
            selected.append(cand)
            if len(selected) >= top_k:
                break

    preview_saved = None
    if preview_image:
        pp = Path(preview_image)
        _render_spot_preview(board_mask, hole_raw, silk_raw, copper_raw, selected, g_min_x, g_max_y, resolution_mm, pp)
        preview_saved = str(pp.resolve())

    # 生成可直接喂给嘉立创 EDA V4.1 官方 CLI 的客编占位符放置代码（供用户或 Agent 一键调用）
    eda_snippet = None
    if selected:
        best = selected[0]
        eda_snippet = (
            f"// 在嘉立创 EDA PCB 底层丝印层放置免费客编占位符 JLCJLCJLCJLC\n"
            f"// 推荐坐标: X={best['center_x_mm']}mm, Y={best['center_y_mm']}mm, 旋转={best['angle_deg']}°\n"
            f"await eda.pcb_PrimitiveString.create(EPCB_LayerId.BOTTOM_SILKSCREEN, "
            f"{round(best['center_x_mm'] / 0.0254, 2)}, {round(best['center_y_mm'] / 0.0254, 2)}, "
            f"'JLCJLCJLCJLC', undefined, 39.37, 6.0, undefined, {best['angle_deg']}, false, true);"
        )

    return {
        "zip_path": str(zp.resolve()),
        "board_bbox_mm": {
            "min_x": round(min_x, 3),
            "max_x": round(max_x, 3),
            "min_y": round(min_y, 3),
            "max_y": round(max_y, 3),
            "width_mm": round(board_w, 3),
            "height_mm": round(board_h, 3),
        },
        "hole_count": len(holes),
        "code_box_mm": {"width_mm": code_width_mm, "height_mm": code_height_mm},
        "free_area_mm2": round(float(free_mask.sum()) * (resolution_mm**2), 2),
        "found_count": len(selected),
        "candidates": selected,
        "preview_image": preview_saved,
        "lceda_cli_snippet": eda_snippet,
        "status": "FOUND" if selected else "NO_SPACE",
    }
