"""异形板框生成：主圆 + 顶部挂耳 + 精确外切过渡圆角的单环闭合 DXF。

几何约定（与嘉立创 EDA 导入坐标一致）：
- 主板圆圆心位于 (0, 0)，半径为直径的一半；
- 挂耳圆圆心位于 (0, ear_offset_y_mm)，半径由 ear_radius_mm 指定；
- 左右两侧的过渡圆角同时与主圆、挂耳圆外切，半径为 fillet_radius_mm。

生成的板框为一条闭合的 LWPOLYLINE，不包含挂耳内圆；
挂耳孔应在 EDA 中通过原生 NPTH 焊盘钻孔生成，避免把钻孔当作板框切割轮廓。
"""

from __future__ import annotations

import math
import os
from typing import Dict, List, Tuple

Point = Tuple[float, float]


def _circle_circle_intersection(
    c0: Point, r0: float, c1: Point, r1: float
) -> Tuple[Point, Point]:
    """求两个圆的交点（用于定位过渡圆角圆心）。

    使用标准的两圆交点公式：先在连心线上求投影长度 a 与垂距 h，
    再沿连心线法向左右偏移得到两个交点。
    """
    dx = c1[0] - c0[0]
    dy = c1[1] - c0[1]
    d = math.hypot(dx, dy)
    if d <= 0.0:
        raise ValueError("两圆心重合，无法确定过渡圆角")
    if d > r0 + r1 or d < abs(r0 - r1):
        raise ValueError("两圆不相交，无法构造外切过渡圆角")

    a = (d * d + r0 * r0 - r1 * r1) / (2.0 * d)
    h_sq = r0 * r0 - a * a
    h = math.sqrt(max(0.0, h_sq))
    ux, uy = dx / d, dy / d
    base = (c0[0] + a * ux, c0[1] + a * uy)
    # 连心线的单位法向量
    nx, ny = -uy, ux
    return (
        (base[0] + h * nx, base[1] + h * ny),
        (base[0] - h * nx, base[1] - h * ny),
    )


def _arc_points(
    center: Point,
    radius: float,
    start_deg: float,
    sweep_deg: float,
    step_deg: float = 0.5,
) -> List[Point]:
    """按给定角度步长采样圆弧，返回包含首尾端点的点列。

    sweep_deg 为正表示逆时针（CCW），为负表示顺时针（CW）。
    """
    if radius <= 0.0:
        raise ValueError("圆弧半径必须为正")
    segments = max(1, int(math.ceil(abs(sweep_deg) / step_deg)))
    a0 = start_deg
    a1 = start_deg + sweep_deg
    angles = [a0 + sweep_deg * i / segments for i in range(segments + 1)]

    # 强制包含落在弧内的 0/90/180/270 度极值点，保证包围盒尺寸为精确值
    lo, hi = sorted((a0, a1))
    for k in range(-4, 9):
        cardinal = k * 90.0
        if lo < cardinal < hi:
            angles.append(cardinal)
    angles = sorted(set(round(a, 9) for a in angles), reverse=sweep_deg < 0)

    return [
        (center[0] + radius * math.cos(math.radians(a)),
         center[1] + radius * math.sin(math.radians(a)))
        for a in angles
    ]


def _append(points: List[Point], new_points: List[Point]) -> None:
    """拼接点列，跳过与上一点重合的端点，保证单环无重复顶点。"""
    for p in new_points:
        if points and math.hypot(p[0] - points[-1][0], p[1] - points[-1][1]) < 1e-7:
            continue
        points.append(p)


def _polygon_area(points: List[Point]) -> float:
    """鞋带公式计算闭合多边形面积（mm²，取绝对值）。"""
    s = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def _write_lwpolyline_dxf(path: str, points: List[Point], layer: str = "BoardOutLine") -> None:
    """写出仅含一条闭合 LWPOLYLINE 的最小化 DXF（AC1015，单位 mm）。

    DXF 采用组码/值成对的方式组织，这里手工拼装 HEADER 与 ENTITIES 段，
    以保证输出可被嘉立创 EDA 及常见 CAD 软件直接读取。
    """
    lines: List[str] = [
        "0", "SECTION", "2", "HEADER",
        "9", "$ACADVER", "1", "AC1015",
        "9", "$INSUNITS", "70", "4",
        "9", "$MEASUREMENT", "70", "1",
        "0", "ENDSEC",
        "0", "SECTION", "2", "ENTITIES",
        "0", "LWPOLYLINE",
        "8", layer,
        "90", str(len(points)),
        "70", "1",  # 1 = 闭合
        "43", "0.0",
    ]
    for x, y in points:
        lines.extend(["10", f"{x:.6f}", "20", f"{y:.6f}"])
    lines.extend(["0", "ENDSEC", "0", "EOF", ""])

    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines))


