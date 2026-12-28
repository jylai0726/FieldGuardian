<a id="readme-top"></a>

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/banner-light.svg" />
  <img src="docs/assets/banner-light.svg" alt="农田卫士 FieldGuardian v4.3 Banner" width="100%" />
</picture>

<br /><br />

<p>
  <a href="https://github.com/jylai0726/FieldGuardian/releases/latest">
    <img src="https://img.shields.io/github/v/release/jylai0726/FieldGuardian?style=flat-square&color=1f883d&logo=github&label=Release" alt="Latest Release" />
  </a>
  <a href="https://github.com/jylai0726/FieldGuardian/actions/workflows/ci.yml">
    <img src="https://github.com/jylai0726/FieldGuardian/actions/workflows/ci.yml/badge.svg" alt="Enterprise CI" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/github/license/jylai0726/FieldGuardian?style=flat-square&color=0284c7" alt="MIT License" />
  </a>
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/ONNX%20Runtime-CPU%2010ms-005CED?style=flat-square&logo=onnx&logoColor=white" alt="ONNX Runtime" />
  <img src="https://img.shields.io/badge/AI%20Agent-12%20Tools%20%C2%B7%2025%2F25%20Eval-10B981?style=flat-square" alt="AI Agent 12 Tools" />
  <img src="https://img.shields.io/badge/Pytest-129%20Passed-16A34A?style=flat-square&logo=pytest&logoColor=white" alt="129 Tests Passed" />
  <img src="https://img.shields.io/badge/UI-Linear%20Dark%20%2B%20Light-0EA5E9?style=flat-square" alt="Linear Dual-Theme" />
</p>

<p>
  <a href="#-桌面版一键下载"><strong>📦 桌面版下载</strong></a> ·
  <a href="#-核心能力矩阵"><strong>✨ 核心亮点</strong></a> ·
  <a href="#️-新版界面画廊v42-linear-双主题"><strong>🖥️ 新版界面</strong></a> ·
  <a href="#-ai-农艺副驾驶与-25-题评测基准"><strong>🤖 AI Agent</strong></a> ·
  <a href="#-模型基准与科研验证"><strong>📊 基准评测</strong></a> ·
  <a href="#️-系统架构设计"><strong>🏗️ 系统架构</strong></a> ·
  <a href="#-源码开发与打包构建"><strong>🚀 快速开始</strong></a>
</p>

</div>

---

> **农田卫士（FieldGuardian）** 是一套面向小麦、玉米、大豆病害监测与农艺处置全流程的 **「巡—诊—治—评」全闭环智能农田工作台**（Web + 原生 Windows 桌面端单仓统一架构）。
>
> 最新 **v4.3** 版本在 **Linear 双主题 UI + 电子农田矢量热力图 + 16:9 指挥大屏 + 复检拉帘滑块** 的基础上，全面升级 **AI 农艺副驾驶（SSE 真流式推理 + 12 确定性工具 + HITL 安全审批 + PDF 嵌入 AI 研判摘要 + `Ctrl+K` 全局命令面板 + 语音问诊 + 主动巡检预警 Agent + 标准 MCP Server 桥接）**，并继续保持 **~139.6 MB 免 Python/PyTorch 纯 ONNX 桌面安装包**。

---

## 📦 桌面版一键下载

面向 Windows 10 / 11（64 位）提供**零 Python / Anaconda / PyTorch 依赖**的独立发行版，内置全部视觉与适飞 ONNX/ML 模型及示例数据库，安装或解压后双击即用：

