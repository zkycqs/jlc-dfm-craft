# JLC-DFM Craft

> 面向嘉立创工艺约束的 AI 自动化 PCB 异形结构设计、制造规则检查（DFM）与自修复工具链  
> 参赛话题：`#嘉立创EDA AI生态热身赛` ｜ 当前版本：`v0.6.0` ｜ 许可证：`MIT`

**JLC-DFM Craft** 是一套与具体大模型解耦（Model-Agnostic）的硬件工程 Agent 工具链与标准 Skill，深度集成 **嘉立创 EDA 专业版（V4.1+）官方 CLI / Source API**，覆盖从 **图形与电路需求输入 → 嘉立创 EDA 原理图与 PCB 自动化构建 → 几何级 DFM 检查与自修复 → 3D 物理仿真预览 → 生产级 Gerber 交付验收** 的完整工程闭环。

![多校全形态与全阻焊色系实测展板](reports/demo_multi_school_showcase.png)

---

## 1. 工程背景与核心问题

在硬件原型开发与异形 PCB（定制徽章、文创挂件、轻量背光板等）的试产过程中，设计稿与工厂可制造性规则之间存在多项高频断点：

1. **异形轮廓闭合与机械孔定义误差**：多段 DXF 圆弧拼接易产生微米级浮点缝隙（如 `0.00003 mm`），导致在线下单仿真解析缓慢或失败；板框内圆未按原生非金属化焊盘（NPTH）处理时，易出现 3D 预览未透空或漏钻孔。
2. **多工艺图层对齐偏差与沉金面积超标**：在嘉立创 EDA 中启用「白色作为背景色」导入位图时，编辑器会自动裁剪四周空白区域，按整板尺寸定位会引起图层偏移；此外，2–4 层沉金工艺免费打样要求露铜受镀面积不超过 **20%**，大面积实心图形极易触发超标加价。
3. **文件级检查难以拦截几何制造缺陷**：仅校验图层存在性与结束符无法发现最小线宽超限、微孔超物理极限、铜箔或钻孔距板边过近、丝印与阻焊开窗重叠等真实工厂退单风险。
4. **原理图器件选型与人工导入断层**：扩展库阻容会引入额外 SMT 换料成本，悬空引脚未区分电源/信号与可标记 NC 引脚易引发 ERC 报错；多数脚本工具仅输出中间文件，缺少直连 EDA 客户端的原生写入与 DRC/Gerber 闭环验证。

---

## 2. 系统架构与嘉立创 EDA 接入方案

```mermaid
flowchart LR
    U["输入需求\n(校徽/Logo · 电路规格 · 工程)"] --> A["任意大模型 / Agent 宿主\n(Antigravity · CodeBuddy · Cursor · Claude Code)"]
    A --> I["标准分发接口层\nSKILL.md · CLI (--json) · 原生 Stdio MCP (11 Tools)"]
    I --> ENG["Python DFM 工程引擎 (jlc-dfm)\n板框闭合 · 3色/4层浮雕 · 雕花减金 · 客编寻址 · 几何DFM · 3D仿真"]
    I --> EDA["嘉立创 EDA V4.1 官方 CLI 桥接层\nlceda-pro invoke · SCH/PCB Source API"]
    ENG --> OUT1["闭合 DXF · 305 DPI 分层图 · HTML 报价看板\nWebGL 3D 物理仿真 · 几何 DFM 热点图"]
    EDA --> OUT2["原理图自动落图/原位换基础库/原生 ERC\nPCB 自动建板/原生 DRC/生产 Gerber 导出"]
```

### 分层说明
- **Agent 接口层**：提供标准化指令规范 [skills/jlc-dfm-craft/SKILL.md](skills/jlc-dfm-craft/SKILL.md)、12 个支持 `--json` 结构化输出的 CLI 子命令，以及零第三方重型依赖的原生 Stdio MCP Server（`jlc-dfm-mcp`，暴露 11 个工具），确保不同模型与宿主可无缝复用。
- **DFM 算法与仿真引擎层**：纯 Python（`Pillow` + `NumPy`）实现单环闭合 DXF 生成、最大欧氏外接圆防切角缩放、双色反差分割、免费三色物理分层（阻焊 + 沉金 + 顶层白丝印）、45° 自适应雕花减金、二维积分图免费客编寻址、`0.05 mm/px` 几何级真 DFM 以及单文件 WebGL 3D PBR 物理仿真。
- **嘉立创 EDA V4.1 原生接入层**：通过官方 `lceda-pro` CLI 与异步 API（`SCH_SourcePrimitiveComponent`、`SCH_SourcePin`、`SCH_Drc`、`PCB_PrimitivePolyline`、`PCB_PrimitivePad`、`PCB_PrimitiveString`、`PCB_Drc`、`PCB_ManufactureData`）实现原理图与 PCB 双域真机写入、持久化屏障同步、原生规则复验与生产 Gerber 导出。

