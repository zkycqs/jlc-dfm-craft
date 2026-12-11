# -*- coding: utf-8 -*-
"""
嘉立创 EDA 专业版 V4.1+ 官方 CLI PCB 真机自动落图与 DRC/Gerber 双闭环引擎 (`jlc-dfm pcb-build`)。

打通“参数规划 → 嘉立创 EDA 原生 PCB 画布写入 → 原生 PCB DRC 校验 → 官方 CLI 导出生产 Gerber → DFM 交叉复验”
的全自动化无头闭环，填补从原理图/文件导出到真实 PCB 工程的最后一公里：
1. 自动计算单环零缝隙闭合板框顶点（mm → mil），调用 `eda.pcb_PrimitivePolyline.create` 写入板框层（Layer 11）；
2. 调用 `eda.pcb_PrimitivePad.create` 在多层（Layer 12）放置原生非金属化 NPTH 挂孔（`metallization=false`）；
3. 调用 `eda.pcb_PrimitiveString.create` 在底层丝印层（Layer 4，镜像开启）自动写入校训、年份落款与免费客编安全占位（`JLCJLCJLCJLC`）；
4. 可选调用 `circuit_planner` 规划背面手焊 LED 回路焊盘坐标并写入底层（Layer 2），零穿正面；
5. 调用 `eda.pcb_Drc.check(true, false, true)` 运行嘉立创原生 PCB DRC；
6. 调用 `eda.pcb_ManufactureData.getGerberFile` 导出真实生产 Gerber ZIP（经 Base64 回传落盘），并自动串联 `audit_gerber_zip` 交叉复验。
"""

from __future__ import annotations

import base64
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .circuit_planner import plan_led_backlight_circuit
from .gerber_audit import audit_gerber_zip
from .lceda_bridge import invoke_js
from .outline_gen import _append, _arc_points, _circle_circle_intersection

MM_TO_MIL = 1000.0 / 25.4  # 39.37007874015748


def _mm_to_mil(val_mm: float) -> float:
    """将毫米转换为嘉立创 EDA PCB 画布内部单位 mil（保留 3 位小数）。"""
    return round(val_mm * MM_TO_MIL, 3)


def sample_outline_mm(
    diameter_mm: float = 45.0,
    ear_radius_mm: float = 5.0,
    ear_offset_y_mm: float = 25.0,
    fillet_radius_mm: float = 3.0,
    step_deg: float = 3.0,
) -> List[Tuple[float, float]]:
    """按给定角度步长生成与 `outline_gen` 几何一致的单环闭合板框顶点列（单位 mm）。"""
    R = diameter_mm / 2.0
    r_ear = ear_radius_mm
    f = fillet_radius_mm
    if R <= 0 or r_ear <= 0 or f <= 0:
        raise ValueError("直径、挂耳半径与圆角半径均必须为正")
    if ear_offset_y_mm <= R:
        raise ValueError("挂耳圆心应位于主板圆外侧（ear_offset_y_mm > 半径）")

    main_center = (0.0, 0.0)
    ear_center = (0.0, ear_offset_y_mm)
    inter1, inter2 = _circle_circle_intersection(main_center, R + f, ear_center, r_ear + f)
    left_f, right_f = sorted([inter1, inter2], key=lambda p: p[0])

    def _deg(a: Tuple[float, float], b: Tuple[float, float]) -> float:
        return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))

    def _ccw_sweep(start: float, end: float) -> float:
        return (end - start) % 360.0

    def _cw_sweep(start: float, end: float) -> float:
        return -((start - end) % 360.0)

    # 切点角度
    a_main_right = _deg(main_center, right_f)
    a_main_left = _deg(main_center, left_f)
    a_rf_main = _deg(right_f, main_center)
    a_rf_ear = _deg(right_f, ear_center)
    a_ear_right = _deg(ear_center, right_f)
    a_ear_left = _deg(ear_center, left_f)
    a_lf_ear = _deg(left_f, ear_center)
    a_lf_main = _deg(left_f, main_center)

    pts: List[Tuple[float, float]] = []
    # 主圆大弧（左切点 → 下方 → 右切点，逆时针）
    _append(pts, _arc_points(main_center, R, a_main_left, _ccw_sweep(a_main_left, a_main_right), step_deg))
    # 右过渡圆角（顺时针外切）
    _append(pts, _arc_points(right_f, f, a_rf_main, _cw_sweep(a_rf_main, a_rf_ear), step_deg))
    # 顶部挂耳圆弧（逆时针）
    _append(pts, _arc_points(ear_center, r_ear, a_ear_right, _ccw_sweep(a_ear_right, a_ear_left), step_deg))
    # 左过渡圆角（顺时针外切）
    _append(pts, _arc_points(left_f, f, a_lf_ear, _cw_sweep(a_lf_ear, a_lf_main), step_deg))

    # 确保闭合（首尾完全重合）
    if pts and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) > 1e-6:
        pts.append(pts[0])
    return pts


