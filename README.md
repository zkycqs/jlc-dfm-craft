# JLC-DFM Craft：面向嘉立创工艺约束的 AI 自动化 PCB 文创与硬件原型设计 Agent

> `#嘉立创EDA AI生态热身赛`

**JLC-DFM Craft** 是一套面向 **嘉立创 EDA 专业版（V4.1+）** 与 **嘉立创真实制造工艺约束** 的模型无关（Model-Agnostic）Agent Skill 与自动化 DFM 工具链，打通从 **“创意矢量 / 轻量电路需求 → 嘉立创 EDA 专业版落图 → 工艺红线校验 → Gerber 拆包体检”** 的全流程闭环。

---

## 1. 场景与工程痛点

在硬件原型开发与 PCB 异形文创（校徽、挂件、背光板）实践中，开发者常卡在“画完图”到“嘉立创顺利免费/低价打样”的最后一公里：

1. **异形板框与机械孔易踩坑**：多段 DXF 圆弧拼接易产生 `0.00003mm` 微米级浮点缝隙，导致嘉立创下单页仿真解析卡顿；板框内圆未转原生非金属化焊盘（NPTH）导致 3D 预览不透空或漏钻。
2. **矢量图转 PCB 多层工艺错位与超标**：嘉立创 EDA 勾选「白色作为背景色」导入 PNG 时会自动裁掉四周白边，直接按整板尺寸摆放会导致图层错位；高分辨率位图会撑爆 Gerber 体积；沉金露铜面积超过 **20%** 会触发免费沉金券失效。
3. **单面手焊与透光布局反复返工**：背面隐藏式 LED 透光电路容易误放插件器件穿透正面，或限流电阻阻值、CR2032 续航估算不准确。
4. **下单前缺乏面向嘉立创规则的自动化 DFM 预检**：缺层、文件未以 `M02*`/`M30` 正常结束、尺寸超 `100×100mm`、钻孔漏失等问题往往等到工厂审单才暴露。

---

## 2. 核心架构与嘉立创 EDA 接入方案

```mermaid
flowchart LR
    U["用户需求 (SVG / 电路规格)"] --> A["任意大模型 Agent\n(Gemini / DeepSeek / Claude / GPT / Qwen)"]
    A --> S["标准 Agent Skill\n(skills/jlc-dfm-craft/SKILL.md)"]
    S --> CLI["jlc-dfm Python DFM 引擎\n(outline / binarize / align / plan-led / audit)"]
    S --> EDA["嘉立创 EDA V4.1 官方 CLI\n(lceda-pro invoke / Source API)"]
    CLI --> D["闭合 DXF / 305 DPI 二值图层 /\n紧包围盒坐标 / Gerber 体检报告"]
    EDA --> P["原理图自动落图 / 自动连线 /\n原生 ERC 校验 / .eprj3 工程"]
```

- **标准 Agent Skill 层**：`skills/jlc-dfm-craft/SKILL.md`，封装嘉立创制造工艺红线知识库与 4 阶段标准工作流，模型无关、宿主无关。
- **Python DFM 引擎层 (`jlc-dfm`)**：提供 5 个标准化子命令，全部支持 `--json` 结构化输出，便于任意大模型精准解析调用。
- **嘉立创 EDA V4.1 接入层**：直接调用官方 `lceda-pro` CLI 与 `Source API`（`SCH_SourcePrimitiveComponent`、`SCH_SourcePin.getGeometry`、`SCH_SourcePrimitiveWire`、`SCH_Drc`）实现高速无头原理图创建、精准引脚连线与 ERC 闭环。

---

## 3. 快速安装与运行

### 环境要求
- Python `>= 3.10`（依赖 `Pillow >= 9.0`）
- 嘉立创 EDA 专业版桌面客户端 `V4.1.70+`（实测版本：`V4.1.128`）

### 安装命令
```bash
git clone https://github.com/zkycqs/jlc-dfm-craft.git
cd jlc-dfm-craft
pip install -e .
```

### 原生 MCP Server 一键接入（零重型依赖，支持任意 MCP 客户端）
安装包自带标准 Stdio MCP 入口 `jlc-dfm-mcp`，在 Antigravity / Claude Code / Cursor / Trae 的 `mcp_config.json` 中加入：
```json
{
  "mcpServers": {
    "jlc-dfm-craft": {
      "command": "jlc-dfm-mcp"
    }
  }
}
```
即可直接调用 `jlc_craft_badge`、`jlc_optimize_gold`、`jlc_find_code_spot`、`jlc_audit_gerber`、`jlc_eda_heal_live` 等 8 个原生工具。

