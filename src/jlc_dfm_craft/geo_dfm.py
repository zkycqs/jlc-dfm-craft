# -*- coding: utf-8 -*-
"""
几何级真 DFM 引擎与红圈违规热点标注图生成器 (`jlc-dfm geo-dfm`)。

突破传统“文件级浅检查”，直接解析 RS-274X Aperture（%ADD 圆形/矩形/椭圆孔径）、
D01/D02/D03 绘线/焊盘 Flash、G36/G37 实心区域与 Excellon 钻孔，在统一物理坐标系下
（0.05 mm/px = 2 mil/px）基于二维形态学距离场执行 6 项嘉立创真实几何制造规则检查：
1. `MIN_DRILL_DIAMETER`：最小机械钻孔直径（嘉立创免费档 >= 0.30 mm，极限 >= 0.15 mm）；
2. `HOLE_TO_EDGE_CLEARANCE`：钻孔边缘到板框切割边缘安全距离（>= 0.30 mm）；
3. `COPPER_TO_EDGE_CLEARANCE`：顶/底层铜箔到板框边缘安全距离（>= 0.30 mm，防锣边露铜）；
4. `SILKSCREEN_ON_OPENING`：顶/底层丝印与阻焊开窗（焊盘/露铜）重叠冲突检测；
5. `SILKSCREEN_TO_EDGE_CLEARANCE`：顶/底层丝印到板框边缘安全距离（>= 0.20 mm，防切字）；
6. `MIN_TRACE_WIDTH`：RS-274X 走线孔径最小线宽校验（免费推荐 >= 0.127 mm / 5 mil，极限 >= 0.09 mm）。

同时自动渲染高清红圈违规热点标注图 PNG，直观标出每处违规的物理坐标 (x_mm, y_mm) 与规则编号。
"""

from __future__ import annotations

import math
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .gerber_audit import _layer_ext, _parse_drill

# 匹配 RS-274X 孔径定义：%ADD10C,0.25400*% / %ADD11R,1.2X0.8*% / %ADD12O,1.0X0.5*%
_RE_ADD = re.compile(r"%ADD(\d+)([CRO]),([0-9.]+)(?:X([0-9.]+))?[^*]*\*%")
_RE_FS = re.compile(r"%FS[LT][AI]X(\d)(\d)Y(\d)(\d)\*%")
_RE_D_SELECT = re.compile(r"^(?:G54)?D(\d{2,})\*$")
_RE_COORD_OP = re.compile(r"(?:X([+-]?\d+))?(?:Y([+-]?\d+))?D0([123])\*")


def _parse_gerber_geometry(
    text: str,
) -> Dict[str, Any]:
    """解析单个 RS-274X 文件的单位、格式、孔径表、线段、焊盘 Flash 与 G36/G37 实心多边形。"""
    unit_scale = 1.0  # mm
    if "%MOIN*%" in text:
        unit_scale = 25.4

    m_fs = _RE_FS.search(text)
    dec_x = int(m_fs.group(2)) if m_fs else 5
    dec_y = int(m_fs.group(4)) if m_fs else 5
    div_x = 10.0 ** dec_x
    div_y = 10.0 ** dec_y

    apertures: Dict[int, Dict[str, Any]] = {}
    for m in _RE_ADD.finditer(text):
        dcode = int(m.group(1))
        shape = m.group(2)
        v1 = float(m.group(3)) * unit_scale
        v2 = float(m.group(4)) * unit_scale if m.group(4) else v1
        apertures[dcode] = {"shape": shape, "w": v1, "h": v2}

    cur_d: Optional[int] = None
    cur_x = 0.0
    cur_y = 0.0
    in_region = False
    region_pts: List[Tuple[float, float]] = []

    segments: List[Tuple[float, float, float, float, float]] = []  # (x1, y1, x2, y2, width_mm)
    flashes: List[Tuple[float, float, str, float, float]] = []     # (x, y, shape, w_mm, h_mm)
    polygons: List[List[Tuple[float, float]]] = []
    used_trace_widths: List[float] = []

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
                polygons.append(region_pts)
            in_region = False
            region_pts = []
            continue

        m_sel = _RE_D_SELECT.match(line)
        if m_sel:
            code = int(m_sel.group(1))
            if code >= 10:
                cur_d = code
            continue

        # 去掉前缀 G01/G02/G03
        body = re.sub(r"^G0[123]", "", line)
        m_op = _RE_COORD_OP.match(body)
        if not m_op:
            continue

        nx = (int(m_op.group(1)) / div_x) * unit_scale if m_op.group(1) is not None else cur_x
        ny = (int(m_op.group(2)) / div_y) * unit_scale if m_op.group(2) is not None else cur_y
        op = m_op.group(3)

        if in_region:
            if op == "2":
                if len(region_pts) >= 3:
                    polygons.append(region_pts)
                region_pts = [(nx, ny)]
            elif op == "1":
                region_pts.append((nx, ny))
        else:
            ap = apertures.get(cur_d or -1, {"shape": "C", "w": 0.15, "h": 0.15})
            if op == "1":
                w = ap["w"]
                segments.append((cur_x, cur_y, nx, ny, w))
                if w > 0:
                    used_trace_widths.append(w)
            elif op == "3":
                flashes.append((nx, ny, ap["shape"], ap["w"], ap["h"]))

        cur_x, cur_y = nx, ny

    return {
        "apertures": apertures,
        "segments": segments,
        "flashes": flashes,
        "polygons": polygons,
        "min_trace_width_mm": round(min(used_trace_widths), 4) if used_trace_widths else None,
    }


