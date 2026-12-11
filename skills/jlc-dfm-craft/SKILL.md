---
name: jlc-dfm-craft
description: >-
  面向嘉立创 EDA 专业版（V4.1+）与嘉立创制造工艺约束的端到端 PCB 文创与轻量硬件原型自动化设计 Skill。
  涵盖异形闭合板框 DXF 生成、矢量分层与 305 DPI 二值化、去白边紧包围盒精确坐标对齐、沉金面积 20% 免费门槛精算、
  背面手焊透光 LED 电路规划、以及 Gerber 拆包 DFM 体检闭环。模型无关，兼容 Gemini / DeepSeek / Claude / GPT / Qwen 等任意支持命令行或 MCP 的 Agent 宿主。
---

# JLC-DFM Craft：嘉立创工艺感知 PCB 自动化设计 Skill

本技能面向硬件原型开发与 PCB 异形文创（校徽/徽章/挂件/发光板）场景，打通 **“创意矢量/电路需求 → 嘉立创 EDA 专业版落图 → 制造工艺约束校验 → Gerber DFM 体检”** 完整闭环。

---

## 1. 适用场景与核心原则

当用户提出以下任一需求时启用本技能：
- 将 Logo / 校徽 / SVG 矢量图制作成嘉立创 PCB 挂件或异形板（蓝油沉金、白油彩色丝印、绿油沉金等）；
- 为异形 PCB 设计背面隐藏式手焊 LED 透光发光电路或基础外设电路；
- 对已导出的嘉立创 Gerber 压缩包进行下单前 DFM 预检与免费打样规则核验。

### 核心工程铁律（零假定原则）
1. **板框必须单环零缝隙闭合**：严禁用多段独立 DXF `ARC` 拼接异形外框（浮点尾差会导致嘉立创下单仿真解析卡死），统一使用单条闭合 `LWPOLYLINE`；挂孔内圆**不放在板框层**，必须使用 EDA 原生**多层非金属化焊盘（NPTH）**。
2. **图片导入必须按紧包围盒校准坐标**：嘉立创 EDA 勾选「白色作为背景色」导入图片时会自动裁掉四周白边；导入前必须用 `jlc-dfm align` 计算去白边后的真实物理宽高及顶层/底层起点坐标（底层起点 X 为右边界）。
3. **分辨率匹配 PCB 物理极限**：铜箔蚀刻极限约 `0.10mm`（254 DPI）、丝印油墨极限约 `0.15mm`（170 DPI）；导入图统一使用 `jlc-dfm binarize --dpi 305` 转纯黑白二值图，避免高分辨率位图撑爆 Gerber。
4. **严守嘉立创免费沉金与下单规则**：
   - 尺寸 `≤ 100mm × 100mm`、单片出货、板厚 `1.6mm`；
   - 免费沉金露铜面积占比 **`≤ 20%`**（超标前必须预警，背面改用丝印而非双面沉金）；
   - 免费客编（`加嘉立创客编`）引导放置于背面非核心视觉区且不压孔、不压丝印。
5. **正面美学保护**：带发光/电路的挂件，所有元器件与走线强制放置在 **`底层 (BottomLayer)`**，单面布线，绝不在顶层走线或放置直插通孔器件。

---

## 2. 标准执行工作流（Workflow）

### 阶段 A：异形板框与机械挂孔生成
运行 CLI 生成绝对闭合 DXF 并获取精确 NPTH 挂孔坐标：
```bash
jlc-dfm outline --out ./output/01_BoardOutLine_Closed.dxf --diameter 45 --json
```
- 导入到嘉立创 EDA `板框层 (BoardOutLine)`，单位 `mm`，参考点选 `图形原点 (0,0)`。
- 在返回的 `npth_hole_mm` 坐标处放置嘉立创原生 **多层非金属化圆形焊盘（NPTH）**。

### 阶段 B：工艺分层、305 DPI 二值化与沉金面积精算
对正面沉金层、顶层白丝印层、底层校训丝印层依次执行二值化与去白边对齐计算：
```bash
jlc-dfm binarize --src ./raw/top_gold.png --dst ./output/top_gold_lite.png --dpi 305 --json
jlc-dfm align --image ./output/top_gold_lite.png --width 45 --height 52.5 --json
```
- 检查输出字段 `enig_free_eligible`：
  - 若 `true`（`enig_bbox_ratio_pct <= 20.0`）：可安全使用嘉立创 2-4 层沉金免费券；
  - 若 `false`：向用户预警并提供“背面改白丝印 / 正面镂空减金”降面积方案。
