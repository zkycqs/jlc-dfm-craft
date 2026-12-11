"""图层工艺辅助：图片真实紧包围盒对齐与 EDA 友好二值化。

嘉立创 EDA 导入图片时会把“白色”视为背景并自动裁边，导致实际图形相对
预期坐标发生漂移。这里的紧包围盒（tight bbox）计算把非白像素的真实
边界换算成毫米，从而给出可直接用于顶层/底层图层起点对齐的坐标。
"""

from __future__ import annotations

import os
from typing import Dict, Tuple

from PIL import Image, ImageOps

WHITE_THRESHOLD = 245

# 板框默认原点：主圆圆心在 (0,0)，板框左上角即 (-22.5, 30.0)
DEFAULT_ORIGIN_X = -22.5
DEFAULT_ORIGIN_Y = 30.0


def _tight_bbox_px(gray: Image.Image, threshold: int = WHITE_THRESHOLD) -> Tuple[int, int, int, int]:
    """返回非白像素的像素级紧包围盒 (left, top, right, bottom)，右/下为开区间。

    灰度值小于 threshold 即视为“有墨”像素。若整图均接近白色，则返回整图范围。
    """
    width, height = gray.size
    mask = gray.point(lambda v: 255 if v < threshold else 0)
    bbox = mask.getbbox()
    if bbox is None:
        return (0, 0, width, height)
    return bbox


def compute_tight_alignment(
    image_path: str,
    board_width_mm: float,
    board_height_mm: float,
    board_origin_x: float = DEFAULT_ORIGIN_X,
    board_origin_y: float = DEFAULT_ORIGIN_Y,
) -> dict:
    """计算图片真实紧包围盒及顶/底图层对齐起点。

    参数
    ----
    image_path: 待分析图片路径
    board_width_mm / board_height_mm: 板框的宽与高（mm），用于像素→毫米换算
    board_origin_x / board_origin_y: 板框左上角在 EDA 中的坐标（默认 -22.5, 30.0）

    返回
    ----
    包含紧包围盒尺寸、顶层起点、底层起点（右边界对齐）、墨迹面积与 ENIG 占比等字段。
    """
    if board_width_mm <= 0 or board_height_mm <= 0:
        raise ValueError("板框宽高必须为正")

    with Image.open(image_path) as img:
        gray = ImageOps.exif_transpose(img).convert("L")
        img_w, img_h = gray.size
        left, top, right, bottom = _tight_bbox_px(gray)

        # 像素→毫米：按整图映射到板框尺寸
        sx = board_width_mm / img_w
        sy = board_height_mm / img_h

        tight_w_mm = (right - left) * sx
        tight_h_mm = (bottom - top) * sy

        # 墨迹面积：统计所有非白像素，按像素面积换算
        mask = gray.point(lambda v: 255 if v < WHITE_THRESHOLD else 0)
        ink_px = sum(1 for v in mask.getdata() if v)
        ink_area_mm2 = ink_px * sx * sy

    # 图像坐标 y 向下，EDA 坐标 y 向上，故用原点减去偏移
    top_start_x = board_origin_x + left * sx
    top_start_y = board_origin_y - top * sy

    # 底层图片水平镜像后导入，需让右边界与板框右边界对齐
    bottom_start_x = board_origin_x + board_width_mm - tight_w_mm
    bottom_start_y = board_origin_y - top * sy

    board_bbox_area = board_width_mm * board_height_mm
    ratio_pct = (ink_area_mm2 / board_bbox_area * 100.0) if board_bbox_area else 0.0

    return {
        "tight_width_mm": round(tight_w_mm, 4),
        "tight_height_mm": round(tight_h_mm, 4),
        "top_layer_start_x": round(top_start_x, 4),
        "top_layer_start_y": round(top_start_y, 4),
        "bottom_layer_start_x": round(bottom_start_x, 4),
        "bottom_layer_start_y": round(bottom_start_y, 4),
        "ink_area_mm2": round(ink_area_mm2, 4),
        "enig_bbox_ratio_pct": round(ratio_pct, 4),
        "enig_free_eligible": bool(ratio_pct <= 20.0),
        "source_pixels": {"width": img_w, "height": img_h},
        "tight_bbox_px": {"left": left, "top": top, "right": right, "bottom": bottom},
        "board_origin_mm": {"x": board_origin_x, "y": board_origin_y},
    }


def binarize_for_eda(
    src_image: str,
    dst_image: str,
    target_dpi: int = 305,
    board_width_mm: float = 45.0,
    board_height_mm: float = 52.5,
    threshold: int = 140,
) -> dict:
    """将高分辨率图片缩放至目标 DPI 并二值化为锐利纯黑白 PNG。

    305 DPI 高于 PCB 常见蚀刻/丝印物理极限（0.1mm/0.15mm），既能保留细节，
    又能显著减小 Gerber 体积。二值化后仅保留 0/255，避免灰度抖动。
    """
    if target_dpi <= 0:
        raise ValueError("目标 DPI 必须为正")

    with Image.open(src_image) as img:
        gray = ImageOps.exif_transpose(img).convert("L")
        src_w, src_h = gray.size
        dpi_info = img.info.get("dpi")
        if dpi_info:
            src_dpi = float(dpi_info[0])
        else:
            # 无 DPI 元数据时，按板宽反推源 DPI
            src_dpi = src_w / (board_width_mm / 25.4) if board_width_mm > 0 else 300.0

        out_w = max(1, int(round(board_width_mm / 25.4 * target_dpi)))
        out_h = max(1, int(round(board_height_mm / 25.4 * target_dpi)))

        resized = gray.resize((out_w, out_h), Image.Resampling.LANCZOS)
        binary = resized.point(lambda v: 255 if v >= threshold else 0, mode="L")

        os.makedirs(os.path.dirname(os.path.abspath(dst_image)), exist_ok=True)
        binary.save(dst_image, format="PNG", optimize=True, dpi=(target_dpi, target_dpi))

    file_bytes = os.path.getsize(dst_image)

    # 使用输出图重新计算紧包围盒，返回可直接用于 EDA 的对齐参数
    alignment = compute_tight_alignment(
        dst_image, board_width_mm=board_width_mm, board_height_mm=board_height_mm
    )

    return {
        "output_path": os.path.abspath(dst_image),
        "pixel_width": out_w,
        "pixel_height": out_h,
        "file_bytes": file_bytes,
        "target_dpi": target_dpi,
        "source_dpi": round(src_dpi, 2),
        "source_pixels": {"width": src_w, "height": src_h},
        "threshold": threshold,
        "alignment": alignment,
        "notes": "纯黑白 PNG，白色被视为 EDA 背景，导入前请以紧包围盒坐标对齐",
    }
