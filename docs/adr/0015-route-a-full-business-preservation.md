# ADR 0015：采用方案 A 融合 ODPlatform 工程架构与 FieldGuardian 全业务功能

- **状态**：已采纳（v4.4.0）
- **背景**：FieldGuardian 已具备完整的农业视觉巡检、适飞决策、处方闭环、双引擎 AI 副驾驶与桌面端功能，但原代码采用平铺目录 `farmguard/`、多份 `requirements*.txt`、多个顶层入口脚本（`app.py` / `desktop_app.py` / `phone_gateway.py`），缺少统一的工作区边界、安全清理回收区、数据集统一转换管线及自动化架构适应度测试。
- **决策**：
  1. 完整迁移至 `src/fieldguardian/` 布局与 `uv` + `pyproject.toml` + `uv.lock`；
  2. 新增 `common/`、`reset/`、`data/` 三大工程基础设施模块，补齐 VOC / YOLO / COCO / LabelMe 转换器；
  3. 保留原 `farmguard/` 全部 61 个业务模块并整体迁入 `src/fieldguardian/app/`，消除全部相对导入、补齐绝对路径解析，兼容 ONNX 轻量化运行时（`scikit-learn>=1.5,<1.6` 保障现有 v3.0 适飞模型零兼容风险）；
  4. 收敛全部入口到唯一 Click 命令 `fg`（`init`/`runs`/`reset`/`trash`/`data`/`serve`/`desktop`/`agent`/`check`）；
  5. 在 `paths.PROTECTED` 中显式保护 `models`、`templates`、`static`、`data/farmguard.sqlite3` 与 `data/uploads`，防止业务数据库与权重被任何清理命令触碰。
- **后果**：
  - 全量 132 条原有业务回归测试 + 19 条新增架构与工程基线测试均通过 `uv run pytest`，`uv run ruff format --check` 与 `uv run ruff check` 零告警；
  - 后续扩展训练/质检/评估流水线可直接复用 `common`、`data.core` 与 `fg` CLI，无需重写工程底座。