def build_pcb_blueprint(
    project_name: str = "JLC_DFM_AutoBadge_PCB",
    diameter_mm: float = 45.0,
    ear_radius_mm: float = 5.0,
    ear_offset_y_mm: float = 25.0,
    hole_diameter_mm: float = 3.5,
    fillet_radius_mm: float = 3.0,
    motto: str = "JLC-DFM CRAFT",
    subtitle: str = "AUTO PCB · 2026",
    include_led_pads: bool = True,
    origin_x_mil: float = 0.0,
    origin_y_mil: float = 0.0,
) -> Dict[str, Any]:
    """离线生成嘉立创 EDA V4.1 PCB 自动落图蓝图与可直接注入执行的 JS 代码。"""
    pts_mm = sample_outline_mm(
        diameter_mm=diameter_mm,
        ear_radius_mm=ear_radius_mm,
        ear_offset_y_mm=ear_offset_y_mm,
        fillet_radius_mm=fillet_radius_mm,
        step_deg=3.0,
    )
    outline_mil: List[List[float]] = [
        [round(origin_x_mil + _mm_to_mil(x), 3), round(origin_y_mil + _mm_to_mil(y), 3)]
        for x, y in pts_mm
    ]

    # 挂耳原生 NPTH 孔中心（mil）
    npth_hole = {
        "x_mm": 0.0,
        "y_mm": ear_offset_y_mm,
        "diameter_mm": hole_diameter_mm,
        "x_mil": round(origin_x_mil, 3),
        "y_mil": round(origin_y_mil + _mm_to_mil(ear_offset_y_mm), 3),
        "diameter_mil": _mm_to_mil(hole_diameter_mm),
    }

    # 底层丝印文字（含免费客编安全占位 JLCJLCJLCJLC，居中置于底部安全区）
    r_main = diameter_mm / 2.0
    bottom_texts = [
        {
            "role": "motto",
            "text": motto,
            "x_mil": round(origin_x_mil, 3),
            "y_mil": round(origin_y_mil + _mm_to_mil(r_main * 0.12), 3),
            "font_size_mil": 65.0,
            "line_width_mil": 8.0,
        },
        {
            "role": "subtitle",
            "text": subtitle,
            "x_mil": round(origin_x_mil, 3),
            "y_mil": round(origin_y_mil - _mm_to_mil(r_main * 0.25), 3),
            "font_size_mil": 48.0,
            "line_width_mil": 7.0,
        },
        {
            "role": "jlc_order_code_placeholder",
            "text": "JLCJLCJLCJLC",
            "x_mil": round(origin_x_mil, 3),
            "y_mil": round(origin_y_mil - _mm_to_mil(r_main * 0.68), 3),
            "font_size_mil": 40.0,  # >= 1mm 嘉立创免费客编最小规范
            "line_width_mil": 6.0,
        },
    ]

    # 可选：底层手焊 LED 回路 SMD 焊盘锚点（零穿正面）
    bottom_pads: List[Dict[str, Any]] = []
    led_plan = None
    if include_led_pads:
        led_plan = plan_led_backlight_circuit(
            vbat_v=3.0, led_vf_v=2.8, target_current_ma=6.0, led_count=3, board_radius_mm=r_main
        )
        pad_idx = 1
        for comp in led_plan["components"]:
            if comp["type"] == "0805_LED":
                cx = origin_x_mil + _mm_to_mil(comp["x_mm"])
                cy = origin_y_mil + _mm_to_mil(comp["y_mm"])
                # 0805 贴片双焊盘（间距 ~2.0mm = 78.7mil，单焊盘 48×52mil）
                for dx_mil, suffix in ((-39.4, "A"), (39.4, "K")):
                    bottom_pads.append({
                        "ref": f"{comp['ref']}_{suffix}",
                        "pad_number": str(pad_idx),
                        "layer": 2,  # BottomLayer
                        "x_mil": round(cx + dx_mil, 3),
                        "y_mil": round(cy, 3),
                        "width_mil": 48.0,
                        "height_mil": 52.0,
                    })
                    pad_idx += 1

    blueprint = {
        "project_name": project_name,
        "board_size_mm": {
            "width_mm": round(diameter_mm, 3),
            "height_mm": round(r_main + ear_offset_y_mm + ear_radius_mm, 3),
        },
        "outline_vertex_count": len(outline_mil),
        "outline_mil": outline_mil,
        "npth_hole": npth_hole,
        "bottom_texts": bottom_texts,
        "bottom_pads": bottom_pads,
        "led_plan_summary": (
            {
                "resistor_ohm_e24": led_plan["resistor_ohm_e24"],
                "runtime_hours": led_plan["runtime_hours"],
                "component_count": len(led_plan["components"]),
            }
            if led_plan
            else None
        ),
    }
    return blueprint


