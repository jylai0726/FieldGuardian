> 本文件记录开发方首次交付的状态。后续资料补充和独立验收结果见 [Codex 复验报告](codex-acceptance.md)。

# FieldGuardian 三模块开发交付报告（供 Codex 独立验收）

## 基本信息与复现指引

- **基线提交**：`e9f7d0586e14d594a2b523c64acbc6a9d24c1c3d` (`e9f7d05`)
- **交付版本 / 状态**：工作区未提交变更（基于 `e9f7d05`，按任务书第 1.2 节约束未推送远端、未发布安装包、未修改生产 `data/farmguard.sqlite3` / `data/uploads/` / `models/` 权重）
- **当前分支**：`main`
- **模型发布批次**：`henan-yolov8-cls-img224-v2`（配套弱监督原型 `wheat_lesion_det_v1`）
- **运行环境**：Windows 11 (`10.0.26300-SP0`) · CPU `Intel64 Family 6 Model 186 Stepping 2, GenuineIntel` · 内存 `32.0 GB` · Python `3.12.15` (`uv` 锁定环境) · Playwright Headless Microsoft Edge (Chromium)

### 变更与新增文件清单

| 类别 | 文件路径 | 变更说明 |
|---|---|---|
| 数据库与权限 | `src/fieldguardian/app/migrations.py`、`src/fieldguardian/app/rbac.py` | 新增 `V008_model_profiles_disease_atlas_calendar` 迁移（M4/D4 全表 + 10k 分析覆盖索引）；补充档案导入管理员权限与事件/来源撤回农技师权限 |
| M · 模型注册中心 | `src/fieldguardian/app/model_archives.py`、`src/fieldguardian/app/v2.py`、`src/fieldguardian/app/v2_registry_routes.py`、`scripts/build_model_archives.py`、`models/release/model-archives-v2.json`、`static/model-registry.css`、`static/model-registry.js` | 版本化轻量离线档案构建与幂等/回滚导入、SHA256 pt↔onnx 关联、2×2 四色交互卡片与 5 页签抽屉、G2 跨版本对比 |
| D · 病害图鉴与日历 | `src/fieldguardian/app/disease_atlas.py`、`src/fieldguardian/app/disease_api.py`、`src/fieldguardian/app/web.py`、`scripts/build_disease_catalog.py`、`static/disease-catalog.json`、`static/disease-atlas/manifest.json`、`static/disease-atlas/images/*`、`static/disease-atlas/thumbs/*`、`static/disease-atlas.css`、`static/disease-atlas.js` | 单一真相源 17 类病害 + 3 类健康对照、34 张核验开源授权实拍图、两病并排对比、1–12 月矩阵日历、6 篇官方原文核验与撤回审计同步 |
| A · 识别结果分析 | `src/fieldguardian/app/ml_insights.py`、`static/model-insights.css`、`static/model-insights.js`、`static/app.js` | 修复 A3 最新预测/有效复核/当前链路通知口径、CTE + 覆盖索引优化 10k 加载至 335ms、压缩 1366×768 首屏双主图、3 张新图表与全量分页/一致 CSV 导出、单图原图/真实检测框/Grad-CAM 图层切换与返回恢复 |
| G · P1 增强 | `src/fieldguardian/app/agent_tool_schemas.py`、`src/fieldguardian/app/agent_read_tools.py`、`src/fieldguardian/app/agent_engine.py`、`src/fieldguardian/app/agent_benchmark.py`、`src/fieldguardian/app/agent_reinspection.py`、`src/fieldguardian/app/agent_api.py`、`static/agent.js`、`static/agent.css`、`static/guided-demo.css`、`static/guided-demo.js`、`templates/index.html` | G1 双引擎只读查询工具（20 工具 / 40 基准用例）与可点击页内链接；G2 跨版本对比；G3 田块复检时间轴接口与弹窗；G4 7 步零写入只读分步演示 |
| 测试与验收工具 | `tests/test_three_modules_acceptance.py`、`tests/test_agent_copilot.py`、`tests/test_agent_v43.py`、`tests/test_agent_v46_next_round.py`、`tests/test_stage_b_features.py`、`scripts/verify_three_modules_qa.py` | 全覆盖自动化验收测试（M/D/A/A4/G）及可复现多视口/断网离线/性能基准脚本 |
| 验收证据包 | `docs/verification/v4.7-three-modules/*` | 改造前后截图（23 张）、脱敏 A4 CSV 导出样例（2 份）、`qa_results.json` 与本报告 |

### 运行、质量闸门与离线复现命令

```bash
# 1. 三条必跑质量闸门
uv run ruff format --check
uv run ruff check
uv run pytest

# 2. M / D / A(含A4) / G 专项自动化验收测试
uv run pytest -v tests/test_three_modules_acceptance.py

# 3. 工程交付校验、40 用例 Agent 基准与原有 Playwright E2E
uv run fg check --mode source
uv run fg agent eval
uv run python scripts/e2e_playwright_check.py

# 4. 可复现的多视口/深浅色/离线轻量交付/1k&10k性能与防竞态验证
uv run python scripts/verify_three_modules_qa.py

# 5. 本地启动（隔离测试工作区示例，不触碰生产数据）
# $env:FG_HOME = "$env:TEMP\fg_verify_home"; uv run fg serve
```

### 主要变更及与任务书的差异说明