---

## 3. 安装与快速开始

### 3.1 环境依赖
- Python `>= 3.10`（核心依赖：`Pillow >= 9.0`、`numpy >= 1.24`）
- 嘉立创 EDA 专业版桌面客户端 `V4.1.70+`（真机实测版本：`V4.1.128`；离线 DFM、3D 仿真与测试集无需启动客户端）

### 3.2 安装命令
```bash
git clone https://github.com/zkycqs/jlc-dfm-craft.git
cd jlc-dfm-craft
pip install -e .
```

### 3.3 MCP 客户端集成（原生 Stdio 协议）
安装后自动注册 `jlc-dfm-mcp` 可执行入口。在任意支持 MCP 的客户端（Antigravity、Claude Code、Cursor、Trae 等）配置如下条目，即可直接调用 `jlc_pcb_build_live`、`jlc_geo_dfm`、`jlc_eda_heal_live`、`jlc_preview_3d`、`jlc_craft_badge` 等 **11 个原生工具**：

```json
{
  "mcpServers": {
    "jlc-dfm-craft": {
      "command": "jlc-dfm-mcp"
    }
  }
}
```

### 3.4 CLI 子命令参考
所有子命令均支持 `--json` 输出，便于 Agent 自动化解析与串联：

```bash
# 1. 生成单环零缝隙闭合板框 DXF 与 NPTH 机械挂孔坐标
jlc-dfm outline --out ./out/01_BoardOutLine_Closed.dxf --diameter 45 --json

# 2. 305 DPI 二值化、紧包围盒对齐坐标计算与 20% 沉金面积校验
jlc-dfm binarize --src ./examples/ucas_badge/A1_1_TopGold_45x52.5mm.png --dst ./out/top_gold.png --dpi 305 --json
jlc-dfm align --image ./out/top_gold.png --width 45 --height 52.5 --json

# 3. 背面手焊透光 LED 电路参数计算与全底层坐标规划
jlc-dfm plan-led --vbat 3.0 --vf 2.8 --count 3 --json

# 4. Gerber 压缩包制造就绪体检（图层完整性、结束符、板框闭合度、钻孔与免费打样资格）
jlc-dfm audit --zip ./examples/ucas_badge/Gerber_UCAS_Badge_A1.zip --format md

# 5. 超 20% 沉金面积自适应 45° 雕花减金（最小铜线宽约束 >= 0.20 mm）
jlc-dfm optimize-gold --src ./raw/over_gold.png --dst ./out/fixed_gold.png --mode hatch --target-pct 19.0 --compare ./out/compare.png --json

# 6. 基于二维积分图的 Gerber 背面免费客编安全位寻址
jlc-dfm find-code-spot --zip ./examples/ucas_badge/Gerber_UCAS_Badge_A1.zip --preview ./out/code_spot.png --json

# 7. 嘉立创 EDA V4.1 原理图/BOM 体检与原位替换立创基础库自修复
jlc-dfm eda-heal --json
jlc-dfm eda-heal --apply --json

# 8. 任意校徽/Logo（PNG/JPG/SVG）一键生成全套打样文件与 HTML 报价决策看板
jlc-dfm craft-badge --logo ./examples/dmu_badge/dmu_logo.png --out ./out/dmu_badge --title "大连海事大学 PCB 校徽挂件" --motto "学汇百川,德济四海" --subtitle "DMU · 1909" --json

# 9. 嘉立创 EDA V4.1 真机 PCB 自动建板、原生 DRC 校验与 Gerber 导出闭环
jlc-dfm pcb-build --out ./out/auto_pcb --name JLC_DFM_AutoPCB_Demo --json

# 10. 几何级真 DFM 检查（0.05 mm/px 网格）与违规坐标热点标注图
jlc-dfm geo-dfm --zip ./examples/adversarial_dfm/bad_controller_pcb.zip --annotate ./out/hotspots.png --json

# 11. 生成 360° 交互式 WebGL 3D PCB 物理仿真器 HTML（支持 standard / deluxe / relief 三种模式）
jlc-dfm preview-3d --top-gold ./examples/ucas_badge/A1_1_TopGold_45x52.5mm.png --out ./out/ucas_3d.html --ear-radius 3.8 --style deluxe --json

# 12. 跨模型厂商同任务自动化兼容性评测
jlc-dfm bench --out-md reports/MULTI_MODEL_BENCHMARK.md --out-json reports/benchmark_results.json
```