def _generate_lceda_pcb_js(
    blueprint: Dict[str, Any],
    create_new_project: bool = True,
    export_gerber: bool = True,
) -> str:
    """将 PCB 蓝图编译为嘉立创 EDA V4.1 官方 CLI 可执行的异步 JS 脚本。"""
    payload_json = json.dumps(blueprint, ensure_ascii=False)
    create_flag = "true" if create_new_project else "false"
    export_flag = "true" if export_gerber else "false"

    return f"""
const cfg = {payload_json};
const CREATE_NEW_PROJECT = {create_flag};
const EXPORT_GERBER = {export_flag};

const report = {{
  projectUuid: null,
  pcbUuid: null,
  createdPrimitives: {{ outlineId: null, npthPadId: null, textIds: [], bottomPadIds: [] }},
  drc: {{ checked: false, passed: false, violationCount: 0, violations: [] }},
  gerber: {{ exported: false, fileName: null, byteLength: 0, base64: null }},
}};

// 1. 如启用新建工程，自动创建干净工程并打开 PCB 画布
const sleep = (ms) => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('pcb-wait-' + Math.random(), ms, resolve));
if (CREATE_NEW_PROJECT) {{
  const uniqueName = cfg.project_name + '_' + Date.now().toString().slice(-4);
  const projUuid = await eda.dmt_Project.createProject(
    uniqueName,
    undefined,
    undefined,
    undefined,
    'Created by JLC-DFM Craft PCB Builder'
  );
  report.projectUuid = projUuid || null;
  if (projUuid) {{
    await sleep(1200);
    await eda.dmt_Project.openProject(projUuid);
    await sleep(1200);
  }}

  let pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
  if (!pcbs || pcbs.length === 0) {{
    await eda.dmt_Board.createBoard('Board1');
    await sleep(1000);
    pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
  }}
  if (pcbs && pcbs.length > 0) {{
    report.pcbUuid = pcbs[0].uuid;
    await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
    await sleep(1000);
  }}
}}

// 2. 写入单环零缝隙闭合板框（Layer 11: BOARD_OUTLINE）
const pts = cfg.outline_mil;
const polySource = [pts[0][0], pts[0][1], 'L'];
for (let i = 1; i < pts.length; i++) {{
  polySource.push(pts[i][0], pts[i][1]);
}}
const poly = eda.pcb_MathPolygon.createPolygon(polySource);
const outlinePrim = await eda.pcb_PrimitivePolyline.create('', 11, poly, 4, false);
report.createdPrimitives.outlineId = outlinePrim ? outlinePrim.getState_PrimitiveId() : null;

// 2.5 在顶层写入一圈精致的装饰金环（TopLayer=1 + TopSolderMask=5 + TopSilkscreen=3，保证顶层铜/阻焊/丝印齐全且距板边 >=1.2mm）
const cx = cfg.npth_hole.x_mil;
const cy = cfg.npth_hole.y_mil - (25.0 * 39.37007874);
const ringR = (cfg.board_size_mm.width_mm / 2.0 - 1.6) * 39.37007874;
const ringPts = [];
for (let k = 0; k <= 72; k++) {{
  const rad = (k * 5.0) * Math.PI / 180.0;
  ringPts.push(Number((cx + ringR * Math.cos(rad)).toFixed(3)), Number((cy + ringR * Math.sin(rad)).toFixed(3)));
}}
const ringPolySrc = [ringPts[0], ringPts[1], 'L', ...ringPts.slice(2)];
const ringPoly = eda.pcb_MathPolygon.createPolygon(ringPolySrc);
await eda.pcb_PrimitivePolyline.create('', 1, ringPoly, 12, false);
await eda.pcb_PrimitivePolyline.create('', 5, ringPoly, 16, false);
await eda.pcb_PrimitiveString.create(3, cx, cy, cfg.project_name, 'default', 50, 8, 4, 0, false, 0, false, false);

// 3. 放置原生非金属化 NPTH 挂孔（Layer 12: MULTI, metallization=false）
const h = cfg.npth_hole;
const npthPad = await eda.pcb_PrimitivePad.create(
  12, 'H1', h.x_mil, h.y_mil, 0,
  ['ELLIPSE', h.diameter_mil, h.diameter_mil],
  '', ['ROUND', h.diameter_mil],
  0, 0, 0, false, 0
);
report.createdPrimitives.npthPadId = npthPad ? npthPad.getState_PrimitiveId() : null;

// 4. 写入底层丝印（Layer 4: BOTTOM_SILKSCREEN, 居中对齐 align=4, 镜像 mirror=true）
for (const t of cfg.bottom_texts) {{
  const prim = await eda.pcb_PrimitiveString.create(
    4, t.x_mil, t.y_mil, t.text, 'default',
    t.font_size_mil, t.line_width_mil, 4, 0, false, 0, true, false
  );
  if (prim) report.createdPrimitives.textIds.push(prim.getState_PrimitiveId());
}}

// 5. 放置背面手焊 LED 贴片焊盘（Layer 2: BOTTOM，零穿正面）
for (const p of cfg.bottom_pads) {{
  const pad = await eda.pcb_PrimitivePad.create(
    2, p.pad_number, p.x_mil, p.y_mil, 0,
    ['ELLIPSE', p.width_mil, p.height_mil],
    '', null, 0, 0, 0, false, 0
  );
  if (pad) report.createdPrimitives.bottomPadIds.push(pad.getState_PrimitiveId());
}}

// 6. 保存文档并执行嘉立创原生 PCB DRC
try {{
  await eda.pcb_Document.save();
}} catch (_) {{}}

const drcDetails = await eda.pcb_Drc.check(true, false, true);
const viols = Array.isArray(drcDetails) ? drcDetails : [];
report.drc = {{
  checked: true,
  passed: viols.length === 0,
  violationCount: viols.length,
  violations: viols.slice(0, 20),
}};

// 7. 调用官方 API 导出生产级 Gerber ZIP 并以 Base64 回传落盘
if (EXPORT_GERBER) {{
  const gFile = await eda.pcb_ManufactureData.getGerberFile(cfg.project_name + '_Gerber');
  if (gFile) {{
    const ab = await gFile.arrayBuffer();
    const bytes = new Uint8Array(ab);
    let bin = '';
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {{
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }}
    report.gerber = {{
      exported: true,
      fileName: gFile.name || (cfg.project_name + '_Gerber.zip'),
      byteLength: bytes.length,
      base64: btoa(bin),
    }};
  }}
}}

return report;
"""


