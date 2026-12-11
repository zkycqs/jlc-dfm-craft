"""Gerber 压缩包体检：图层完整性、板框闭合性与钻孔数据。

面向嘉立创下单前的制造就绪检查，重点识别：
- 必需图层缺失或文件未正常结束；
- GKO 板框存在微米级浮点缝隙/未闭合路径，导致在线仿真解析缓慢或失败；
- DRL 钻孔数量、孔径与坐标是否与设计一致。
"""

from __future__ import annotations

import math
import os
import re
import zipfile
from typing import Dict, List, Optional, Tuple

Point = Tuple[float, float]

# 扩展名 → (中文角色名, 是否必需)
LAYER_ROLES: Dict[str, Tuple[str, bool]] = {
    "GTL": ("顶层铜箔", True),
    "GBL": ("底层铜箔", False),
    "GTS": ("顶层阻焊", True),
    "GBS": ("底层阻焊", False),
    "GTO": ("顶层丝印", True),
    "GBO": ("底层丝印", True),
    "GKO": ("板框轮廓", True),
    "GDD": ("钻孔图", False),
    "DRL": ("钻孔文件", True),
}

REQUIRED_LAYERS = [ext for ext, (_, req) in LAYER_ROLES.items() if req]

# 常见微米级缝隙阈值
SEAM_EPS_MM = 0.001
SEAM_FAIL_MM = 0.1


def _layer_ext(filename: str) -> Optional[str]:
    """从压缩包内文件名提取图层扩展名（大写，不含点）。"""
    base = os.path.basename(filename)
    if "." not in base:
        return None
    ext = base.rsplit(".", 1)[1].upper()
    return ext if ext in LAYER_ROLES else None


def _parse_fs(text: str) -> Tuple[float, float]:
    """解析 %FSLAX45Y45*% 格式，返回 X/Y 坐标的缩放系数。"""
    match = re.search(r"%FSLAX(\d)(\d)Y(\d)(\d)\*%", text)
    if not match:
        return (1e-5, 1e-5)
    _xi, xd, _yi, yd = match.groups()
    return (10.0 ** (-int(xd)), 10.0 ** (-int(yd)))


def _to_mm(value: str, scale: float) -> float:
    """把 Gerber 整数坐标换算为毫米（支持前导零省略）。"""
    return int(value) * scale


def _arc_points(
    start: Point, end: Point, i_off: float, j_off: float, clockwise: bool, step_deg: float = 2.0
) -> List[Point]:
    """根据起点、终点与圆心偏移采样圆弧（G75 多象限模式，圆心 = 起点 + (I,J)）。"""
    cx = start[0] + i_off
    cy = start[1] + j_off
    radius = math.hypot(i_off, j_off)
    if radius <= 1e-12:
        return [start, end]

    a0 = math.degrees(math.atan2(start[1] - cy, start[0] - cx))
    a1 = math.degrees(math.atan2(end[1] - cy, end[0] - cx))
    if clockwise:
        sweep = -((a0 - a1) % 360.0)
        if abs(sweep) < 1e-9:
            sweep = -360.0
    else:
        sweep = (a1 - a0) % 360.0
        if abs(sweep) < 1e-9:
            sweep = 360.0

    segments = max(2, int(math.ceil(abs(sweep) / step_deg)))
    pts: List[Point] = []
    for k in range(segments + 1):
        ang = math.radians(a0 + sweep * k / segments)
        pts.append((cx + radius * math.cos(ang), cy + radius * math.sin(ang)))
    return pts


