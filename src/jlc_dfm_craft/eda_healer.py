# -*- coding: utf-8 -*-
"""
深度直连嘉立创 EDA V4.1 官方 CLI 的「原理图与 BOM 制造自修复引擎」（EDA Healer）。

核心闭环能力：
1. 扫描实时打开的嘉立创 EDA 工程（或离线 JSON 快照），提取全部器件属性、立创库等级、封装与引脚连线状态；
2. 规则诊断四大制造与成本隐患：
   - 停产/EOL 物料拦截；
   - 扩展库（Extended Part）常见贴片阻容触发 ¥18/种 SMT 换料费 → 自动匹配立创基础库（Basic Part）在售替代料；
   - 文创/单面背板模式（badge_mode）下直插通孔（TH/插件）穿透正面美学预警；
   - 未连线且未打 No Connect 的悬空引脚区分“合法可自动标 NC 空脚”与“关键电源/信号疑似漏连”；
3. 支持 `--apply` 模式直接调用官方 Source API（`SCH_SourcePrimitiveComponent.replace` 与
   `SCH_SourcePin.setNoConnect`）执行原位无损自修复，并等待持久化屏障后重跑原生 `sch_Drc.check` 闭环复验！
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .lceda_bridge import invoke_js

# 常见 0805/0603 立创基础库（Basic Part）标准阻容替代映射表（避免 ¥18/种 SMT 扩展库换料费）
BASIC_PART_SUBSTITUTES: Dict[str, Dict[str, str]] = {
    "0805_5.1K": {"lcsc_id": "C27834", "name": "0805W8F5101T5E", "desc": "0805 5.1kΩ ±1% 厚声基础库"},
    "0805_1K":   {"lcsc_id": "C17513", "name": "0805W8F1001T5E", "desc": "0805 1kΩ ±1% 厚声基础库"},
    "0805_2K":   {"lcsc_id": "C17514", "name": "0805W8F2001T5E", "desc": "0805 2kΩ ±1% 厚声基础库"},
    "0805_10K":  {"lcsc_id": "C17414", "name": "0805W8F1002T5E", "desc": "0805 10kΩ ±1% 厚声基础库"},
    "0805_47K":  {"lcsc_id": "C17713", "name": "0805W8F4702T5E", "desc": "0805 47kΩ ±1% 厚声基础库"},
    "0805_100R": {"lcsc_id": "C17408", "name": "0805W8F1000T5E", "desc": "0805 100Ω ±1% 厚声基础库"},
    "0805_33R":  {"lcsc_id": "C17634", "name": "0805W8F330JT5E", "desc": "0805 33Ω ±1% 厚声基础库"},
    "0805_100NF":{"lcsc_id": "C49678", "name": "CC0805KRX7R9BB104", "desc": "0805 100nF 50V 基础库"},
    "0805_10UF": {"lcsc_id": "C15850", "name": "CL21A106KAYNNNE", "desc": "0805 10uF 25V 基础库"},
}

# 允许自动安全标记 No Connect 的非关键引脚名称模式
SAFE_NC_PIN_PATTERNS = re.compile(
    r"^(SBU1|SBU2|DP1|DP2|DN1|DN2|D\+|D-|NC|N/C|DISCH|DIS|EP_NC)$", re.IGNORECASE
)
# 绝对禁止自动标记 NC 的关键电源/核心引脚模式
CRITICAL_PIN_PATTERNS = re.compile(
    r"^(VCC|VDD|VBUS|VBAT|GND|VSS|BAT|OUT|IN|PROG|CE|RESET|RST|TRIG|THRES|\+|-|A|K|C|B|E)$", re.IGNORECASE
)


def _match_basic_passive_key(comp: Dict[str, Any]) -> Optional[str]:
    """根据器件名称/位号/封装推断常见 0805 阻容规格键，用于匹配立创基础库等价替代料。"""
    des = str(comp.get("designator", "")).upper()
    blob = " ".join([
        str(comp.get("name", "")),
        str(comp.get("part_name", "")),
        str(comp.get("footprint", "")),
        str(comp.get("description", "")),
    ]).upper()

    if "0805" not in blob:
        return None
    if des.startswith("R"):
        if re.search(r"5\.1K|5101", blob):
            return "0805_5.1K"
        if re.search(r"47K|4702", blob):
            return "0805_47K"
        if re.search(r"10K|1002", blob):
            return "0805_10K"
        if re.search(r"\b2K\b|2\.0K|2001", blob):
            return "0805_2K"
        if re.search(r"\b1K\b|1\.0K|1001", blob):
            return "0805_1K"
        if re.search(r"100R|100Ω|1000", blob):
            return "0805_100R"
        if re.search(r"33R|33Ω|330J", blob):
            return "0805_33R"
    elif des.startswith("C"):
        if re.search(r"100NF|0\.1UF|104", blob):
            return "0805_100NF"
        if re.search(r"10UF|106", blob):
            return "0805_10UF"
    return None


def diagnose_schematic_snapshot(
    snapshot: Dict[str, Any],
    badge_mode: bool = False,
    extended_fee_cny: float = 18.0,
) -> Dict[str, Any]:
    """
    对原理图快照执行嘉立创制造与成本规则诊断（纯离线可复现，也可接收实时 CLI 提取的快照）。
    """
    components: List[Dict[str, Any]] = snapshot.get("components", [])
    issues: List[Dict[str, Any]] = []
    auto_fixes: List[Dict[str, Any]] = []
    saved_extended_keys = set()

    for comp in components:
        des = str(comp.get("designator", "?"))
        pid = str(comp.get("primitiveId", ""))
        name = str(comp.get("name", ""))
        part_name = str(comp.get("part_name", ""))
        part_class = str(comp.get("part_class", ""))
        footprint = str(comp.get("footprint", ""))
        supplier_id = str(comp.get("supplier_id", ""))
        desc = str(comp.get("description", ""))
        text_all = f"{name} {part_name} {desc}"

        # 规则 1：停产 / EOL 物料检测
        if re.search(r"停产|OBSOLETE|\bEOL\b|NRND", text_all, re.IGNORECASE):
            issues.append({
                "rule": "EOL_PART",
                "severity": "ERROR",
                "designator": des,
                "message": f"{des} ({name}) 属于停产/EOL 物料，存在无法采购或 SMT 缺料风险",
                "suggestion": "替换为立创在售活跃替代型号（如拨动开关改用卧贴 MSK12C02 / C431540）",
            })

        # 规则 2：文创/单面模式检测直插通孔器件穿透正面
        if badge_mode and re.search(r"SW-TH|插件|DIP-|HDR-TH|THT", f"{footprint} {part_name}", re.IGNORECASE):
            # MSK12C02 虽封装名带 SW-TH 但为卧贴 SMD，需做白名单排除
            if "MSK12C02" not in name.upper() and "卧贴" not in text_all:
                issues.append({
                    "rule": "TH_PIERCE_FRONT",
                    "severity": "ERROR",
                    "designator": des,
                    "message": f"{des} ({footprint}) 为直插通孔封装，在文创挂件模式会穿透正面校徽图案",
                    "suggestion": "更换为纯贴片（SMD）封装并放置于底层 (BottomLayer)",
                })

        # 规则 3：扩展库常规阻容换立创基础库（节省 SMT 换料费）
        is_extended = "EXTENDED" in part_class.upper()
        if is_extended:
            basic_key = _match_basic_passive_key(comp)
            if basic_key and basic_key in BASIC_PART_SUBSTITUTES:
                sub = BASIC_PART_SUBSTITUTES[basic_key]
                if sub["lcsc_id"] != supplier_id:
                    saved_extended_keys.add(basic_key)
                    issues.append({
                        "rule": "EXTENDED_PASSIVE_COST",
                        "severity": "WARN",
                        "designator": des,
                        "message": f"{des} ({name} / {supplier_id}) 为扩展库阻容，SMT 贴片将额外产生约 ¥{extended_fee_cny:.0f} 换料费",
                        "suggestion": f"建议原位替换为立创基础库 {sub['name']} ({sub['lcsc_id']}，{sub['desc']})",
                    })
                    auto_fixes.append({
                        "action": "replace_component",
                        "designator": des,
                        "primitiveId": pid,
                        "from_name": name,
                        "to_name": sub["name"],
                        "to_lcsc_id": sub["lcsc_id"],
                        "reason": f"扩展库阻容替换为立创基础库，节省 SMT 换料费（{sub['desc']}）",
                    })

        # 规则 4：悬空引脚检测与安全 NC 自动补标判定
        for pin in comp.get("pins", []):
            connected = bool(pin.get("connected", False))
            no_conn = bool(pin.get("noConnected", False))
            if connected or no_conn:
                continue
            pnum = str(pin.get("number", ""))
            pname = str(pin.get("name", ""))
            pin_id = str(pin.get("pinId", ""))

            if SAFE_NC_PIN_PATTERNS.match(pname) or (des.startswith("SW") and pnum == "1"):
                issues.append({
                    "rule": "UNMARKED_NC_PIN",
                    "severity": "WARN",
                    "designator": des,
                    "message": f"{des}.{pnum} ({pname}) 为未使用的合法空脚但未标记 No Connect，会触发 ERC 告警",
                    "suggestion": "自动补打原生 No Connect 标记",
                })
                auto_fixes.append({
                    "action": "set_no_connect",
                    "designator": des,
                    "primitiveId": pid,
                    "pinId": pin_id,
                    "pinNumber": pnum,
                    "pinName": pname,
                    "reason": f"为合法未用引脚 {des}.{pnum}({pname}) 自动补标 No Connect",
                })
            elif CRITICAL_PIN_PATTERNS.match(pname):
                issues.append({
                    "rule": "CRITICAL_FLOATING_PIN",
                    "severity": "ERROR",
                    "designator": des,
                    "message": f"{des}.{pnum} ({pname}) 为关键电源/信号引脚且处于悬空未连线状态！",
                    "suggestion": "禁止自动标 NC，请检查电路拓扑并补齐连线",
                })

    error_cnt = sum(1 for i in issues if i["severity"] == "ERROR")
    warn_cnt = sum(1 for i in issues if i["severity"] == "WARN")
    est_savings = round(len(saved_extended_keys) * extended_fee_cny, 2)

    status = "FAIL" if error_cnt > 0 else ("WARN" if warn_cnt > 0 else "PASS")
    return {
        "project": snapshot.get("project", {}),
        "component_count": len(components),
        "native_erc_passed": snapshot.get("native_erc_passed"),
        "status": status,
        "error_count": error_cnt,
        "warning_count": warn_cnt,
        "estimated_smt_savings_cny": est_savings,
        "issues": issues,
        "auto_fixes": auto_fixes,
        "auto_fixable_count": len(auto_fixes),
    }


def extract_live_schematic_snapshot(session_id: Optional[str] = None) -> Dict[str, Any]:
    """通过官方 lceda-pro CLI 从当前打开的嘉立创 EDA 专业版工程提取实时原理图快照。"""
    js_extract = r"""