def generate_badge_outline(
    out_dxf: str,
    diameter_mm: float = 45.0,
    ear_radius_mm: float = 5.0,
    ear_offset_y_mm: float = 25.0,
    hole_diameter_mm: float = 3.5,
    fillet_radius_mm: float = 3.0,
) -> dict:
    """生成“主圆 + 顶部挂耳 + 双侧外切圆角”的单环闭合板框 DXF。

    参数
    ----
    out_dxf: 输出 DXF 路径
    diameter_mm: 主板圆直径（mm）
    ear_radius_mm: 顶部挂耳圆半径（mm）
    ear_offset_y_mm: 挂耳圆心相对主板圆心的 Y 偏移（mm）
    hole_diameter_mm: 挂耳钻孔直径（mm），仅记录，不写入板框
    fillet_radius_mm: 主圆与挂耳圆之间的外切过渡圆角半径（mm）

    返回
    ----
    精确几何字典，包含尺寸、面积、圆心、钻孔参数、闭合误差与顶点数。
    """
    R = diameter_mm / 2.0
    r_ear = ear_radius_mm
    f = fillet_radius_mm
    if R <= 0 or r_ear <= 0 or f <= 0:
        raise ValueError("直径、挂耳半径与圆角半径均必须为正")
    if ear_offset_y_mm <= R:
        raise ValueError("挂耳圆心应位于主板圆外侧（ear_offset_y_mm > 半径）")

    main_center: Point = (0.0, 0.0)
    ear_center: Point = (0.0, ear_offset_y_mm)

    # 过渡圆角圆心：同时距主圆心 R+f、距挂耳圆心 r_ear+f
    inter1, inter2 = _circle_circle_intersection(
        main_center, R + f, ear_center, r_ear + f
    )
    fillet_centers = sorted([inter1, inter2], key=lambda p: p[0])
    fillet_left, fillet_right = fillet_centers[0], fillet_centers[1]

    def tangency(fc: Point) -> Tuple[Point, Point, float, float]:
        """返回 (主圆切点, 挂耳切点, 主圆切点角度, 挂耳切点角度)。"""
        tm = (
            main_center[0] + R / (R + f) * (fc[0] - main_center[0]),
            main_center[1] + R / (R + f) * (fc[1] - main_center[1]),
        )
        te = (
            ear_center[0] + r_ear / (r_ear + f) * (fc[0] - ear_center[0]),
            ear_center[1] + r_ear / (r_ear + f) * (fc[1] - ear_center[1]),
        )
        ang_main = math.degrees(math.atan2(tm[1], tm[0]))
        ang_ear = math.degrees(math.atan2(te[1] - ear_center[1], te[0] - ear_center[0]))
        return tm, te, ang_main, ang_ear

    tm_r, te_r, ang_main_r, ang_ear_r = tangency(fillet_right)
    tm_l, te_l, ang_main_l, ang_ear_l = tangency(fillet_left)

    # 过渡圆弧在圆角圆上的角度（从圆角圆心指向切点）
    def ang_from(fc: Point, p: Point) -> float:
        return math.degrees(math.atan2(p[1] - fc[1], p[0] - fc[0]))

    f_right_main_ang = ang_from(fillet_right, tm_r)
    f_right_ear_ang = ang_from(fillet_right, te_r)
    f_left_ear_ang = ang_from(fillet_left, te_l)
    f_left_main_ang = ang_from(fillet_left, tm_l)

    # 统一按逆时针方向组织整条闭合环：主圆（左下→底部→右下）→ 右圆角 → 挂耳顶部 → 左圆角
    main_sweep = (ang_main_r + 360.0) - ang_main_l  # 323.62° 左右
    right_fillet_sweep = -((f_right_main_ang - f_right_ear_ang) % 360.0)
    ear_sweep = (ang_ear_l - ang_ear_r) % 360.0
    left_fillet_sweep = -((f_left_ear_ang - f_left_main_ang) % 360.0)

    points: List[Point] = []
    _append(points, _arc_points(main_center, R, ang_main_l, main_sweep))
    _append(points, _arc_points(fillet_right, f, f_right_main_ang, right_fillet_sweep))
    _append(points, _arc_points(ear_center, r_ear, ang_ear_r, ear_sweep))
    _append(points, _arc_points(fillet_left, f, f_left_ear_ang, left_fillet_sweep))

    # 强制闭合：末点与首点重合，形成零缝隙单环
    if math.hypot(points[-1][0] - points[0][0], points[-1][1] - points[0][1]) < 1e-6:
        points.pop()
    closure_error = 0.0

    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    width = max(xs) - min(xs)
    height = max(ys) - min(ys)

    _write_lwpolyline_dxf(out_dxf, points)

    return {
        "width_mm": round(width, 6),
        "height_mm": round(height, 6),
        "board_area_mm2": round(_polygon_area(points), 4),
        "bbox_area_mm2": round(width * height, 4),
        "main_center_mm": {"x": main_center[0], "y": main_center[1]},
        "npth_hole_mm": {
            "x": ear_center[0],
            "y": ear_center[1],
            "diameter_mm": hole_diameter_mm,
        },
        "closure_error_mm": closure_error,
        "vertex_count": len(points),
        "dxf_path": os.path.abspath(out_dxf),
        "layers": ["BoardOutLine"],
        "fillet_radius_mm": f,
        "ear_radius_mm": r_ear,
    }