- 按返回的 `tight_width_mm`、`tight_height_mm`、`top_layer_start_x/y`（或底层 `bottom_layer_start_x/y`）精确设置图元属性。

### 阶段 C：背面手焊透光 LED 电路规划（可选发光版）
```bash
jlc-dfm plan-led --vbat 3.0 --vf 2.8 --count 3 --json
```
- 获取自动计算的 E24 标准限流电阻阻值（如 `33Ω 0805`）、CR2032 续航估算与全部元件的 `BottomLayer` 布局坐标。
- 若已连接嘉立创 EDA V4.1 MCP（如 `easyeda-mcp-pro` `full` 模式）：
  1. 检索立创现货大封装器件（CR2032 卧式贴片座、卧贴拨动开关 `MSK12C02`、`0805` 电阻与蓝光 LED）；
  2. 自动放置原理图器件、按网络名连接并标记开关空档 `No Connect`；
  3. 执行 ERC 检查确保 `0 Error`，同步至 PCB 后将元件全部定位至 `BottomLayer` 并仅勾选 `底层` 自动布线。

### 阶段 D：Gerber 拆包 DFM 终检与免费客编寻址
导出 Gerber 压缩包后，必须执行自动化体检与免费客编背面安全寻址：
```bash
jlc-dfm audit --zip ./output/Gerber_PCB.zip --format md
jlc-dfm find-code-spot --zip ./output/Gerber_PCB.zip --preview ./output/code_spot.png --json
```
- 校验 `GTL / GTS / GTO / GBO / GKO / DRL` 全部齐全且正常结束（`M02*` / `M30`）；
- 校验 `GKO` 板框闭合误差与外形尺寸（是否 `≤ 100×100mm`）；
- 校验 `DRL` 钻孔数量、孔径与坐标（防止机械挂孔漏钻）；
- 若选择嘉立创免费客编，自动用二维积分图算出避开板边/钻孔/底层丝印的 Top-3 居中安全坐标。

### 阶段 E：超标沉金雕花减金与 `lceda-pro` 原位自修复闭环（v0.2 核心能力）
1. **沉金面积超 20% 自动雕花减金**：
   ```bash
   jlc-dfm optimize-gold --src ./raw/over_gold.png --dst ./output/fixed_gold.png --mode hatch --target-pct 19.0 --compare ./output/compare.png --json
   ```
   在保持最小铜线宽 `>= 0.20mm` 前提下，自动将超标实心露铜转为 45° 雕花网纹或双线描金边，一键压入 20% 免费沉金红线。
2. **嘉立创 EDA V4.1 原理图/BOM 原位自修复**：
   ```bash
   jlc-dfm eda-heal --json
   jlc-dfm eda-heal --apply --json
   ```
   自动扫描当前打开工程中的停产料、文创通孔冲突（`--badge-mode`）、扩展库阻容（自动匹配立创基础库节省 ¥18/种 SMT 换料费）与未标 NC 空脚，执行 `SCH_SourcePrimitiveComponent.replace` 与 `SCH_SourcePin.setNoConnect` 后重跑原生 `eda.sch_Drc.check` 复验。

---

## 3. 多模型与多宿主兼容说明

本 Skill 不绑定任何特定大模型或专有运行时：
- **标准 CLI 接口**：所有工具子命令均提供 `--json` 机器可读输出，兼容任意支持 Shell / Bash / PowerShell 工具调用的 Agent（Antigravity、Claude Code、Cursor、CodeBuddy、Codex CLI、OpenClaw 等）；
- **标准 MCP 协同**：与嘉立创 EDA 专业版 V4.1+ 的扩展桥接（如 `easyeda-mcp-pro`、`JLC_EDA-MCP`）及官方 CLI 无缝配合；
- **验证基准**：详见仓库 `reports/MULTI_MODEL_BENCHMARK.md` 中的多模型实测记录。