### 核心 CLI 命令一览
```bash
# 1. 生成 45mm 圆形 + 平滑圆角挂耳单环零缝隙闭合 DXF，并输出精确 NPTH 挂孔坐标
jlc-dfm outline --out ./out/01_BoardOutLine_Closed.dxf --diameter 45 --json

# 2. 305 DPI 纯黑白二值化 + 自动计算去白边紧包围盒坐标与沉金面积占比（20% 免费红线检查）
jlc-dfm binarize --src ./examples/ucas_badge/A1_1_TopGold_45x52.5mm.png --dst ./out/top_gold_lite.png --dpi 305 --json
jlc-dfm align --image ./out/top_gold_lite.png --width 45 --height 52.5 --json

# 3. 规划 CR2032 + 3×LED 背面手焊透光电路与全底层布局坐标
jlc-dfm plan-led --vbat 3.0 --vf 2.8 --count 3 --json

# 4. 对导出的 Gerber 压缩包执行全量 DFM 体检（支持 --format md 或 --json）
jlc-dfm audit --zip ./examples/ucas_badge/Gerber_UCAS_Badge_A1.zip --format md

# 5. [v0.2 创新] 沉金面积超 20% 时自动 45° 雕花减金（保最小线宽 >=0.20mm）并输出前后对比图
jlc-dfm optimize-gold --src ./raw/over_gold.png --dst ./out/fixed_gold.png --mode hatch --target-pct 19.0 --compare ./out/compare.png --json

# 6. [v0.2 创新] 二维积分图全局寻址 Gerber 背面免费客编安全落点（自动避开钻孔/丝印/板边）
jlc-dfm find-code-spot --zip ./examples/ucas_badge/Gerber_UCAS_Badge_A1.zip --preview ./out/code_spot.png --json

# 7. [v0.2 创新] 直连嘉立创 EDA V4.1 官方 CLI 扫描原理图并原位替换基础库/补标 NC 自修复
jlc-dfm eda-heal --json            # 只读体检与 SMT 换料费省钱报告
jlc-dfm eda-heal --apply --json    # 一键原位替换基础库 + 补标 NC + 重跑原生 ERC 复验

# 8. [v0.3 通用流水线] 任意高校校徽 / 社团 Logo（PNG/JPG/SVG）一键生成全套挂件文件与 HTML 看板
jlc-dfm craft-badge --logo ./examples/demo_red_emblem.png --out ./out/red_badge --title "通用朱红高校徽章" --motto "求是创新,致知力行" --subtitle "UNIVERSAL BADGE · 2026" --json
```

---

## 3.5 核心算法实测视觉效果（v0.2 ~ v0.3 亮点）

### ① 通用任意校徽一键流水线 + 一页式 HTML 报价决策看板（不限学校，自动识别主色与雕花减金）
![通用红金校徽 HTML 看板](reports/demo_universal_dashboard.png)

### ② 沉金超标自适应 45° 雕花减金优化器（`44.60%` → `18.49%`，一键压入 20% 免费沉金红线）
![沉金雕花减金对比图](reports/demo_over_gold_compare.png)

### ② Gerber 背面免费客编安全寻址（二维积分图自动命中底部中轴对称黄金位，最小余量 `3.20mm`）
![免费客编背面安全寻址图](reports/demo_ucas_code_spot.png)

### ③ `lceda-pro` 官方 CLI 原理图原位自修复实测（`NE555_Breathing_LED_6456` 真机闭环）
- **修复前**：检测到 `R1 / R2 (RMC08055.1K1%N / C269748)` 为扩展库阻容（SMT 贴片将额外收取约 ¥18 换料费）；
- **执行 `jlc-dfm eda-heal --apply`**：自动调用官方 `SCH_SourcePrimitiveComponent.replace` 将 `R1 / R2` 原位无损替换为立创基础库 **`0805W8F5101T5E (C27834)`**，等待持久化屏障并重跑原生 `eda.sch_Drc.check`；
- **修复后复验**：`status: PASS`、`error_count: 0`、`warning_count: 0`、`estimated_smt_savings_cny: 0.0`、`native_erc_passed: true`。

---

