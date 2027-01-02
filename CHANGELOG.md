# Changelog

All notable changes to **FieldGuardian（农田卫士）** are documented in this file.

## [4.10.0] - 2027-01-02

### Added & Changed (Linear × Apple HIG 极简旗舰工作台重构、物理动效引擎、拖拽手势与桌面端同步)
- **全新极简旗舰视觉体系与左侧通栏可折叠外壳（[flagship-ui.css](static/flagship-ui.css)、[index.html](templates/index.html)、[layout-polish.js](static/layout-polish.js)、[theme-toggle.js](static/theme-toggle.js)）**：移除厚重毛玻璃盒、暖色焦散阴影与高饱和蓝渐变按钮堆砌，升级为纯净暖灰白 / 线性深炭黑画布 + 精细 `1px` 线框 + 克制的**精准农业翡翠绿主色**（`#0E7C5B` / 深色 `#22B881`）；改为左侧通栏可折叠侧边栏（`228px ↔ 64px`，支持 `[` 快捷键与持久化）+ 52px 极简粘性顶栏（移除冗余 `.contextbar` 面包屑横条、将搜索与 `Ctrl+K` 合并并将主题/全屏/演示/切号收敛至右上角账户菜单）。
- **4 大高频核心页骨架大改版（[dashboard.js](static/dashboard.js)、[v2.js](static/v2.js)、[model-insights.js](static/model-insights.js)、[app.js](static/app.js)）**：
  - **`#dashboard` 全域数据大屏**：无框页头 + 单容器 4 列细线 KPI 指标条 + `1.6fr : 360px` 非对称布局 + 翡翠绿/青色图表重绘（解决长地块名 X 轴重叠与深色即时重绘），并将臃肿通栏 AI 栏精简移入右侧辅助栏。
  - **`#cockpit` 环境感知与适飞总览**：将同步控制、动态航拍开关、新增地区与地块切换分段条移出航拍画面，保留纯净地块图与底部高对比 HUD；右侧三张玻璃盒合并为 1 个细线遥测面板 + 4 列紧凑闭环计数条。
  - **`#analytics` 识别结果分析**：将上方 7 层控制条压缩为 3 层结构（标题与范围同行 + 单行 30px 无框内联筛选条 + 紧凑 4 列细线 KPI + Linear 下划线视图签），核心图表在 `1366×768` 首屏完整露出。
  - **`#routes` 智能路由与复核中心**：修正标题与下划线子导航层级，重构 2 栏 5 步连线 Agent 推理轨迹决策卡与候选模型评分榜。
- **零依赖物理动效引擎与拖拽/手势交互（[motion-core.js](static/motion-core.js)、[motion-core.css](static/motion-core.css)、[drag-feel.js](static/drag-feel.js)、[drag-feel.css](static/drag-feel.css)、[layout-polish.css](static/layout-polish.css)）**：纯原生实现 Bézier 缓动、阻尼弹簧与 FLIP 滑动指示器、首屏 KPI 数字滚动与 SVG 评分环入场、路由区块错峰浮现、异步按钮状态反馈、高危删除 **0.8s 长按确认**、上传队列指针/键盘无障碍拖拽排序、磁吸拖放区、病害双槽拖拽对比及抽屉轻扫关闭；100% 严格 CSP 合规并支持 `prefers-reduced-motion` 与移动端 GPU 模糊节流。
- **工程、文档与发行版同步**：补齐 [.github/workflows/ci.yml](.github/workflows/ci.yml) 对新增 3 个前端脚本的 `node --check` 检查（共 21 个 JS）；更新 `v4.10` 双主题 Banner、13 张全新旗舰实机截图、[README.md](README.md) 与 [README_DESKTOP.md](README_DESKTOP.md)，并重新构建发布 `v4.10.0` Windows 安装包、绿色便携包与轻量源码包。

## [4.9.0] - 2027-01-02