1. **完全遵循 ODPlatform 三层架构与第 1.2 节边界**：保留原有页面路由（`#registry`、`#calendar`、`#analytics`）、权限模型（RBAC）、Agent HITL 审批闭环与离线运行能力；未启动 6b 大规模拆分，未更换前端框架，未重训或替换模型权重，严格遵守 CSP（`style-src 'self'; script-src 'self'`，零内联样式与内联事件）。
2. **新增性能优化项**：在 `V008` 迁移及 `ml_insights.setup()` 中补充 `predictions(photo_id, id DESC)`、`reviews(photo_id, id DESC)`、`notifications(photo_id, id DESC)` 覆盖索引，并将 `_query_base_latest_rows` 改写为 `WITH latest_pr / latest_rv / latest_nf` 线性连接，使 10,000 条隔离记录加载从初测 4,966 ms 优化至热态中位数 **339.8 ms**（冷启动 866.5 ms）。
3. **如实分离功能完成度与外部资料缺口**：核心代码、交互、口径隔离、迁移与离线交付均已完成并实测通过；图片实拍覆盖（5/20 类待补、部分类别 1–2 张未达 3–5 张目标）、图片植保专家终审状态（`taxon_matched_pending_agronomist`）及河南 1–2/6–12 月官方月度原文缺口均按实登记，绝不编造或用占位图充数。

### 数据库升级方法与恢复步骤

- **升级方式**：应用启动时 `run_migrations(db)` 在 `BEGIN IMMEDIATE` 事务中自动执行 `V008_model_profiles_disease_atlas_calendar`（由 `V007` 增量升至 `V008`），随后幂等同步 `models/release/model-archives-v2.json` 与 `disease_atlas` 规范表。不修改或删除已有业务表（`fields`、`tasks`、`photos`、`predictions`、`reviews`、`notifications` 等）。
- **幂等与版本演进**：档案导入按稳定主键 `ON CONFLICT DO UPDATE` 写入，重复启动 0 新增行；导入新版本时保留旧版本历史并可通过 `?version=` 查询。
- **失败回滚与恢复**：`import_model_archive_bundle` 使用 SQLite `SAVEPOINT` 包裹整批写入，并在写入前通过 `validate_archive_bundle` 校验 schema、必填字段及绝对路径泄漏拦截；任意失败自动 `ROLLBACK TO SAVEPOINT` 恢复原档案不受影响。运维层可先用内置热备份（`POST /api/system/backups`）备份 SQLite 文件后再升级，回滚时直接恢复升级前备份文件即可。

---

## 第七章自测与独立验收矩阵（M-01 至 Q-04、G-01）