---

## 4. 核心功能实测与工程效果

### 4.1 交互式 WebGL 3D 物理仿真与工艺风格对比（`v0.6`）
`jlc-dfm preview-3d` 基于物理高度场（`1.6 mm` FR-4 挤出板厚、`35 μm` 铜箔微凸法线、ENIG 金属度/粗糙度贴图）编译单文件可交互 3D 仿真 HTML，支持 360° 旋转、滚轮微距缩放、光源角度实时调节与 4 层 3D 爆炸拆解，并提供三种工艺风格：
- `standard`：经典 2 层工艺；
- `deluxe`（精美版）：`3.8 mm` 精致小挂耳单圈白丝印环 + 外圈一粗一细纪念币双金环，自动控制线宽保留充足的 20% 免费沉金审单余量；
- `relief`（4 层物理浮雕版）：将宽大实心主体转为 `35 μm` 盖油微凸浅色铜（不计入沉金受镀面积），仅对轮廓与精细文字开窗沉金，在进一步降低沉金占比的同时增强立体层次感。

![经典版与精美版 3D 物理渲染及 2.5 倍微距细节对比](reports/demo_3d_old_vs_new_detail.png)
![4 层物理浮雕工艺仿真预览](reports/demo_4layer_relief_enamel.png)

### 4.2 嘉立创 EDA V4.1 真机 SCH + PCB 双闭环与几何级 DFM（`v0.5`）
- **PCB 真机全自动落图与导出闭环**：调用 `jlc-dfm pcb-build` 直连嘉立创 EDA V4.1，27 秒内自动新建云端工程（`project_uuid: e559b6341a214d9a8a5f54122dd8e39b`），写入单环零缝隙闭合板框（`45.0 × 52.5 mm`，`closure_error_mm = 0.0`）、原生 `Ø3.5 mm` NPTH 挂孔、顶层金环与底层客编占位丝印，执行原生 `eda.pcb_Drc.check`（`0 Violations`），导出 `18.4 KB` 生产 Gerber ZIP 并经 `geo-dfm` 交叉复验 `0 FAIL / 0 WARN`。
- **原理图原位自修复闭环**：在真实工程 `NE555_Breathing_LED_6456`（22 器件、17 网络、8 个 NC 引脚）上，执行 `jlc-dfm eda-heal --apply` 自动调用 `SCH_SourcePrimitiveComponent.replace` 将扩展库阻容 `R1/R2 (C269748)` 无损替换为立创基础库 `0805W8F5101T5E (C27834)`，降低 SMT 换料成本并重跑原生 `eda.sch_Drc.check` 确认通过。
- **几何级真 DFM 对抗验证**：解析 RS-274X 孔径（`%ADD`）与 Excellon 钻孔，在 `0.05 mm/px` 网格下校验最小钻孔、钻孔/铜箔/丝印到板边安全距、丝印压阻焊开窗及最小走线宽。在故意埋入 5 类制造缺陷的 `50 × 40 mm` 通用控制板上全部检出并输出红圈坐标定位图。

![真机自动导出 Gerber 几何级 DFM 零违规验证](reports/demo_auto_pcb_geodfm.png)
![通用控制板 5 类几何制造缺陷红圈定位图](reports/demo_geo_dfm_hotspots.png)

### 4.3 跨校通用流水线、自适应减金与免费客编寻址（`v0.2 – v0.4`）
- **跨校零改写适配与 45° 雕花减金**：针对大连海事大学（DMU）校徽，系统自动识别主色 `#00003E` 匹配蓝油阻焊，检测到原图沉金露铜 `31.86%` 超过 20% 免费红线后，自动在 `≥ 0.20 mm` 最小线宽约束下执行 45° 雕花减金压至 `18.90%`（预计节省沉金工艺加价约 ¥60），并生成自包含 HTML 报价决策看板；同时支持基于最大欧氏外接圆的盾形/不规则校徽防切角缩放，以及基于内部纯白占比的免费三色物理分层（如剑桥大学红油 + 沉金 + 顶层白丝印）。
- **Gerber 背面免费客编安全寻址**：利用二维积分图在 $O(W \cdot H)$ 时间内全局检索真实下单 Gerber 背面最大无障碍空白区，自动避开钻孔、丝印与板框边缘，在国科大真实工程中命中底部中轴对称位（最小安全余量 `3.20 mm`）。

