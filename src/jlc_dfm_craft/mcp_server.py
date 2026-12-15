# -*- coding: utf-8 -*-
"""
零重型依赖原生 Stdio MCP Server（`jlc-dfm-mcp`）。

纯 Python 标准库实现标准 JSON-RPC 2.0 / Model Context Protocol (MCP) 换行分隔 Stdio 协议，
无需安装第三方 `mcp` SDK 即可无缝接入 Antigravity / Claude Code / Cursor / Trae / 嘉立创官方 Agent，
将 JLC-DFM Craft 的全部核心能力以标准化 Tool 形式暴露给任意大模型。
"""

from __future__ import annotations

import json
import sys
from typing import Any, Callable, Dict, List

from . import __version__
from .badge_crafter import craft_universal_badge
from .circuit_planner import plan_led_backlight_circuit
from .code_placer import find_safe_order_code_spots
from .eda_healer import diagnose_schematic_snapshot, heal_live_schematic
from .geo_dfm import run_geometry_dfm
from .gerber_audit import audit_gerber_zip
from .gold_optimizer import optimize_enig_gold_layer
from .layer_craft import binarize_for_eda, compute_tight_alignment
from .outline_gen import generate_badge_outline
from .pcb_builder import build_live_pcb_in_lceda
from .preview_3d import generate_interactive_3d_preview

SUPPORTED_PROTOCOL_VERSION = "2025-03-26"

TOOLS_SPEC: List[Dict[str, Any]] = [
    {
        "name": "jlc_craft_badge",
        "description": "通用任意校徽/Logo 一键生成可打样 PCB 挂件全套文件（闭合板框 DXF、自动主色匹配阻焊、超 20% 沉金自动 45° 雕花减金、自定义背面校训、精确 EDA 导入坐标与一页式 HTML 报价看板）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "logo_path": {"type": "string", "description": "任意校徽/Logo 图片路径（支持 PNG/JPG/SVG）"},
                "out_dir": {"type": "string", "description": "输出目录路径"},
                "title": {"type": "string", "default": "Custom PCB Badge"},
                "diameter_mm": {"type": "number", "default": 45.0},
                "motto": {"type": "string", "default": "自强不息,厚德载物"},
                "subtitle": {"type": "string", "default": "PCB CRAFT · 2026"},
                "soldermask": {"type": "string", "default": "auto", "enum": ["auto", "blue", "red", "purple", "green", "black", "white"]},
                "gold_mode": {"type": "string", "default": "hatch", "enum": ["hatch", "hatch_cross", "outline"]},
            },
            "required": ["logo_path", "out_dir"],
        },
    },
    {
        "name": "jlc_generate_outline",
        "description": "生成单环零缝隙闭合的 LWPOLYLINE 异形挂件板框 DXF，并返回精确 NPTH 机械挂孔坐标。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "out_dxf": {"type": "string"},
                "diameter_mm": {"type": "number", "default": 45.0},
                "hole_diameter_mm": {"type": "number", "default": 3.5},
            },
            "required": ["out_dxf"],
        },
    },
    {
        "name": "jlc_optimize_gold",
        "description": "检测沉金露铜占比，超 20% 免费门槛时自动 45° 雕花或等宽描金边压入免费红线（最小铜线宽 >=0.20mm）并生成前后对比图。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "src_image": {"type": "string"},
                "dst_image": {"type": "string"},
                "mode": {"type": "string", "default": "hatch", "enum": ["hatch", "hatch_cross", "outline"]},
                "target_pct": {"type": "number", "default": 19.0},
                "compare_image": {"type": "string"},
            },
            "required": ["src_image", "dst_image"],
        },
    },
    {
        "name": "jlc_audit_gerber",
        "description": "拆包体检嘉立创 Gerber ZIP（校验图层齐全性、M02*/M30 结束符、GKO 闭合度与外框尺寸、DRL 钻孔及免费打样资格）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "zip_path": {"type": "string"},
                "max_free_size_mm": {"type": "number", "default": 100.0},
            },
            "required": ["zip_path"],
        },
    },
    {
        "name": "jlc_find_code_spot",
        "description": "基于二维积分图全局搜索 Gerber 背面最大内接空白区，输出嘉立创免费客编（JLCJLCJLCJLC）Top-3 居中安全坐标与背面实视图。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "zip_path": {"type": "string"},
                "preview_image": {"type": "string"},
                "top_k": {"type": "integer", "default": 3},
            },
            "required": ["zip_path"],
        },
    },
    {
        "name": "jlc_plan_led_circuit",
        "description": "规划背面手焊透光 LED 电路（自动计算 E24 标准限流电阻、CR2032 续航与全 BottomLayer 布局坐标）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "vbat_v": {"type": "number", "default": 3.0},
                "led_vf_v": {"type": "number", "default": 2.8},
                "led_count": {"type": "integer", "default": 3},
            },
        },
    },
    {
        "name": "jlc_eda_heal_live",
        "description": "通过官方 lceda-pro V4.1 CLI 扫描当前打开的嘉立创 EDA 原理图，诊断停产料/扩展库换料费/悬空脚；apply_fixes=true 时原位替换立创基础库并重跑 ERC 复验。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "apply_fixes": {"type": "boolean", "default": False},
                "badge_mode": {"type": "boolean", "default": False},
                "session_id": {"type": "string"},
            },
        },
    },
    {
        "name": "jlc_align_layer",
        "description": "计算导入嘉立创 EDA 专业版（勾选白色作为背景色）后的去白边紧包围盒宽高、顶/底层精确起点坐标及沉金占比。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "image_path": {"type": "string"},
                "board_width_mm": {"type": "number", "default": 45.0},
                "board_height_mm": {"type": "number", "default": 52.5},
            },
            "required": ["image_path"],
        },
    },
    {
        "name": "jlc_pcb_build_live",
        "description": "直连嘉立创 EDA V4.1 官方 CLI 全自动新建 PCB 工程、写入闭合板框/NPTH挂孔/底层丝印、运行原生 PCB DRC 并一键导出生产级 Gerber ZIP 闭环复验。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "out_dir": {"type": "string", "description": "输出目录（保存脚本与导出的 Gerber ZIP）"},
                "project_name": {"type": "string", "default": "JLC_DFM_AutoBadge_PCB"},
                "diameter_mm": {"type": "number", "default": 45.0},
                "motto": {"type": "string", "default": "JLC-DFM CRAFT"},
                "subtitle": {"type": "string", "default": "AUTO PCB 2026"},
                "create_new_project": {"type": "boolean", "default": True},
            },
            "required": ["out_dir"],
        },
    },
    {
        "name": "jlc_geo_dfm",
        "description": "对 Gerber 压缩包执行几何级真 DFM 体检（铜/丝印/钻孔到板边安全距、丝印压焊盘/开窗、最小钻孔直径、最小走线宽），并输出带红圈坐标定位的违规热点标注图 PNG。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "zip_path": {"type": "string", "description": "Gerber ZIP 文件路径"},
                "annotate_image": {"type": "string", "description": "可选：红圈违规热点标注图输出 PNG 路径"},
                "px_per_mm": {"type": "number", "default": 20.0},
            },
            "required": ["zip_path"],
        },
    },
    {
        "name": "jlc_preview_3d",
        "description": "将沉金/丝印图层一键编译为 360° 交互式 WebGL 3D PCB 物理仿真器 HTML（含 1.6mm FR-4 挤出、35μm 铜箔微凸法线、ENIG 金属反射与 4 层爆炸拆解）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "top_gold_png": {"type": "string", "description": "顶层沉金 PNG 路径"},
                "out_html": {"type": "string", "description": "输出 3D 仿真 HTML 路径"},
                "soldermask": {"type": "string", "default": "blue"},
                "relief_mode": {"type": "boolean", "default": False},
                "ear_radius_mm": {"type": "number", "default": 3.8},
            },
            "required": ["top_gold_png", "out_html"],
        },
    },
]