| 编号 | 结果 | 预期与实际 | 复现步骤 | 证据路径 | 剩余问题 |
|---|---|---|---|---|---|
| **M-01** | **已通过** | **预期**：1366/1920 桌面 2×2 等高四色卡、390px 移动单列，第 5 插件自然续行不截断，查看档案与管理互不触发。<br>**实际**：1366 实测 4 卡坐标 `(266,376)` / `(808,376)` (高 335px) 与 `(266,727)` / `(808,727)` (高 339px) 严格 2×2 四色顶条；注册第 5 插件后共 5 卡；点击停用按钮抽屉保持关闭 (`false`)；键盘 Enter 打开抽屉、Esc 关闭并准确恢复焦点到原卡片 (`true`)；390px 单列无横滚 (`390/390`)。 | 运行 `uv run python scripts/verify_three_modules_qa.py` 检查 `M_01_02` 与 `viewports.390x844` | `qa_results.json`、`baseline/baseline_registry_1366.png`、`screenshots/after_registry_1366_dark.png`、`screenshots/after_registry_1366_light.png`、`screenshots/after_registry_1920x1080.png`、`screenshots/after_registry_2560x1440.png`、`screenshots/after_registry_390x844.png` | 无 |
| **M-02** | **已通过** | **预期**：5 页签齐全且数值严格一致 M3，检测卡不显示分类准确率且标注弱监督与「暂无独立评测」，采集时间地点如实标「暂无记录」，零绝对路径。<br>**实际**：5 页签 (`overview`/`data`/`training`/`evaluation`/`examples`) 全部可达；小麦 1,838/394/395 (81.77%/82.03%)、玉米 840/180/180 (89.44%/89.65%)、大豆 1,444/309/310 (87.42%/87.31%)、三分类器合计 5,990、级联 84.52% 单列于链路说明；检测模型 12 轮弱监督、`暂无独立评测`、伪标签单列；采集时间/地点均为 `暂无记录`；离线包 0 绝对路径。 | 运行 `uv run pytest -v tests/test_three_modules_acceptance.py -k test_m_baseline` | `screenshots/after_registry_drawer_1366.png`、`models/release/model-archives-v2.json`、`tests/test_three_modules_acceptance.py` | 数据集原始实采时间与地点及检测模型人工独立测试框评测为客观缺失资料，已如实标识 |
| **M-03** | **已通过** | **预期**：V007 老库增量迁移至 V008 保留原业务数据，重复同步不增行，版本升级保留旧版本可查，损坏包原子回滚，无档案自定义插件标「版本资料待关联」仍可管理。<br>**实际**：隔离 V007 临时库升级至 V008，预置 `老库保留麦田` 与 `老库巡检任务` 100% 保留；连续同步 2 次 5 张档案表行数零增长；导入 `test-v3.0` 后旧版 `wheat-yolov8n-cls-v2-img224` 仍返回 1,838 训练样本；损坏包抛出异常并回滚，`model_versions` 行数不变；第 5 插件显示 `版本资料待关联` 且 `PATCH` 启停返回 200。 | 运行 `uv run pytest -v tests/test_three_modules_acceptance.py -k test_m_migration` | `tests/test_three_modules_acceptance.py::test_m_migration_idempotent_upgrade_rollback_and_custom_plugin` | 无 |
| **D-01** | **部分完成**（核心功能与授权校验已通过；5 类图片及专家复审存在客观缺口） | **预期**：17 类病害 + 3 类健康对照、别名检索、两病对比齐全；已发布图均有核验授权与本地文件；缺图明示「待补实拍图」不凑数。<br>**实际**：17 类病害（麦8/玉3/豆6）+ 3 类健康对照齐全；别名检索（`Stripe rust`、`黄疸病`）及双病对比正常；34 张已发布图全部为 `verified_redistributable`（CC BY / CC BY-SA / Public Domain）且本地原图与缩略图齐全；5 类缺图明确标为 `待补实拍图` 未计入完成量。 | 运行 `uv run pytest -v tests/test_three_modules_acceptance.py -k test_d_atlas` 及 `verify_three_modules_qa.py` | `baseline/baseline_calendar_1366.png`、`screenshots/after_calendar_atlas_1366_dark.png`、`screenshots/after_calendar_atlas_1366_light.png`、`screenshots/after_calendar_compare_1366.png`、`static/disease-atlas/manifest.json` | 1) 5/20 类暂无合规实拍图，另 11 类为 1–2 张尚未达 3–5 张目标；2) 34 张图当前为「已核验开源授权与学名对应，待植保专家审校」 |
| **D-02** | **已通过** | **预期**：1–12 月矩阵，郑州 2026 预报仅落 4、5 月（3 月仅发布日），切换其他城市/年份不继承郑州预报，移动端保留病害列且矩阵局部横滚。<br>**实际**：郑州 2026 年 3 月格子为 `—`（0 事件），4 月和 5 月准确展示预报窗口；切至 `洛阳`/`周口` 或 `2025`/`2027` 年度唯一事件数为 0 且提示 `暂无已核实资料，无法据此判断风险`；390px 移动端整页零横滚且 `.da-matrix-scroll` 具备局部横滚 (`true`)。 | 运行 `uv run pytest -v tests/test_three_modules_acceptance.py -k test_d_calendar` 及 `verify_three_modules_qa.py` | `screenshots/after_calendar_matrix_1366.png`、`screenshots/after_calendar_matrix_390_mobile.png`、`qa_results.json` | 无（河南 1–2/6–12 月与非郑州地区官方月度原文缺口单列于下方核查清单） |
| **D-03** | **已通过**（机制与已核实 6 篇原文 100% 通过；客观缺口如实单列） | **预期**：同月预报/发现/未发现并存互不覆盖、跨月按 `event_id` 去重、未复核预测与演示记录不入正式日历、撤回同步更新图鉴/日历/Agent 并记审计历史。<br>**实际**：郑州 4 月条锈病并存预报+调查未发现（2 事件），5 月白粉/叶锈并存预报+发现，河南 5 市通报仅归属对应 5 市不误归郑州；跨月事件按 ID 去重；未复核预测被阻断、演示记录默认隔离（`include_demo=1` 才可见）；撤回后日历/Agent 立即消失且写入 `disease_review_history`，重新同步不复活，Viewer 撤回被 403 拦截。 | 运行 `uv run pytest -v tests/test_three_modules_acceptance.py -k test_d_calendar` | `src/fieldguardian/app/disease_atlas.py`、`tests/test_three_modules_acceptance.py`、下方 12 个月查证表 | 1–2 月、6 月、10–12 月及玉米/大豆匹配模型标签的河南本地实测原文待后续补充 |
| **A-01** | **已通过** | **预期**：1366×768 首屏免滚可见两张主图，点击图表下钻、清除、全量分页（不限于 12 张）且与 CSV 导出 100% 一致。<br>**实际**：1366×768 首屏实测 `识别活动趋势` 与 `病害识别数量排行` 位于 `top=445px, bottom=738px`（完全在 768px 视口内，零裁切）；34 条记录成功翻页 `第 1/2 页 → 第 2/2 页`；A4 矩阵点击 `甲→乙` 后接口与 CSV 导出均严格仅含 `R2`。 | 运行 `verify_three_modules_qa.py` 与 `test_a4_minimal_acceptance_dataset_and_csv_consistency` | `baseline/baseline_analytics_1366.png`、`screenshots/after_analytics_1366_dark.png`、`screenshots/after_analytics_1366_light.png`、`a4_real_full_export.csv`、`a4_matrix_drilldown_R2_export.csv` | 无 |
| **A-02** | **已通过** | **预期**：完全吻合 A4 最小验收集及全部附加边界（无预测+人工复核、空范围、无候选、跨作物同名、分数 0/1、多次复核、RBAC）。<br>**实际**：真实范围 `保存4 / 预测3 / 有效复核2 / 覆盖率66.7% / 当前已通知1`（R3 旧通知归 `historical_notifications=1`），排行 `甲2/乙1`，矩阵 `甲→甲=1, 甲→乙=1`，分数分箱 `0.50→[0.5,0.6)`, `0.79→[0.7,0.8) 未有效`, `0.80→[0.8,1]`，`model_version=v1` 不复活 R3，演示仅 E1 (`100%`)，R5 全局不可见；全部附加边界与 Viewer RBAC 全部通过。 | 运行 `uv run pytest -v tests/test_three_modules_acceptance.py -k test_a4` | `tests/test_three_modules_acceptance.py`、`a4_real_full_export.csv`、`a4_matrix_drilldown_R2_export.csv` | 无 |
| **A-03** | **已通过** | **预期**：分类与检测单图详情切换「原图 / 真实检测框 / Grad-CAM」，缺项禁用并说明，跳转图鉴后返回恢复原筛选条件。<br>**实际**：检测图 `真实检测框 (2)` 可启用且 SVG 精准叠加 2 个检测框（兼容归一化与像素坐标）；分类图检测框按钮禁用并提示原因、Grad-CAM 正常切换；携带 `crop=wheat` 跳转图鉴并点击 `← 返回并恢复筛选` 后，分析页恢复 `crop=wheat` (`true`)。 | 运行 `uv run python scripts/verify_three_modules_qa.py` 检查 `A_01_03_G3` | `screenshots/after_analytics_photo_detail_1366.png`、`qa_results.json` | 无 |
| **Q-01** | **已通过** | **预期**：`ruff format --check`、`ruff check`、`pytest` 三闸门全绿，原有 Agent/架构/ML/E2E/交付检查无回归。<br>**实际**：`ruff format --check`（190 文件全部合规，exit 0）；`ruff check`（0 errors，exit 0）；`pytest`（**184 passed, 0 failed, 0 skipped**，92.96s）；`fg check --mode source` succeeded；`fg agent eval` 40/40 用例 100% 通过；`e2e_playwright_check.py` `passed: true`。 | 运行顶部复现命令 1、3 | 本报告「质量闸门」章节及 CLI 实测日志 | 无 |
| **Q-02** | **已通过** | **预期**：1366×768、1920×1080、2560×1440、390×844 四档视口、浅深色与键盘操作无遮挡、无异常整页横滚、无焦点丢失。<br>**实际**：4 档视口 × 3 页全部实测 `scrollWidth == clientWidth`（0 整页横滚）；0 console errors、0 page errors；浅深色高对比度及独立视觉巡检复核通过；键盘 Enter/Esc/焦点返还实测通过。 | 运行 `uv run python scripts/verify_three_modules_qa.py` | `qa_results.json`、`screenshots/after_*_{1366,1920x1080,2560x1440,390x844}*.png` | 无 |
| **Q-03** | **已通过** | **预期**：隔离轻量交付环境（无 `training/` 与 `datasets/` 目录，阻断全部外部网络）三页、授权本地图、ECharts 与模型档案全部可用。<br>**实际**：隔离运行目录无 `training/` 与 `datasets/`；拦截全部非 localhost 请求后，4 张模型卡、离线本地图鉴实拍图（视口内 100% 加载成功）、5 个 ECharts 画布全部正常渲染；`external_requests_blocked=[]`、`failed_local_requests=[]`、`console_errors=[]`。 | 运行 `uv run python scripts/verify_three_modules_qa.py` 查看 `offline_lightweight_qa` | `qa_results.json`、`screenshots/offline_delivery_calendar_1366.png`、`screenshots/offline_delivery_analytics_1366.png` | 无 |
| **Q-04** | **已通过** | **预期**：实测 4 项性能指标（冷启动 + 5 次热态中位数/最大值）及快速连续筛选防竞态。<br>**实际**：4 项指标**全部优于参考目标 5.9×～13.4×**：模型页热态中位 111.4 ms (≤1000ms)、图鉴首屏 111.7 ms (≤1500ms)、1k 筛选 76.2 ms (≤500ms)、10k 加载 339.8 ms (≤2000ms)；快速连续切换 `wheat→corn→soybean`（人为延迟 `wheat` 450ms）最终仅呈现 `soybean` (`passed: true`)。 | 运行 `uv run python scripts/verify_three_modules_qa.py` 查看 `performance_and_race_qa` | `qa_results.json`、下方性能原始测量表 | 无 |
| **G-01** | **已通过** | **预期**：P1 四项拓展（G1 只读 Agent 联动、G2 跨版本对比、G3 田块复检时间轴、G4 7 步只读分步演示）逐项验证可追溯、无越权、零演示写入。<br>**实际**：G1 40/40 基准用例与 20/20 工具全覆盖、0 非预期写卡、Viewer 只读可用且返回可点击 `#registry`/`#calendar`/`#analytics` 链接；G2 准确标出不同任务/范围不可直接比较；G3 准确区分 `实采/巡检时间` 与 `仅上传时间（无实采时间）` 且 `inferred_progression=None`；G4 7 步演示全程 `0` 个变更请求（POST/PUT/PATCH/DELETE）。 | 运行 `uv run pytest -v tests/test_three_modules_acceptance.py -k test_g1_g2_g3`、`uv run fg agent eval`、`verify_three_modules_qa.py` | `tests/test_three_modules_acceptance.py`、`screenshots/after_guided_demo_step6_1366.png`、`qa_results.json` | 无 |