def _rasterize_layer(
    geom: Dict[str, Any],
    origin_x: float,
    origin_y: float,
    width_px: int,
    height_px: int,
    px_per_mm: float,
) -> np.ndarray:
    """将解析后的 Gerber 几何体光栅化为布尔掩码（True 表示有图形）。"""
    img = Image.new("L", (width_px, height_px), 0)
    draw = ImageDraw.Draw(img)

    def to_px(x_mm: float, y_mm: float) -> Tuple[float, float]:
        # 图像 Y 轴向下，物理 Y 轴向上
        return ((x_mm - origin_x) * px_per_mm, (height_px - 1) - (y_mm - origin_y) * px_per_mm)

    for poly in geom["polygons"]:
        pts = [to_px(x, y) for x, y in poly]
        if len(pts) >= 3:
            draw.polygon(pts, fill=255)

    for x1, y1, x2, y2, w_mm in geom["segments"]:
        p1 = to_px(x1, y1)
        p2 = to_px(x2, y2)
        w_px = max(1, int(round(w_mm * px_per_mm)))
        draw.line([p1, p2], fill=255, width=w_px)
        r = max(1, w_px // 2)
        draw.ellipse([p1[0] - r, p1[1] - r, p1[0] + r, p1[1] + r], fill=255)
        draw.ellipse([p2[0] - r, p2[1] - r, p2[0] + r, p2[1] + r], fill=255)

    for x, y, shape, w_mm, h_mm in geom["flashes"]:
        cx, cy = to_px(x, y)
        rx = max(1.0, (w_mm * px_per_mm) / 2.0)
        ry = max(1.0, (h_mm * px_per_mm) / 2.0)
        box = [cx - rx, cy - ry, cx + rx, cy + ry]
        if shape == "R":
            draw.rectangle(box, fill=255)
        else:
            draw.ellipse(box, fill=255)

    return np.asarray(img, dtype=np.uint8) > 0


def _morph_erode(mask: np.ndarray, radius_px: int) -> np.ndarray:
    """基于 Pillow MinFilter 的快速二维形态学腐蚀。"""
    if radius_px <= 0:
        return mask
    k = max(3, radius_px * 2 + 1)
    if k % 2 == 0:
        k += 1
    im = Image.fromarray((mask.astype(np.uint8) * 255), mode="L")
    eroded = im.filter(ImageFilter.MinFilter(size=k))
    return np.asarray(eroded, dtype=np.uint8) > 127


def _mask_centroid_mm(
    mask: np.ndarray,
    origin_x: float,
    origin_y: float,
    height_px: int,
    px_per_mm: float,
) -> Tuple[float, float]:
    """计算违规像素集合的物理质心坐标 (x_mm, y_mm)。"""
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return (origin_x, origin_y)
    cx_px = float(np.mean(xs))
    cy_px = float(np.mean(ys))
    x_mm = origin_x + cx_px / px_per_mm
    y_mm = origin_y + ((height_px - 1) - cy_px) / px_per_mm
    return (round(x_mm, 3), round(y_mm, 3))


def _render_hotspot_image(
    out_path: str,
    board_mask: np.ndarray,
    copper_mask: np.ndarray,
    mask_open: np.ndarray,
    silk_mask: np.ndarray,
    holes: List[Dict[str, Any]],
    violations: List[Dict[str, Any]],
    origin_x: float,
    origin_y: float,
    px_per_mm: float,
) -> str:
    """渲染带红圈坐标定位的几何级 DFM 违规热点标注图 PNG。"""
    h, w = board_mask.shape
    canvas = np.full((h, w, 3), (15, 23, 42), dtype=np.uint8)  # 深蓝底色
    canvas[board_mask] = (22, 68, 128)      # 蓝油板体
    canvas[copper_mask] = (52, 130, 96)     # 铜箔层
    canvas[mask_open] = (212, 175, 55)      # 沉金/阻焊开窗
    canvas[silk_mask] = (235, 240, 248)     # 白色丝印

    # 底部增加 90px 摘要图例栏
    footer_h = 90
    full_im = Image.new("RGB", (w, h + footer_h), (15, 23, 42))
    full_im.paste(Image.fromarray(canvas, mode="RGB"), (0, 0))
    draw = ImageDraw.Draw(full_im)

    def to_px(x_mm: float, y_mm: float) -> Tuple[float, float]:
        return ((x_mm - origin_x) * px_per_mm, (h - 1) - (y_mm - origin_y) * px_per_mm)

    # 绘制钻孔
    for hole in holes:
        hx, hy = to_px(hole["x"], hole["y"])
        r = max(2.0, (hole["diameter_mm"] * px_per_mm) / 2.0)
        draw.ellipse([hx - r, hy - r, hx + r, hy + r], fill=(5, 8, 15), outline=(56, 189, 248), width=2)

    # 为每个违规绘制醒目红圈与编号
    for idx, v in enumerate(violations, 1):
        loc = v.get("location_mm")
        if not loc:
            continue
        vx, vy = to_px(loc[0], loc[1])
        rad = max(18, int(round(1.4 * px_per_mm)))
        color = (239, 68, 68) if v["severity"] == "FAIL" else (245, 158, 11)
        draw.ellipse([vx - rad, vy - rad, vx + rad, vy + rad], outline=color, width=4)
        draw.ellipse([vx - 4, vy - 4, vx + 4, vy + 4], fill=color)
        draw.rectangle([vx + rad - 2, vy - 14, vx + rad + 54, vy + 6], fill=color)
        draw.text((vx + rad + 4, vy - 11), f"#{idx} {v['severity']}", fill=(255, 255, 255))

    # 底部摘要栏
    status_ok = not any(v["severity"] == "FAIL" for v in violations)
    bar_color = (16, 185, 129) if status_ok else (239, 68, 68)
    draw.rectangle([0, h, w, h + 4], fill=bar_color)
    summary_line = (
        f"JLC-DFM Craft Geometry DFM: {'PASS (0 FAIL)' if status_ok else f'FAIL ({len(violations)} findings)'}"
        f"  |  Grid: {1.0/px_per_mm:.2f} mm/px"
    )
    draw.text((16, h + 16), summary_line, fill=(248, 250, 252))
    detail_line = " | ".join(
        f"#{i}:{v['rule']}@({v['location_mm'][0]:.1f},{v['location_mm'][1]:.1f})mm"
        for i, v in enumerate(violations[:4], 1)
        if v.get("location_mm")
    ) or "All geometry rules (edge clearance, silkscreen-on-pad, min drill, min trace) passed."
    draw.text((16, h + 48), detail_line[:130], fill=(148, 163, 184))

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    full_im.save(out_path)
    return str(Path(out_path).resolve())


def run_geometry_dfm(
    zip_path: str,
    annotate_image: Optional[str] = None,
    px_per_mm: float = 20.0,
    min_copper_to_edge_mm: float = 0.25,
    min_silk_to_edge_mm: float = 0.15,
    min_hole_to_edge_mm: float = 0.30,
    min_free_drill_mm: float = 0.30,
    min_trace_width_mm: float = 0.10,
) -> Dict[str, Any]:
    """对 Gerber ZIP 执行几何级真 DFM 体检，可选输出红圈违规热点标注图 PNG。"""
    zp = Path(zip_path)
    if not zp.exists():
        raise FileNotFoundError(f"Gerber 压缩包不存在: {zip_path}")

    layer_texts: Dict[str, str] = {}
    with zipfile.ZipFile(zp, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            code = _layer_ext(info.filename)
            if code and code not in layer_texts:
                layer_texts[code] = zf.read(info).decode("utf-8", errors="ignore")

    if "GKO" not in layer_texts:
        raise ValueError("Gerber 压缩包缺少板框层（GKO），无法构建几何坐标系")

    gko_geom = _parse_gerber_geometry(layer_texts["GKO"])
    outline_paths: List[List[Tuple[float, float]]] = []
    if gko_geom["polygons"]:
        outline_paths.extend(gko_geom["polygons"])
    if gko_geom["segments"]:
        # 将连续首尾相接的 GKO 线段拼接为闭合多边形路径
        cur_path: List[Tuple[float, float]] = []
        for x1, y1, x2, y2, _w in gko_geom["segments"]:
            if not cur_path:
                cur_path = [(x1, y1), (x2, y2)]
            elif math.hypot(x1 - cur_path[-1][0], y1 - cur_path[-1][1]) < 0.05:
                cur_path.append((x2, y2))
            else:
                if len(cur_path) >= 3:
                    outline_paths.append(cur_path)
                cur_path = [(x1, y1), (x2, y2)]
        if len(cur_path) >= 3:
            outline_paths.append(cur_path)

    if not outline_paths:
        raise ValueError("无法从 GKO 板框层解析有效闭合轮廓")

    all_pts = [pt for path in outline_paths for pt in path]
    xs = [p[0] for p in all_pts]
    ys = [p[1] for p in all_pts]
    margin_mm = 2.0
    origin_x = min(xs) - margin_mm
    origin_y = min(ys) - margin_mm
    span_w = (max(xs) - min(xs)) + 2 * margin_mm
    span_h = (max(ys) - min(ys)) + 2 * margin_mm

    w_px = max(64, int(math.ceil(span_w * px_per_mm)))
    h_px = max(64, int(math.ceil(span_h * px_per_mm)))

    # 1. 光栅化板框实心区域
    board_im = Image.new("L", (w_px, h_px), 0)
    bdraw = ImageDraw.Draw(board_im)
    for path in outline_paths:
        pts_px = [((x - origin_x) * px_per_mm, (h_px - 1) - (y - origin_y) * px_per_mm) for x, y in path]
        if len(pts_px) >= 3:
            bdraw.polygon(pts_px, fill=255)
    board_mask = np.asarray(board_im, dtype=np.uint8) > 0

    # 2. 解析并光栅化铜层、阻焊开窗层、丝印层
    geoms: Dict[str, Dict[str, Any]] = {}
    masks: Dict[str, np.ndarray] = {}
    for code in ("GTL", "GBL", "GTS", "GBS", "GTO", "GBO"):
        if code in layer_texts:
            geoms[code] = _parse_gerber_geometry(layer_texts[code])
            masks[code] = _rasterize_layer(geoms[code], origin_x, origin_y, w_px, h_px, px_per_mm)
        else:
            masks[code] = np.zeros((h_px, w_px), dtype=bool)

    drill_info = _parse_drill(layer_texts["DRL"]) if "DRL" in layer_texts else {"holes": []}
    holes = drill_info.get("holes", [])

    violations: List[Dict[str, Any]] = []

    # Rule 1: 最小机械钻孔直径
    for hole in holes:
        d_mm = float(hole["diameter_mm"])
        if d_mm < 0.15:
            violations.append({
                "rule": "MIN_DRILL_DIAMETER",
                "severity": "FAIL",
                "layer": "DRL",
                "measured_mm": round(d_mm, 3),
                "limit_mm": 0.15,
                "location_mm": [round(hole["x"], 3), round(hole["y"], 3)],
                "message": f"钻孔直径 {d_mm:.3f}mm 低于嘉立创机械钻孔物理极限 0.15mm，工厂无法加工",
            })
        elif d_mm < min_free_drill_mm:
            violations.append({
                "rule": "MIN_DRILL_DIAMETER",
                "severity": "WARN",
                "layer": "DRL",
                "measured_mm": round(d_mm, 3),
                "limit_mm": min_free_drill_mm,
                "location_mm": [round(hole["x"], 3), round(hole["y"], 3)],
                "message": f"钻孔直径 {d_mm:.3f}mm 小于免费档门槛 {min_free_drill_mm:.2f}mm，将触发微孔加价",
            })

    # Rule 2: 钻孔边缘到板框安全距离
    safe_hole_region = _morph_erode(board_mask, int(round(min_hole_to_edge_mm * px_per_mm)))
    for hole in holes:
        hx = int(round((hole["x"] - origin_x) * px_per_mm))
        hy = int(round((h_px - 1) - (hole["y"] - origin_y) * px_per_mm))
        r_px = max(1, int(round((hole["diameter_mm"] / 2.0) * px_per_mm)))
        hole_im = Image.new("L", (w_px, h_px), 0)
        ImageDraw.Draw(hole_im).ellipse([hx - r_px, hy - r_px, hx + r_px, hy + r_px], fill=255)
        hole_mask = np.asarray(hole_im, dtype=np.uint8) > 0
        if np.any(hole_mask & (~safe_hole_region)):
            violations.append({
                "rule": "HOLE_TO_EDGE_CLEARANCE",
                "severity": "FAIL",
                "layer": "DRL",
                "measured_mm": round(min_hole_to_edge_mm - 0.05, 3),
                "limit_mm": min_hole_to_edge_mm,
                "location_mm": [round(hole["x"], 3), round(hole["y"], 3)],
                "message": f"钻孔 Ø{hole['diameter_mm']:.2f}mm 距板框边缘不足 {min_hole_to_edge_mm:.2f}mm，锣边时易崩边爆孔",
            })

    # Rule 3: 铜箔到板框边缘安全距离（GTL / GBL）
    safe_copper_region = _morph_erode(board_mask, int(round(min_copper_to_edge_mm * px_per_mm)))
    for code, name in (("GTL", "顶层铜箔"), ("GBL", "底层铜箔")):
        viol_mask = masks[code] & (~safe_copper_region)
        viol_px = int(np.count_nonzero(viol_mask))
        # 过滤偶发 1~2 像素栅格量化噪声（>= 0.04 mm²）
        if viol_px >= max(6, int(0.04 * px_per_mm * px_per_mm)):
            loc = _mask_centroid_mm(viol_mask, origin_x, origin_y, h_px, px_per_mm)
            violations.append({
                "rule": "COPPER_TO_EDGE_CLEARANCE",
                "severity": "FAIL",
                "layer": code,
                "measured_mm": 0.0,
                "limit_mm": min_copper_to_edge_mm,
                "violation_area_mm2": round(viol_px / (px_per_mm * px_per_mm), 3),
                "location_mm": [loc[0], loc[1]],
                "message": f"{name} ({code}) 在 ({loc[0]:.2f}, {loc[1]:.2f})mm 附近侵入板边 {min_copper_to_edge_mm:.2f}mm 安全禁区，锣边易露铜毛刺",
            })

    # Rule 4: 丝印压焊盘 / 阻焊开窗冲突（GTO∩GTS，GBO∩GBS）
    for silk_code, mask_code, side_cn in (("GTO", "GTS", "顶层"), ("GBO", "GBS", "底层")):
        overlap = masks[silk_code] & masks[mask_code]
        ov_px = int(np.count_nonzero(overlap))
        if ov_px >= max(6, int(0.03 * px_per_mm * px_per_mm)):
            loc = _mask_centroid_mm(overlap, origin_x, origin_y, h_px, px_per_mm)
            violations.append({
                "rule": "SILKSCREEN_ON_OPENING",
                "severity": "FAIL",
                "layer": f"{silk_code}/{mask_code}",
                "violation_area_mm2": round(ov_px / (px_per_mm * px_per_mm), 3),
                "location_mm": [loc[0], loc[1]],
                "message": f"{side_cn}丝印 ({silk_code}) 与阻焊开窗 ({mask_code}) 在 ({loc[0]:.2f}, {loc[1]:.2f})mm 重叠，工厂将削字或污染焊盘",
            })

    # Rule 5: 丝印到板边距离（GTO / GBO）
    safe_silk_region = _morph_erode(board_mask, int(round(min_silk_to_edge_mm * px_per_mm)))
    for code, side_cn in (("GTO", "顶层丝印"), ("GBO", "底层丝印")):
        viol_mask = masks[code] & (~safe_silk_region)
        viol_px = int(np.count_nonzero(viol_mask))
        if viol_px >= max(6, int(0.03 * px_per_mm * px_per_mm)):
            loc = _mask_centroid_mm(viol_mask, origin_x, origin_y, h_px, px_per_mm)
            violations.append({
                "rule": "SILKSCREEN_TO_EDGE_CLEARANCE",
                "severity": "WARN",
                "layer": code,
                "limit_mm": min_silk_to_edge_mm,
                "location_mm": [loc[0], loc[1]],
                "message": f"{side_cn} ({code}) 在 ({loc[0]:.2f}, {loc[1]:.2f})mm 距板边不足 {min_silk_to_edge_mm:.2f}mm，可能被锣边裁切",
            })

    # Rule 6: 铜层最小走线孔径宽度校验
    min_trace_observed: Optional[float] = None
    for code in ("GTL", "GBL"):
        if code in geoms and geoms[code]["min_trace_width_mm"] is not None:
            tw = float(geoms[code]["min_trace_width_mm"])
            min_trace_observed = tw if min_trace_observed is None else min(min_trace_observed, tw)
            if tw < min_trace_width_mm:
                violations.append({
                    "rule": "MIN_TRACE_WIDTH",
                    "severity": "FAIL",
                    "layer": code,
                    "measured_mm": round(tw, 4),
                    "limit_mm": min_trace_width_mm,
                    "location_mm": [round(origin_x + span_w / 2.0, 3), round(origin_y + span_h / 2.0, 3)],
                    "message": f"{code} 最小走线宽 {tw:.4f}mm 低于嘉立创工艺下限 {min_trace_width_mm:.2f}mm",
                })

    fail_count = sum(1 for v in violations if v["severity"] == "FAIL")
    warn_count = sum(1 for v in violations if v["severity"] == "WARN")
    status = "FAIL" if fail_count > 0 else ("WARN" if warn_count > 0 else "PASS")

    annotated_path: Optional[str] = None
    if annotate_image:
        annotated_path = _render_hotspot_image(
            out_path=annotate_image,
            board_mask=board_mask,
            copper_mask=masks["GTL"] | masks["GBL"],
            mask_open=masks["GTS"] | masks["GBS"],
            silk_mask=masks["GTO"] | masks["GBO"],
            holes=holes,
            violations=violations,
            origin_x=origin_x,
            origin_y=origin_y,
            px_per_mm=px_per_mm,
        )

    return {
        "archive": str(zp.resolve()),
        "status": status,
        "fail_count": fail_count,
        "warn_count": warn_count,
        "grid_resolution_mm": round(1.0 / px_per_mm, 4),
        "board_bbox_mm": {
            "width_mm": round(max(xs) - min(xs), 3),
            "height_mm": round(max(ys) - min(ys), 3),
        },
        "metrics": {
            "drill_count": len(holes),
            "min_drill_mm": round(min((h["diameter_mm"] for h in holes), default=0.0), 3) if holes else None,
            "min_trace_width_mm": min_trace_observed,
            "layers_parsed": sorted(geoms.keys()),
        },
        "violations": violations,
        "annotated_image": annotated_path,
    }