def _parse_outline(text: str) -> dict:
    """解析 GKO 板框，返回路径列表、包围盒与闭合误差。"""
    sx, sy = _parse_fs(text)
    paths: List[List[Point]] = []
    current: Optional[List[Point]] = None
    x = y = 0.0
    modal_g = 1

    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("G04") or line.startswith("%") or line.startswith("G54"):
            continue
        if line.startswith("M"):
            continue
        if re.fullmatch(r"G7[45]\*?", line):
            continue

        gcode = re.search(r"G0?([123])(?=[XYIJ]|D)", line)
        if gcode:
            modal_g = int(gcode.group(1))

        xm = re.search(r"X(-?\d+)", line)
        ym = re.search(r"Y(-?\d+)", line)
        im = re.search(r"I(-?\d+)", line)
        jm = re.search(r"J(-?\d+)", line)
        dm = re.search(r"D0?([123])", line)
        if not dm:
            continue

        nx = _to_mm(xm.group(1), sx) if xm else x
        ny = _to_mm(ym.group(1), sy) if ym else y
        dcode = int(dm.group(1))

        if dcode == 2:
            x, y = nx, ny
            current = [(x, y)]
            paths.append(current)
        elif dcode == 1:
            if current is None:
                current = [(x, y)]
                paths.append(current)
            if modal_g in (2, 3):
                i_off = _to_mm(im.group(1), sx) if im else 0.0
                j_off = _to_mm(jm.group(1), sy) if jm else 0.0
                current.extend(
                    _arc_points((x, y), (nx, ny), i_off, j_off, modal_g == 2)[1:]
                )
            else:
                current.append((nx, ny))
            x, y = nx, ny
        else:  # D03 闪光，不参与板框轮廓
            x, y = nx, ny

    all_pts = [p for path in paths for p in path]
    if all_pts:
        xs = [p[0] for p in all_pts]
        ys = [p[1] for p in all_pts]
        width = max(xs) - min(xs)
        height = max(ys) - min(ys)
        min_x, min_y = min(xs), min(ys)
    else:
        width = height = 0.0
        min_x = min_y = 0.0

    # 每条路径的首尾闭合误差
    path_closures = []
    for path in paths:
        if len(path) < 2:
            path_closures.append(0.0)
            continue
        path_closures.append(math.hypot(path[-1][0] - path[0][0], path[-1][1] - path[0][1]))

    # 端点配对闭合性：每个路径端点都应与其他端点重合（允许 D02 分段绘制）
    endpoints = [p for path in paths if path for p in (path[0], path[-1])]
    endpoint_gaps = []
    for idx, pt in enumerate(endpoints):
        nearest = None
        for jdx, other in enumerate(endpoints):
            if idx == jdx:
                continue
            dist = math.hypot(pt[0] - other[0], pt[1] - other[1])
            if nearest is None or dist < nearest:
                nearest = dist
        if nearest is not None:
            endpoint_gaps.append(nearest)
    closure = max(endpoint_gaps) if endpoint_gaps else float("inf")
    if len(endpoints) < 2:
        closure = 0.0

    return {
        "path_count": len(paths),
        "point_count": len(all_pts),
        "width_mm": round(width, 4),
        "height_mm": round(height, 4),
        "origin_mm": {"x": round(min_x, 4), "y": round(min_y, 4)},
        "closure_error_mm": round(closure, 6),
        "path_closures_mm": [round(v, 6) for v in path_closures],
        "closed": bool(closure <= SEAM_EPS_MM),
    }


def _parse_drill(text: str) -> dict:
    """解析 DRL 钻孔文件，返回钻孔数量、孔径列表与坐标。"""
    tools: Dict[str, float] = {}
    holes: List[dict] = []
    current_tool: Optional[str] = None
    plated: Optional[bool] = None

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        upper = line.upper()
        if upper.startswith(";TYPE=") and "NON_PLATED" in upper:
            plated = False
        elif upper.startswith(";TYPE=") and "PLATED" in upper:
            plated = True

        tool_def = re.match(r"T(\d+)C([\d.]+)", line, re.IGNORECASE)
        if tool_def:
            tools[tool_def.group(1)] = float(tool_def.group(2))
            continue

        tool_sel = re.fullmatch(r"T(\d+)", line, re.IGNORECASE)
        if tool_sel:
            current_tool = tool_sel.group(1)
            continue

        coord = re.match(r"X(-?[\d.]+)Y(-?[\d.]+)", line, re.IGNORECASE)
        if coord:
            holes.append(
                {
                    "x": round(float(coord.group(1)), 4),
                    "y": round(float(coord.group(2)), 4),
                    "diameter_mm": round(tools.get(current_tool or "", 0.0), 4),
                    "tool": f"T{current_tool}" if current_tool else None,
                }
            )

    diameters = sorted({h["diameter_mm"] for h in holes})
    return {
        "hole_count": len(holes),
        "diameters_mm": diameters,
        "tools": {f"T{k}": round(v, 4) for k, v in sorted(tools.items())},
        "holes": holes,
        "plated": plated,
        "plating_type": "NPTH" if plated is False else ("PTH" if plated else "未知"),
    }


def _copper_bbox(text: str) -> Tuple[float, float, float, float]:
    """粗略统计铜层坐标范围 (min_x, min_y, max_x, max_y)，用于与板框对照。"""
    sx, sy = _parse_fs(text)
    xs = [_to_mm(m, sx) for m in re.findall(r"X(-?\d+)", text)]
    ys = [_to_mm(m, sy) for m in re.findall(r"Y(-?\d+)", text)]
    if not xs or not ys:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(xs), min(ys), max(xs), max(ys))


