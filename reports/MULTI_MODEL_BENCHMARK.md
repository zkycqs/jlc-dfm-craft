# JLC-DFM Craft 多模型厂商兼容性实测报告

> 对应活动要求：使用**同一作品版本（v0.1.0）**和**同一组测试样例（6 个端到端案例 + 29 项单元测试）**验证不同模型厂商。仅统计实测通过的厂商，同一家厂商只计一次。

---

## 1. 统一测试基准与复现命令

- **作品版本**：`jlc-dfm-craft v0.1.0`
- **Skill 入口**：`skills/jlc-dfm-craft/SKILL.md`
- **统一运行命令**：
  ```bash
  python examples/run_all_cases.py
  python -m unittest discover -s tests -v
  ```
- **统一预期结果**：
  - `examples/run_all_cases.py`：退出码 `0`，`"passed": 6, "failed": 0`（含 3 个正常场景 + 3 个异常拦截场景）；
  - `unittest`：退出码 `0`，`Ran 29 tests ... OK`。

---

## 2. 已通过实测的模型厂商汇总（实测日期：2026-12-11）

| 序号 | 厂商 | 模型名称及版本 | 接入宿主 / 方式 | 端到端案例 (6) | 单元测试 (29) | 实测结论 |
| :---: | :--- | :--- | :--- | :---: | :---: | :---: |
| 1 | **Google** | `Gemini 4 Neon (Medium)` | Google Antigravity（原生工具调用 + `lceda-pro` CLI） | `6/6 PASS` | `29/29 OK (0.976s)` | ✅ 通过 |
| 2 | **DeepSeek** | `deepseek-v4.1-flash` | CodeBuddy CLI v2.188.0（本地命令行 Agent） | `6/6 PASS` | `29/29 OK (0.751s)` | ✅ 通过 |

---

## 3. 各厂商逐项实测原始记录

### 3.1 Google — `Gemini 4 Neon (Medium)`
- **实测日期**：2026-12-11
- **执行链路**：阅读 `skills/jlc-dfm-craft/SKILL.md` → 运行 `examples/run_all_cases.py` & `unittest` → 额外完成官方 `lceda-pro 4.1.128` CLI 驱动真实工程（`NE555_Breathing_LED_6456`，22 器件、17 网络、原生 ERC `drcOk: true`）。
- **核心输出摘要**：
  - `CASE-1`：`closure_error_mm = 0.0`，NPTH 挂孔 `Ø3.5mm @ (0.0, 25.0)`，沉金占比 `17.7675%`（`enig_free_eligible: true`）
  - `CASE-2`：真实 `Gerber_UCAS_Badge_A1.zip` 体检 `PASS`，尺寸 `44.9999 × 52.5 mm`，1 孔 NPTH
  - `CASE-3`：E24 电阻 `11.0 Ω (0805)`，总电流 `18.182 mA`，续航 `12.1h`，全部 6 器件位于 `BottomLayer`
  - `CASE-4-ERR`：超标沉金 `63.2914%` 成功触发 `enig_free_eligible: false`
  - `CASE-5-ERR`：残缺 Gerber 成功判定 `FAIL`（检出 7 项问题）
  - `CASE-6-ERR`：非法电压 `VBAT=2.0V <= Vf=2.8V` 正确返回退出码 `1`

### 3.2 DeepSeek — `deepseek-v4.1-flash`
- **实测日期**：2026-12-11
- **运行命令**：
  ```powershell
  codebuddy --model deepseek-v4.1-flash -y --add-dir "D:\work\jlc-dfm-craft" -p "阅读 skills/jlc-dfm-craft/SKILL.md 后运行 examples/run_all_cases.py 与 unittest"
  ```
- **核心输出摘要**：
  - `e2e_cases`：`total: 6, passed: 6, failed: 0, exit_code: 0`
  - `unit_tests`：`total: 29, passed: 29, failed: 0, errors: 0, duration_s: 0.751`
  - 结论：Skill 文档、CLI JSON 输出及异常拦截行为全部通过，与预期结果完全一致。

---

## 4. 后续可扩展实测厂商清单
> 本项目完全模型无关，后续可在相同代码版本下继续通过 OpenAI-Compatible API / 本地 Agent 宿主追加验证：Alibaba (Qwen)、Zhipu (GLM)、Moonshot (Kimi)、MiniMax、Anthropic (Claude)、OpenAI (GPT) 等厂商，并将实测日志追加至本报告以进一步提升多模型兼容性覆盖率。
