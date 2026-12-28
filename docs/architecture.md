# FieldGuardian 工程架构说明

> 本文档说明 FieldGuardian（农田卫士）在 v4.4.0 中落地 **ODPlatform 工程架构** 后的分层设计、工作区目录契约、统一 CLI 入口与业务子系统映射。

## 1. 三层单向架构（由 `tests/test_architecture.py` 强制守护）

```mermaid
flowchart TD
    CLI["命令行最外层<br/>fieldguardian.cli (fg)"]
    RESET["清理模块<br/>fieldguardian.reset"]
    DATA_CONV["格式转换子包<br/>fieldguardian.data.convert"]
    DATA_CORE["数据核心层<br/>fieldguardian.data.core"]
    APP["智慧农田业务层<br/>fieldguardian.app"]
    COMMON["平台基础层<br/>fieldguardian.common"]

    CLI --> RESET
    CLI --> DATA_CONV
    CLI --> DATA_CORE
    CLI --> APP
    CLI --> COMMON
    RESET --> COMMON
    DATA_CONV --> DATA_CORE
    DATA_CONV --> COMMON
    DATA_CORE --> COMMON
    APP --> COMMON
```

- **`fieldguardian.common`（基础层）**：错误与退出码（`errors.py`）、跨平台安全命名与运行编号（`naming.py`）、原子落盘与严格 YAML 1.2（`fileio.py`）、工作区定位与区域表（`paths.py`）、彩色分级日志（`logs.py`）、运行上下文与无索引扫描查询（`run.py` / `runs.py`）、统一计时与基准（`perf.py`）、装饰器注册表（`registry.py`）。
- **`fieldguardian.reset`（安全清理模块）**：`build_plan`（dry-run）→ `move_to_trash`（清单先行、原子改名、故障/Ctrl+C 回滚）→ `restore`（非覆盖合并恢复）→ `empty_trash`（先加 `.deleting` 再删除）→ `.fg/history.jsonl` 操作审计。
- **`fieldguardian.data`（数据统一表示与多格式转换模块）**：
  - `data.core`：不可变 `Box`/`Obj`/`Sample`（绝对像素、EXIF 显示方向对齐、0.01 px 规范化）、`manifest.jsonl`、任务自动推断（`detect`/`segment`/`obb`/`pose`）、严格数据集配置校验（拼写模糊建议）。
  - `data.convert`：通过 `READERS`/`WRITERS` 注册表插件化支持 **VOC / YOLO / LabelMe / COCO** 读取与 **VOC / YOLO / COCO** 写出及零漂移往返转换。
- **`fieldguardian.app`（农田卫士核心业务层）**：
  - Web 工作台与 REST/OpenAPI API（Flask + SQLite + Waitress WSGI）：按职责拆分为应用工厂 `web.py`、通用助手与预测管线 `web_core.py`、田块/任务/照片/复核/通知路由 `web_tasks_routes.py`、手机扫码配对与移动端上传路由 `web_phone_routes.py`
  - 原生桌面端（pywebview Edge WebView2 + 系统托盘 + 单实例锁 + 诊断导出）
  - 实时摄像头双线程引擎（`frame_source` + MJPEG + MP4 录制 + 预测平滑器）
  - 视觉推理与可插拔模型注册中心（ONNX Runtime 优先 + YOLOv8n-det 小麦病斑检测插件 + OOD/温标校准/热力图）
  - 适飞决策与闭环业务（HGB+MLP v3.0 + 土壤因子 + 严重度分级 + 处方/配药/喷洒/复检/PDF 报告）：v2 蓝图按领域拆分为协调入口 `v2.py`、驾驶舱与气象适飞派发 `v2_cockpit_routes.py`、模型注册与路由审批 `v2_registry_routes.py`、分级配药喷洒复检闭环 `v2_closedloop_routes.py`
  - 双引擎 AI 农艺副驾驶（16 项 Grounded 工具 + SSE 流式 + HITL 安全红线 + 多图会诊/缺素联合处方/多区48h编队排程 + 主动告警 + 零依赖 MCP stdio 服务 + 25 用例基准）：工具层拆分为门面 `agent_tools.py`、Schema 协议 `agent_tool_schemas.py`、只读查询工具 `agent_read_tools.py` 与 HITL 提案/执行 `agent_hitl_actions.py`
- **`fieldguardian.cli`（统一命令行入口 `fg`）**：
  - 采用 `FgGroup` 按需延迟导入（`LAZY_COMMANDS`），子命令故障彼此隔离：
    - `fg init` / `fg runs list|show` / `fg reset` / `fg trash list|restore|empty`
    - `fg data new|convert` / `fg train flight`
    - `fg serve [--phone-gateway]` / `fg desktop [--check|--smoke-test]`
    - `fg agent mcp|alerts|eval` / `fg check [--mode source|delivery]`

## 2. 工作区区域表（`paths.AREAS` 与 `paths.PROTECTED`）

