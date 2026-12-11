"""LED 背光电路规划：限流电阻、续航与背面单面布局。

适用于 CR2032 纽扣电池供电的亚克力/PCB 校徽夜光板。所有器件放在
BottomLayer，避免破坏正面的校徽图案与阻焊观感。
"""

from __future__ import annotations

import math
from typing import List

# E24 系列标准阻值（1Ω ~ 10MΩ 的十倍程展开）
E24_BASE = [
    1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0,
    3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1,
]


def nearest_e24(value_ohm: float) -> float:
    """返回最接近给定阻值的 E24 标准值。"""
    if value_ohm <= 0:
        raise ValueError("电阻值必须为正")
    decade = 10.0 ** math.floor(math.log10(value_ohm))
    candidates: List[float] = []
    for base in E24_BASE:
        candidates.append(base * decade)
        candidates.append(base * decade * 10.0)
    return min(candidates, key=lambda v: (abs(v - value_ohm), v))


def plan_led_backlight_circuit(
    vbat_v: float = 3.0,
    led_vf_v: float = 2.8,
    target_current_ma: float = 6.0,
    led_count: int = 3,
    board_radius_mm: float = 22.5,
) -> dict:
    """规划 3 颗 LED 并联 + 单颗限流电阻的 CR2032 背光电路。

    参数
    ----
    vbat_v: 电池电压（CR2032 标称 3.0V）
    led_vf_v: 单颗 LED 正向压降（白光约 2.8V）
    target_current_ma: 单颗 LED 目标电流（mA）
    led_count: LED 数量
    board_radius_mm: 主圆半径（mm），用于布局边界

    返回
    ----
    电阻理论值/E24 选型、总电流、续航估算与背面布局坐标。
    """
    if led_count <= 0:
        raise ValueError("LED 数量必须为正")
    if target_current_ma <= 0:
        raise ValueError("目标电流必须为正")
    if vbat_v <= led_vf_v:
        raise ValueError("电池电压必须高于 LED 正向压降，否则无法点亮")

    total_current_ma = target_current_ma * led_count
    resistor_theoretical = (vbat_v - led_vf_v) / (total_current_ma / 1000.0)
    resistor_e24 = nearest_e24(resistor_theoretical)
    actual_current_ma = (vbat_v - led_vf_v) / resistor_e24 * 1000.0
    runtime_hours = 220.0 / actual_current_ma  # CR2032 典型容量 220mAh

    # 背光布局：3 颗 LED 在中心透光区按 120° 均布
    led_radius = min(13.0, board_radius_mm * 0.58)
    leds = []
    for idx in range(led_count):
        angle = 90.0 + idx * (360.0 / led_count)
        rad = math.radians(angle)
        leds.append(
            {
                "ref": f"LED{idx + 1}",
                "type": "LED_0805",
                "x_mm": round(led_radius * math.cos(rad), 3),
                "y_mm": round(led_radius * math.sin(rad), 3),
                "rotation_deg": round(angle - 90.0, 1),
                "layer": "BottomLayer",
            }
        )

    battery_y = -board_radius_mm * 0.62
    components = leds + [
        {
            "ref": "BT1",
            "type": "CR2032_HOLDER",
            "x_mm": 0.0,
            "y_mm": round(battery_y, 3),
            "rotation_deg": 0.0,
            "layer": "BottomLayer",
            "note": "电池座开口朝下，便于更换",
        },
        {
            "ref": "SW1",
            "type": "SPDT_SMD",
            "x_mm": round(board_radius_mm * 0.72, 3),
            "y_mm": 0.0,
            "rotation_deg": 90.0,
            "layer": "BottomLayer",
            "note": "卧贴拨动开关，侧边操作",
        },
        {
            "ref": "R1",
            "type": "RES_0805",
            "x_mm": round(-board_radius_mm * 0.68, 3),
            "y_mm": 0.0,
            "rotation_deg": 0.0,
            "layer": "BottomLayer",
            "note": f"限流电阻 {resistor_e24:g}Ω，与 3 颗 LED 并联支路串联",
        },
    ]

    # 简易连通性网表，方便后续生成原理图/PCB 时核对
    nets = [
        {"name": "VBAT", "nodes": ["BT1.+", "SW1.1"]},
        {"name": "VLED", "nodes": ["SW1.2", "R1.1"]},
        {"name": "LED_A", "nodes": ["R1.2"] + [f"{led['ref']}.A" for led in leds]},
        {"name": "GND", "nodes": ["BT1.-"] + [f"{led['ref']}.K" for led in leds]},
    ]

    layout_note = (
        "全部器件位于 BottomLayer：LED 在中心透光区 120° 均布，"
        "CR2032 电池座在下方，拨动开关在右侧，限流电阻在左侧并与 3 颗 LED 并联支路串联。"
    )

    return {
        "vbat_v": vbat_v,
        "led_vf_v": led_vf_v,
        "target_current_ma": target_current_ma,
        "led_count": led_count,
        "resistor_ohm_theoretical": round(resistor_theoretical, 3),
        "resistor_ohm_e24": resistor_e24,
        "resistor_package": "0805",
        "actual_current_ma": round(actual_current_ma, 3),
        "actual_current_per_led_ma": round(actual_current_ma / led_count, 3),
        "total_current_ma": round(actual_current_ma, 3),
        "runtime_hours": round(runtime_hours, 2),
        "battery": {"type": "CR2032", "capacity_mah": 220},
        "components": components,
        "nets": nets,
        "layout_note": layout_note,
        "board_radius_mm": board_radius_mm,
    }
