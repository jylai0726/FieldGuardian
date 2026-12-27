# Changelog

All notable changes to **FieldGuardian（农田卫士）** are documented in this file.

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