const cur = await eda.dmt_Project.getCurrentProjectInfo();
if (!cur) throw new Error('当前无打开工程，请先在嘉立创 EDA 中打开目标工程');
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
if (!schs || schs.length === 0) throw new Error('当前工程中未找到原理图');
const sch = schs[0];
const page = sch.page[0];
const identity = { projectId: cur.uuid, schematicName: sch.name, pageName: page.name };

// 打开图页以确保画布与 DRC 可用
await eda.dmt_EditorControl.openDocument(page.uuid);
const prims = await eda.sch_PrimitiveComponent.getAll();
const wires = await eda.sch_PrimitiveWire.getAll();

// 收集所有导线端点坐标用于判断引脚是否已连线
const wirePoints = new Set();
for (const w of (wires || [])) {
  const line = w.getState_Line ? w.getState_Line() : (w.line || []);
  const flat = Array.isArray(line[0]) ? line : [];
  for (const pt of flat) {
    if (Array.isArray(pt) && pt.length >= 2) {
      wirePoints.add(`${Math.round(pt[0])},${Math.round(pt[1])}`);
    }
  }
  if (!Array.isArray(line[0]) && line.length >= 2) {
    for (let i = 0; i + 1 < line.length; i += 2) {
      wirePoints.add(`${Math.round(line[i])},${Math.round(line[i + 1])}`);
    }
  }
}

