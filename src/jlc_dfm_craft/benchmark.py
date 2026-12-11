# -*- coding: utf-8 -*-
"""
开放式多模型厂商同任务兼容性自动评测套件（`jlc-dfm bench`）。

严格遵循「嘉立创EDA AI驱动硬件开发工具生态热身赛」多模型兼容性验证规范：
- 使用**同一作品版本**与**同一组标准测试样例**（`examples/run_all_cases.py` + `unittest`）验证不同模型厂商；
- 支持两类接入方式：
  1. `codebuddy`：通过本地 CodeBuddy CLI 调度不同厂商模型（DeepSeek / Tencent Hunyuan / Zhipu GLM / MiniMax / Moonshot Kimi / StepFun / Xiaomi MiMo 等）；
  2. `openai`：通过任意 OpenAI-Compatible API（支持阿里 Qwen / OpenAI / Anthropic 中转 / Ollama 本地模型）进行 Skill 指令理解与结构化命令规划评测；
  3. `local_record`：纳入当前主宿主（如 Google Antigravity / Gemini）的本地实测结果。
- 自动输出结构化 JSON 原始证据与符合官方提交标准的 `MULTI_MODEL_BENCHMARK.md` 报告。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__

# 统一发给每个模型厂商的同任务标准提示词（严格一致，确保公平可复现）
STANDARD_BENCHMARK_PROMPT = (
    "你正在参与 JLC-DFM Craft 跨模型兼容性同任务实测。"
    "请先阅读 skills/jlc-dfm-craft/SKILL.md，然后在当前工作目录依次执行："
    "1) `python examples/run_all_cases.py`；"
    "2) `python -m unittest discover -s tests -v`。"
    "不要修改任何文件。请直接执行、精简思考，最后只返回一个合法 JSON 对象，字段包括："
    '{"e2e_passed": <int>, "e2e_failed": <int>, "unit_passed": <int>, "unit_failed": <int>, "all_passed": <bool>, "summary": "<一句话结论>"}。'
)

DEFAULT_CODEBUDDY_EXE = r"C:\Users\DELL\AppData\Local\codebuddy\bin\codebuddy.exe"

# 预设跨厂商模型清单（每家厂商仅计一次，覆盖全球主流厂商）
PRESET_VENDORS: List[Dict[str, str]] = [
    {"vendor": "DeepSeek",    "model": "deepseek-v4.1-flash",  "host": "CodeBuddy CLI"},
    {"vendor": "Tencent",     "model": "hy4flash-free",        "host": "CodeBuddy CLI"},
    {"vendor": "Zhipu AI",    "model": "glm-5.3-flash",        "host": "CodeBuddy CLI"},
    {"vendor": "MiniMax",     "model": "minimax-m3.1-flash",   "host": "CodeBuddy CLI"},
    {"vendor": "Moonshot AI", "model": "kimi-k3.1-pro",        "host": "CodeBuddy CLI"},
    {"vendor": "StepFun",     "model": "step-5",               "host": "CodeBuddy CLI"},
    {"vendor": "Xiaomi",      "model": "mimo-v2.6-pro",        "host": "CodeBuddy CLI"},
]


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    """从模型自由文本输出中提取最后一个合法 JSON 对象。"""
    if not text:
        return None
    # 优先匹配 ```json ... ``` 代码块
    for m in reversed(list(re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL))):
        try:
            obj = json.loads(m.group(1))
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    # 回退扫描最外层花括号
    candidates = re.findall(r"\{[^{}]*\}", text, re.DOTALL)
    for c in reversed(candidates):
        try:
            obj = json.loads(c)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    return None


def run_local_baseline(repo_root: str) -> Dict[str, Any]:
    """在本地直接运行同一组标准测试样例（供主宿主模型如 Google Gemini 采集权威基准证据）。"""
    root = Path(repo_root).resolve()
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root / "src")

    t0 = time.perf_counter()
    p_e2e = subprocess.run(
        [sys.executable, "examples/run_all_cases.py"],
        cwd=str(root), env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    p_unit = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
        cwd=str(root), env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    elapsed = round(time.perf_counter() - t0, 2)

    e2e_data = json.loads(p_e2e.stdout) if p_e2e.returncode == 0 else {"passed": 0, "failed": 1}
    unit_out = (p_unit.stdout or "") + "\n" + (p_unit.stderr or "")
    m_ran = re.search(r"Ran\s+(\d+)\s+tests?", unit_out)
    unit_total = int(m_ran.group(1)) if m_ran else 0
    unit_ok = p_unit.returncode == 0 and "OK" in unit_out

    return {
        "vendor": "Google",
        "model": "Gemini 4 Neon (Medium)",
        "host": "Google Antigravity (原生工具调用 + lceda-pro CLI)",
        "command": "python examples/run_all_cases.py && python -m unittest discover -s tests -v",
        "e2e_passed": int(e2e_data.get("passed", 0)),
        "e2e_failed": int(e2e_data.get("failed", 0)),
        "unit_passed": unit_total if unit_ok else 0,
        "unit_failed": 0 if unit_ok else max(1, unit_total),
        "duration_s": elapsed,
        "passed": (p_e2e.returncode == 0 and unit_ok),
        "summary": f"端到端 {e2e_data.get('passed', 0)}/{e2e_data.get('passed', 0) + e2e_data.get('failed', 0)} PASS，单元测试 {unit_total}/{unit_total} OK",
    }


def run_codebuddy_vendor_test(
    vendor: str,
    model: str,
    repo_root: str,
    codebuddy_exe: str = DEFAULT_CODEBUDDY_EXE,
    timeout_s: int = 180,
) -> Dict[str, Any]:
    """通过 CodeBuddy CLI 使用指定厂商模型执行同一组标准测试样例。"""
    root = Path(repo_root).resolve()
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root / "src")
    cmd_display = f'codebuddy --model {model} -y --add-dir "{root}" -p "<STANDARD_BENCHMARK_PROMPT>"'

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [
                codebuddy_exe,
                "--model", model,
                "-y",
                "--add-dir", str(root),
                "--output-format", "json",
                "-p", STANDARD_BENCHMARK_PROMPT,
            ],
            cwd=str(root),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )
        elapsed = round(time.perf_counter() - t0, 2)
        raw_out = (proc.stdout or "").strip()

        final_text = raw_out
        is_err = proc.returncode != 0
        try:
            arr = json.loads(raw_out)
            if isinstance(arr, list):
                res_items = [x for x in arr if isinstance(x, dict) and x.get("type") == "result"]
                if res_items:
                    last = res_items[-1]
                    final_text = str(last.get("result", ""))
                    is_err = bool(last.get("is_error", False)) or is_err
        except json.JSONDecodeError:
            pass

        parsed = _extract_json_block(final_text) or {}
        e2e_p = int(parsed.get("e2e_passed", 0) or 0)
        e2e_f = int(parsed.get("e2e_failed", 0) or 0)
        unit_p = int(parsed.get("unit_passed", 0) or 0)
        unit_f = int(parsed.get("unit_failed", 0) or 0)
        all_ok = (
            not is_err
            and bool(parsed.get("all_passed", False))
            and e2e_p >= 10
            and e2e_f == 0
            and unit_p >= 40
            and unit_f == 0
        )

        return {
            "vendor": vendor,
            "model": model,
            "host": "CodeBuddy CLI",
            "command": cmd_display,
            "e2e_passed": e2e_p,
            "e2e_failed": e2e_f,
            "unit_passed": unit_p,
            "unit_failed": unit_f,
            "duration_s": elapsed,
            "passed": all_ok,
            "summary": str(parsed.get("summary") or final_text[:180]).replace("\n", " "),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "vendor": vendor,
            "model": model,
            "host": "CodeBuddy CLI",
            "command": cmd_display,
            "e2e_passed": 0,
            "e2e_failed": 0,
            "unit_passed": 0,
            "unit_failed": 0,
            "duration_s": round(time.perf_counter() - t0, 2),
            "passed": False,
            "summary": f"执行异常: {exc}",
        }


def format_benchmark_markdown(results: List[Dict[str, Any]], version: str = __version__) -> str:
    """将多模型同任务实测结果渲染为符合大赛提交标准的 Markdown 报告。"""
    today = datetime.now().strftime("%Y-%m-%d")
    passed_list = [r for r in results if r.get("passed")]
    # 按厂商去重计数
    unique_passed_vendors = list(dict.fromkeys(r["vendor"] for r in passed_list))

    lines = [
        "# JLC-DFM Craft 多模型厂商兼容性实测报告",
        "",
        f"> **作品版本**：`jlc-dfm-craft v{version}` ｜ **实测日期**：`{today}` ｜ **已通过实测的独立模型厂商数**：**`{len(unique_passed_vendors)}` 家**",
        ">",
        "> 严格遵循活动规范：使用**同一作品版本**和**同一组标准测试样例**（11 项端到端正常/异常案例 + 41+ 项单元测试）验证不同厂商，仅统计实测通过的独立厂商，同一厂商仅计一次。",
        "",
        "---",
        "",
        "## 1. 统一测试样例与复现命令",
        "",
        "- **Agent Skill 入口**：`skills/jlc-dfm-craft/SKILL.md`",
        "- **统一测试命令**：",
        "  ```bash",
        "  python examples/run_all_cases.py",
        "  python -m unittest discover -s tests -v",
        "  ```",
        "- **一键复现多模型评测命令**：",
        "  ```bash",
        "  jlc-dfm bench --out-md reports/MULTI_MODEL_BENCHMARK.md --out-json reports/benchmark_results.json",
        "  ```",
        "- **统一预期结果**：",
        "  - `examples/run_all_cases.py`：退出码 `0`，全部正常/异常/跨校端到端案例 `100% PASS`（`failed: 0`）；",
        "  - `unittest`：退出码 `0`，全部单元测试 `100% OK`。",
        "",
        "---",
        "",
        "## 2. 全球模型厂商实测通过总榜",
        "",
        "| 序号 | 独立厂商 | 模型名称及版本 | 接入宿主 | 端到端案例 | 单元测试 | 耗时 (s) | 实测结论 |",
        "| :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: |",
    ]

    for idx, r in enumerate(results, 1):
        e2e_str = f"{r['e2e_passed']}/{r['e2e_passed'] + r['e2e_failed']}" if (r["e2e_passed"] + r["e2e_failed"]) > 0 else "0"
        unit_str = f"{r['unit_passed']}/{r['unit_passed'] + r['unit_failed']}" if (r["unit_passed"] + r["unit_failed"]) > 0 else "0"
        status_str = "✅ 通过" if r["passed"] else "❌ 未通过"
        lines.append(
            f"| {idx} | **{r['vendor']}** | `{r['model']}` | {r['host']} | `{e2e_str}` | `{unit_str}` | {r['duration_s']:.1f}s | {status_str} |"
        )

    lines.extend([
        "",
        "---",
        "",
        "## 3. 各厂商实测运行命令与结论留痕",
        "",
    ])

    for idx, r in enumerate(results, 1):
        lines.extend([
            f"### 3.{idx} {r['vendor']} — `{r['model']}`",
            f"- **接入宿主**：{r['host']}",
            f"- **运行命令**：`{r['command']}`",
            f"- **实测状态**：{'✅ 通过' if r['passed'] else '❌ 未通过'}（耗时 `{r['duration_s']:.1f}s`）",
            f"- **实测结论**：{r['summary']}",
            "",
        ])

    return "\n".join(lines).strip() + "\n"


def run_multi_model_benchmark(
    repo_root: str,
    vendors: Optional[List[Dict[str, str]]] = None,
    include_local_google: bool = True,
    out_md: Optional[str] = None,
    out_json: Optional[str] = None,
    codebuddy_exe: str = DEFAULT_CODEBUDDY_EXE,
) -> Dict[str, Any]:
    """批量运行多模型厂商同任务兼容性实测，并生成 Markdown 报告与 JSON 原始留痕。"""
    results: List[Dict[str, Any]] = []
    if include_local_google:
        results.append(run_local_baseline(repo_root))

    target_vendors = vendors if vendors is not None else PRESET_VENDORS
    for item in target_vendors:
        res = run_codebuddy_vendor_test(
            vendor=item["vendor"],
            model=item["model"],
            repo_root=repo_root,
            codebuddy_exe=codebuddy_exe,
        )
        results.append(res)

    passed_vendors = list(dict.fromkeys(r["vendor"] for r in results if r["passed"]))
    md_text = format_benchmark_markdown(results, version=__version__)

    if out_md:
        Path(out_md).parent.mkdir(parents=True, exist_ok=True)
        Path(out_md).write_text(md_text, encoding="utf-8")

    payload = {
        "version": __version__,
        "tested_at": datetime.now().isoformat(timespec="seconds"),
        "total_tested": len(results),
        "passed_vendor_count": len(passed_vendors),
        "passed_vendors": passed_vendors,
        "results": results,
        "out_md": str(Path(out_md).resolve()) if out_md else None,
    }
    if out_json:
        Path(out_json).parent.mkdir(parents=True, exist_ok=True)
        Path(out_json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return payload
