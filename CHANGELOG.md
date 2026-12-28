# Changelog

All notable changes to **FieldGuardian（农田卫士）** are documented in this file.

## [4.4.0] - 2026-12-28

### Changed & Added (ODPlatform 工程架构全面升级 · 方案 A)
- **`src/fieldguardian/` 三层单向包布局与 `uv` 现代工具链**：建立 `pyproject.toml` + `uv.lock` + `.python-version`（Python 3.12）+ `.editorconfig` + `.gitattributes` + `fg-workspace.yaml`，移除全部旧 `requirements*.txt` 与顶层零散入口脚本（`app.py` / `desktop_app.py` / `phone_gateway.py` / `farmguard/`）。
- **基础层 `fieldguardian.common`（9 模块）**：统一落地错误与退出码契约（`FgError`）、跨平台安全命名与运行编号、原子落盘与严格 YAML 1.2（`fileio.py`）、工作区唯一定位与受保护资产防线（`paths.py`）、分级彩色日志（`logs.py`）、`start_run()` 运行目录与无索引查询（`run.py` / `runs.py`）、统一计时基准（`perf.py`）和通用装饰器注册表（`registry.py`）。
- **安全清理与回收区 `fieldguardian.reset`**：实现 `fg reset`（默认 dry-run，`--yes` 清单先行移入 `.fg/trash/`，异常/Ctrl+C 自动回滚）与 `fg trash list|restore|empty`（非覆盖合并恢复、先加 `.deleting` 再删除、`.fg/history.jsonl` 操作审计），并保护 `models`/`templates`/`static`/`data/farmguard.sqlite3`/`data/uploads`。
- **数据核心与多格式转换 `fieldguardian.data`**：落地不可变绝对像素统一表示（含 EXIF 显示方向自动对齐）与任务推断，并通过注册表插件化支持 **VOC / YOLO / LabelMe / COCO** 读取与 **VOC / YOLO / COCO** 写出及零漂移往返转换，新增 `configs/datasets/wheat_lesion.yaml`。
- **全业务迁入 `fieldguardian.app` 与统一 `fg` CLI**：将原 `farmguard/` 61 个业务模块及 Web/桌面/手机网关/MCP/评测基准全部迁移至绝对导入架构，收敛到单一 Click 入口 `fg`（`init` / `runs` / `reset` / `trash` / `data` / `serve` / `desktop` / `agent` / `check`），同步修复 Flask 3.1 SSE 流式上下文数据库复用问题。
- **架构适应度测试与文档体系**：新增 [tests/test_architecture.py](tests/test_architecture.py) 自动守护三层依赖方向与 `.gitignore` 规则，新增 [AGENTS.md](AGENTS.md)、[docs/architecture.md](docs/architecture.md) 与 [docs/adr/](docs/adr/README.md)；全仓库通过 `uv run ruff format --check`、`uv run ruff check` 及全量 **151 项** `uv run pytest` 回归。

## [4.3.1] - 2026-12-28

### Fixed
- **修复 Waitress 生产服务器下 Agent SSE 流式对话 500 错误**：移除 `POST /api/agent/chat/stream` 响应中违反 PEP 3333 规范的 hop-by-hop 响应头 `Connection: keep-alive`（此前在 Flask test_client 下不报错、但在桌面端 Waitress 下触发 `AssertionError`），并在前端 [agent.js](static/agent.js) 补充流式 5xx 自动降级至 `/api/agent/chat` 兜底；新增真实 Waitress 端到端回归测试。
- **修复「数据与闭环分析」页面 500 报错**：[ml_insights.py](farmguard/ml_insights.py) 对 v2 模型 `manifest.json` 改为全防御性 `.get(...)` 读取并补齐 `limitations` / `evaluation_scope` / `calibration` 默认口径，解决 `KeyError: 'limitations'` 导致的 `/api/models/report` 500 故障。
- **修复深/浅双主题切换时白天（浅色）模式字体看不清及图表不同步问题**：全面补齐 [linear-theme.css](static/linear-theme.css) 中针对 `theme.css` / `workflow.css` / `v2.css` / `model-insights.css` 的浅色高对比度字体、提示框与控件 `color-scheme: light` 覆盖，修复 `.cmd-overlay` 指挥大屏在浅色模式下的暗色作用域隔离，并为 [model-insights.js](static/model-insights.js) 全部 11 类 ECharts 图表接入 `mlTheme()` 双主题色板与 `fg:theme-change` 实时重绘。