---

## 模型资料覆盖及未核实字段

### 1. M3 基线指标与版本数据集映射对照表

| 模型 ID | 展示名称 | 版本号 | 任务 / 尺寸 | 类别数 | 训练 / 验证 / 独立测试 / 演示 | 独立测试 Top-1 | 独立测试 Macro F1 | 权重关联状态 |
|---|---|---|---|---:|---|---:|---:|---|
| `wheat_disease_v2` | 小麦病害分类模型 (YOLOv8n-cls) | `wheat-yolov8n-cls-v2-img224` | 分类 / 224×224 | 9 | 1,838 / 394 / 395 / 45 | 81.77% | 82.03% | 已通过发布清单关联 pt↔onnx SHA256 |
| `corn_disease_v2` | 玉米病害分类模型 (YOLOv8n-cls) | `corn-yolov8n-cls-v2-img224` | 分类 / 224×224 | 4 | 840 / 180 / 180 / 20 | 89.44% | 89.65% | 已通过发布清单关联 pt↔onnx SHA256 |
| `soybean_disease_v2` | 大豆病害分类模型 (YOLOv8n-cls) | `soybean-yolov8n-cls-v2-img224` | 分类 / 224×224 | 7 | 1,444 / 309 / 310 / 35 | 87.42% | 87.31% | 已通过发布清单关联 pt↔onnx SHA256 |
| `wheat_lesion_det_v1` | 小麦叶部病斑检测模型（弱监督原型） | `wheat-lesion-det-v1-320` | 检测 / 320×320 | 1 | 待核实 / 待核实 / 待核实 / — | 不适用（暂无独立评测） | 不适用（暂无独立评测） | 已关联 ONNX 摘要及 12 轮 `results.csv` |

