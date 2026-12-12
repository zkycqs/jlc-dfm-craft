# JLC-DFM Craft 参赛演示视频发布包（B站 / 任意平台直接复制使用）

> **成品视频文件（本机 1080p 30fps 带中文配音与硬字幕）**：`D:\work\jlc-dfm-craft\video\JLC_DFM_Craft_Demo_1080p.mp4`（时长 `2:47`，体积约 `8.2 MB`）

---

## 一、推荐发布标题（直接复制）

> **AI 27秒真机自动画PCB+导出Gerber！免费券白嫖3色沉金校徽还能省¥60？｜JLC-DFM Craft #嘉立创EDA AI生态热身赛**

---

## 二、视频简介文案（已完整保留必填话题，直接复制）

```text
#嘉立创EDA AI生态热身赛

开源仓库（欢迎 Star / 复现 / 提 Issue）：
https://github.com/zkycqs/jlc-dfm-craft

JLC-DFM Craft v0.5.0 是面向嘉立创 EDA 专业版（V4.1+）与嘉立创真实制造工艺约束的模型无关（Model-Agnostic）AI Agent 工具链，提供标准 SKILL.md + JSON CLI + 零依赖 10 工具原生 Stdio MCP Server：

1. 跨校全形态/全阻焊色系 3 秒出板：自动匹配蓝/紫/红/绿/黑阻焊、最大欧氏外接圆防切角、双色反差分割、免费 3 色物理分层（阻焊 + 沉金 + 顶层白丝印，零彩印费）；
2. 20% 免费沉金红线守护：超标自动 45° 雕花减金（保最小铜宽 ≥ 0.20mm），大连海事 31.86%→18.90%、哈佛 36.82%→18.82% 立省 ¥60；
3. Gerber 背面免费客编安全寻址：二维积分图 O(W·H) 全局命中底部中轴黄金位（最小余量 3.20mm）；
4. 嘉立创 EDA V4.1 真机 SCH + PCB 双闭环：原理图原位换立创基础库省 SMT 换料费（NE555 22 器件 ERC 0 违规）+ PCB 27 秒零人工建板/原生 DRC 0 违规/导出生产 Gerber；
5. 几何级真 DFM（0.05mm/px）：在故意埋雷的通用控制板上精准红圈揪出全部 5 类工厂退单违规；
6. 8 家全球主流模型厂商同版本同任务 100% 实测通过（Google / DeepSeek / Tencent / Zhipu AI / MiniMax / Moonshot AI / StepFun / Xiaomi），50/50 单元测试 OK + 13/13 端到端案例 PASS。

一键复现：
git clone https://github.com/zkycqs/jlc-dfm-craft.git
cd jlc-dfm-craft && pip install -e .
python -m unittest discover -s tests -v
python examples/run_all_cases.py
```

---

## 三、推荐标签（Tags）

`嘉立创EDA`、`PCB设计`、`AI Agent`、`MCP`、`硬件开发`、`沉金PCB`、`开源项目`、`#嘉立创EDA AI生态热身赛`

---

## 四、8 幕分镜时间轴（总长 2:47）

| 幕次 | 时间轴 | 展示画面与核心实证 |
| :---: | :---: | :--- |
| 01 | `0:00 – 0:23` | 项目总览、4 大真实工程痛点与 4 项硬核指标（50 单测 / 13 E2E / 8 厂商 / 10 MCP） |
| 02 | `0:23 – 0:43` | 6 校全形态全色系实测展板（剑桥免费 3 色、港中大紫金凤、北电黑金、哈佛、中农、清华） |
| 03 | `0:43 – 1:05` | 大连海事 31.86%→18.90% 自适应 45° 雕花减金省 ¥60 + 自包含 HTML 报价看板 |
| 04 | `1:05 – 1:23` | 真实国科大 Gerber 背面二维积分图免费客编寻址（安全余量 3.20mm）与 CLI JSON 输出 |
| 05 | `1:23 – 1:45` | 嘉立创 EDA V4.1 真机 SCH 原位换基础库 + PCB 27 秒零人工建板过 DRC 导出 Gerber |
| 06 | `1:45 – 2:06` | `0.05mm/px` 几何级真 DFM 对 50×40mm 故意埋雷控制板红圈揪出全部 5 类工厂退单违规 |
| 07 | `2:06 – 2:29` | 8 家全球主流模型厂商 100% 实测通过总榜 + 零依赖 10 工具原生 Stdio MCP Server |
| 08 | `2:29 – 2:47` | GitHub 开源地址、一键复现命令与 `#嘉立创EDA AI生态热身赛` 致谢收尾 |