### Added & Changed (多用户权限协同、液态玻璃数据大屏首页、90 FPS 外接摄像头与独立发行版上线)
- **多用户自助注册与四角色演示工作台（[auth.py](src/fieldguardian/app/auth.py)、[rbac.py](src/fieldguardian/app/rbac.py)、[login.html](templates/login.html)、[app.js](static/app.js)、[governance.js](static/governance.js)）**：新增 `/register` 与 `/api/auth/register` 自助注册接口（硬性禁止普通页面注册管理员）、管理员重置密码/删号及四角色权限矩阵；启动自动预置 `404`（系统管理员）/ `tech`（植保技术师）/ `pilot`（飞手运维员）/ `viewer`（只读访客）四套演示账号并在登录页直接提供一键切换卡片；按当前角色动态渲染侧边栏菜单、专属待办与越权路由守卫。
- **「全域数据大屏」默认首页与全站显眼 AI 智能体触达（[dashboard.js](static/dashboard.js)、[dashboard.css](static/dashboard.css)、[agent.js](static/agent.js)、[index.html](templates/index.html)）**：将苹果风液态玻璃数据大屏（`#dashboard`）升级为默认首页（支持浅/深主题与一键 16:9 全屏投屏），内置角色化 AI 指令条与快捷提示芯片，并在全站右下角新增随手可点的悬浮液态玻璃 AI 胶囊（`#fg-agent-fab`，同步主动预警红点）。
- **90 FPS 外接摄像头三线程解耦链路（[camera.py](src/fieldguardian/app/frame_source/sources/camera.py)、[camera_service.py](src/fieldguardian/app/camera_service.py)、[v2.js](static/v2.js)）**：Windows 默认启用 `MSMF` + `MJPG` 与单帧缓冲区、移除 `30 FPS` 硬上限，将原始采集、按需 MJPEG 编码与异步零拷贝推理拆分为三线程解耦架构，前端支持目标帧率/编码选择与采集/预览双帧率 HUD。
- **模型档案数据溯源与界面专项优化（[model_archives.py](src/fieldguardian/app/model_archives.py)、[model-registry.js](static/model-registry.js)、[disease-atlas.css](static/disease-atlas.css)、[model-insights.css](static/model-insights.css)）**：为模型注册卡片新增训练数据类型、采集时间、采集地点与样本规模溯源摘要条，并专项优化病害图鉴、识别分析、数据大屏与桌面端窗口排版。
- **工程与发版同步**：修复 [scripts/build_desktop_lite.ps1](scripts/build_desktop_lite.ps1) 在 PowerShell 5.1 下的内联脚本引号转义；新增 [test_multiuser_dashboard_ux.py](tests/test_multiuser_dashboard_ux.py) 使全量测试增至 **190 项**；正式构建并上线 `v4.9.0` Windows 安装包、免 Python 绿色便携包与无数据集轻量源码包。

## [4.8.0-ui] - 2026-12-29

### Added & Changed (Apple Liquid Glass 全站 UI 重构与 Windows CI 修复)
- **三层苹果风液态玻璃设计系统（[static/liquid-glass-theme.css](static/liquid-glass-theme.css) + [static/liquid-glass-fx.js](static/liquid-glass-fx.js)）**：对标 Apple iOS 26 / macOS Tahoe 与 `liquidglass.onemorethink.dev/docs`，落地高可读磨砂玻璃卡（`frosted`）、3D 凸面胶囊按钮（`hybrid`，苹果蓝主按钮与鼠标跟随镜面高光追踪）和内凹槽悬浮透镜标签（`liquid`）；默认浅色大气冷中性画布，一键切换黑曜石深色主题；全站 100% 严格 CSP 合规并支持 `prefers-reduced-motion` / `prefers-reduced-transparency`。
- **动态航拍微动效驾驶舱与离线农田航拍背景（[static/v2.js](static/v2.js)、[static/images/aerial-farmland-backdrop.jpg](static/images/aerial-farmland-backdrop.jpg)）**：适飞总览升级为左航拍舞台（Ken Burns 漂移、可点击双地块 SVG、无人机轨迹与雷达脉冲、动效启停开关）+ 右侧数据与 AI 快捷控制栏，并锁定右上角同步胶囊与双田块卡片底部 `0px` 对齐。
- **全站页面与图表同步**：登录页升级为 `34px` 连续圆角磨砂玻璃卡、胶囊输入框与统一苹果蓝图标；`model-insights.js` / `stage-b.js` ECharts 色板与双主题切换联动；修复治理页数据库迁移表第 4 列裁切（摘要截断 8 位 + 悬停完整哈希）与双卡 `0px` 底部对齐；修复 `#registry` 遗留彩色顶边与 `390px` 移动端顶部栏右缘贴边。
- **修复 GitHub Actions Windows Quality Gate 连续失败（#13–#22）**：在 [src/fieldguardian/cli/app.py](src/fieldguardian/cli/app.py) 的 `FgGroup.main()` 新增 `_ensure_utf8_stdio()` 自动将非 UTF-8 控制台/管道（如英文 Windows Server 默认 `cp1252`）切换至 UTF-8；在 [.github/workflows/ci.yml](.github/workflows/ci.yml) 注入 `PYTHONUTF8=1` / `PYTHONIOENCODING=utf-8` 并补齐 `model-registry.js` / `disease-atlas.js` / `guided-demo.js` / `liquid-glass-fx.js` 的 `node --check` 检查；在 [tests/test_odp_cli.py](tests/test_odp_cli.py) 新增 `test_cli_check_survives_cp1252_stdout` 回归测试。GitHub Actions Run `52525867591` 实测全绿（187/187 pytest）。

## [4.7.0] - 2026-12-29