const components = [];
for (const c of (prims || [])) {
  const pid = c.getState_PrimitiveId ? c.getState_PrimitiveId() : c.primitiveId;
  const des = c.getState_Designator ? c.getState_Designator() : (c.designator || '');
  // 跳过图框等非电气器件
  if (!des || des === 'Drawing' || (c.getState_ComponentType && c.getState_ComponentType() !== 'part')) continue;
  const other = (c.getState_OtherProperty ? c.getState_OtherProperty() : c.otherProperty) || {};
  const mfgPart = (c.getState_ManufacturerId ? c.getState_ManufacturerId() : '') || other['Manufacturer Part'] || '';
  const supId = (c.getState_SupplierId ? c.getState_SupplierId() : '') || other['Supplier Part'] || '';
  const dispName = mfgPart || other['LCSC Part Name'] || (c.getState_Name ? c.getState_Name() : '');

  // 读取画布引脚真实 noConnected 状态，并与 SourcePin.getGeometry 合并
  const canvasPins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(pid).catch(() => []);
  const ncByNum = new Map();
  for (const cp of (canvasPins || [])) {
    const num = String(cp.getState_PinNumber ? cp.getState_PinNumber() : '');
    const nc = Boolean(cp.getState_NoConnected ? cp.getState_NoConnected() : false);
    if (num) ncByNum.set(num, nc);
  }

  const g = await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: pid }).catch(() => ({ ok: false }));
  const pins = (g && g.ok ? g.value : []).map(p => {
    const px = Math.round(p.x);
    const py = Math.round(p.y);
    const pnum = String(p.pinNumber ?? p.number ?? '');
    return {
      pinId: p.pinId || p.primitiveId || '',
      number: pnum,
      name: String(p.pinName ?? p.name ?? ''),
      x: p.x,
      y: p.y,
      connected: wirePoints.has(`${px},${py}`),
      noConnected: Boolean(ncByNum.get(pnum) || p.noConnected || p.noConnect)
    };
  });
  components.push({
    primitiveId: pid,
    designator: des,
    name: dispName,
    part_name: other['LCSC Part Name'] || '',
    supplier_id: supId,
    part_class: other['JLCPCB Part Class'] || '',
    footprint: other['Supplier Footprint'] || '',
    description: other['Description'] || '',
    pins
  });
}

