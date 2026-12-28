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
  - Web 工作台与 REST/OpenAPI API（Flask + SQLite + Waitress WSGI）
  - 原生桌面端（pywebview Edge WebView2 + 系统托盘 + 单实例锁 + 诊断导出）
  - 实时摄像头双线程引擎（`frame_source` + MJPEG + MP4 录制 + 预测平滑器）
  - 视觉推理与可插拔模型注册中心（ONNX Runtime 优先 + YOLOv8n-det 小麦病斑检测插件 + OOD/温标校准/热力图）
  - 适飞决策与闭环业务（HGB+MLP v3.0 + 土壤因子 + 严重度分级 + 处方/配药/喷洒/复检/PDF 报告）
  - 双引擎 AI 农艺副驾驶（12 项 Grounded 工具 + SSE 流式 + HITL 安全红线 + 主动告警 + 零依赖 MCP stdio 服务 + 25 用例基准）
- **`fieldguardian.cli`（统一命令行入口 `fg`）**：
  - 采用 `FgGroup` 按需延迟导入（`LAZY_COMMANDS`），子命令故障彼此隔离：
    - `fg init` / `fg runs list|show` / `fg reset` / `fg trash list|restore|empty`
    - `fg data new|convert`
    - `fg serve [--phone-gateway]` / `fg desktop [--check|--smoke-test]`
    - `fg agent mcp|alerts|eval` / `fg check`

## 2. 工作区区域表（`paths.AREAS` 与 `paths.PROTECTED`）

| 区域 | 可清理 | 按数据集划分 | 用途说明 | `.gitignore` |
| :--- | :---: | :---: | :--- | :---: |
| `runs` | 是 | 是 | `start_run()` 运行目录（`run.json`/`run.log`/`perf.jsonl`） | `/runs/` |
| `data/processed` | 是 | 是 | 数据格式转换产物与 `manifest.jsonl` | `/data/processed/` |
| `artifacts` | 是 | 否 | 评测报告、导出包与测试临时目录 | `/artifacts/` |
| `runtime` | 是 | 否 | WebView2 配置与网关运行时状态 | `/runtime/` |
| `.fg` | **否** | 否 | 平台元数据：回收区 `.fg/trash/` 与 `.fg/history.jsonl` | `/.fg/` |
| `configs` | **否** | 否 | 人写的配置文件（如 `configs/datasets/wheat_lesion.yaml`），进 git | 进 git |
| `data/raw` | **否** | 是 | 原始图像与标注，只读永不清理 | `/data/raw/` |

> 第二道防线 `paths.PROTECTED` 额外保护 `fg-workspace.yaml`、`models`、`templates`、`static`、`data/farmguard.sqlite3`、`data/uploads` 及 `.git`，即使区域表被误改也绝不误删。
