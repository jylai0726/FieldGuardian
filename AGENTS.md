# FieldGuardian（农田卫士）开发规范（遵循 ODPlatform 工程架构）

> 本文件面向所有协作者与 AI 编程助手。每一条规则均有对应的自动化检查（`ruff`、`pytest` 架构适应度测试或代码评审）。

## 1. 环境与依赖（ADR 0001 / 0002）

1. **统一使用 `uv` 与 `pyproject.toml` + `uv.lock`**，严禁再使用 `requirements*.txt` 或直接 `pip install`。
2. 新增/移除依赖一律通过 `uv add` / `uv remove`；运行一切脚本与命令一律通过 `uv run ...`。
3. 默认 `uv sync` 安装轻量 ONNX/Web/Desktop 核心运行时；重型 PyTorch/Ultralytics 训练依赖隔离在 `[project.optional-dependencies].train` 中。

## 2. 包布局与依赖方向（ADR 0005 / 0006）

```
src/fieldguardian/
├── __init__.py          # 版本号 __version__
├── __main__.py          # python -m fieldguardian 入口
├── common/              # 基础层：错误、命名、原子读写、工作区路径、日志、运行记录、计时、注册表
├── reset/               # 功能模块：安全清理（dry-run 默认）、清单先行回收区、回滚与非覆盖恢复
├── data/                # 功能模块：core（统一表示/EXIF/清单/配置）+ convert（VOC/YOLO/COCO/LabelMe）
├── app/                 # 功能模块：Web 工作台、桌面端、视觉 ONNX、适飞 ML、双引擎 AI Agent 与 MCP
└── cli/                 # 命令行最外层：唯一入口 fg（Click 按需导入子命令）
```

4. **依赖方向严格单向**：`fieldguardian.cli` → 功能模块（`reset` / `data` / `app`）→ 基础层（`fieldguardian.common`）。
5. **一律使用绝对导入**（`ruff` `TID252` 强制），严禁相对导入。
6. `fieldguardian.common` 只能依赖根包 `fieldguardian` 和 `fieldguardian.common.*`；功能模块严禁导入 `fieldguardian.cli.*`；`data.core` 严禁依赖 `data` 子包，`data` 子包只能依赖 `data.core` 和 `common`。以上全部由 `tests/test_architecture.py` 自动验收。

## 3. 工作区边界与安全清理（ADR 0005 / 0012）

7. **工作区唯一事实来源**：`src/fieldguardian/common/paths.py` 的 `AREAS` 与 `PROTECTED`。定位顺序：`FG_HOME` 环境变量 → 从代码位置逐级向上查找 `fg-workspace.yaml`。
8. 任何新增可清理生成区必须同时登记在 `paths.AREAS` 并以 `/<area>/` 写入 `.gitignore`（不能写裸 `data/`，否则会误忽略 `src/fieldguardian/data/`）。
9. **受保护资产绝对禁删**：`fg-workspace.yaml`、`.fg`、`configs`、`data/raw`、`models`、`templates`、`static`、`data/farmguard.sqlite3`、`data/uploads` 以及 `.git`。
10. 清理操作默认 dry-run，加 `--yes` 才移入 `.fg/trash/`（清单先行 + 中途异常/Ctrl+C 自动回滚）；恢复绝不覆盖原位置已有同名文件；所有清理/恢复/清空追加记录到 `.fg/history.jsonl`。

## 4. 文件读写、日志、错误、运行与性能（ADR 0004 / 0007–0011）

11. **两类错误分离**：用户可处理的错误抛 `FgError` 子类（含 `message` 与 `hint`，CLI 退出码 `1`）；程序缺陷保留原始异常与完整堆栈；命令用法错误退出码 `2`；Ctrl+C 退出码 `130`。
12. **禁止 `print()`**（`ruff` `T20` 强制）：过程信息用 `logging.getLogger(__name__)` 输出到 stderr；命令结果仅在 `cli/` 层用 `click.echo()` 输出到 stdout。
13. **路径一律用 `pathlib.Path`**（`ruff` `PTH` 强制），禁止 `os.path` 与 `os.replace`。
14. **落盘走 `common/fileio.py`**：整份 JSON/YAML 走原子写入；不断增长的记录走 `append_jsonl`；CSV 带 UTF-8 BOM；YAML 严格按 1.2 规则且禁止重复键。
15. **批处理与评测走 `start_run()`**：自动在 `runs/<数据集|_workspace>/<阶段>/<运行编号>/` 生成 `run.json`、`run.log`、`config.yaml` 与 `perf.jsonl`。

## 5. 可扩展性与数据表示（ADR 0013 / 0014）

16. 新增数据格式只新增一个读取器/写出器文件并用 `@READERS.register` / `@WRITERS.register` 登记，禁止修改分发流程写 `if/elif`。
17. 所有标注先转为绝对像素显示方向（EXIF 校正后，保留 2 位小数）的不可变 `Sample` / `Obj` / `Box` 统一表示。

## 6. 提交前质量闸门

每次改动提交前必须全部通过：

```bash
uv run ruff format --check
uv run ruff check
uv run pytest
```

提交信息采用约定式中文格式：`类型(范围): 说明`（如 `refactor(arch): 迁移至 ODPlatform 三层包架构与 fg CLI`）。