![大连海事大学 HTML 报价决策看板](reports/demo_dmu_dashboard.png)
![大连海事大学 45° 雕花减金前后对比](reports/demo_dmu_gold_compare.png)
![通用朱红校徽自动匹配红油与看板预览](reports/demo_universal_dashboard.png)
![Gerber 背面免费客编安全位寻址标注图](reports/demo_ucas_code_spot.png)

---

## 5. 自动化测试与复现指南

仓库包含 **54 项单元测试** 与 **14 项端到端验收案例**（覆盖正常流程、异常拦截、跨校实测、真机产出复验、对抗埋雷与 3D 物理仿真），可通过以下命令一键复现：

```bash
# 运行全部 54 项单元测试
python -m unittest discover -s tests -v

# 运行全部 14 项端到端验收案例
python examples/run_all_cases.py
```

| 案例编号 | 类型 | 场景说明 | 预期验收标准 |
| :--- | :---: | :--- | :--- |
| `CASE-1` | 正常 | 45 mm 异形闭合 DXF 生成 + 305 DPI 二值化与沉金占比精算 | `closure_error_mm = 0.0`，NPTH `Ø3.5 mm @ (0, 25)`，沉金 `17.77% <= 20%` |
| `CASE-2` | 正常 | 真实下单 Gerber 包（`Gerber_UCAS_Badge_A1.zip`）DFM 体检 | 9 项文件齐全、尺寸 `45.0 × 52.5 mm`、1 处 NPTH 孔，`status: PASS` |
| `CASE-3` | 正常 | CR2032 (3 V) + 3×0805 LED 背面手焊透光电路规划 | 选型 E24 电阻 `11 Ω (0805)`，理论续航 `12.1 h`，全部器件位于 `BottomLayer` |
| `CASE-4-ERR` | 异常 | 构造露铜占比 `63.29%` 的超标沉金图层 | 检出超 20% 红线，返回 `enig_free_eligible: false` |
| `CASE-5-ERR` | 异常 | 构造缺层且未以 `M02*` 结束的残缺 Gerber 包 | 检出 7 项缺陷，返回 `status: FAIL` 与修复建议 |
| `CASE-6-ERR` | 异常 | 输入非法供电电压（`VBAT = 2.0 V <= Vf = 2.8 V`） | 拒绝规划并返回非零退出码（`exit_code = 1`） |
| `CASE-7-V02` | 创新 | 超标 `63.24%` 沉金自适应 45° 雕花减金 | 压入 `18.77% <= 20%`，估算节省工艺费 `¥60` |
| `CASE-8-V02` | 创新 | 真实 Gerber 背面二维积分图免费客编寻址 | 返回 Top-3 候选位，最优位置最小安全余量 `3.20 mm` |
| `CASE-9-V02` | 创新 | 原理图/BOM 制造体检（停产/通孔/扩展库/悬空脚区分） | 准确命中全部 5 类规则，估算 SMT 换料费可省 `¥18+` |
| `CASE-10-V03` | 通用 | 朱红校徽一键流水线与 HTML 看板生成 | 自动匹配红油阻焊、减金 `33.73% → 18.80%`、生成 HTML 看板 |
| `CASE-11-DMU` | 跨校 | 大连海事大学（DMU）校徽零改写端到端验证 | 自动识别蓝油、`31.86% → 18.90%` 压入免费红线、生成 HTML 看板 |
| `CASE-12-PCB-V05` | 真机 PCB | 嘉立创 EDA V4.1 真机自动落图产出 Gerber 几何复验 | 蓝图 231 顶点闭合、真机原生 PCB DRC 0 违规、几何 DFM `0 FAIL PASS` |
| `CASE-13-GEODFM-ERR` | 对抗测试 | 50 × 40 mm 通用控制板埋入 5 类工厂退单几何缺陷 | 全部 5 类规则检出（`FAIL = 5`），输出红圈热点标注图 |
| `CASE-14-3D-SIM` | 3D 仿真 | 360° WebGL 交互式 3D PCB 仿真与 4 层浮雕模式 | 生成可交互 3D HTML，沉金 `< 12%` 且盖油微凸铜 `> 5%` |

此外，[examples/ne555_breathing_led/](examples/ne555_breathing_led/) 提供了基于官方 `lceda-pro` CLI + Source API 全自动构建「Type-C 充电 + TP4056 + NE555 呼吸灯板」的完整可复现脚本（22 器件、17 网络、8 个 NC 引脚，原生 ERC `drcOk: true`）。

---

## 6. 立项目标验收表

