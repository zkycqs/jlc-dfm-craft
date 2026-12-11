# JLC-DFM Craft 系统架构与嘉立创 EDA V4.1 接入指南

## 1. 模块划分

- `src/jlc_dfm_craft/outline_gen.py`：参数化几何计算主圆与挂耳圆的外切过渡圆角，输出单环闭合 `LWPOLYLINE` DXF（`$INSUNITS=4` mm），与原生 NPTH 钻孔坐标解耦。
- `src/jlc_dfm_craft/layer_craft.py`：按 PCB 蚀刻（0.10mm）与丝印（0.15mm）物理极限提供 305 DPI 纯黑白二值化，计算非白像素紧包围盒以补偿嘉立创 EDA 导入自动裁白边，并精确核算沉金占比。
- `src/jlc_dfm_craft/gerber_audit.py`：解析 Gerber ZIP 中的铜皮、阻焊、丝印、板框（`GKO`，兼容 `G01`/`G02`/`G03` 与 `%FSLAX45Y45*%`）及钻孔（`DRL`），输出 JSON / Markdown 制造就绪报告。
- `src/jlc_dfm_craft/circuit_planner.py`：面向单面背面手焊发光板，自动计算 E24 限流电阻、续航估算与全 `BottomLayer` 布局坐标。
- `src/jlc_dfm_craft/cli.py`：统一命令行入口 `jlc-dfm`，所有子命令均支持 `--json` 结构化输出。

## 2. 嘉立创 EDA V4.1 官方 CLI（`lceda-pro`）接入要点

1. 使用官方检测脚本定位 `lceda-pro.exe` 并通过 `lceda-pro doctor` 确认 `connected: true`、`versionMatch: true`。
2. 在 Windows PowerShell 中调用 `lceda-pro` 时需使用 `| Out-String` 捕获标准输出，大段脚本使用 `--code-file`。
3. 原理图写入优先采用 `Source API`（`SCH_SourcePrimitiveComponent.add`、`SCH_SourcePin.getGeometry`、`SCH_SourcePrimitiveWire.add`、`SCH_SourcePin.setNoConnect`），写入后调用 `SCH_SourceDocument.waitForPersistReady` 与 `SCH_Document.waitForAllDocsConsistent`，再执行 `eda.sch_Drc.check` 形成闭环。