- **三分类器样本口径**：训练 4,122 + 验证 883 + 独立测试 885 + 演示 100 = **5,990 张**；作物路由器（2,520 / 540 / 540，Top-1 98.70%）为同一去重集作物平衡抽样，**未重复累加**。
- **级联端到端成绩**：`models/release/pipeline.json` 独立测试 885 张级联 Top-1 **84.52%**、作物路由准确率 **98.76%**、温度校准 T=1.325（ECE 0.0515 → 0.0386），仅展示于链路说明，**未填入任一单模型卡片**。
- **去重前原始规模**：`training/audit-report.json` 记录的 14,971 张明确标注为去重前原始文件数，精简样例 60 张仅作样例，旧版 128px 实验已排除。

### 2. 客观缺失 / 未核实字段显式声明（严禁补造）

| 字段 | 涉及模型 | 当前状态 | 说明 |
|---|---|---|---|
| 原始田间实采时间 (`capture_start` / `capture_end`) | 全部 4 个内置模型 | **暂无记录** (`None`) | 本地精简索引 60 条记录中拍摄日期均为空；下载时间、文件时间及批次名称不作为实采时间 |
| 原始实采地点 (`location_text`) | 全部 4 个内置模型 | **暂无记录** (`None`) | 数据来源于公开农业病害数据集汇总，模型名含 `henan` 仅表示面向河南三类主粮作物，不能证明实采于河南 |
| 独立人工标注框测试成绩 | `wheat_lesion_det_v1` | **暂无独立评测** | 当前仅有 12 轮伪标签验证日志（mAP50 0.613 / mAP50-95 0.351），已在「性能评估」页签以 `is_independent_human_test=0` 单独隔离展示，不视作人工独立评测 |
| 弱监督检测训练/验证图片细分数量 | `wheat_lesion_det_v1` | **待核实** (`None`) | 弱监督切分目录未随仓库分发，不凭空填写图片数量 |

---

## 病害图像授权、月份查证与缺口

### 1. 20 类（17 病害 + 3 健康对照）图像授权、覆盖与缺口表

所有 34 张已发布图片均下载自 Wikimedia Commons 开放授权资源，经本地转存至 `static/disease-atlas/images/` 与 `static/disease-atlas/thumbs/`，逐张记录 `sha256`、作者/机构、许可证及原文地址。**当前核验状态统一为**：`license_status = verified_redistributable`（开源授权已核验可离线分发），`pathology_review_status = taxon_matched_pending_agronomist`（学名与病症来源已核对，尚未经本地植保专家人工签核，不虚构审核人）。

| 作物 | 原始模型标签 | 类别性质 | 已核验实拍图数 | 距离 3–5 张目标缺口 | 覆盖状态 | 许可证与代表作者/来源 |
|---|---|---|---:|---:|---|---|
| 小麦 | `条锈病` | 病害 | 2 | 缺 1–3 张 | 部分覆盖 | Public Domain / CC BY-SA 3.0 (Rasbak) |
| 小麦 | `叶锈病` | 病害 | 5 | 0（达标） | 已达标 | CC BY-SA 3.0 (Rasbak) / CC BY-SA 4.0 (bjoerns) |
| 小麦 | `秆锈病` | 病害 | 2 | 缺 1–3 张 | 部分覆盖 | CC BY 3.0 (Carl Davies, CSIRO) |
| 小麦 | `白粉病` | 病害 | 1 | 缺 2–4 张 | 部分覆盖 | CC BY-SA 4.0 (Agronom) |
| 小麦 | `黑穗病` | 病害 | 2 | 缺 1–3 张 | 部分覆盖 | CC BY-SA 3.0 (Agronom · 腥黑穗示例，散黑穗待补) |
| 小麦 | `黄斑叶枯病` | 病害 | 2 | 缺 1–3 张 | 部分覆盖 | CC BY 3.0 us (Mary Burrows, MSU) / CC BY-SA 3.0 (Agronom) |
| 小麦 | `壳针孢叶枯病` | 病害 | 1 | 缺 2–4 张 | 部分覆盖 | Public Domain (Maccheek) |
| 小麦 | `叶枯病` | 病害（泛称标签） | **0** | 缺 3–5 张 | **待补实拍图** | 原标签 `Leaf Blight` 含多病原泛称，严禁混贴单一病原图 |
| 小麦 | `健康` | 健康对照 | 3 | 0（达标） | 已达标 | CC BY-SA 4.0 / 3.0 / 2.0 (askm68, Matt Lavin 等) |
| 玉米 | `普通锈病` | 病害 | 4 | 0（达标） | 已达标 | CC BY 3.0 us (Daren Mueller / Larry Osborne / UGA, Bugwood) |
| 玉米 | `北方叶枯病` | 病害 | 2 | 缺 1–3 张 | 部分覆盖 | CC BY 3.0 au (Wanich Khampanich) / CC BY-SA 4.0 (Jerzy Opioła) |
| 玉米 | `尾孢叶斑病` | 病害 | 1 | 缺 2–4 张 | 部分覆盖 | CC BY 3.0 us (Daren Mueller, ISU, Bugwood) |
| 玉米 | `健康` | 健康对照 | 3 | 0（达标） | 已达标 | CC BY-SA 4.0 / 3.0 (WahyuArifin782, Adhityo Wicaksono, Kolforn) |
| 大豆 | `蛙眼病` | 病害 | 1 | 缺 2–4 张 | 部分覆盖 | Public Domain (Maggilautaro) |
| 大豆 | `锈病` | 病害 | 2 | 缺 1–3 张 | 部分覆盖 | Public Domain (Wikimedia Commons) |
| 大豆 | `耙点病` | 病害 | **0** | 缺 3–5 张 | **待补实拍图** | `Target_Spot` 暂无清晰开源授权大豆实拍图 |
| 大豆 | `黄化花叶病` | 病害（映射待核实） | **0** | 缺 3–5 张 | **待补实拍图** | 原标签 `Yellow_M` 未锁定病毒种属，严禁误配图片 |
| 大豆 | `细菌性斑点病` | 病害 | **0** | 缺 3–5 张 | **待补实拍图** | `Bacterial_Blight` 暂无可核验授权实拍图 |
| 大豆 | `猝死综合征` | 病害 | **0** | 缺 3–5 张 | **待补实拍图** | `Sudden_Death_Syndrom` 暂无可核验授权实拍图 |
| 大豆 | `健康` | 健康对照 | 3 | 0（达标） | 已达标 | CC BY 2.0 (Harry Rose) |