def _dispatch_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    handlers: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
        "jlc_craft_badge": lambda a: craft_universal_badge(**a),
        "jlc_generate_outline": lambda a: generate_badge_outline(**a),
        "jlc_optimize_gold": lambda a: optimize_enig_gold_layer(**a),
        "jlc_audit_gerber": lambda a: audit_gerber_zip(**a),
        "jlc_find_code_spot": lambda a: find_safe_order_code_spots(**a),
        "jlc_plan_led_circuit": lambda a: plan_led_backlight_circuit(**a),
        "jlc_eda_heal_live": lambda a: heal_live_schematic(**a),
        "jlc_align_layer": lambda a: compute_tight_alignment(**a),
        "jlc_pcb_build_live": lambda a: build_live_pcb_in_lceda(**a),
        "jlc_geo_dfm": lambda a: run_geometry_dfm(**a),
        "jlc_preview_3d": lambda a: generate_interactive_3d_preview(**a),
    }
    if name not in handlers:
        raise ValueError(f"未知 MCP 工具: {name}")
    return handlers[name](args)


def handle_jsonrpc_message(msg: Dict[str, Any]) -> Dict[str, Any] | None:
    """处理单条 MCP JSON-RPC 2.0 请求消息；通知类消息返回 None。"""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    # 通知（无 id）无需响应
    if req_id is None:
        return None

    try:
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": params.get("protocolVersion", SUPPORTED_PROTOCOL_VERSION),
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "jlc-dfm-craft", "version": __version__},
                },
            }
        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SPEC}}
        if method == "tools/call":
            tool_name = params.get("name", "")
            tool_args = params.get("arguments") or {}
            out = _dispatch_tool(tool_name, tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}],
                    "isError": False,
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    except Exception as exc:  # noqa: BLE001
        if method == "tools/call":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": str(exc)},
        }


def main() -> int:
    """运行 Stdio JSON-RPC 主循环。"""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle_jsonrpc_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