## 4. 可运行测试案例（3 正常 + 3 异常，一键复现）

一键运行全部 6 个端到端案例与 29 项单元测试：

```bash
# 运行 29 项单元测试
python -m unittest discover -s tests -v

# 一键运行全部 6 个端到端验收案例（3 正常 + 3 异常）
python examples/run_all_cases.py
```

| 案例编号 | 类型 | 场景说明 | 预期结果 |
| :--- | :---: | :--- | :--- |
| `CASE-1` | 正常 | 45mm 异形闭合 DXF 生成 + 305 DPI 二值化与沉金占比精算 | `closure_error_mm = 0.0`，NPTH 挂孔 `Ø3.5mm @ (0, 25)`，沉金占比 `17.77% <= 20%`（`enig_free_eligible: true`） |
| `CASE-2` | 正常 | 真实嘉立创下单 Gerber 包（`Gerber_UCAS_Badge_A1.zip`）DFM 体检 | 9 个文件齐全、板框 `45.0×52.5mm`、1 个 `Ø3.5mm` NPTH 孔，`status: PASS`，`free_coupon_eligible: true` |
| `CASE-3` | 正常 | CR2032 (3V) + 3×0805 蓝光 LED 背面手焊透光电路规划 | 自动选型 E24 标准电阻 `11Ω (0805)`，续航 `12.1h`，全部 6 器件坐标位于 `BottomLayer` |
| `CASE-4-ERR` | 异常 | 构造露铜占比 `63.29%` 的超标沉金图层 | 精准检出超 20% 免费门槛，返回 `enig_free_eligible: false` 预警 |
| `CASE-5-ERR` | 异常 | 构造缺层且未以 `M02*` 结束的残缺 Gerber 压缩包 | 自动检出 7 项缺陷，返回 `status: FAIL` 与修复建议 |
| `CASE-6-ERR` | 异常 | 输入非法供电电压（`VBAT=2.0V <= Vf=2.8V`） | 拒绝生成并返回非零退出码（`exit_code = 1`）与中文错误原因 |

此外，`examples/ne555_breathing_led/` 提供了基于官方 `lceda-pro` CLI + Source API 全自动构建「Type-C 充电 + TP4056 + NE555 呼吸灯板」的完整可复现脚本（22 个立创现货器件、17 条网络、8 个 No-Connect 引脚，原生 ERC `drcOk: true`）。

---

## 5. 立项目标验收表

| 验收维度 | 目标要求 | 当前状态 | 核验证据 |
| :--- | :--- | :---: | :--- |
| 异形板框闭合生成 | 单环零缝隙闭合 `LWPOLYLINE` DXF + 精确 NPTH 坐标 | ✅ 已达成 | `tests/test_jlc_dfm_craft.py` + `CASE-1` (`closure_error_mm = 0.0`) |
| 工艺分层与沉金精算 | 305 DPI 二值化、去白边紧包围盒对齐、20% 免费沉金预警 | ✅ 已达成 | `CASE-1` (`17.77% PASS`) + `CASE-4-ERR` (`63.29% 拦截`) |
| 嘉立创 EDA CLI 接入 | 基于官方 `lceda-pro` CLI/Source API 实现原理图自动落图与 ERC | ✅ 已达成 | `examples/ne555_breathing_led/`（22 器件，`drcOk: true`） |
| Gerber 拆包 DFM 体检 | 图层/结束符/板框尺寸与闭合度/钻孔自动审计 | ✅ 已达成 | `CASE-2`（真实打样包 `PASS`）+ `CASE-5-ERR`（残缺包 `FAIL`） |
| 背面手焊透光规划 | E24 限流计算 + 全底层防穿正面布局 + 异常电压拦截 | ✅ 已达成 | `CASE-3` + `CASE-6-ERR` |
| 多模型厂商同任务实测 | 同一版本与同一组测试样例跨厂商实测通过 | ✅ 已达成 | 详见 [reports/MULTI_MODEL_BENCHMARK.md](reports/MULTI_MODEL_BENCHMARK.md) |

---

## 6. 多模型厂商兼容性实测

本项目通过标准化 `SKILL.md` + `jlc-dfm --json` 接口解耦模型与工具，已在多个全球主流模型厂商上使用**同一作品版本与同一组测试样例**完成实测验证，详见 [多模型实测报告](reports/MULTI_MODEL_BENCHMARK.md)。

---

## 7. 许可证

MIT License.
