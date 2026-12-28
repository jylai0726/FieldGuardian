# 架构决策记录（ADR）索引

FieldGuardian（农田卫士）自 v4.4.0 起完整继承并落地 ODPlatform 工程规范，以下索引汇总所有生效的工程与业务架构决策。

## 工程基线决策（继承自 ODPlatform 规范 0001–0014）

| 编号 | 决策主题 | 核心落地点 |
| :---: | :--- | :--- |
| ADR 0001 | 使用 `uv` + `pyproject.toml` + `uv.lock` 统一环境管理 | [pyproject.toml](../../pyproject.toml)、移除 `requirements*.txt` |
| ADR 0002 | Python 3.12 + 严格 `ruff` 11 项规则 + `pytest` 质量闸门 | [.python-version](../../.python-version)、[ci.yml](../../.github/workflows/ci.yml) |
| ADR 0003 | 单一 Click CLI 入口 `fg` + `LAZY_COMMANDS` 按需导入 | [src/fieldguardian/cli/app.py](../../src/fieldguardian/cli/app.py) |
| ADR 0004 | 错误分层（`FgError` 退出码 1 vs 程序缺陷堆栈 vs 用法错误 2） | [src/fieldguardian/common/errors.py](../../src/fieldguardian/common/errors.py) |
| ADR 0005 | `fg-workspace.yaml` + `FG_HOME` 工作区唯一定位 | [src/fieldguardian/common/paths.py](../../src/fieldguardian/common/paths.py) |
| ADR 0006 | 三层单向依赖约束与架构适应度测试 | [tests/test_architecture.py](../../tests/test_architecture.py) |
| ADR 0007 | 跨平台安全命名规则与时间前缀运行编号 | [src/fieldguardian/common/naming.py](../../src/fieldguardian/common/naming.py) |
| ADR 0008 | 统一原子文件 I/O、JSONL、BOM CSV、严格 YAML 1.2 | [src/fieldguardian/common/fileio.py](../../src/fieldguardian/common/fileio.py) |
| ADR 0009 | 过程走 stderr 分级彩色日志、结果走 stdout、运行留 `run.log` | [src/fieldguardian/common/logs.py](../../src/fieldguardian/common/logs.py) |
| ADR 0010 | `start_run()` 运行目录与无索引 `runs` 扫描查询 | [src/fieldguardian/common/run.py](../../src/fieldguardian/common/run.py) |
| ADR 0011 | `timer` / `@timed` / `benchmark` 统一性能测量并自动汇入 `run.json` | [src/fieldguardian/common/perf.py](../../src/fieldguardian/common/perf.py) |
| ADR 0012 | `reset` / `trash` 两道防线、dry-run 默认、清单先行与回滚 | [src/fieldguardian/reset/](../../src/fieldguardian/reset/) |
| ADR 0013 | 不可变统一数据表示（绝对像素 + EXIF 显示方向）与配置校验 | [src/fieldguardian/data/core/](../../src/fieldguardian/data/core/) |
| ADR 0014 | 通用装饰器 `Registry` 与插件化多格式读写器（VOC/YOLO/COCO/LabelMe） | [src/fieldguardian/common/registry.py](../../src/fieldguardian/common/registry.py) |

## FieldGuardian 项目演进 ADR

- [0015-route-a-full-business-preservation.md](0015-route-a-full-business-preservation.md)：以方案 A 将原 `farmguard/` 全业务迁入 `fieldguardian.app`，与 `common`/`reset`/`data`/`cli` 融合为统一 `fg` 平台。