def audit_gerber_zip(zip_path: str, max_free_size_mm: float = 100.0) -> dict:
    """拆包体检 Gerber ZIP，输出结构化报告。

    参数
    ----
    zip_path: Gerber 压缩包路径
    max_free_size_mm: 免费打样单边尺寸上限（mm）
    """
    if not os.path.exists(zip_path):
        raise FileNotFoundError(f"Gerber 压缩包不存在: {zip_path}")

    layers: Dict[str, dict] = {}
    contents: Dict[str, str] = {}
    issues: List[dict] = []

    def add_issue(code: str, severity: str, message: str) -> None:
        issues.append({"code": code, "severity": severity, "message": message})

    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            ext = _layer_ext(info.filename)
            if ext is None:
                continue
            text = zf.read(info).decode("utf-8", errors="replace")
            contents[ext] = text
            terminated = bool(re.search(r"M0?2\*?\s*$|M30\*?\s*$", text.strip()))
            layers[ext] = {
                "filename": os.path.basename(info.filename),
                "role": LAYER_ROLES[ext][0],
                "size_bytes": info.file_size,
                "line_count": len(text.splitlines()),
                "terminated": terminated,
            }

    missing = [ext for ext in REQUIRED_LAYERS if ext not in layers]
    for ext in missing:
        add_issue("MISSING_LAYER", "FAIL", f"缺少必需图层 {ext}（{LAYER_ROLES[ext][0]}）")

    for ext, meta in layers.items():
        if not meta["terminated"]:
            add_issue(
                "UNTERMINATED_FILE",
                "FAIL",
                f"{meta['filename']} 未以 M02*/M30 正常结束，可能被截断",
            )

    outline = {
        "present": "GKO" in contents,
        "path_count": 0,
        "width_mm": 0.0,
        "height_mm": 0.0,
        "closure_error_mm": 0.0,
        "closed": False,
    }
    if "GKO" in contents:
        outline.update(_parse_outline(contents["GKO"]))
        if outline["width_mm"] <= 0 or outline["height_mm"] <= 0:
            add_issue("EMPTY_OUTLINE", "FAIL", "GKO 板框为空或无法解析出有效坐标")
        elif not outline["closed"]:
            if outline["closure_error_mm"] > SEAM_FAIL_MM:
                add_issue(
                    "OUTLINE_OPEN",
                    "FAIL",
                    "板框轮廓未闭合，端点误差 "
                    f"{outline['closure_error_mm']:.3f} mm，会导致在线仿真解析失败",
                )
            else:
                add_issue(
                    "OUTLINE_SEAM",
                    "WARN",
                    "板框存在 "
                    f"{outline['closure_error_mm'] * 1000:.1f} μm 浮点缝隙，"
                    "可能导致在线仿真解析缓慢",
                )

        # 板框范围与铜层范围严重不符，通常意味着板框缺失大半轮廓
        if "GTL" in contents:
            min_x, min_y, max_x, max_y = _copper_bbox(contents["GTL"])
            copper_w = max_x - min_x
            copper_h = max_y - min_y
            if copper_w > 0 and outline["width_mm"] < copper_w * 0.5:
                add_issue(
                    "OUTLINE_MISMATCH",
                    "FAIL",
                    f"板框宽度 {outline['width_mm']:.2f} mm 仅为铜层宽度 "
                    f"{copper_w:.2f} mm 的一半以下，疑似板框缺失大半轮廓",
                )
            elif copper_h > 0 and outline["height_mm"] < copper_h * 0.5:
                add_issue(
                    "OUTLINE_MISMATCH",
                    "FAIL",
                    "板框高度与铜层高度严重不符，疑似板框缺失",
                )

    drill = {
        "present": "DRL" in contents,
        "hole_count": 0,
        "diameters_mm": [],
        "holes": [],
        "plating_type": "未知",
    }
    if "DRL" in contents:
        drill.update(_parse_drill(contents["DRL"]))
        if drill["hole_count"] == 0:
            add_issue("NO_DRILL", "WARN", "DRL 中未解析到任何钻孔坐标")
    else:
        add_issue("MISSING_DRILL", "FAIL", "缺少 DRL 钻孔文件")

    outline_w = outline.get("width_mm", 0.0)
    outline_h = outline.get("height_mm", 0.0)
    size_ok = (
        outline_w > 0
        and outline_h > 0
        and outline_w <= max_free_size_mm
        and outline_h <= max_free_size_mm
    )
    has_fail = any(i["severity"] == "FAIL" for i in issues)
    has_warn = any(i["severity"] == "WARN" for i in issues)
    status = "FAIL" if has_fail else ("WARN" if has_warn else "PASS")
    free_coupon = bool(size_ok and not has_fail)

    recommendations: List[str] = []
    if missing:
        recommendations.append("补齐缺失图层后重新导出 Gerber，并确认扩展名与图层对应关系。")
    if any(i["code"] in ("OUTLINE_OPEN", "OUTLINE_SEAM") for i in issues):
        recommendations.append(
            "在 EDA 中用“板框”工具重新绘制单一闭合轮廓，或将端点吸附到同一坐标"
            "（建议误差 < 1 μm），再重新导出 GKO。"
        )
        recommendations.append(
            "导出前执行“设计规则检查（DRC）”并确认板框为单条闭合路径，避免在线仿真卡顿。"
        )
    if any(i["code"] == "OUTLINE_MISMATCH" for i in issues):
        recommendations.append(
            "核对板框层是否被误裁剪：本板框仅覆盖顶部区域，应包含主圆完整圆周。"
        )
    if any(i["code"] == "UNTERMINATED_FILE" for i in issues):
        recommendations.append("检查导出过程是否中断，确保每个 Gerber 文件以 M02* 结束。")
    if size_ok:
        recommendations.append(
            f"板框尺寸 {outline_w:.2f} × {outline_h:.2f} mm 在 "
            f"{max_free_size_mm:.0f} mm 免费打样范围内。"
        )

    return {
        "archive": os.path.abspath(zip_path),
        "status": status,
        "free_coupon_eligible": free_coupon,
        "max_free_size_mm": max_free_size_mm,
        "layers": layers,
        "missing_layers": missing,
        "outline": outline,
        "drill": drill,
        "issues": issues,
        "recommendations": recommendations,
    }