| 验收维度 | 目标要求 | 验收状态 | 核验证据 |
| :--- | :--- | :---: | :--- |
| 异形板框闭合生成 | 单环零缝隙闭合 `LWPOLYLINE` DXF + 精确 NPTH 坐标 | ✅ 已达成 | `tests/test_jlc_dfm_craft.py` + `CASE-1` (`closure_error_mm = 0.0`) |
| 工艺分层与沉金控制 | 305 DPI 二值化、去白边对齐、20% 免费红线预警与自适应减金 | ✅ 已达成 | `CASE-1` / `CASE-4-ERR` / `CASE-7-V02` / `CASE-11-DMU` |
| 嘉立创 EDA CLI 深度接入 | 基于官方 `lceda-pro` CLI 实现原理图与 PCB 双域写入及原生检查 | ✅ 已达成 | `examples/ne555_breathing_led/` + `CASE-12-PCB-V05` (`0 Violations`) |
| 制造规则审计（文件 + 几何） | 图层/闭合/钻孔审计 + `0.05 mm/px` 几何 DFM 与热点标注 | ✅ 已达成 | `CASE-2` / `CASE-5-ERR` / `CASE-13-GEODFM-ERR` |
| 背面手焊电路与 3D 仿真 | E24 限流计算、全底层布局与 360° WebGL 3D 物理仿真 | ✅ 已达成 | `CASE-3` / `CASE-6-ERR` / `CASE-14-3D-SIM` |
| 多模型厂商同任务实测 | 同一作品版本与同一组测试样例跨独立厂商实测通过 | ✅ 已达成 | 8 家独立厂商 100% 通过，见 [MULTI_MODEL_BENCHMARK.md](reports/MULTI_MODEL_BENCHMARK.md) |

---

## 7. 多模型厂商兼容性实测

本项目通过标准化 `SKILL.md`、`jlc-dfm --json` 与原生 Stdio MCP 解耦底层模型，已使用 **同一作品版本（`v0.4.0`）与同一组标准测试样例** 在 **8 家全球主流模型厂商** 上完成实测验证（每家独立厂商仅计一次）：

| 序号 | 独立厂商 | 模型名称及版本 | 接入宿主 | 端到端案例 | 单元测试 | 耗时 | 实测结论 |
| :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| 1 | **Google** | `Gemini 4 Neon (Medium)` | Google Antigravity + lceda-pro CLI | `11/11` | `46/46` | 47.0s | ✅ 通过 |
| 2 | **DeepSeek** | `deepseek-v4.1-flash` | CodeBuddy CLI | `11/11` | `46/46` | 86.3s | ✅ 通过 |
| 3 | **Tencent** | `hy4flash-free` | CodeBuddy CLI | `11/11` | `46/46` | 62.4s | ✅ 通过 |
| 4 | **Zhipu AI** | `glm-5.3-flash` | CodeBuddy CLI | `11/11` | `46/46` | 89.8s | ✅ 通过 |
| 5 | **MiniMax** | `minimax-m3.1-flash` | CodeBuddy CLI | `11/11` | `46/46` | 121.0s | ✅ 通过 |
| 6 | **Moonshot AI** | `kimi-k3.1-pro` | CodeBuddy CLI | `11/11` | `46/46` | 78.5s | ✅ 通过 |
| 7 | **StepFun** | `step-5` | CodeBuddy CLI | `11/11` | `46/46` | 62.4s | ✅ 通过 |
| 8 | **Xiaomi** | `mimo-v2.6-pro` | CodeBuddy CLI | `11/11` | `46/46` | 65.2s | ✅ 通过 |

完整复现命令与各厂商原始 JSON 留痕详见：[多模型实测报告](reports/MULTI_MODEL_BENCHMARK.md) ｜ [原始 JSON 留痕](reports/benchmark_results.json)。

---

## 8. 仓库目录结构

```text
jlc-dfm-craft/
├── src/jlc_dfm_craft/       # 核心 DFM 引擎、EDA CLI 桥接、3D 仿真、CLI 与原生 MCP Server
├── skills/jlc-dfm-craft/    # 模型无关标准 Agent Skill (SKILL.md)
├── examples/                # 14 项端到端验收脚本、真实校徽/Gerber/NE555/对抗测试样本
├── tests/                   # 54 项自动化单元测试套件
├── reports/                 # 多模型实测报告、原始 JSON 留痕与高清实测对比图
├── docs/                    # 系统架构文档与演示视频发布规范
└── pyproject.toml           # 打包配置与 jlc-dfm / jlc-dfm-mcp 入口定义
```

---

## 9. 许可证

本项目基于 [MIT License](LICENSE) 开源。