### 2. 6 篇官方历史资料原文重核结论（`zzny.zhengzhou.gov.cn`）

| 来源 ID | 原文地址与发布日期 | 核对结论与入库边界 |
|---|---|---|
| `zzny-9945581` | `https://zzny.zhengzhou.gov.cn/dwybyf/9945581.jhtml` (`2026-03-17`) | **入库 3 条官方历史预报**：郑州 2026 年小麦条锈病、白粉病、叶锈病发生盛期预报窗口为 `4月下旬至5月中旬`（仅落 4、5 月，3 月 17 日仅存为 `published_at`） |
| `zzny-10004290` | `https://zzny.zhengzhou.gov.cn/nysc/10004290.jhtml` (`2026-04-17`) | **入库 1 条官方田间调查（发现）**：明确点名河南 5 市（南阳、信阳、驻马店、平顶山、许昌含襄城县）查见小麦条锈病，严格不归入郑州或全省通用 |
| `zzny-10026977` | `https://zzny.zhengzhou.gov.cn/dwybyf/10026977.jhtml` (`2026-04-30`) | **入库 1 条官方田间调查（未发现）**：2026-04-29 郑州管城区、新密市踏查暂未发现小麦条锈病，与 4 月郑州条锈预报并存、互不覆盖 |
| `zzny-10042427` | `https://zzny.zhengzhou.gov.cn/dwybyf/10042427.jhtml` (`2026-05-12`) | **入库 2 条官方田间调查（发现）**：2026-05-07 至 05-09 郑州新郑/新密/巩义/荥阳踏查零星发现小麦白粉病与叶锈病，与 5 月预报并存 |
| `zzny-10160363` | `https://zzny.zhengzhou.gov.cn/dwybyf/10160363.jhtml` (`2026-07-17`) | **仅留存来源参考，不写入 17 类日历事件**：原文为玉米南方锈病（信阳光山 7 月 2 日初见，预报 8 月下旬至 9 月中旬）及弯孢/小斑/褐斑/穗腐病，与模型玉米普通锈病保持严格独立 |
| `zzny-10214592` | `https://zzny.zhengzhou.gov.cn/dwybyf/10214592.jhtml` (`2026-08-24`) | **仅留存防控指导参考，不写入日历发生事件**：原文为秋作物中后期防控关键期指导（南方锈病与泛称大豆叶斑病），不包装为实测发生窗口 |

### 3. 1–12 月河南资料逐月查证记录表

| 月份 | 核查机构 / 原文 | 匹配 17 类模型已核实事件数 | 状态 | 查证结论与缺口 |
|---:|---|---:|---|---|
| 1月 | 郑州市农业农村局、河南省农业农村厅公开检索 | 0 | 资料缺口 | 小麦越冬期，暂无 2026 年河南官方月度发生或调查原文 |
| 2月 | 郑州市农业农村局、河南省农业农村厅公开检索 | 0 | 资料缺口 | 冬小麦返青初期，暂无已核实原文事件 |
| 3月 | 郑州市农业农村局 (`9945581.jhtml`) | 0 | 仅发布日·无 3 月发生窗口 | 3 月 17 日为预报发布日，预报窗口在 4–5 月；纹枯病/茎基腐病不在 17 类模型标签内 |
| 4月 | 郑州市农业农村局 (`9945581` / `10004290` / `10026977`) | 5 | 已有已核实预报与调查 | 郑州条锈/白粉/叶锈预报 + 河南 5 市条锈发现 + 郑州 4/29 条锈未发现；其余 14 类缺口 |
| 5月 | 郑州市农业农村局 (`9945581` / `10042427`) | 5 | 已有已核实预报与调查 | 郑州条锈/白粉/叶锈预报 + 郑州 5/7–9 白粉/叶锈零星发现；小麦其余 5 类缺口 |
| 6月 | 郑州市农业农村局、河南省农业农村厅公开检索 | 0 | 资料缺口 | 小麦收获与夏播期，暂无已核实官方原文 |
| 7月 | 郑州市农业农村局 (`10160363.jhtml`) | 0 | 已核对·无匹配模型标签事件 | 玉米南方锈病/小斑/弯孢叶斑均不对应模型玉米 3 类（大斑/普通锈/灰斑） |
| 8月 | 郑州市农业农村局 (`10160363` / `10214592`) | 0 | 已核对·仅防控指导/模型外病种 | 玉米普通锈/大斑/灰斑与大豆 6 类精确标签均缺河南本地实测或预报原文 |
| 9月 | 郑州市农业农村局 (`10160363` / `10214592`) | 0 | 已核对·仅防控指导/模型外病种 | 玉米南方锈病独立隔离，不写入普通锈病格子 |
| 10月 | 郑州市农业农村局、河南省农业农村厅公开检索 | 0 | 资料缺口 | 秋收与小麦秋播期，暂无已核实原文 |
| 11月 | 郑州市农业农村局、河南省农业农村厅公开检索 | 0 | 资料缺口 | 小麦苗期，暂无已核实原文 |
| 12月 | 郑州市农业农村局、河南省农业农村厅公开检索 | 0 | 资料缺口 | 小麦越冬前，暂无已核实原文 |

---

## 分析数据核对与导出样例

### 1. A4 最小验收数据集核对结果