| 区域 | 可清理 | 按数据集划分 | 用途说明 | `.gitignore` |
| :--- | :---: | :---: | :--- | :---: |
| `runs` | 是 | 是 | `start_run()` 运行目录（`run.json`/`run.log`/`perf.jsonl`） | `/runs/` |
| `data/processed` | 是 | 是 | 数据格式转换产物与 `manifest.jsonl` | `/data/processed/` |
| `artifacts` | 是 | 否 | 评测报告、导出包与测试临时目录 | `/artifacts/` |
| `runtime/cache` | 是 | 否 | 运行时可重建缓存（YOLO/ONNX 临时缓存） | `/runtime/cache/` |
| `runtime/diagnostics` | 是 | 否 | 桌面端一键导出的诊断 zip 快照 | `/runtime/diagnostics/` |
| `runtime/exports` | 是 | 否 | 主动学习导出的临时数据集压缩包 | `/runtime/exports/` |
| `.fg` | **否** | 否 | 平台元数据：回收区 `.fg/trash/` 与 `.fg/history.jsonl` | `/.fg/` |
| `configs` | **否** | 否 | 人写的配置文件（如 `configs/datasets/wheat_lesion.yaml`），进 git | 进 git |
| `user_config` | **否** | 否 | 本机用户持久化配置（`desktop_settings.json`、`llm_config.json`），永不清理、不进 git | `/user_config/` |
| `data/raw` | **否** | 是 | 原始图像与标注，只读永不清理 | `/data/raw/` |

> 第二道防线 `paths.PROTECTED` 额外保护 `fg-workspace.yaml`、`user_config`、`models`、`templates`、`static`、`data/farmguard.sqlite3`、`data/uploads`、旧版 `runtime/desktop_settings.json` / `runtime/llm_config.json` 及 `.git`，即使区域表被误改也绝不误删。

## 3. 全入口统一路径解析规则（`resolve_app_workspace` / `resolve_resource_root`）

所有入口（`fg` CLI、Flask Web、`DesktopServerManager`、AI Agent）严格分离 **只读资源根** 与 **可写工作区根**：

- **只读资源根（`resolve_resource_root()`）**：存放随代码/安装包分发的 `templates/`、`static/`、`models/release/`、`models/flight/`、内置只读插件 `models/registry/`、`datasets/`、`seed_data/`（PyInstaller 打包态取 `_MEIPASS`，源码态取仓库根）。
- **可写工作区根（`resolve_app_workspace()`）**：存放 `data/`、`user_config/`、`models/registry/`（用户上传插件）、`models/flight/`（本地重训产物默认输出）、`runtime/`、`runs/`、`.fg/`，按以下严格优先顺序解析：
  1. 显式 `FG_HOME` 环境变量（最高优先级；目录缺少 `fg-workspace.yaml` 时直接报 `WorkspaceError`，绝不静默回退到源码目录）；
  2. `FARMGUARD_DATA_DIR` 环境变量（兼容旧脚本与 Inno Setup 桌面安装器；若末级为 `data` 则取其父目录）；
  3. 打包桌面模式（`sys.frozen`）：程序目录可写时优先使用程序目录，否则回落到 `%LOCALAPPDATA%\FieldGuardian`；
  4. 源码开发模式：向上定位含 `fg-workspace.yaml` 的工作区根目录。
- **适飞模型解析优先级（`resolve_flight_model_dir()`）**：
  1. 显式 `FG_FLIGHT_MODEL_DIR` 环境变量（最高优先级）；
  2. 工作区自训练模型 `<workspace>/models/flight/flight_suitability.joblib`（执行 `fg train flight` 后下次启动自动优先加载，并按文件 `mtime_ns` 自动刷新缓存）；
  3. 只读内置资源模型 `<resource_root>/models/flight/flight_suitability.joblib`。

## 4. 交付边界、锁依赖封包与自检模式（Source vs Delivery）

- **标准交付形态与封包契约**：
  1. **完整源码工作区**（`git clone` + `uv sync --locked`）：包含 `src/fieldguardian/`、`templates/`、`static/` 与内置 ONNX/适飞模型，开箱支持 Web、桌面与 `fg` CLI；
  2. **Windows 独立桌面安装包 / 绿色便携包**（`scripts/build_desktop_lite.ps1` + `installer/FieldGuardian.iss`）：
     - 封包环境统一由 `uv sync --locked --no-dev --group build` 按 `uv.lock` 锁定安装（`pyinstaller` 独立归入 `build` 组，严格排除 `dev`/`train` 重型依赖），封包前强制校验 `scikit-learn` 版本与 `models/flight/report.json` 一致；
     - 演示数据严格来自经脱敏整理的 `seed_data/`（由 `uv run python scripts/prepare_seed_data.py` 从 `data/` 只读备份生成并清理会话、对话与审计痕迹），绝不直接打包实时业务 `data/`；
     - 便携 ZIP 与 Inno Setup 安装器版本号均自动读取 `fieldguardian.__version__`（通过 `/DMyAppVersion=` 传入 `ISCC.exe`），由 `tests/test_architecture.py` 守护零漂移。
  3. **纯 Python wheel（`uv build`）边界**：wheel 仅分发 Python 库与 `fg` CLI 元数据，**不包含**顶层 `templates/`、`static/` 及大型模型权重。若在非完整工作区直接启动 Web，应用会在初始化阶段立即抛出带指引的 `ConfigError`（避免运行至登录页才报 `TemplateNotFound`）。
- **两档自检契约**：
  - `uv run fg check --mode source`（及 `fg desktop --check --mode source`）：仅校验运行依赖、前端静态资源与核心内置模型，**不依赖 `.gitignore` 忽略的个人业务库或原始数据集目录**，供 GitHub Actions PR 门禁与他人纯净复现使用；
  - `uv run fg check --mode delivery`（及 `fg desktop --check --mode delivery`、`scripts/delivery_check.py`）：在发布或现场演示前额外严格校验演示数据库、`uploads/` 与 `datasets/metadata/catalog.sqlite3`。