const ercOk = await eda.sch_Drc.check(false, false).catch(() => null);
return {
  project: {
    uuid: cur.uuid,
    friendlyName: cur.friendlyName,
    schematicName: sch.name,
    pageName: page.name
  },
  native_erc_passed: ercOk,
  components
};
"""
    res = invoke_js(js_extract, session_id=session_id, timeout_ms=60000)
    if not res.get("ok"):
        raise RuntimeError(f"提取实时原理图快照失败: {res.get('error')}")
    return res["value"]


def heal_live_schematic(
    session_id: Optional[str] = None,
    apply_fixes: bool = False,
    badge_mode: bool = False,
) -> Dict[str, Any]:
    """
    执行端到端真机诊断与（可选 `--apply`）原位自修复闭环：
    扫描 → 规则诊断 → Source API 原位替换基础库/补标 NC → 等待持久化 → 重跑原生 ERC 复验！
    """
    snapshot = extract_live_schematic_snapshot(session_id=session_id)
    report = diagnose_schematic_snapshot(snapshot, badge_mode=badge_mode)
    report["mode"] = "apply" if apply_fixes else "dry_run"
    report["applied_fixes"] = []

    if not apply_fixes or not report["auto_fixes"]:
        return report

    proj = snapshot["project"]
    fixes_json_lines = []
    for fx in report["auto_fixes"]:
        if fx["action"] == "replace_component":
            fixes_json_lines.append(
                f"{{ action: 'replace', des: {fx['designator']!r}, pid: {fx['primitiveId']!r}, toName: {fx['to_name']!r}, toLcsc: {fx['to_lcsc_id']!r} }}"
            )
        elif fx["action"] == "set_no_connect" and fx.get("pinId"):
            fixes_json_lines.append(
                f"{{ action: 'nc', des: {fx['designator']!r}, pid: {fx['primitiveId']!r}, pinId: {fx['pinId']!r} }}"
            )

    js_apply = f"""
const identity = {{
  projectId: {proj['uuid']!r},
  schematicName: {proj['schematicName']!r},
  pageName: {proj['pageName']!r}
}};
const sysLib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const fixes = [{", ".join(fixes_json_lines)}];
const applied = [];

for (const fx of fixes) {{
  if (fx.action === 'replace') {{
    const devs = await eda.lib_Device.getByLcscIds([fx.toLcsc]);
    const targetName = (devs && devs[0] && devs[0].name) ? devs[0].name : fx.toName;
    const r = await eda.sch_SourcePrimitiveComponent.replace({{
      ...identity,
      primitiveId: fx.pid,
      libraryUuid: sysLib,
      name: targetName
    }});
    applied.push({{ ...fx, targetName, ok: Boolean(r && r.ok), error: r && !r.ok ? r.error : null }});
  }} else if (fx.action === 'nc') {{
    const r = await eda.sch_SourcePin.setNoConnect({{
      ...identity,
      primitiveId: fx.pid,
      pinId: fx.pinId,
      noConnect: true
    }});
    applied.push({{ ...fx, ok: Boolean(r && r.ok), error: r && !r.ok ? r.error : null }});
  }}
}}

await eda.sch_SourceDocument.waitForPersistReady({{ projectId: identity.projectId }});
await eda.sch_Document.waitForAllDocsConsistent({{ timeoutMs: 30000 }}).catch(() => null);
const ercAfter = await eda.sch_Drc.check(false, false).catch(() => null);
await eda.sch_Document.save().catch(() => null);
return {{ applied, ercAfter }};
"""
    apply_res = invoke_js(js_apply, session_id=session_id, timeout_ms=90000)
    if not apply_res.get("ok"):
        raise RuntimeError(f"原位自修复执行失败: {apply_res.get('error')}")

    val = apply_res["value"]
    report["applied_fixes"] = val.get("applied", [])
    report["erc_after_heal"] = val.get("ercAfter")
    return report