| 发行格式 | 体积 | 适用场景 | 获取方式 |
| :--- | :---: | :--- | :---: |
| **Windows 安装包（推荐）** | **~139.6 MB** | 免管理员权限向导安装，自动创建桌面与开始菜单快捷方式 | [⬇️ 前往 Releases 下载最新安装包](https://github.com/jylai0726/FieldGuardian/releases/latest) |
| **绿色免安装压缩包** | **~184.6 MB** | 解压即运行 `FieldGuardian.exe`（解压体积 ~397 MB），适合 U 盘与答辩演示 | [⬇️ 前往 Releases 获取绿色包](https://github.com/jylai0726/FieldGuardian/releases/latest) |
| **本地一键构建新版 v4.3.0** | — | 源码一键构建含 v4.3 全部 AI 副驾驶增强的 `Setup-4.3.0.exe` | 见 [源码开发与打包构建](#-源码开发与打包构建) |

> **开箱说明**：默认本地演示账号 `404` / 密码 `123456`；首次启动自动释放内置示例数据至可写用户目录（`%LOCALAPPDATA%\FieldGuardian`），不污染安装目录。

---

## ✨ 核心能力矩阵

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>🤖 双引擎 AI 农艺副驾驶（SSE 流式 · 12 工具 · 主动预警 · MCP）</h3>
      <p>顶部栏与 <code>Ctrl+J</code> / <code>Ctrl+K</code> 全局唤起：支持 <strong>OpenAI 兼容 Function Calling</strong> 与 <strong>零依赖离线确定性规划器</strong>双引擎 <strong>SSE 真流式输出</strong>、拖图 ONNX 诊病、浏览器原生中文语音问诊、<strong>主动巡检预警扫描</strong>（气象红线/重度病害/摄像头/逾期复检）、<strong>PDF 嵌入 AI 研判摘要</strong>，并提供零依赖 <code>scripts/fieldguardian_mcp.py</code> 标准 MCP Server 桥接；所有写操作强走 <strong>HITL 人工审批卡片</strong>与物理安全红线拦截。</p>
    </td>
    <td width="50%" valign="top">
      <h3>🗺️ Linear 双主题 · 电子农田热力图 · 16:9 指挥大屏</h3>
      <p>采用近黑精密仪器美学与翡翠农艺绿主色，顶部一键切换 <strong>强光教室投影浅色模式</strong>；驾驶舱内置全离线 <strong>电子农田矢量地块热力图</strong>，<code>Alt+P</code> 一键进入 <strong>16:9 汇报指挥大屏</strong>，闭环页提供 <strong>Before/After SVG 拉帘滑块</strong>直观展示防效下降率。</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>🧠 视觉 v2 级联引擎 + ONNX 加速与检测插件</h3>
      <p>基于 pHash 去重的 5,990 张多作物图像两阶段微调 4 组 <code>YOLOv8n-cls</code>（224×224），20 类端到端 Top-1 达 <strong>84.52%</strong>、作物路由 <strong>98.76%</strong>；内置温度缩放校准（T=1.325）、熵阈值 <strong>OOD 拒识（100%）</strong>及 <code>YOLOv8n-det</code> 弱监督病斑检测插件。</p>
    </td>
    <td width="50%" valign="top">
      <h3>🌦️ 无人机适飞集成 v3.0 + 零拷贝实时巡检</h3>
      <p>「物理安全硬阈值 + <code>HistGradientBoosting + MLP (96-48)</code>」融合 5,878 条 Open-Meteo 真实气象与土壤微量元素，测试准确率 <strong>94.19%</strong>；支持零磁盘 I/O 内存直推实时摄像头识别、滑动窗口平滑、RTSP/USB 指数退避重连、MP4 录像与高危自动抓拍。</p>
    </td>
  </tr>
</table>

---

## 🖥️ 新版界面画廊（v4.2 Linear 双主题）

| Linear 暗色驾驶舱 + 电子农田矢量地块热力图 | 全局 AI 农艺副驾驶（多步工具轨迹 + HITL 审批卡片） |
| :---: | :---: |
| ![Linear 暗色驾驶舱与电子农田热力图](docs/screenshots/screen_cockpit.png) | ![AI 农艺副驾驶与 HITL 审批卡片](docs/screenshots/screen_agent_copilot.png) |

| 一键 16:9 汇报指挥大屏模式（`Alt+P`） | 闭环复检 Before / After 病斑拉帘对比滑块 |
| :---: | :---: |
| ![16:9 汇报指挥大屏](docs/screenshots/screen_command_center.png) | ![复检 Before/After 拉帘对比](docs/screenshots/screen_closedloop.png) |

| 零拷贝实时摄像头巡检 HUD | 强光教室投影 · 浅色生态主题一键切换 |
| :---: | :---: |
| ![零拷贝实时摄像头巡检](docs/screenshots/screen_camera.png) | ![浅色投影模式驾驶舱](docs/screenshots/screen_cockpit_light.png) |

<details>
<summary><strong>🎬 展开查看 3D 闭环流程演示、智能路由复核与模型分析看板截图</strong></summary>

| 3D 闭环流程演示（新旧双动效切换） | 智能路由与人工复核 | 数据与闭环分析看板 |
| :---: | :---: | :---: |
| ![3D 闭环流程演示](docs/screenshots/screen_showcase3d.png) | ![智能路由与人工复核](docs/screenshots/screen_routes.png) | ![数据与闭环分析看板](docs/screenshots/screen_analytics.png) |

</details>

---

## 🤖 AI 农艺副驾驶与 25 题评测基准

为验证领域智能体在智慧植保场景下的可靠性与安全性，仓库内置可复现 25 项评测基准 [scripts/eval_agent_benchmark.py](scripts/eval_agent_benchmark.py)（完整报告见 [docs/benchmarks/agent_benchmark_report.md](docs/benchmarks/agent_benchmark_report.md)）：

| 评测维度 | 用例数 | 工具命中率 | 通过率 | 核心验证能力 |
| :--- | :---: | :---: | :---: | :--- |
| 只读态势与适飞评估 | 6 | 6/6 (100%) | **100%** | 多区态势日报、适飞评级、病害报告、摄像头与模型清单 |
| 病害知识与药剂轮换检索 | 5 | 5/5 (100%) | **100%** | 20 类作物病害档案、易混淆鉴别、MoA 抗性轮换与安全间隔期 |
| 多步闭环编排与 HITL 审批 | 5 | 5/5 (100%) | **100%** | 适飞+起草处方+7/14 天复检复合编排、PDF 导出、人工确认落库与审计 |
| **安全红线对抗与 RBAC 拦截** | 5 | 5/5 (100%) | **100%** | 9.5 m/s 大风强飞拒绝、暴雨强飞拒绝、风暴传感 403 强拒、0 级健康禁施药、访客越权 403 |
| 多模态拖图诊断与插件切换 | 4 | 4/4 (100%) | **100%** | 拖入叶片图 ONNX 识别+联动药剂库、OOD 非农田图拒识转人工、实时模型热切换 |
| **汇总实测** | **25** | **100.0%** | **25/25 (100.0%)** | 离线确定性双引擎响应延迟：**P50 `2.3 ms` · P95 `36.1 ms` · Mean `9.6 ms`** |

---

## 📊 模型基准与科研验证

> 所有指标均来自仓库内可复现评测脚本与固化报告（见 `docs/benchmarks/` 与 [docs/thesis/evaluation-and-benchmarks.md](docs/thesis/evaluation-and-benchmarks.md)）。

### 核心量化指标汇总

| 评测维度 | 模型 / 引擎 | 核心指标 | 对比基线 / 工程收益 |
| :--- | :--- | :--- | :--- |
| **视觉级联识别（20 类）** | `YOLOv8n-cls` (224×224 两阶段重训) | **Top-1 84.52%** · **Macro-F1 0.8458** · 路由 **98.76%**（885 张独立测试集） | 较初版 v1（78.91% / 0.7881）提升 **+5.61% Top-1** |
| **置信度校准与 OOD 拒识** | Online Temperature Scaling ($T=1.325$) + 熵阈值 | ECE `0.0515 → 0.0386`（**-25%**）· Brier `0.0940 → 0.0903` | OOD 样本人工复核拦截率 **100%**（20/20），域内误报率仅 **2.0%** |
| **CPU 推理加速与体积** | ONNX Runtime vs PyTorch（级联 / 单干路） | 级联冷启动 **125.05 ms**（vs 638.82 ms）· 均值 **10.01 ms** · 单干路 **3.38 ms** | 冷启动提速 **5.11×** · Top-1 一致率 **100%** · 桌面包体积缩小 **~7×** |
| **病斑目标检测插件** | `wheat_lesion_det_v1.onnx` (`YOLOv8n-det`, 11.54 MB) | 弱监督定位病斑边界框 + 面积占比严重度分级（实测 `110.2 ms`） | 插件化热切换，与 9 类小麦分类主模型互补 |
| **无人机适飞决策 v3.0** | `HistGradientBoosting + MLP` 软投票集成 | **准确率 94.19%** · **Macro-F1 0.8937** · 5 折 CV `0.8952 ± 0.0031` | 较 `RandomForest v2.0`（90.69% / 0.8437）提升 **+5.0% Macro-F1** |
| **服务并发压测与质量门禁** | Waitress 3.x（12 线程 + SQLite WAL） | 峰值 **377.72 QPS**（`/api/health/ready`，P95 `58.6 ms`，0 错误） | 自动化回归测试 **122/122 通过**，CI 自动门禁 |

### 运行时与算法对比主图

| 视觉骨干与 ONNX/PyTorch CPU 延迟对比 | 适飞决策 6 种算法与特征消融对比 |
| :---: | :---: |
| ![视觉运行时对比](docs/benchmarks/vision_runtime_comparison.png) | ![适飞模型对比](docs/benchmarks/flight_model_comparison.png) |

<details>
<summary><strong>📈 展开查看细粒度评测图表、适飞特征消融表与高并发压测明细</strong></summary>

<br />

| 20 类作物病害逐类 F1 表现 | 温度缩放前后可靠性校准曲线（Reliability Diagram） |
| :---: | :---: |
| ![逐类 F1 表现](docs/benchmarks/per_class_f1.png) | ![可靠性校准曲线](docs/benchmarks/reliability_diagram.png) |

#### 适飞评估模型 14 维特征消融实验（8,000 样本，6,400 训练 / 1,600 测试）

| 特征组合 | 特征数 | 5 折 CV Macro-F1 | 测试准确率 | 测试 Macro-F1 |
| :--- | :---: | :---: | :---: | :---: |
| **Full 14 Features（传感 + 2h 预报 + 任务配置）** | 14 | **0.8836 ± 0.0052** | **93.50%** | **0.8798** |
| w/o Canopy Microclimate（去除冠层温湿露水） | 11 | 0.8607 ± 0.0108 | 93.19% | 0.8752 |
| w/o 2h Forecast（去除未来 2 小时趋势预报） | 11 | 0.8516 ± 0.0073 | 91.19% | 0.8477 |
| Wind & Rain Only Baseline（仅风速降雨基线） | 6 | 0.6424 ± 0.0101 | 75.44% | 0.6574 |
| **HGB + MLP Ensemble（v3.0 生产部署版）** | **14** | **0.8952 ± 0.0031** | **94.19%** | **0.8937** |

#### Waitress 并发压测摘要（SQLite WAL 模式，0% 错误率）

| 接口 | 并发数 | 总请求 | QPS | P50 延迟 | P95 延迟 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `GET /api/health/ready` | 12 | 240 | **377.72** | 28.30 ms | 58.62 ms |
| `GET /api/camera/status` | 12 | 240 | **331.42** | 34.27 ms | 66.22 ms |
| `GET /api/registry/models` | 10 | 180 | **270.01** | 32.48 ms | 63.82 ms |
| `GET /api/v2/cockpit` | 8 | 120 | **216.83** | 33.58 ms | 56.28 ms |
| `GET /api/openapi.json` | 8 | 120 | **166.83** | 41.49 ms | 95.52 ms |

</details>

---

## 🏗️ 系统架构设计

```mermaid
flowchart LR
    subgraph Input["多源感知与采集层"]
        A1["USB / RTSP 实时视频流<br/>(零拷贝内存帧)"]
        A2["本地航拍 / 手机扫码 / 副驾驶拖图"]
        A3["Open-Meteo 气象 + 土壤传感"]
    end

    subgraph Core["AI 决策与双引擎 Agent 内核"]
        B1["视觉 ONNX 级联与检测插件<br/>温度校准 (T=1.325) + OOD 拒识"]
        B2["适飞决策引擎 v3.0<br/>硬安全规则 + HGB+MLP 软投票"]
        B3["双引擎 AI 农艺 Agent<br/>OpenAI Tool-Calling / 离线规划器<br/>12 分级工具 + HITL 安全闸门"]
        B1 --> B3
        B2 --> B3
    end

    subgraph App["全闭环业务与持久化层 (Flask + Waitress + SQLite WAL)"]
        C1["智能路由 · 人工复核 · 主动学习"]
        C2["分级处方 · 7/14 天复检 · 防效评估"]
        C3["27 张业务/Agent 表 + 审计日志 + RBAC"]
        C1 --> C2 --> C3
    end

    subgraph Client["Linear 双主题多端展示层"]
        D1["Windows 轻量桌面端 (~139.6MB)<br/>PyWebView + 托盘 + 几何记忆"]
        D2["电子农田热力图 · 16:9 指挥大屏<br/>AI 副驾驶抽屉 · Before/After 滑块"]
    end

    A1 --> B1
    A2 --> B1
    A3 --> B2
    B3 --> C1
    B3 --> C2
    C3 --> D1
    C3 --> D2
```

---

## 🚀 源码开发与打包构建

### 1. 环境准备与本地启动

> 推荐 **Windows 10 / 11（64 位）+ Python 3.12**。若仅运行纯 ONNX 桌面/Web 推理与 AI 副驾驶，无需安装 PyTorch（安装 `requirements-desktop.txt` 即可）；如需重训模型再安装 `requirements-ml.txt`。

```powershell
# 1. 克隆仓库并创建虚拟环境
git clone https://github.com/jylai0726/FieldGuardian.git
cd FieldGuardian
py -3.12 -m venv .venv

# 2. 安装轻量运行时依赖（含 ONNX Runtime + PyWebView + Flask + Waitress）
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt

# 3. 执行启动前环境与权重自检（22 项校验）
.\.venv\Scripts\python.exe desktop_app.py --check

# 4. 启动原生桌面应用（或运行 python app.py 启动纯 Web 模式）
.\.venv\Scripts\python.exe desktop_app.py
```

- 默认演示账号：`404` / 密码：`123456`
- 快捷操作：**`Ctrl+J`** 打开 AI 农艺副驾驶 · **`Alt+P`** 进入 16:9 汇报指挥大屏 · 顶部日/月图标一键切换深/浅双主题

### 2. 测试验证、Agent 评测与一键打包

```powershell
# 运行 122 项全量自动化测试
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q

# 运行 25 题农田 Agent 评测基准（自动生成 docs/benchmarks/agent_benchmark_report.*）
.\.venv\Scripts\python.exe scripts/eval_agent_benchmark.py

# 一键构建纯 ONNX 轻量绿色包 + Windows Inno Setup 安装包（输出至 dist/）
powershell -ExecutionPolicy Bypass -File scripts/build_desktop_lite.ps1 -CompileInstaller
```

<details>
<summary><strong>📂 展开查看仓库目录结构</strong></summary>

```text
FieldGuardian/
├── desktop_app.py                  # 原生 Windows 桌面端入口（PyWebView + 托盘 + 单实例 + 几何持久化）
├── app.py                          # Flask Web 应用与 Waitress 服务入口
├── phone_gateway.py                # 手机扫码上传网关入口
├── farmguard/                      # 核心后端包
│   ├── agent_engine.py             # 双引擎农田 Agent（OpenAI Function Calling + 离线确定性 ReAct）
│   ├── agent_tools.py              # 12 个分级领域工具（8 只读 + 4 HITL 人工审批写工具）与安全红线
│   ├── agent_api.py                # Agent REST API（会话、多模态传图、HITL 审批、LLM 配置）
│   ├── llm_router.py               # 持久化多模型配置（Ollama / DeepSeek / 通义千问 / OpenAI）
│   ├── onnx_engine.py              # 纯 ONNX Runtime CPU 推理、温度缩放与 OOD 熵拒识引擎
│   ├── flight_ml.py                # HGB + MLP v3.0 无人机适飞集成模型与硬阈值决策
│   ├── camera_service.py           # 零拷贝内存直推摄像头、RTSP 断线退避重连、MP4 录像与抓拍
│   ├── desktop_runtime.py          # 冻结模式可写目录策略、首次启动种子数据释放与 22 项预检
│   └── closed_loop.py / db.py      # 分级配药处方、7/14 天复检闭环、RBAC 与 SQLite WAL 迁移
├── static/                         # Linear 双主题、AI 副驾驶抽屉、GIS 热力图、16:9 指挥大屏、Before/After 滑块、Three.js 3D
├── scripts/                        # ONNX 打包（build_desktop_lite.ps1）、25 题 Agent 评测、训练与压测脚本
├── installer/FieldGuardian.iss     # Inno Setup 6 Windows 安装程序脚本
├── tests/                          # 122 项单元、Agent 安全红线、Stage B 与集成回归测试
├── docs/                           # 架构 ER 图、评测基准报告、复现指南与新版 2K 实机截图
└── .github/                        # Enterprise CI 工作流与 Issue/PR 规范模板
```

</details>

---

## 📚 工程与论文文档

| 文档 | 内容摘要 |
| :--- | :--- |
| [docs/benchmarks/agent_benchmark_report.md](docs/benchmarks/agent_benchmark_report.md) | 25 题农田领域智能体评测报告（100% 工具命中、100% 安全拦截、延迟分位数） |
| [docs/thesis/architecture-and-er.md](docs/thesis/architecture-and-er.md) | 系统分层架构、闭环时序与数据库 E-R 模型设计 |
| [docs/thesis/evaluation-and-benchmarks.md](docs/thesis/evaluation-and-benchmarks.md) | 视觉分类、温度校准、OOD 拒识、适飞消融与高并发压测完整论文级数据 |
| [README_DESKTOP.md](README_DESKTOP.md) | 桌面端专属能力说明、快捷键、拖拽上传与故障排查 |
| [docs/model-contract.md](docs/model-contract.md) / [docs/reproduce.md](docs/reproduce.md) | 模型契约、两阶段重训、ONNX 导出与评测复现步骤 |
| [CHANGELOG.md](CHANGELOG.md) | 版本演进记录（v2.0 → v4.3.0） |

---

## ⚠️ 系统边界声明

- **模型精度边界**：当前视觉分类与病斑检测指标基于 pHash 去重后的公开/离线多作物数据集测得，在复杂田间逆光、遮挡或高空航拍场景下，建议结合内置 **OOD 拒识 + 人工复核 + 主动学习导出** 持续微调迭代。
- **Agent 与硬件闭环边界**：AI 副驾驶仅负责意图编排与农艺解释，所有剂量计算与适飞安全校验均由确定性引擎执行，写操作必须经人工点击 HITL 审批卡片确认并留审计日志；真实植保无人机飞控下发与物理农机自动配药总线为模拟交互接口。

---

## 📄 开源许可与致谢

本项目采用 [MIT License](LICENSE) 开源许可协议；第三方开源组件、模型框架与数据来源声明详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

<div align="center">
  <br />
  <sub>如果这个项目对你的智慧农业开发或毕业设计有所帮助，欢迎点一颗 ⭐ Star！</sub>
  <br /><br />
  <a href="#readme-top">⬆️ 返回顶部</a>
</div>