## [4.3.0] - 2026-12-28

### Added
- **SSE 真流式推理与实时工具进度推送（`POST /api/agent/chat/stream`）**：新增 `text/event-stream` 流式接口与 `stream_openai_chat`，实时推送 `session` / `tool_start` / `tool_result` / `action_card` / `token` / `done` 事件；离线确定性引擎与在线 LLM Function Calling 均支持流式呈现与零依赖自动降级。
- **AI 农艺副驾驶摘要嵌入 A4 中文 PDF 处方报告**：[pdf_report.py](farmguard/pdf_report.py) 新增「五、AI 农艺副驾驶综合研判与复检建议」独立专章，自动融合实时气象适飞校核、严重度分级优先级、MoA 轮换与近期副驾驶会诊摘要（支持 `?include_agent=0/1` 与 `?agent_summary=...`）。
- **`Ctrl+K` 全局命令面板 + 浏览器原生语音问诊**：顶栏与 `Ctrl+K` 一键唤起全键盘命令面板（支持 9 大工作台跳转、监测地块 AI 直达、演示控制与高频指令检索）；副驾驶输入框接入零体积 Web Speech API（`zh-CN`）中文语音转写。
- **主动巡检预警 Agent（`GET /api/agent/alerts`）**：自动扫描多区气象适飞红线、未处置重度病害（≥3 级）、实时摄像头重度检出与 24h 内到期复检工单，在顶栏显示告警角标并在副驾驶抽屉内支持一键交由 AI 处置。
- **零依赖标准 MCP Server 桥接脚本（[fieldguardian_mcp.py](scripts/fieldguardian_mcp.py)）**：纯 Python JSON-RPC 2.0 over stdio 暴露 12 个确定性农田工具与主动巡检预警工具（共 13 个工具），严格保持写操作 HITL 审批与物理安全红线不可绕过。

## [4.2.0] - 2026-12-27

### Added
- **电子农田矢量地块热力态势图**：全离线 SVG 精耕农田地块沙盘，实时按地块最新病害严重度自动着色，联动显示无人机航线、适飞评级与风速，点击地块一键唤起 AI 副驾驶诊治。
- **一键 16:9 汇报指挥大屏模式（`Alt+P`）**：全屏融合电子农田热力图、实时时钟、多区适飞遥测、核心 KPI 与 AI 快捷指挥台，专为答辩投影演示设计。
- **复检防效 Before / After 拉帘滑块对比器**：100% 严格 CSP 合规的 SVG `<clipPath>` 拉帘交互，支持左右拖动对比施药前与复检后叶片病斑、病情指数 DI 及防效下降率。
- **25 题农田 Agent 评测基准（[eval_agent_benchmark.py](scripts/eval_agent_benchmark.py)）**：实测总通过率 **25/25（100.0%）**、工具路由准确率 **100.0%**、安全红线与 RBAC 越权拦截率 **100.0%（5/5）**、端到端响应 P50 `2.3 ms` / P95 `36.1 ms`，并同步扩展全部 20 类病害别名与读写意图分离。
- **全量回归扩充**：全仓自动化测试达 **122 项**，更新 6 张 `2160×1350` Linear 双主题与新功能实机截图。

## [4.1.0] - 2026-12-27

