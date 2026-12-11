# -*- coding: utf-8 -*-
"""
嘉立创 EDA 专业版 V4.1+ 官方 CLI（lceda-pro / easyeda-pro）Python 桥接驱动层。

严格遵循官方 easyeda-cli-skill 规范：
1. 自动探测本机大陆版 (lceda-pro) 或国际版 (easyeda-pro) 安装路径与版本；
2. 解决 Windows PowerShell 下直接管道捕获 Electron CLI stdout 为空的兼容问题；
3. 大段 JS 统一通过临时 --code-file 传入，并严格校验顶层 JSON 封包 `ok` 字段。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional


def detect_cli_executable() -> Dict[str, Any]:
    """自动探测本机可用的 lceda-pro / easyeda-pro 可执行文件路径。"""
    candidates = [
        ("lceda-pro", shutil.which("lceda-pro")),
        ("easyeda-pro", shutil.which("easyeda-pro")),
        ("lceda-pro", r"D:\LCEDA\lceda-pro.exe"),
        ("lceda-pro", r"C:\Program Files\lceda-pro\lceda-pro.exe"),
        ("easyeda-pro", r"C:\Program Files\easyeda-pro\easyeda-pro.exe"),
    ]
    for dist, path in candidates:
        if path and Path(path).exists():
            return {
                "found": True,
                "distribution": dist,
                "executable": str(Path(path).resolve()).replace("\\", "/"),
            }
    return {"found": False, "distribution": None, "executable": None}


def _run_cli_json(args: List[str], timeout_s: int = 90) -> Dict[str, Any]:
    """执行官方 CLI 命令并解析返回的 JSON 封包。"""
    info = detect_cli_executable()
    if not info["found"]:
        raise RuntimeError("未在本机检测到嘉立创 EDA 专业版 V4.1+ 客户端（lceda-pro / easyeda-pro）")

    exe = info["executable"]
    if os.name == "nt":
        # Windows 上直接调用 Electron CLI 时需经 PowerShell Out-String 才能稳定捕获 stdout
        quoted_args = " ".join("'" + a.replace("'", "''") + "'" for a in args)
        ps_cmd = f"& '{exe}' {quoted_args} | Out-String"
        proc = subprocess.run(
            ["pwsh", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )
    else:
        proc = subprocess.run(
            [exe, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )

    raw = (proc.stdout or "").strip()
    # 从可能包含前缀日志的输出中定位最后一段完整 JSON 对象
    json_start = raw.find("{")
    if json_start == -1:
        raise RuntimeError(f"CLI 未返回有效 JSON（exit={proc.returncode}）: {raw[:240]} {proc.stderr[:240]}")

    # 兼容多行前缀：寻找顶层 JSON 起始处
    payload = None
    for idx in range(len(raw)):
        if raw[idx] == "{":
            try:
                payload = json.loads(raw[idx:])
                break
            except json.JSONDecodeError:
                continue

    if payload is None:
        raise RuntimeError(f"无法解析 CLI JSON 输出: {raw[:300]}")
    return payload


def cli_doctor() -> Dict[str, Any]:
    """探测本地嘉立创 EDA 桥接服务运行状态与版本匹配情况。"""
    return _run_cli_json(["doctor"], timeout_s=20)


def list_sessions() -> List[Dict[str, Any]]:
    """列出所有活跃的嘉立创 EDA 窗口会话。"""
    res = _run_cli_json(["session", "list"], timeout_s=20)
    if not res.get("ok"):
        raise RuntimeError(f"session list 失败: {res.get('error')}")
    return res.get("value") or []


def get_active_session_id() -> str:
    """获取当前首个存活的嘉立创 EDA 会话 ID。"""
    sessions = list_sessions()
    for s in sessions:
        if s.get("status") == "alive" and s.get("sessionId"):
            return str(s["sessionId"])
    raise RuntimeError("未发现正在运行的嘉立创 EDA 专业版会话，请先打开桌面版客户端")


def invoke_js(js_code: str, session_id: Optional[str] = None, timeout_ms: int = 60000) -> Dict[str, Any]:
    """将 JS 源码写入临时文件并通过 `--code-file` 注入运行，返回完整 JSON 封包。"""
    sid = session_id or get_active_session_id()
    with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as tf:
        tf.write(js_code)
        code_path = tf.name.replace("\\", "/")

    try:
        return _run_cli_json(
            ["invoke", "--session", sid, "--timeout", str(timeout_ms), "--code-file", code_path],
            timeout_s=max(30, timeout_ms // 1000 + 20),
        )
    finally:
        try:
            os.remove(code_path)
        except OSError:
            pass
