# JLC-DFM Craft 多模型厂商兼容性实测报告

> **作品版本**：`jlc-dfm-craft v0.4.0` ｜ **实测日期**：`2026-12-11` ｜ **已通过实测的独立模型厂商数**：**`8` 家**
>
> 严格遵循活动规范：使用**同一作品版本**和**同一组标准测试样例**（11 项端到端正常/异常案例 + 41+ 项单元测试）验证不同厂商，仅统计实测通过的独立厂商，同一厂商仅计一次。

---

## 1. 统一测试样例与复现命令

- **Agent Skill 入口**：`skills/jlc-dfm-craft/SKILL.md`
- **统一测试命令**：
  ```bash
  python examples/run_all_cases.py
  python -m unittest discover -s tests -v
  ```
- **一键复现多模型评测命令**：
  ```bash
  jlc-dfm bench --out-md reports/MULTI_MODEL_BENCHMARK.md --out-json reports/benchmark_results.json
  ```
- **统一预期结果**：
  - `examples/run_all_cases.py`：退出码 `0`，全部正常/异常/跨校端到端案例 `100% PASS`（`failed: 0`）；
  - `unittest`：退出码 `0`，全部单元测试 `100% OK`。

---

## 2. 全球模型厂商实测通过总榜

| 序号 | 独立厂商 | 模型名称及版本 | 接入宿主 | 端到端案例 | 单元测试 | 耗时 (s) | 实测结论 |
| :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| 1 | **Google** | `Gemini 4 Neon (Medium)` | Google Antigravity (原生工具调用 + lceda-pro CLI) | `11/11` | `46/46` | 47.0s | ✅ 通过 |
| 2 | **DeepSeek** | `deepseek-v4.1-flash` | CodeBuddy CLI | `11/11` | `46/46` | 86.3s | ✅ 通过 |
| 3 | **Tencent** | `hy4flash-free` | CodeBuddy CLI | `11/11` | `46/46` | 62.4s | ✅ 通过 |
| 4 | **Zhipu AI** | `glm-5.3-flash` | CodeBuddy CLI | `11/11` | `46/46` | 89.8s | ✅ 通过 |
| 5 | **MiniMax** | `minimax-m3.1-flash` | CodeBuddy CLI | `11/11` | `46/46` | 121.0s | ✅ 通过 |
| 6 | **Moonshot AI** | `kimi-k3.1-pro` | CodeBuddy CLI | `11/11` | `46/46` | 78.5s | ✅ 通过 |
| 7 | **StepFun** | `step-5` | CodeBuddy CLI | `11/11` | `46/46` | 62.4s | ✅ 通过 |
| 8 | **Xiaomi** | `mimo-v2.6-pro` | CodeBuddy CLI | `11/11` | `46/46` | 65.2s | ✅ 通过 |

---

## 3. 各厂商实测运行命令与结论留痕

### 3.1 Google — `Gemini 4 Neon (Medium)`
- **接入宿主**：Google Antigravity (原生工具调用 + lceda-pro CLI)
- **运行命令**：`python examples/run_all_cases.py && python -m unittest discover -s tests -v`
- **实测状态**：✅ 通过（耗时 `47.0s`）
- **实测结论**：端到端 11/11 PASS，单元测试 46/46 OK

### 3.2 DeepSeek — `deepseek-v4.1-flash`
- **接入宿主**：CodeBuddy CLI
- **运行命令**：`codebuddy --model deepseek-v4.1-flash -y --add-dir "D:\work\jlc-dfm-craft" -p "<STANDARD_BENCHMARK_PROMPT>"`
- **实测状态**：✅ 通过（耗时 `86.3s`）
- **实测结论**：E2E 11 个用例全通过、46 个单元测试全通过，当前实现跨模型兼容性验证正常。

### 3.3 Tencent — `hy4flash-free`
- **接入宿主**：CodeBuddy CLI
- **运行命令**：`codebuddy --model hy4flash-free -y --add-dir "D:\work\jlc-dfm-craft" -p "<STANDARD_BENCHMARK_PROMPT>"`
- **实测状态**：✅ 通过（耗时 `62.4s`）
- **实测结论**：全部通过：11 个端到端用例与 46 个单元测试均成功，无失败项。

### 3.4 Zhipu AI — `glm-5.3-flash`
- **接入宿主**：CodeBuddy CLI
- **运行命令**：`codebuddy --model glm-5.3-flash -y --add-dir "D:\work\jlc-dfm-craft" -p "<STANDARD_BENCHMARK_PROMPT>"`
- **实测状态**：✅ 通过（耗时 `89.8s`）
- **实测结论**：E2E 全部 11 个案例与 46 项单元测试一次性全部通过，JLC-DFM Craft 在当前环境下兼容性实测无任何失败。

### 3.5 MiniMax — `minimax-m3.1-flash`
- **接入宿主**：CodeBuddy CLI
- **运行命令**：`codebuddy --model minimax-m3.1-flash -y --add-dir "D:\work\jlc-dfm-craft" -p "<STANDARD_BENCHMARK_PROMPT>"`
- **实测状态**：✅ 通过（耗时 `121.0s`）
- **实测结论**：端到端 11/11 用例与46 个单元测试全部通过，未修改任何源码。

### 3.6 Moonshot AI — `kimi-k3.1-pro`
- **接入宿主**：CodeBuddy CLI
- **运行命令**：`codebuddy --model kimi-k3.1-pro -y --add-dir "D:\work\jlc-dfm-craft" -p "<STANDARD_BENCHMARK_PROMPT>"`
- **实测状态**：✅ 通过（耗时 `78.5s`）
- **实测结论**：端到端测试 11 项和单元测试 46 项全部通过。

### 3.7 StepFun — `step-5`
- **接入宿主**：CodeBuddy CLI
- **运行命令**：`codebuddy --model step-5 -y --add-dir "D:\work\jlc-dfm-craft" -p "<STANDARD_BENCHMARK_PROMPT>"`
- **实测状态**：✅ 通过（耗时 `62.4s`）
- **实测结论**：端到端测试11项全部通过，单元测试46项全部通过，整体验证成功。

### 3.8 Xiaomi — `mimo-v2.6-pro`
- **接入宿主**：CodeBuddy CLI
- **运行命令**：`codebuddy --model mimo-v2.6-pro -y --add-dir "D:\work\jlc-dfm-craft" -p "<STANDARD_BENCHMARK_PROMPT>"`
- **实测状态**：✅ 通过（耗时 `65.2s`）
- **实测结论**：全部通过：E2E 11/11 用例与单元测试 46/46 均成功，无失败项。