### Added & Verified (三大核心模块升级与独立复验)
- **模型档案中心（`#registry`）**：新增 `V008_model_profiles_disease_atlas_calendar` 数据库迁移、版本化离线轻档案与 `.pt ↔ .onnx` SHA256 关联；重构 2×2 四卡 + 第五插件 + 五页签抽屉与 G2 跨版本对比。
- **病害图鉴与河南发生日历（`#calendar`）**：统一 17 类病害 + 3 类健康对照单一真相源，补充 **47 张本地开源授权参考图**（42 张常规图 + 5 张候选鉴别图）与 **9 条淅川/河南官方调查事件**（2025 年 1 条 + 2026 年 8 条），支持两病并排对比、1–12 月矩阵日历与撤回审计同步。
- **识别结果分析（`#analytics`）**：修复最新预测/有效复核/当前链路口径，CTE + 覆盖索引优化万条加载热态中位数至 `334.2 ms`，压缩 1366×768 首屏双图，新增 3 张图表、钻取/分页/一致 CSV 导出、单图多图层切换及 G4 7 步零写入分步演示。
- **AI Agent 扩展与并发幂等**：扩展至 **20 个领域工具 / 21 个 MCP 工具 / 40 项评测用例**，补齐审批复核与并发幂等、只读地块复检助手与封包门禁；详见 [docs/verification/v4.7-three-modules/codex-acceptance.md](docs/verification/v4.7-three-modules/codex-acceptance.md)。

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
- **修复「数据与闭环分析」页面 500 报错**：对 v2 模型 `manifest.json` 改为全防御性 `.get(...)` 读取并补齐 `limitations` / `evaluation_scope` / `calibration` 默认口径，解决 `KeyError: 'limitations'` 导致的 `/api/models/report` 500 故障。
- **修复深/浅双主题切换时白天（浅色）模式字体看不清及图表不同步问题**：全面补齐浅色高对比度字体、提示框与控件 `color-scheme: light` 覆盖，修复 `.cmd-overlay` 指挥大屏在浅色模式下的暗色作用域隔离，并为 [model-insights.js](static/model-insights.js) 全部 ECharts 图表接入 `mlTheme()` 双主题色板与 `fg:theme-change` 实时重绘。

## [4.3.0] - 2026-12-28

### Added
- **SSE 真流式推理与实时工具进度推送（`POST /api/agent/chat/stream`）**：新增 `text/event-stream` 流式接口与 `stream_openai_chat`，实时推送 `session` / `tool_start` / `tool_result` / `action_card` / `token` / `done` 事件；离线确定性引擎与在线 LLM Function Calling 均支持流式呈现与零依赖自动降级。
- **AI 农艺副驾驶摘要嵌入 A4 中文 PDF 处方报告**：新增「五、AI 农艺副驾驶综合研判与复检建议」独立专章，自动融合实时气象适飞校核、严重度分级优先级、MoA 轮换与近期副驾驶会诊摘要。
- **`Ctrl+K` 全局命令面板 + 浏览器原生语音问诊**：顶栏与 `Ctrl+K` 一键唤起全键盘命令面板；副驾驶输入框接入零体积 Web Speech API（`zh-CN`）中文语音转写。
- **主动巡检预警 Agent（`GET /api/agent/alerts`）**：自动扫描多区气象适飞红线、未处置重度病害、实时摄像头重度检出与 24h 内到期复检工单。
- **零依赖标准 MCP Server 桥接脚本**：纯 Python JSON-RPC 2.0 over stdio 暴露确定性农田工具与主动巡检预警工具，严格保持写操作 HITL 审批与物理安全红线不可绕过。

## [4.2.0] - 2026-12-27

### Added
- **电子农田矢量地块热力态势图**、**一键 16:9 汇报指挥大屏模式（`Alt+P`）**、**复检防效 Before / After 拉帘滑块对比器**与 **25 题农田 Agent 评测基准（[eval_agent_benchmark.py](scripts/eval_agent_benchmark.py)）**。
- 全仓自动化测试达 **122 项**。

## [4.1.0] - 2026-12-27

### Added
- **农田卫士 AI 农艺副驾驶（Agent 模块）**：新增 12 个确定性农田领域工具与双引擎 ReAct 编排器、HITL 安全审批闸门、全局右滑抽屉与多模态拖图问诊、Linear 精密农艺双主题 UI。

## [4.0.0] - 2026-12-27

### Added
- **ONNX-Lite 独立桌面发行版**：PyInstaller + Inno Setup 6 构建纯 ONNX Runtime 桌面端（安装包 `139.54 MB` / 绿色压缩包 `184.54 MB`）。
- **YOLOv8n-det 弱监督病斑目标检测插件**（`wheat_lesion_det_v1.onnx`）、**视觉模型 v2（Top-1 `84.52%` / Macro-F1 `0.8458`）**、**在线温度缩放校准（T=1.325）与 OOD 拒识（100%）**、**适飞预测模型 v3.0（HGB+MLP，准确率 `94.19%`）**与**零拷贝实时摄像头巡检**。

## [2.0.0] - 2026-11-30

### Added
- 初版「巡—诊—治—评」全闭环 Web 工作台（Flask + SQLite + Three.js + ECharts + YOLOv8n-cls + RandomForest `flight-rf-v2.0` + OpenCV 采集）。