def build_live_pcb_in_lceda(
    out_dir: str,
    project_name: str = "JLC_DFM_AutoBadge_PCB",
    diameter_mm: float = 45.0,
    ear_radius_mm: float = 5.0,
    ear_offset_y_mm: float = 25.0,
    hole_diameter_mm: float = 3.5,
    motto: str = "JLC-DFM CRAFT",
    subtitle: str = "AUTO PCB · 2026",
    include_led_pads: bool = True,
    create_new_project: bool = True,
    export_gerber: bool = True,
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    """在本地嘉立创 EDA V4.1 真机中全自动构建 PCB、执行原生 DRC、导出 Gerber 并交叉复验。"""
    out_root = Path(out_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    blueprint = build_pcb_blueprint(
        project_name=project_name,
        diameter_mm=diameter_mm,
        ear_radius_mm=ear_radius_mm,
        ear_offset_y_mm=ear_offset_y_mm,
        hole_diameter_mm=hole_diameter_mm,
        motto=motto,
        subtitle=subtitle,
        include_led_pads=include_led_pads,
    )
    js_code = _generate_lceda_pcb_js(
        blueprint,
        create_new_project=create_new_project,
        export_gerber=export_gerber,
    )
    script_path = out_root / f"{project_name}_build.js"
    script_path.write_text(js_code, encoding="utf-8")

    raw_resp = invoke_js(js_code, session_id=session_id, timeout_ms=120000)
    if not raw_resp.get("ok"):
        raise RuntimeError(f"嘉立创 EDA PCB 真机构建失败: {raw_resp.get('error')}")

    val = raw_resp.get("value") or {}
    gerber_zip_path: Optional[str] = None
    audit_result: Optional[Dict[str, Any]] = None

    g_info = val.get("gerber") or {}
    if g_info.get("exported") and g_info.get("base64"):
        raw_bytes = base64.b64decode(g_info["base64"])
        zip_path = out_root / f"{project_name}_Gerber.zip"
        zip_path.write_bytes(raw_bytes)
        gerber_zip_path = str(zip_path)
        # 立即串联 Gerber 体检做闭环交叉验证
        audit_result = audit_gerber_zip(gerber_zip_path)

    return {
        "mode": "live_lceda_pcb",
        "project_name": project_name,
        "project_uuid": val.get("projectUuid"),
        "pcb_uuid": val.get("pcbUuid"),
        "script_path": str(script_path),
        "created_primitives": val.get("createdPrimitives"),
        "native_pcb_drc": val.get("drc"),
        "gerber_exported": bool(gerber_zip_path),
        "gerber_zip_path": gerber_zip_path,
        "gerber_bytes": g_info.get("byteLength", 0),
        "gerber_audit": (
            {
                "status": audit_result["status"],
                "free_coupon_eligible": audit_result["free_coupon_eligible"],
                "outline": audit_result["outline"],
                "drill": audit_result["drill"],
                "issue_count": len(audit_result["issues"]),
            }
            if audit_result
            else None
        ),
    }