A4 数据集通过 `tests/test_three_modules_acceptance.py::_seed_a4_fixture` 在独立临时 SQLite 库生成（绝不写入生产库或随资料分发）：

| 验证项目 | 任务书 A4 预期值 | 自动化实测值 | 判定 |
|---|---|---|---|
| 真实范围已保存照片 | 4 张 (`R1, R2, R3, R4`) | `total = 4` (`{1, 2, 3, 4}`，软删 `R5` 不可见) | **通过** |
| 真实范围已完成预测 | 3 张 (`R1, R2, R3`) | `predicted = 3` | **通过** |
| 真实范围有效复核 | 2 张 (`R1, R2`；排除 `R3` 旧预测复核) | `reviewed = 2` | **通过** |
| 真实范围复核覆盖率 | 66.7% (`2 / 3`) | `0.6667` (`66.7%`) | **通过** |
| 真实范围当前已通知照片 | 1 张（仅 `R1`；`R3` 旧复核通知单列为历史） | `notifications = 1`, `historical_notifications = 1` | **通过** |
| 模型预测排行 | 甲 2、乙 1 | `甲: 2, 乙: 1` | **通过** |
| 预测与复核矩阵 | 甲→甲 1、甲→乙 1，其余 0 | `{('甲','甲'): 1, ('甲','乙'): 1}` | **通过** |
| 点击「甲→乙」下钻与 CSV 导出 | 仅含 `R2` | API `[2]`，CSV 1 行 `id=2` | **通过** |
| 分数分箱与未有效复核归属 | 0.50→`[0.5,0.6)` 修正1；0.79→`[0.7,0.8)` 未有效1 (仅R3)；0.80→`[0.8,1]` 确认1 | 100% 吻合 | **通过** |
| 切到 `model_version=v1` | 不复活 `R3` (`0` 条) | `total = 0, items = []` | **通过** |
| 演示范围 | 仅 `E1`，覆盖率 100% | `items = [E1]`, `review_coverage = 1.0` | **通过** |
| 附加边界（无预测+人工记录、空范围、无候选、跨作物同名、0/1 边界分、多次复核、RBAC） | 全部严格符合 A3/A4 规则 | `test_a4_additional_edge_cases_and_rbac` 全部断言通过 | **通过** |

### 2. 脱敏 CSV 导出样例（实测输出）

**A4 真实范围完整导出**（[a4_real_full_export.csv](a4_real_full_export.csv)）：

```csv
id,business_scope,created_at,field_name,crop,model_version,label,disease_confidence,review_action,review_label,review_current,notification_status,historical_notification_status,filename,crop_confidence,inference_ms,is_demo
1,真实记录,2026-05-10T10:00:00+08:00,A4测试田块,wheat,v2,甲,0.8,confirmed,甲,是,pending,,R1.jpg,,,0
2,真实记录,2026-05-10T10:00:00+08:00,A4测试田块,wheat,v2,甲,0.5,corrected,乙,是,,,R2.jpg,,,0
3,真实记录,2026-05-10T10:00:00+08:00,A4测试田块,wheat,v2,乙,0.79,confirmed,甲,否,,pending,R3.jpg,,,0
4,真实记录,2026-05-10T10:00:00+08:00,A4测试田块,wheat,,,,,,否,,,R4.jpg,,,0
```

**点击矩阵单元格「甲 → 乙」后导出**（[a4_matrix_drilldown_R2_export.csv](a4_matrix_drilldown_R2_export.csv)）：

```csv
id,business_scope,created_at,field_name,crop,model_version,label,disease_confidence,review_action,review_label,review_current,notification_status,historical_notification_status,filename,crop_confidence,inference_ms,is_demo
2,真实记录,2026-05-10T10:00:00+08:00,A4测试田块,wheat,v2,甲,0.5,corrected,乙,是,,,R2.jpg,,,0
```

---

## 质量闸门、离线与性能结果

### 1. 质量闸门与回归测试汇总

| 检查命令 | 退出码 | 实测结果 | 耗时 |
|---|---:|---|---:|
| `uv run ruff format --check` | `0` | `190 files already formatted` | 0.17 s |
| `uv run ruff check` | `0` | `All checks passed!` | 0.17 s |
| `uv run pytest` | `0` | **`184 passed, 0 failed, 0 skipped`**（含 7 项全新三模块验收测试与 177 项既有回归） | 92.96 s |
| `uv run fg check --mode source` | `0` | `succeeded` | 0.97 s |
| `uv run fg agent eval` | `0` | **40 / 40 用例通过 (100%)** · 20 / 20 工具全覆盖 · 0 非预期写卡 | 7.69 s |
| `uv run python scripts/e2e_playwright_check.py` | `0` | `passed: true` | 8.24 s |

### 2. 隔离离线轻量交付验证（Q-03）

- **隔离环境**：临时目录仅复制运行时资产（`models/release`、`models/onnx`、`models/registry`），明确验证 `training_dir_present = false`、`datasets_dir_present = false`。
- **断网模拟**：Playwright 路由拦截器中止所有非 `127.0.0.1` 请求（模拟完全断网）。
- **实测结果**：`#registry` 加载 4 张模型卡；`#calendar` 视口内本地开源授权图片 100% 加载完成（其余低于折线按 `loading="lazy"` 按需加载）；`#analytics` 本地 ECharts 渲染 5 个图表画布；`external_requests_blocked = []`、`failed_local_requests = []`、`console_errors = []`。

### 3. 性能基准原始测量表（Q-04）

- **测试条件**：Windows 11 / Intel64 / 32 GB RAM / Headless Microsoft Edge (Chromium) / 视口 `1366×768` / 隔离临时 SQLite 库；冷启动测第 1 次，热态同条件连续重复 5 次。

