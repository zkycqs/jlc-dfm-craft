# -*- coding: utf-8 -*-
"""
一页式自包含 HTML 视觉预览与嘉立创用券/报价决策看板生成器（HTML Report Dashboard）。

特点：
1. 根据任意校徽自动推荐的阻焊油墨色（蓝/红/紫/绿/黑/白）实时合成正反面沉金/白丝印仿真效果图；
2. 所有图片内嵌 Base64 Data URI，单文件独立便携，双击浏览器即可查看，录演示视频零外链烦恼；
3. 附带嘉立创免费沉金红线核验、预计省费测算、以及嘉立创 EDA 专业版精确到 0.001mm 的导入坐标表。
"""

from __future__ import annotations

import base64
import html
import io
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

from .pcb_builder import sample_outline_mm


def _render_simulated_pcb_b64(
    layer_png_path: str,
    soldermask_rgb: Tuple[int, int, int],
    fg_rgb: Tuple[int, int, int],
    diameter_mm: float,
    ear_radius_mm: float,
    ear_offset_y_mm: float,
    hole_diameter_mm: float,
    board_w_mm: float,
    board_h_mm: float,
    overlay_silk_png: Optional[str] = None,
) -> str:
    """将 1-bit 黑白图层合成为带圆形+挂耳+透空挂孔的逼真 PCB 预览图并编码为 Base64 PNG。"""
    im = Image.open(layer_png_path).convert("L")
    w, h = im.size
    fg = np.asarray(im, dtype=np.uint8) < 128

    # 使用与真实 DXF / 真机 PCB 100% 一致的精确外切圆角闭合多边形作为板形 Alpha 遮罩
    px_per_mm = w / board_w_mm
    r_main = diameter_mm * 0.5
    cx = w * 0.5
    cy = (board_h_mm - r_main) * px_per_mm
    ear_cy = cy - ear_offset_y_mm * px_per_mm

    mask_im = Image.new("L", (w, h), 0)
    mdraw = ImageDraw.Draw(mask_im)
    outline_pts_mm = sample_outline_mm(
        diameter_mm=diameter_mm,
        ear_radius_mm=ear_radius_mm,
        ear_offset_y_mm=ear_offset_y_mm,
        fillet_radius_mm=3.0,
        step_deg=1.0,
    )
    outline_pts_px = [(cx + x_mm * px_per_mm, cy - y_mm * px_per_mm) for x_mm, y_mm in outline_pts_mm]
    mdraw.polygon(outline_pts_px, fill=255)
    # 挖空顶部机械挂孔
    r_hole = (hole_diameter_mm * 0.5) * px_per_mm
    mdraw.ellipse([cx - r_hole, ear_cy - r_hole, cx + r_hole, ear_cy + r_hole], fill=0)

    alpha = np.asarray(mask_im, dtype=np.uint8)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    for c in range(3):
        rgba[:, :, c] = np.where(fg, fg_rgb[c], soldermask_rgb[c])
    if overlay_silk_png and Path(overlay_silk_png).exists():
        silk_im = Image.open(overlay_silk_png).convert("L")
        if silk_im.size != (w, h):
            silk_im = silk_im.resize((w, h), Image.Resampling.NEAREST)
        silk_mask = np.asarray(silk_im, dtype=np.uint8) < 128
        for c, val in enumerate((245, 247, 250)):
            rgba[:, :, c] = np.where(silk_mask & (~fg), val, rgba[:, :, c])
    rgba[:, :, 3] = alpha

    out_im = Image.fromarray(rgba, mode="RGBA")
    buf = io.BytesIO()
    out_im.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _file_to_b64(path: str) -> str:
    data = Path(path).read_bytes()
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def generate_badge_html_report(
    manifest: Dict[str, Any],
    top_gold_png: str,
    bottom_motto_png: str,
    compare_png: Optional[str],
    out_html: str,
    top_silk_png: Optional[str] = None,
) -> str:
    """生成单文件自包含 HTML 可视化预览与嘉立创报价决策看板。"""
    sm = manifest["soldermask"]
    sm_rgb = tuple(int(v) for v in sm["rgb"])
    out_info = manifest["outline"]
    bw = float(out_info["width_mm"])
    bh = float(out_info["height_mm"])
    dia = float(out_info["diameter_mm"]) if "diameter_mm" in out_info else bw
    npth = out_info["npth_hole_mm"]
    ear_y = float(npth["y"])
    hole_d = float(npth["diameter_mm"])
    ear_r = max(4.0, bh - dia * 0.5 - ear_y)

    front_b64 = _render_simulated_pcb_b64(
        top_gold_png, sm_rgb, (224, 186, 68), dia, ear_r, ear_y, hole_d, bw, bh,
        overlay_silk_png=top_silk_png,
    )
    back_b64 = _render_simulated_pcb_b64(
        bottom_motto_png, sm_rgb, (245, 247, 250), dia, ear_r, ear_y, hole_d, bw, bh
    )
    compare_html = ""
    if compare_png and Path(compare_png).exists():
        cmp_b64 = _file_to_b64(compare_png)
        compare_html = f"""
        <section class="card full">
          <h2>自适应沉金面积优化对比（20% 免费沉金红线守护）</h2>
          <img class="compare-img" src="{cmp_b64}" alt="ENIG Optimization Comparison" />
        </section>
        """

    gold = manifest["gold_optimization"]
    quote = manifest["jlc_quote_decision"]
    rec = quote["recommended_order_params"]
    cost = quote["estimated_cost_cny"]
    color_a = manifest["color_analysis"]

    rows_html = []
    for item in manifest["eda_import_layers"]:
        coord_str = (
            f"宽 {item['width_mm']:.3f}mm × 高 {item['height_mm']:.3f}mm ｜ 起点 ({item['start_x_mm']:.3f}, {item['start_y_mm']:.3f})mm"
            if "width_mm" in item
            else "-"
        )
        rows_html.append(
            f"<tr>"
            f"<td>第 {item['step']} 步</td>"
            f"<td><strong>{html.escape(item['layer'])}</strong></td>"
            f"<td><code>{html.escape(Path(item['file']).name)}</code></td>"
            f"<td><code>{html.escape(coord_str)}</code></td>"
            f"<td>{html.escape(item['action'])}</td>"
            f"</tr>"
        )

    status_badge = (
        '<span class="badge ok">✅ 符合嘉立创 2-4 层免费沉金券条件</span>'
        if (quote["free_size_eligible"] and quote["enig_free_eligible"])
        else '<span class="badge warn">⚠️ 超出免费沉金条件，建议调整工艺</span>'
    )

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{html.escape(manifest['title'])} · JLC-DFM Craft 工艺看板</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Microsoft YaHei", "PingFang SC", system-ui, sans-serif;
    background: #0b1120; color: #e2e8f0; line-height: 1.6; padding: 28px 20px 60px;
  }}
  .wrap {{ max-width: 1120px; margin: 0 auto; }}
  header {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
    gap: 16px; padding-bottom: 20px; border-bottom: 1px solid rgba(148,163,184,0.18); margin-bottom: 24px;
  }}
  h1 {{ font-size: 24px; color: #f8fafc; }}
  .sub {{ color: #94a3b8; font-size: 13px; margin-top: 4px; }}
  .badge {{ display: inline-block; padding: 6px 14px; border-radius: 999px; font-size: 13px; font-weight: 600; }}
  .badge.ok {{ background: rgba(34,197,94,0.16); color: #4ade80; border: 1px solid rgba(74,222,128,0.4); }}
  .badge.warn {{ background: rgba(245,158,11,0.16); color: #fbbf24; border: 1px solid rgba(251,191,36,0.4); }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(310px, 1fr)); gap: 20px; margin-bottom: 20px; }}
  .card {{
    background: rgba(30,41,59,0.62); border: 1px solid rgba(148,163,184,0.18);
    border-radius: 16px; padding: 20px;
  }}
  .card.full {{ margin-bottom: 20px; }}
  h2 {{ font-size: 16px; color: #f8fafc; margin-bottom: 14px; display: flex; align-items: center; gap: 8px; }}
  .preview-box {{
    display: flex; justify-content: center; align-items: center; padding: 14px;
    background: radial-gradient(circle at 50% 40%, rgba(56,189,248,0.12), rgba(15,23,42,0.85));
    border-radius: 12px;
  }}
  .preview-box img {{ max-width: 240px; height: auto; filter: drop-shadow(0 16px 26px rgba(0,0,0,0.55)); }}
  .kpi-row {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; }}
  .kpi {{ background: rgba(15,23,42,0.65); border-radius: 10px; padding: 12px 14px; }}
  .kpi .k {{ font-size: 12px; color: #94a3b8; }}
  .kpi .v {{ font-size: 18px; font-weight: 700; color: #f8fafc; margin-top: 2px; }}
  .kpi .v.gold {{ color: #facc15; }}
  .kpi .v.green {{ color: #4ade80; }}
  .swatch {{ display: inline-block; width: 12px; height: 12px; border-radius: 3px; vertical-align: middle; margin-right: 6px; border: 1px solid rgba(255,255,255,0.3); }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid rgba(148,163,184,0.14); vertical-align: top; }}
  th {{ color: #94a3b8; font-weight: 600; }}
  code {{ background: rgba(15,23,42,0.8); padding: 2px 6px; border-radius: 5px; color: #93c5fd; font-family: Consolas, monospace; font-size: 12px; }}
  .compare-img {{ width: 100%; border-radius: 12px; border: 1px solid rgba(148,163,184,0.2); }}
  footer {{ text-align: center; color: #64748b; font-size: 12px; margin-top: 28px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>{html.escape(manifest['title'])}</h1>
      <div class="sub">JLC-DFM Craft 通用校徽/文创 PCB 制造就绪看板 ｜ 尺寸 {bw:.1f} × {bh:.1f} mm ｜ 挂孔 Ø{hole_d:.1f}mm NPTH</div>
    </div>
    <div>{status_badge}</div>
  </header>

  <div class="grid">
    <section class="card">
      <h2>正面模拟 · {html.escape(sm['name_cn'])}阻焊 + 沉金 (ENIG)</h2>
      <div class="preview-box"><img src="{front_b64}" alt="Front PCB Preview" /></div>
    </section>
    <section class="card">
      <h2>背面模拟 · {html.escape(sm['name_cn'])}阻焊 + 白丝印校训</h2>
      <div class="preview-box"><img src="{back_b64}" alt="Back PCB Preview" /></div>
    </section>
    <section class="card">
      <h2>嘉立创工艺与省钱核心指标</h2>
      <div class="kpi-row">
        <div class="kpi">
          <div class="k">识别主色 / 推荐阻焊</div>
          <div class="v"><span class="swatch" style="background:{html.escape(sm['hex'])}"></span>{html.escape(sm['name_cn'])}</div>
          <div class="k">原图主色 {html.escape(color_a['dominant_hex'])}</div>
        </div>
        <div class="kpi">
          <div class="k">最终沉金占比（红线 ≤20%）</div>
          <div class="v gold">{gold['after']['enig_bbox_ratio_pct']:.2f}%</div>
          <div class="k">优化前 {gold['before']['enig_bbox_ratio_pct']:.2f}%</div>
        </div>
        <div class="kpi">
          <div class="k">用券预估价（5 片）</div>
          <div class="v green">{html.escape(cost['with_enig_coupon_5pcs'])}</div>
          <div class="k">{html.escape(rec['coupon'])}</div>
        </div>
        <div class="kpi">
          <div class="k">雕花减金预计省费</div>
          <div class="v">¥{cost['saved_by_auto_hatch_cny']}</div>
          <div class="k">策略: {html.escape(str(gold['params'].get('strategy')))}</div>
        </div>
      </div>
    </section>
  </div>

  {compare_html}

  <section class="card full">
    <h2>嘉立创 EDA 专业版精确导入坐标清单（已自动补偿去白边偏移）</h2>
    <table>
      <thead>
        <tr><th>步骤</th><th>目标图层</th><th>文件名</th><th>精确宽高与起点坐标</th><th>操作说明</th></tr>
      </thead>
      <tbody>
        {"".join(rows_html)}
      </tbody>
    </table>
  </section>

  <footer>Generated by JLC-DFM Craft · #嘉立创EDA AI生态热身赛</footer>
</div>
</body>
</html>
"""
    out_p = Path(out_html)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(doc, encoding="utf-8")
    return str(out_p.resolve())