### Added
- **农田卫士 AI 农艺副驾驶（Agent 模块）**：新增 12 个确定性农田领域工具（8 只读 + 4 强审批写工具）与双引擎 ReAct 编排器（OpenAI 兼容 Function Calling + 零依赖离线确定性兜底）。
- **HITL 安全审批闸门与红线拦截**：起草分级配药处方、排程 7/14 天复检、热切换实时模型与 PDF 导出均生成待审批卡片，人工确认后落库并记入 `audit_logs`；高风速/降雨/超温/0 级健康自动触发安全硬拦截。
- **全局右滑 AI 副驾驶抽屉与多模态拖图问诊**：支持顶部入口与 `Ctrl+J` 快捷键、工具调用轨迹折叠核查、直接拖入病叶图片走本地 ONNX 视觉诊断、会话历史持久化，以及界面内可视化配置云端/本地 Ollama LLM。
- **Linear 精密农艺双主题 UI**：全面替换为 Linear 风格近黑翡翠绿主题与真实红黄绿交通灯语义，并在顶部栏新增「深色 / 强光投影浅色」一键双主题切换（同步适配登录页）。
- **自动化回归覆盖**：新增 6 项 Agent、安全红线、RBAC 与多模态测试（全仓达 120 项自动化测试）。

## [4.0.0] - 2026-12-27

### Added
- **ONNX-Lite 独立桌面发行版**：通过 PyInstaller + Inno Setup 6 构建纯 ONNX Runtime 桌面端，零 PyTorch / Ultralytics / Anaconda 依赖；发布标准安装包 `FieldGuardian-Desktop-Setup-4.0.0.exe`（139.54 MB）与免安装绿色压缩包（184.54 MB），较完整训练环境体积缩小约 **7×**。
- **冻结模式可写目录与自动释放数据**：首次在只读安装目录下启动时自动释放内置 `seed_data`（SQLite 数据库与演示样本）至 `%LOCALAPPDATA%\FieldGuardian`（支持 `FARMGUARD_DATA_DIR` 覆盖）。
- **YOLOv8n-det 弱监督病斑目标检测插件**：新增并注册 `wheat_lesion_det_v1.onnx`（11.54 MB），支持病斑边界框检测与严重度分级。
- **视觉模型 v2（224×224 两阶段重训）**：基于 pHash 去重后的 5,990 张多作物图像重训 4 组 `YOLOv8n-cls` 模型（路由 + 小麦 + 玉米 + 大豆），885 张独立测试集端到端 Top-1 准确率由 `78.91%` 提升至 **`84.52%`**，Macro-F1 由 `0.7881` 提升至 **`0.8458`**，作物路由准确率 **`98.76%`**。
- **置信度校准与 OOD 拒识**：内置在线温度缩放（$T=1.325$，ECE `0.0515 → 0.0386`，Brier `0.0940 → 0.0903`）与熵阈值 OOD 未知样本拦截（20/20 OOD 样本 100% 触发人工复核，域内误报率仅 `2.0%`）。
- **适飞预测模型 v3.0（`flight-hgb-mlp-v3.0`）**：升级为 `HistGradientBoosting + MLP (96-48)` 软投票集成模型，融合 5,878 条 Open-Meteo 真实气象逐时观测，测试准确率 **`94.19%`**、Macro-F1 **`0.8937`**（5 折 CV `0.8952 ± 0.0031`）。
- **零磁盘 I/O 实时摄像头巡检与桌面体验增强**：支持内存直推识别、滑动窗口平滑、RTSP/USB 指数退避断线重连、Windows 摄像头友好名称识别、本地 MP4 录像、重度病害自动抓拍、窗口几何记忆、系统托盘通知与 Edge WebView2 检测回退。
- **主动学习样本回流与企业级工程治理**：新增人工复核纠偏样本导出队列（`farmguard/active_learning.py`）、OpenAPI 文档、Waitress 并发压测报告、GitHub Actions CI 质量门禁与 114 项全量自动化测试。

## [2.0.0] - 2026-11-30

### Added
- 初版「巡—诊—治—评」全闭环 Web 工作台（Flask + SQLite + Three.js + ECharts + YOLOv8n-cls + RandomForest `flight-rf-v2.0` + OpenCV 采集）。
- 支持 3D 农田闭环流程演示、气象与土壤适飞看板、手机扫码上传、智能路由与人工复核、分级配药工单及 7/14 天复检闭环。
