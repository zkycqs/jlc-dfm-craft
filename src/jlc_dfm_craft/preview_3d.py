# -*- coding: utf-8 -*-
"""
交互式 WebGL 3D PCB 物理仿真器生成引擎 (`jlc-dfm preview-3d`)。

将任意 1-bit 沉金图层与板框参数一键编译为单文件自包含 WebGL 3D PBR 交互式仿真 HTML：
- 真实 1.6mm FR-4 挤出板厚 + 透空 NPTH 挂孔内壁圆柱阴影；
- 四通道物理贴图（Albedo 基础色 / 35μm Bump 高度法线 / Metalness 金属度 / Roughness 粗糙度）；
- 支持「360° 鼠标旋转 / 滚轮微距缩放 / 翻转看背面校训与免费客编 / 光源角度实时拖动 / 3D 叠层爆炸拆解」；
- 可选启用「4 层免费物理浮雕模式（`relief_mode=True`）」：自动将宽大实心主体转为 35μm 盖油微凸浅色铜，
  仅保留 0.28mm 鎏金细线稿轮廓，在不占沉金配额的前提下做出四层立体质感。
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .badge_crafter import JLC_SOLDERMASK_PALETTE
from .pcb_builder import sample_outline_mm

THREE_CDN_FALLBACK = "https://cdn.staticfile.net/three.js/r128/three.min.js"


def _pil_to_b64(im: Image.Image) -> str:
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _decompose_relief_layers(
    fg: np.ndarray,
    bmask: np.ndarray,
    px_per_mm: float,
    relief_mode: bool,
) -> Tuple[np.ndarray, np.ndarray]:
    """根据 relief_mode 返回 (gold_mask, relief_copper_mask)。"""
    fg_in = fg & bmask
    if not relief_mode:
        return fg_in, np.zeros_like(fg_in, dtype=bool)

    k_rim = max(3, int(round(0.28 * px_per_mm)) * 2 + 1)
    if k_rim % 2 == 0:
        k_rim += 1
    fg_pad = np.pad(fg_in, k_rim, mode="constant", constant_values=False)
    eroded = (
        np.asarray(
            Image.fromarray((fg_pad.astype(np.uint8) * 255), mode="L").filter(ImageFilter.MinFilter(k_rim)),
            dtype=np.uint8,
        )
        > 127
    )[k_rim:-k_rim, k_rim:-k_rim]
    gold_mask = fg_in & (~eroded)
    relief_mask = eroded & bmask
    return gold_mask, relief_mask


def _build_back_texture(
    soldermask_rgb: Tuple[int, int, int],
    motto_lines: Tuple[str, str],
    subtitle: str,
    size: Tuple[int, int] = (512, 600),
) -> str:
    w, h = size
    im = Image.new("RGB", (w, h), soldermask_rgb)
    d = ImageDraw.Draw(im)
    px_mm = w / 45.0
    cx = w * 0.5
    cy = 30.0 * px_mm
    for r_mm, wm in ((20.5, 0.40), (19.3, 0.20)):
        rp = r_mm * px_mm
        d.ellipse([cx - rp, cy - rp, cx + rp, cy + rp], outline=(242, 246, 252), width=max(2, int(round(wm * px_mm))))

    def _f(sz: int, cjk: bool = True):
        paths = (
            [r"C:\Windows\Fonts\simkai.ttf", r"C:\Windows\Fonts\msyhbd.ttc"]
            if cjk
            else [r"C:\Windows\Fonts\timesbd.ttf", r"C:\Windows\Fonts\msyhbd.ttc"]
        )
        for p in paths:
            if Path(p).exists():
                return ImageFont.truetype(p, sz)
        return ImageFont.load_default()

    d.text((cx, cy - 5.6 * px_mm), motto_lines[0], fill=(244, 247, 252), font=_f(int(3.5 * px_mm), True), anchor="mm")
    d.line([(cx - 10.0 * px_mm, cy - 1.2 * px_mm), (cx + 10.0 * px_mm, cy - 1.2 * px_mm)], fill=(244, 247, 252), width=max(2, int(0.32 * px_mm)))
    if len(motto_lines) > 1 and motto_lines[1]:
        d.text((cx, cy + 3.4 * px_mm), motto_lines[1], fill=(244, 247, 252), font=_f(int(3.5 * px_mm), True), anchor="mm")
    d.text((cx, cy + 9.6 * px_mm), subtitle, fill=(244, 247, 252), font=_f(int(2.3 * px_mm), False), anchor="mm")
    d.text((cx, cy + 15.6 * px_mm), "JLCJLCJLCJLC", fill=(210, 224, 242), font=_f(int(1.25 * px_mm), False), anchor="mm")
    return _pil_to_b64(im)


def generate_interactive_3d_preview(
    top_gold_png: str,
    out_html: str,
    title: str = "JLC-DFM Craft 3D PCB Preview",
    soldermask: str = "blue",
    diameter_mm: float = 45.0,
    ear_radius_mm: float = 3.8,
    ear_offset_y_mm: float = 24.4,
    hole_diameter_mm: float = 3.5,
    top_silk_png: Optional[str] = None,
    relief_mode: bool = False,
    style: str = "standard",
    motto: str = "博学笃志,格物明德",
    subtitle: str = "JLC-DFM · 2026",
    tex_size: Tuple[int, int] = (640, 746),
    three_js_path: Optional[str] = None,
) -> Dict[str, Any]:
    """生成单文件交互式 WebGL 3D PCB 物理仿真器 HTML，支持 standard / deluxe(精美版) / relief(4层浮雕)。"""
    src_p = Path(top_gold_png)
    if not src_p.exists():
        raise FileNotFoundError(f"顶层沉金图不存在: {top_gold_png}")

    sm_meta = JLC_SOLDERMASK_PALETTE.get(soldermask, JLC_SOLDERMASK_PALETTE["blue"])
    sm_rgb = tuple(int(c) for c in sm_meta["rgb"])
    # 盖油微凸铜颜色：阻焊基础色提亮约 1.55 倍模拟底层 35μm 铜反光
    relief_rgb = tuple(min(235, int(c * 1.55 + 18)) for c in sm_rgb)

    im = Image.open(src_p).convert("L")
    w, h = im.size
    fg = np.asarray(im, dtype=np.uint8) < 128

    r_main = diameter_mm * 0.5
    board_w = diameter_mm
    board_h = r_main + ear_offset_y_mm + ear_radius_mm
    px_mm = w / board_w
    cx = w * 0.5
    cy = (board_h - r_main) * px_mm
    ear_cy = cy - ear_offset_y_mm * px_mm

    pts_mm = sample_outline_mm(
        diameter_mm=diameter_mm,
        ear_radius_mm=ear_radius_mm,
        ear_offset_y_mm=ear_offset_y_mm,
        fillet_radius_mm=min(3.0, max(1.8, ear_radius_mm * 0.62)),
        step_deg=2.0,
    )
    bmask_im = Image.new("L", (w, h), 0)
    bd = ImageDraw.Draw(bmask_im)
    bd.polygon([(cx + x * px_mm, cy - y * px_mm) for x, y in pts_mm], fill=255)
    r_hole_px = (hole_diameter_mm * 0.5) * px_mm
    bd.ellipse([cx - r_hole_px, ear_cy - r_hole_px, cx + r_hole_px, ear_cy + r_hole_px], fill=0)
    bmask = np.asarray(bmask_im, dtype=np.uint8) > 127

    use_relief = bool(relief_mode or style == "relief")
    gold_mask, relief_mask = _decompose_relief_layers(fg, bmask, px_mm, relief_mode=use_relief)

    if top_silk_png and Path(top_silk_png).exists():
        s_im = Image.open(top_silk_png).convert("L").resize((w, h), Image.Resampling.NEAREST)
        silk_mask = (np.asarray(s_im, dtype=np.uint8) < 128) & bmask & (~gold_mask)
    else:
        silk_mask = np.zeros((h, w), dtype=bool)

    # 精美版（deluxe）：去掉挂孔区旧金环、改为小挂耳极细白丝印环 + 外圈一粗一细纪念币双金环（留足免费沉金审单余量）
    if style == "deluxe":
        yy, xx = np.ogrid[:h, :w]
        in_ear = ((xx - cx) ** 2 + (yy - ear_cy) ** 2) <= (3.35 * px_mm) ** 2
        gold_mask = gold_mask & (~in_ear)
        deco_im = Image.new("L", (w, h), 0)
        dg = ImageDraw.Draw(deco_im)
        for r_mm, w_mm in ((r_main - 1.25, 0.22), (r_main - 1.90, 0.12)):
            rp = r_mm * px_mm
            dg.ellipse([cx - rp, cy - rp, cx + rp, cy + rp], outline=255, width=max(1, int(round(w_mm * px_mm))))
        gold_mask = (gold_mask | (np.asarray(deco_im, dtype=np.uint8) > 127)) & bmask
        ear_s = Image.new("L", (w, h), 0)
        esd = ImageDraw.Draw(ear_s)
        r_ew = (hole_diameter_mm * 0.5 + 0.50) * px_mm
        esd.ellipse([cx - r_ew, ear_cy - r_ew, cx + r_ew, ear_cy + r_ew], outline=255, width=max(2, int(round(0.24 * px_mm))))
        silk_mask = (silk_mask | (np.asarray(ear_s, dtype=np.uint8) > 127)) & bmask & (~gold_mask)

    bbox_px = float(w * h)
    gold_pct = round(100.0 * float(gold_mask.sum()) / bbox_px, 2)
    relief_pct = round(100.0 * float(relief_mask.sum()) / bbox_px, 2)
    silk_pct = round(100.0 * float(silk_mask.sum()) / bbox_px, 2)

    # 构造四通道 PBR 物理贴图
    albedo = np.full((h, w, 3), sm_rgb, dtype=np.uint8)
    albedo[relief_mask] = relief_rgb
    albedo[gold_mask] = (238, 194, 74)
    albedo[silk_mask] = (245, 248, 252)

    bump = np.full((h, w), 35, dtype=np.uint8)
    bump[relief_mask] = 175
    bump[gold_mask] = 220
    bump[silk_mask] = 250

    metal = np.full((h, w), 22, dtype=np.uint8)
    metal[relief_mask] = 45
    metal[gold_mask] = 248
    metal[silk_mask] = 0

    rough = np.full((h, w), 96, dtype=np.uint8)
    rough[relief_mask] = 82
    rough[gold_mask] = 42
    rough[silk_mask] = 205

    def _rgba_layer(m: np.ndarray, rgb: Tuple[int, int, int]) -> str:
        arr = np.zeros((h, w, 4), dtype=np.uint8)
        arr[m, :3] = rgb
        arr[m, 3] = 255
        return _pil_to_b64(Image.fromarray(arr, mode="RGBA").resize(tex_size, Image.Resampling.LANCZOS))

    maps = {
        "albedo": _pil_to_b64(Image.fromarray(albedo, mode="RGB").resize(tex_size, Image.Resampling.LANCZOS)),
        "bump": _pil_to_b64(Image.fromarray(bump, mode="L").filter(ImageFilter.GaussianBlur(1.0)).resize(tex_size, Image.Resampling.LANCZOS)),
        "metal": _pil_to_b64(Image.fromarray(metal, mode="L").resize(tex_size, Image.Resampling.LANCZOS)),
        "rough": _pil_to_b64(Image.fromarray(rough, mode="L").resize(tex_size, Image.Resampling.LANCZOS)),
        "exp_relief": _rgba_layer(relief_mask, relief_rgb),
        "exp_gold": _rgba_layer(gold_mask, (242, 198, 76)),
        "exp_silk": _rgba_layer(silk_mask, (246, 249, 255)),
    }

    m_parts = [s.strip() for s in motto.replace("，", ",").split(",") if s.strip()]
    m_tuple = (m_parts[0] if m_parts else "JLC-DFM", m_parts[1] if len(m_parts) > 1 else "")
    back_b64 = _build_back_texture(sm_rgb, m_tuple, subtitle)

    payload = json.dumps({
        "outline": [[round(x, 3), round(y, 3)] for x, y in pts_mm],
        "hole": [0.0, ear_offset_y_mm, hole_diameter_mm * 0.5],
        "board_w": board_w,
        "board_h": board_h,
        "r_main": r_main,
        "maps": maps,
        "back": back_b64,
    })

    if three_js_path and Path(three_js_path).exists():
        three_tag = f"<script>{Path(three_js_path).read_text(encoding='utf-8')}</script>"
        offline_bundle = True
    else:
        three_tag = f'<script src="{THREE_CDN_FALLBACK}"></script>'
        offline_bundle = False

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<title>{title}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: radial-gradient(circle at 50% 35%, #162238 0%, #090f1c 75%); color: #f1f5f9; font-family: "Microsoft YaHei", system-ui, sans-serif; overflow: hidden; height: 100vh; }}
  #wrap {{ width: 100vw; height: 100vh; cursor: grab; }}
  .hud {{ position: fixed; top: 16px; left: 20px; right: 20px; display: flex; justify-content: space-between; align-items: center; pointer-events: none; z-index: 10; }}
  .card {{ background: rgba(15, 23, 42, 0.85); border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 12px; padding: 10px 16px; pointer-events: auto; }}
  .card h1 {{ font-size: 16px; color: #f8fafc; }}
  .card p {{ font-size: 12px; color: #94a3b8; margin-top: 3px; }}
  .bar {{ position: fixed; bottom: 18px; left: 50%; transform: translateX(-50%); background: rgba(15, 23, 42, 0.88); border: 1px solid #334155; border-radius: 14px; padding: 10px 18px; display: flex; gap: 20px; align-items: center; font-size: 13px; }}
  button {{ background: #1e293b; color: #e2e8f0; border: 1px solid #334155; border-radius: 8px; padding: 6px 11px; cursor: pointer; }}
  button:hover {{ border-color: #38bdf8; }}
  input[type=range] {{ width: 130px; accent-color: #eab308; }}
</style>
</head>
<body>
<div class="hud">
  <div class="card">
    <h1>{title}</h1>
    <p>阻焊：{sm_meta['cn']} ｜ 沉金露铜：{gold_pct:.2f}%（{'✅ 符合免费沉金券' if gold_pct <= 20.0 else '⚠️ 超 20% 红线'}） ｜ 盖油浮雕：{relief_pct:.2f}% ｜ 白丝印：{silk_pct:.2f}%</p>
  </div>
  <div class="card" style="display:flex;gap:8px;">
    <button onclick="flip()">翻转看背面</button>
    <button onclick="spin=!spin">切换自转</button>
    <button onclick="rx=-0.3;ry=0;tz=84;">复位视角</button>
  </div>
</div>
<div class="bar">
  <span>3D 叠层爆炸拆解 <input type="range" min="0" max="100" value="0" oninput="setExplode(this.value)" /></span>
  <span>主光源角度 <input type="range" min="0" max="360" value="35" oninput="setLight(this.value)" /></span>
</div>
<div id="wrap"></div>
{three_tag}
<script>
const D = {payload};
const wrap = document.getElementById('wrap');
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(36, window.innerWidth / window.innerHeight, 0.5, 500);
camera.position.set(0, -14, 84);
const renderer = new THREE.WebGLRenderer({{ antialias: true, alpha: true }});
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.toneMapping = THREE.ACESFilmicToneMapping;
wrap.appendChild(renderer.domElement);

const c = document.createElement('canvas'); c.width = 512; c.height = 256;
const ctx = c.getContext('2d');
const g = ctx.createLinearGradient(0, 0, 512, 256);
g.addColorStop(0, '#10203a'); g.addColorStop(0.25, '#f8fafc'); g.addColorStop(0.55, '#fef3c7'); g.addColorStop(0.85, '#e0f2fe'); g.addColorStop(1, '#0b1220');
ctx.fillStyle = g; ctx.fillRect(0, 0, 512, 256);
const envMap = new THREE.CanvasTexture(c);
envMap.mapping = THREE.EquirectangularReflectionMapping;
scene.environment = envMap;

scene.add(new THREE.AmbientLight(0xdbeafe, 0.55));
const keyL = new THREE.DirectionalLight(0xffffff, 1.55); keyL.position.set(55, 65, 95); scene.add(keyL);
const rimL = new THREE.DirectionalLight(0xfde68a, 0.9); rimL.position.set(-70, -45, 60); scene.add(rimL);
const backL = new THREE.DirectionalLight(0x93c5fd, 0.85); backL.position.set(0, 20, -90); scene.add(backL);

const shape = new THREE.Shape();
shape.moveTo(D.outline[0][0], D.outline[0][1]);
for (let i = 1; i < D.outline.length; i++) shape.lineTo(D.outline[i][0], D.outline[i][1]);
shape.closePath();
const hp = new THREE.Path(); hp.absarc(D.hole[0], D.hole[1], D.hole[2], 0, Math.PI * 2, true); shape.holes.push(hp);

const thickness = 1.6;
const geo = new THREE.ExtrudeGeometry(shape, {{ depth: thickness, bevelEnabled: true, bevelThickness: 0.08, bevelSize: 0.08, bevelSegments: 2, curveSegments: 32 }});
geo.translate(0, 0, -thickness / 2);
const pos = geo.attributes.position, uv = geo.attributes.uv;
for (let i = 0; i < pos.count; i++) uv.setXY(i, (pos.getX(i) + D.r_main) / D.board_w, (pos.getY(i) + D.r_main) / D.board_h);
uv.needsUpdate = true;

const loader = new THREE.TextureLoader();
const frontMat = new THREE.MeshStandardMaterial({{
  map: loader.load(D.maps.albedo), bumpMap: loader.load(D.maps.bump), bumpScale: 0.42,
  metalnessMap: loader.load(D.maps.metal), metalness: 1.0,
  roughnessMap: loader.load(D.maps.rough), roughness: 1.0, envMap, envMapIntensity: 1.45
}});
const sideMat = new THREE.MeshStandardMaterial({{ color: 0x4b5c4a, roughness: 0.72, metalness: 0.08, envMap }});
const root = new THREE.Group();
root.add(new THREE.Mesh(geo, [frontMat, sideMat]));

const capGeo = new THREE.ShapeGeometry(shape, 32);
const cp = capGeo.attributes.position, cuv = capGeo.attributes.uv;
for (let i = 0; i < cp.count; i++) cuv.setXY(i, 1.0 - (cp.getX(i) + D.r_main) / D.board_w, (cp.getY(i) + D.r_main) / D.board_h);
cuv.needsUpdate = true;
const backCap = new THREE.Mesh(capGeo, new THREE.MeshStandardMaterial({{ map: loader.load(D.back), roughness: 0.38, metalness: 0.12, envMap, side: THREE.BackSide }}));
backCap.position.z = -thickness / 2 - 0.095;
root.add(backCap);

function mkExp(b64, met, rgh, z) {{
  const gg = new THREE.ShapeGeometry(shape, 24);
  const p = gg.attributes.position, u = gg.attributes.uv;
  for (let i = 0; i < p.count; i++) u.setXY(i, (p.getX(i) + D.r_main) / D.board_w, (p.getY(i) + D.r_main) / D.board_h);
  u.needsUpdate = true;
  const m = new THREE.Mesh(gg, new THREE.MeshStandardMaterial({{ map: loader.load(b64), transparent: true, alphaTest: 0.25, metalness: met, roughness: rgh, envMap, side: THREE.DoubleSide }}));
  m.position.z = z; m.visible = false; return m;
}}
const eRel = mkExp(D.maps.exp_relief, 0.25, 0.35, 0.92);
const eGold = mkExp(D.maps.exp_gold, 0.96, 0.18, 0.94);
const eSilk = mkExp(D.maps.exp_silk, 0.0, 0.80, 0.96);
root.add(eRel, eGold, eSilk);
root.position.y = -3.5;
scene.add(root);

let drag = false, lx = 0, ly = 0, rx = -0.3, ry = 0, crx = -0.3, cry = 0, tz = 84, cz = 84, spin = true;
wrap.addEventListener('pointerdown', e => {{ drag = true; lx = e.clientX; ly = e.clientY; spin = false; }});
window.addEventListener('pointerup', () => drag = false);
window.addEventListener('pointermove', e => {{
  if (!drag) return;
  ry += (e.clientX - lx) * 0.009; rx = Math.max(-1.45, Math.min(1.45, rx + (e.clientY - ly) * 0.009));
  lx = e.clientX; ly = e.clientY;
}});
wrap.addEventListener('wheel', e => {{ e.preventDefault(); tz = Math.max(36, Math.min(180, tz + e.deltaY * 0.08)); }}, {{ passive: false }});
function flip() {{ spin = false; ry = Math.abs(ry % (Math.PI * 2)) < 1.5 ? Math.PI : 0; rx = 0; }}
function setExplode(v) {{
  const t = v / 100.0, show = t > 0.01;
  eRel.visible = eGold.visible = eSilk.visible = show;
  eRel.position.z = 0.92 + t * 4.5; eGold.position.z = 0.94 + t * 9.5; eSilk.position.z = 0.96 + t * 14.5;
}}
function setLight(deg) {{
  const rad = deg * Math.PI / 180;
  keyL.position.set(Math.cos(rad) * 85, Math.sin(rad) * 85, 90);
}}
function loop() {{
  requestAnimationFrame(loop);
  if (spin) ry += 0.0045;
  crx += (rx - crx) * 0.1; cry += (ry - cry) * 0.1; cz += (tz - cz) * 0.1;
  root.rotation.x = crx; root.rotation.y = cry; camera.position.z = cz; camera.lookAt(0, 0, 0);
  renderer.render(scene, camera);
}}
loop();
</script>
</body>
</html>
"""
    out_p = Path(out_html)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(html, encoding="utf-8")

    return {
        "out_html": str(out_p.resolve()),
        "soldermask": sm_meta["cn"],
        "style": "relief" if use_relief else style,
        "relief_mode": use_relief,
        "ear_radius_mm": ear_radius_mm,
        "gold_ratio_pct": gold_pct,
        "relief_copper_pct": relief_pct,
        "top_silk_pct": silk_pct,
        "enig_free_eligible": gold_pct <= 20.0,
        "offline_three_bundled": offline_bundle,
        "html_bytes": out_p.stat().st_size,
    }