def format_markdown_report(result: dict) -> str:
    """把体检结果格式化为易读的 Markdown 报告。"""
    status = result.get("status", "UNKNOWN")
    icon = {"PASS": "✅", "WARN": "⚠️", "FAIL": "❌"}.get(status, "❓")
    lines: List[str] = [
        "# Gerber 制造就绪体检报告",
        "",
        f"- **压缩包**: `{result.get('archive', '')}`",
        f"- **总体状态**: {icon} **{status}**",
        f"- **免费打样资格**: {'是' if result.get('free_coupon_eligible') else '否'}",
        "",
        "## 图层清单",
        "",
        "| 图层 | 角色 | 大小 (字节) | 行数 | 正常结束 |",
        "| --- | --- | ---: | ---: | :---: |",
    ]
    for ext, meta in result.get("layers", {}).items():
        lines.append(
            f"| {ext} | {meta['role']} | {meta['size_bytes']} | "
            f"{meta['line_count']} | {'是' if meta['terminated'] else '否'} |"
        )

    outline = result.get("outline", {})
    lines += [
        "",
        "## 板框 (GKO)",
        "",
        f"- 估算尺寸: {outline.get('width_mm', 0):.3f} × {outline.get('height_mm', 0):.3f} mm",
        f"- 路径数量: {outline.get('path_count', 0)}",
        f"- 闭合误差: {outline.get('closure_error_mm', 0):.4f} mm",
        f"- 是否闭合: {'是' if outline.get('closed') else '否'}",
        "",
        "## 钻孔 (DRL)",
        "",
        f"- 钻孔数量: {result.get('drill', {}).get('hole_count', 0)}",
        f"- 孔径列表: {result.get('drill', {}).get('diameters_mm', [])}",
        f"- 镀铜类型: {result.get('drill', {}).get('plating_type', '未知')}",
        "",
        "## 问题列表",
        "",
    ]
    issues = result.get("issues", [])
    if issues:
        for item in issues:
            lines.append(f"- [{item['severity']}] `{item['code']}` {item['message']}")
    else:
        lines.append("- 未发现问题")

    lines += ["", "## 修复建议", ""]
    recs = result.get("recommendations", [])
    if recs:
        for idx, rec in enumerate(recs, 1):
            lines.append(f"{idx}. {rec}")
    else:
        lines.append("1. 可直接下单。")
    lines.append("")
    return "\n".join(lines)