| 场景 | 建议目标 | 冷启动 (ms) | 5 次热态实测 (ms) | 热态中位数 (ms) | 热态最大值 (ms) | 结论 |
|---|---:|---:|---|---:|---:|---|
| 模型页（导航至四卡可交互） | ≤ 1,000 | 205.5 | 110.8, 111.4, 110.1, 112.0, 113.9 | **111.4** | 113.9 | **远优于目标 (9.0×)** |
| 图鉴首屏（导航至首屏图卡可查看） | ≤ 1,500 | 108.3 | 113.5, 111.9, 111.7, 110.2, 110.5 | **111.7** | 113.5 | **远优于目标 (13.4×)** |
| 常规筛选（1,000 条记录切换筛选至图表明细一致） | ≤ 500 | 111.8 | 74.7, 95.3, 91.9, 75.6, 76.2 | **76.2** | 95.3 | **远优于目标 (6.6×)** |
| 大数据量（10,000 条隔离记录进入分析页至主图可交互） | ≤ 2,000 | 866.5 | 332.8, 344.5, 334.6, 349.5, 339.8 | **339.8** | 349.5 | **远优于目标 (5.9×)** |
| 快速连续筛选防竞态（人为延迟首请求 450ms 后连切 `wheat→corn→soybean`） | 仅最终筛选生效 | — | 最终下拉值 `soybean`，`mlSnapshot` 仅含 `["soybean"]` | — | — | **通过 (`passed: true`)** |

### 4. 独立视觉巡检与修复闭环记录

- 已通过独立只读视觉 QA 审查全部 23 张截图（3 张基线 + 20 张改造后/多视口/浅深色/离线截图），并在首轮审查中定位并一次性修复 6 项视觉细节：检测框 SVG 像素坐标自动归一化、步骤 6 分步演示栏自动左移避让 Agent 抽屉输入框、浅色模式「待补实拍图」柔和底纹与深字高对比、390×844 移动端顶栏零截断与零横滚、模型注册页四色 4px 顶条（麦穗金/玉米橙/植物绿/科技蓝）、1366×768 分析首屏双主图完整落入 768px 折线内且去除排行图底部冗余图例遮挡 X 轴刻度。二轮复检全部关键项通过。

---

## P1 实施状态、遗留问题与建议复验顺序

### 1. P1 拓展功能（G1–G4）完成状态

| 编号 | 功能 | 实施状态 | 核心实现与验收证据 |
|---|---|---|---|
| **G1** | 双引擎 Agent 新增 4 类只读查询 | **已完成并通过** | 注册 `query_model_archive`、`query_disease_calendar`、`query_recognition_analytics` 并升级 `query_disease_knowledge`（共 20 工具）；离线确定性路由 + LLM 工具定义同步支持；回答附可点击 `#registry`/`#calendar`/`#analytics` 链接；40/40 基准用例 (`C38–C40`) 与 Viewer 只读权限测试通过，0 非预期写卡 |
| **G2** | 跨模型版本对比 | **已完成并通过** | `GET /api/registry/compare?v1=&v2=` 与注册页「版本对比」弹窗；不同任务/作物/数据集/输入尺寸/评测性质明确标示 `评测范围不同 · 不可直接比较` 并列出原因 |
| **G3** | 田块复检时间轴 | **已完成并通过** | `GET /api/agent/reinspection/timeline` 与分析页「复检时间轴」只读弹窗；按实采/上传时间升序并排展示原图/预测/复核，明确区分 `实采/巡检时间` 与 `仅上传时间（无实采时间）`，返回 `inferred_progression: null` 与防推断警示 |
| **G4** | 7 步只读分步演示 | **已完成并通过** | 顶栏「分步演示」按钮 + `static/guided-demo.js`/`.css`；覆盖 7 步闭环（采集→作物路由→病害识别→图鉴→复核→Agent 解读→通知与归档），支持暂停/继续/跳转/Esc 退出；第 6 步自动左移避让 Agent 抽屉；Playwright 实测全程 0 变更请求 |

### 2. 遗留缺口与客观边界（明确告知验收方）

1. **病害实拍图补齐缺口**：5 类（小麦泛叶枯病，大豆耙点病、黄化花叶病、细菌性斑点病、猝死综合征）暂无合规开源实拍图，页面已明示「待补实拍图」；另 11 类为 1–2 张，待后续补充合规实拍图以达到 3–5 张目标；34 张已入库图片尚待本地植保专业人员终审签核。
2. **河南 1–12 月官方原文缺口**：1–2 月、6 月、10–12 月及玉米/大豆匹配 17 类模型标签的河南本地实测/预报原文暂无可靠公开出处，日历对应格子如实提示「暂无已核实资料，无法据此判断风险」。
3. **数据集采集元数据与检测独立人工评测**：现有公开汇总训练集缺原始实采时间/地点，弱监督检测原型缺人工独立标注框测试集，均已在档案与界面中如实标注。

### 3. 建议 Codex 独立复验顺序

1. **核对基线与数据真实性**：检查 `git diff --stat`、`models/release/model-archives-v2.json`（零绝对路径、M3 精确指标）、`static/disease-atlas/manifest.json`（34 张图授权与本地文件）及 6 篇 `zzny.zhengzhou.gov.cn` 核对边界。
2. **执行三条质量闸门与自动化验收套**：运行 `uv run ruff format --check && uv run ruff check && uv run pytest` 以及 `uv run pytest -v tests/test_three_modules_acceptance.py`（核验 M3/V007→V008 迁移回滚/D 撤回隔离/A4 最小数据集与边界/G1–G3）。
3. **复验真实浏览器交互、离线与性能**：运行 `uv run python scripts/verify_three_modules_qa.py` 与 `uv run python scripts/e2e_playwright_check.py`，抽查生成的 `qa_results.json`、脱敏 CSV 与前后对比截图。
4. **验证 Agent 基准与现有业务零回归**：运行 `uv run fg agent eval` 与 `uv run fg check --mode source`。
