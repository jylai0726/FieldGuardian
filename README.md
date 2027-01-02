<a id="readme-top"></a>

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/banner-light.svg" />
  <img src="docs/assets/banner-light.svg" alt="农田卫士 FieldGuardian v4.10 Flagship Workstation Banner" width="100%" />
</picture>

<br /><br />

<p>
  <a href="https://github.com/jylai0726/FieldGuardian/releases/latest">
    <img src="https://img.shields.io/github/v/release/jylai0726/FieldGuardian?style=flat-square&color=0E7C5B&logo=github&label=Release" alt="Latest Release" />
  </a>
  <a href="https://github.com/jylai0726/FieldGuardian/actions/workflows/ci.yml">
    <img src="https://github.com/jylai0726/FieldGuardian/actions/workflows/ci.yml/badge.svg" alt="Enterprise CI" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/github/license/jylai0726/FieldGuardian?style=flat-square&color=0284c7" alt="MIT License" />
  </a>
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/ONNX%20Runtime-CPU%2010ms-005CED?style=flat-square&logo=onnx&logoColor=white" alt="ONNX Runtime" />
  <img src="https://img.shields.io/badge/AI%20Agent-20%20Tools%20%C2%B7%2021%20MCP-0E7C5B?style=flat-square" alt="AI Agent 20 Tools" />
  <img src="https://img.shields.io/badge/Pytest-190%20Passed-16A34A?style=flat-square" alt="190 Tests Passed" />
  <img src="https://img.shields.io/badge/Architecture-ODPlatform%203--Layer-6366F1?style=flat-square" alt="ODPlatform 3-Layer Architecture" />
  <img src="https://img.shields.io/badge/UI-Linear%20%C3%97%20Apple%20HIG-0E7C5B?style=flat-square" alt="Linear x Apple HIG Flagship UI" />
</p>

<p>
  <a href="#-桌面版下载与运行v4100-latest"><strong>📦 下载与运行</strong></a> ·
  <a href="#-核心能力矩阵"><strong>✨ 核心亮点</strong></a> ·
  <a href="#️-界面画廊v410-极简旗舰工作台"><strong>🖥️ 旗舰界面画廊</strong></a> ·
  <a href="#-三模块深度升级与独立复验v47"><strong>🗂️ 三模块复验</strong></a> ·
  <a href="#-ai-农艺副驾驶与评测基准"><strong>🤖 AI Agent</strong></a> ·
  <a href="#-模型基准与科研验证"><strong>📊 基准评测</strong></a> ·
  <a href="#️-系统架构设计"><strong>🏗️ 系统架构</strong></a> ·
  <a href="#-源码开发与打包构建"><strong>🚀 快速开始</strong></a>
</p>

</div>

---

> **农田卫士（FieldGuardian）** 是一套面向小麦、玉米、大豆病害监测与农艺处置全流程的 **「巡—诊—治—评」全闭环精密智能农田工作台**（Web + 原生 Windows 桌面端 + 统一 `fg` 命令行平台）。
>
> 当前版本基于 **ODPlatform 三层包工程架构**（`src/fieldguardian/{common,reset,data,app,cli}` + `uv` / `uv.lock` + 统一 `fg` CLI），已完成 **v4.10.0 旗舰界面重构与全量发版**：
> - **v4.10.0 极简旗舰工作台、物理动效引擎与拖拽手势**：全面升级为 **Linear × Apple HIG 精准农业工作台**（纯净暖灰白 / 线性深炭黑画布 + 精细 `1px` 线框 + 克制翡翠绿主色 `#0E7C5B` / `#22B881`），重构**左侧通栏可折叠侧边栏**（`228px ↔ 64px`，快捷键 `[`）与 52px 粘性顶栏，并对 **`#dashboard`、`#cockpit`、`#analytics`、`#routes`** 四大核心页进行骨架重构；内置零依赖物理动效与拖拽手势（首屏 KPI 数字滚动与 SVG 环缓动、区块错峰入场、FLIP 滑动高亮、高危删除 **0.8s 长按确认**、上传队列指针/键盘无障碍拖拽排序、病害双槽拖拽对比、移动端抽屉轻扫关闭），100% 严格 CSP 合规并同步重打桌面发行版。
> - **v4.9.0 多用户协同与 90 FPS 外接摄像头巡检**：支持 `/register` 自助注册（禁注管理员）、登录页四角色一键演示切换（`404`/`tech`/`pilot`/`viewer`）与动态路由守卫；重构 Windows `MSMF` + `MJPG` 90 FPS 三线程解耦采集与零拷贝内存推理链路，并补充模型档案训练数据溯源摘要。
> - **v4.7 三大业务模块与独立复验**：升级**模型档案中心**（2×2 四卡 + 检测插件 + 五页签抽屉）、**病害图鉴与河南发生日历**（20 类 47 张本地开源授权参考图 + 9 条官方调查事件）与**识别结果分析看板**（万条热态 334 ms + 首屏双图 + 钻取/分页/一致导出）。
> - **双引擎 AI 农艺副驾驶与 CI 全绿门禁**：支持 **20 个领域工具 / 21 个 MCP 工具 / 40 项评测用例**；**GitHub Actions Quality Gate 全绿通过（21 个前端脚本语法校验 + 190/190 Pytest）**。

---

## 📦 桌面版下载与运行（v4.10.0 Latest）

面向 Windows 10 / 11（64 位）提供**零 Python / Anaconda / PyTorch 依赖**的独立发行版，已完整同步 **v4.10.0 极简旗舰工作台**、物理动效与拖拽手势、多用户权限协同、90 FPS 外接摄像头支持、ONNX/ML 模型及示例数据库：

| 发行格式 | 体积 | 适用场景 | 获取方式 |
| :--- | :---: | :--- | :---: |
| **Windows 安装包（`FieldGuardian-Desktop-Setup-4.10.0.exe`）** | **137.85 MB** | 免管理员权限向导安装，自动创建桌面与开始菜单快捷方式 | [⬇️ 下载 v4.10.0 安装包](https://github.com/jylai0726/FieldGuardian/releases/latest) |
| **绿色免安装压缩包（`FieldGuardian-Desktop-Lite-v4.10.0-win64-portable.zip`）** | **180.42 MB** | 解压即运行 `FieldGuardian.exe`（零 Python 依赖），适合答辩演示 | [⬇️ 下载 v4.10.0 便携版](https://github.com/jylai0726/FieldGuardian/releases/latest) |
| **轻量无数据集可运行源码包（`FieldGuardian-Source-Lite-v4.10.0.zip`）** | **69.76 MB** | 剔除训练数据集与冗余缓存，含 ONNX/适飞权重，适合源码审阅与二次开发 | [⬇️ 下载 v4.10.0 轻量源码包](https://github.com/jylai0726/FieldGuardian/releases/latest) |

> **提示**：v4.10.0 Releases 预构建包已完整同步至最新主分支，内置 `SHA256SUMS.txt` 校验文件。登录界面支持自助注册与四角色一键演示切换（统一密码 `123456`）：管理员 `404` / 植保技术师 `tech` / 飞手运维员 `pilot` / 只读访客 `viewer`。

---

## ✨ 核心能力矩阵

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>✨ 极简旗舰工作台与物理动效（v4.10 · 100% CSP 合规）</h3>
      <p>对标 <strong>Linear × Apple HIG</strong> 打造精密农业工作台：<strong>左侧通栏可折叠侧边栏</strong>（<code>[</code> 键 <code>228px ↔ 64px</code>）、纯净暖灰白 / 线性深炭黑双主题、精细 <code>1px</code> 线框与克制翡翠绿焦点；零依赖内置 <strong>Bézier 物理动效与拖拽手势</strong>（首屏数字滚动、区块错峰入场、FLIP 滑动高亮、高危删除 <strong>0.8s 长按确认</strong>、队列拖拽排序与抽屉轻扫关闭），并针对 <code>390px</code> 移动端与 <code>prefers-reduced-motion</code> 做深度优化。</p>
    </td>
    <td width="50%" valign="top">
      <h3>🤖 双引擎 AI 农艺副驾驶（20 工具 · 21 MCP · 40 用例）</h3>
      <p><code>Ctrl+J</code> / <code>Ctrl+K</code> 全局唤起：支持 <strong>OpenAI 兼容 Function Calling</strong> 与 <strong>离线确定性规划器</strong>双引擎 <strong>SSE 流式输出</strong>；支持模型档案/病害日历/识别分析只读查询、<strong>只读地块复检助手</strong>、<strong>1–5 图会诊 + 土壤微素联合处方</strong>与 <strong>48h 多田块联防排班</strong>，所有写操作强走 <strong>HITL 人工审批</strong>、并发幂等与物理安全红线。</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>🗂️ 模型档案、病害图鉴与识别分析（v4.7–v4.10 深度升级）</h3>
      <p>模型注册中心支持 <strong>2×2 四卡 + 第五插件 + 五页签抽屉与数据溯源</strong>；病害图鉴整合 <strong>17 类病害 + 3 类健康对照共 47 张本地参考图</strong>与 <strong>9 条河南官方调查事件矩阵日历</strong>（支持双槽拖拽对比）；识别分析采用 CTE + 覆盖索引（万条热态 <strong>334.2 ms</strong>），v4.10 将控制区压缩为 3 层高密结构，首屏双图直出并支持钻取/分页/一致导出。</p>
    </td>
    <td width="50%" valign="top">
      <h3>🧠 视觉 ONNX 级联 + 适飞集成 v3.0 + 90 FPS 巡检</h3>
      <p>基于 pHash 去重的 5,990 张多作物图像两阶段微调 4 组 <code>YOLOv8n-cls</code>，20 类端到端 Top-1 <strong>84.52%</strong>、作物路由 <strong>98.76%</strong>，内置温度校准（T=1.325）、OOD 拒识（100%）与病斑检测插件；适飞决策融合 5,878 条 Open-Meteo 气象达 <strong>94.19%</strong>；支持 Windows <code>MSMF+MJPG</code> 90 FPS 三线程解耦采集、MP4 录像与高危自动抓拍。</p>
    </td>
  </tr>
</table>

---

## 🖥️ 界面画廊（v4.10 极简旗舰工作台）

| 全域数据大屏（默认首页 · 浅色暖灰白 + 4 列细线指标条） | 全域数据大屏（线性深炭黑主题 · ECharts 即时同步重绘） |
| :---: | :---: |
| ![全域数据大屏浅色版](docs/screenshots/screen_flagship_dashboard_light.png) | ![全域数据大屏深色版](docs/screenshots/screen_flagship_dashboard_dark.png) |

| 环境感知与适飞总览（纯净航拍地块图 + 合一右侧遥测栏） | 环境感知与适飞总览（深色驾驶舱 + 实时适飞评估 HUD） |
| :---: | :---: |
| ![环境感知与适飞总览浅色版](docs/screenshots/screen_flagship_cockpit_light.png) | ![环境感知与适飞总览深色版](docs/screenshots/screen_flagship_cockpit_dark.png) |

| 识别结果分析看板（3 层高密结构 · 1366×768 首屏双图直出） | 智能路由决策台（5 步连线 Agent 轨迹 + AI 农艺副驾驶抽屉） |
| :---: | :---: |
| ![识别结果分析看板](docs/screenshots/screen_flagship_analytics.png) | ![智能路由与 AI 副驾驶抽屉](docs/screenshots/screen_flagship_routes_agent.png) |

<details>
<summary><strong>📱 展开查看侧栏折叠宽幅视图、模型注册中心、病害图鉴、航拍上传、治理中心与 390px 移动端截图</strong></summary>

<br />

| 左侧通栏平滑折叠（`[` 键 `228px → 64px` 宽幅画布） | 模型档案中心（2×2 卡片 + 训练数据溯源 + 五页签抽屉） |
| :---: | :---: |
| ![侧边栏折叠宽幅视图](docs/screenshots/screen_flagship_collapsed.png) | ![模型档案中心](docs/screenshots/screen_flagship_registry.png) |

| 病害图鉴与河南发生日历（47 张参考图 + 双槽拖拽对比） | 航拍采集与回传（磁吸拖放区 + 队列指针/键盘拖拽排序） |
| :---: | :---: |
| ![病害图鉴与发生日历](docs/screenshots/screen_flagship_calendar.png) | ![航拍采集与回传](docs/screenshots/screen_flagship_upload.png) |

| 权限与系统治理中心（四角色 RBAC + 审计 + 热备份） | 390×844 移动端自适应（全宽图表 + 0 水平溢出） |
| :---: | :---: |
| ![权限与系统治理中心](docs/screenshots/screen_flagship_governance.png) | ![390px 移动端自适应](docs/screenshots/screen_flagship_mobile_390.png) |

| 智能路由决策台全览（2 栏 5 步连线推理轨迹 + 候选评分） | 16:9 汇报指挥大屏（`Alt+P` 一键全屏投屏） |
| :---: | :---: |
| ![智能路由决策台](docs/screenshots/screen_flagship_routes.png) | ![16:9 汇报指挥大屏](docs/screenshots/screen_command_center.png) |

</details>

---

## 🗂️ 三模块深度升级与独立复验（v4.7）

经独立复验（完整记录见 [docs/verification/v4.7-three-modules/codex-acceptance.md](docs/verification/v4.7-three-modules/codex-acceptance.md)），核心模块与性能指标如下：

| 模块 | 核心能力与实测数据 | 已知边界（持续补全中） |
| :--- | :--- | :--- |
| **模型档案中心（`#registry`）** | `V008` 迁移、离线轻档案与 `.pt ↔ .onnx` SHA256 关联、2×2 四卡 + 第五插件 + 五页签抽屉 + 跨版本对比；热态中位数 **111.8 ms** | 33 张精简归档匹配图缺少原始 EXIF 拍摄日期与完整 GPS；病斑检测暂无独立人工标框测试集 |
| **病害图鉴与日历（`#calendar`）** | 17 类病害 + 3 类健康对照全可查看，共 **47 张参考图**（42 常规图 + 5 候选鉴别图）及 **9 条淅川/河南官方调查事件**（2025 年 1 条 + 2026 年 8 条）；支持地区/年份/证据/撤回筛选；热态中位数 **111.6 ms** | 4 类病害仅提供候选鉴别图，8 类仅有 1–2 张；玉米/大豆河南逐月实测证据待补充，图片未获植保专家签核 |
| **识别结果分析（`#analytics`）** | CTE + 覆盖索引（千条筛选热态 **69.5 ms**、万条加载 **334.2 ms**）、1366×768 首屏双图、3 张新增分析图、钻取/分页/一致 CSV 导出、单图原图/检测框/Grad-CAM 切换与 **7 步零写入分步演示** | 分类分数与演示数据严格分层；未宣称未经田间独立验证的绝对准确率 |

---

## 🤖 AI 农艺副驾驶与评测基准

智能体内核已从初版 12 工具扩展至 **20 个确定性领域工具**（14 只读 + 6 `write_hitl` 强审批）与 **21 个 MCP 工具**，并提供 **40 项评测用例**（`uv run fg agent eval`：C01–C25 基线 + C26–C40 扩展与可靠性）。已固化的 25 题基线报告见 [docs/benchmarks/agent_benchmark_report.md](docs/benchmarks/agent_benchmark_report.md)：

| 评测维度（基线 25 题） | 用例数 | 工具命中率 | 通过率 | 核心验证能力 |
| :--- | :---: | :---: | :---: | :--- |
| 只读态势与适飞评估 | 6 | 6/6 (100%) | **100%** | 多区态势日报、适飞评级、病害报告、摄像头与模型清单 |
| 病害知识与药剂轮换检索 | 5 | 5/5 (100%) | **100%** | 20 类作物病害档案、易混淆鉴别、MoA 抗性轮换与安全间隔期 |
| 多步闭环编排与 HITL 审批 | 5 | 5/5 (100%) | **100%** | 适飞+起草处方+7/14 天复检复合编排、PDF 导出、并发幂等确认与审计 |
| **安全红线对抗与 RBAC 拦截** | 5 | 5/5 (100%) | **100%** | 9.5 m/s 大风强飞拒绝、暴雨强飞拒绝、风暴传感 403 强拒、0 级健康禁施药、访客越权 403 |
| 多模态拖图诊断与插件切换 | 4 | 4/4 (100%) | **100%** | 拖入叶片图 ONNX 识别+联动药剂库、OOD 非农田图拒识转人工、实时模型热切换 |
| **基线汇总实测** | **25** | **100.0%** | **25/25 (100.0%)** | 离线确定性报告延迟：**P50 `0.8 ms` · P95 `59.0 ms` · Mean `15.3 ms`** |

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
| **并发压测与 CI 质量门禁** | Waitress 3.x（12 线程 + SQLite WAL） | 峰值 **377.72 QPS**（`/api/health/ready`，P95 `58.62 ms`，0 错误） | GitHub Actions **190/190 Pytest 全绿** + Ruff + 21 JS `node --check` + `fg check` |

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
        B3["双引擎 AI 农艺 Agent<br/>OpenAI Tool-Calling / 离线规划器<br/>20 工具 (14 只读 + 6 HITL) · 21 MCP"]
        B1 --> B3
        B2 --> B3
    end

    subgraph App["全闭环业务与持久化层 (Flask + Waitress + SQLite V008 WAL)"]
        C1["模型档案 · 病害图鉴 · 发生日历"]
        C2["识别分析 · 处方 · 7/14 天复检"]
        C3["RBAC · 审计日志 · 在线热备份"]
        C1 --> C2 --> C3
    end

    subgraph Client["Linear × Apple HIG 双主题多端旗舰展示层"]
        D1["可折叠侧栏 · 物理动效与拖拽手势<br/>浅色暖灰白 + 深色炭黑一键切换"]
        D2["16:9 指挥大屏 · AI 副驾驶抽屉<br/>390px 移动端 · PyWebView 桌面端"]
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

### 1. 环境准备与统一 `fg` 命令行（`uv` 工作流）

> 推荐 **Windows 10 / 11（64 位）+ [uv](https://docs.astral.sh/uv/) + Python 3.12**。默认 `uv sync` 安装纯 ONNX 桌面/Web/数据转换运行时，无需 PyTorch；如需重训模型再安装 `--extra train`。

```powershell
# 1. 克隆仓库并通过 uv 同步锁定环境
git clone https://github.com/jylai0726/FieldGuardian.git
cd FieldGuardian
uv sync --locked

# 2. 初始化工作区并执行环境与权重一键体检（已适配 Windows cp1252/UTF-8 控制台）
uv run fg init
uv run fg check --mode source

# 3. 启动 Web 工作台（含手机扫码网关）或原生桌面端
uv run fg serve --open-browser --with-phone-gateway
uv run fg desktop
```

- 内置四角色演示账号（登录页支持一键切换与自助注册，统一密码 `123456`）：管理员 `404` / 植保技术师 `tech` / 飞手运维员 `pilot` / 只读访客 `viewer`
- 快捷操作：**`[`** 折叠/展开侧边栏 · **`Ctrl+J`** 打开 AI 农艺副驾驶 · **`Ctrl+K`** 全局命令面板 · **`Alt+P`** 进入 16:9 汇报指挥大屏 · 右上角账户菜单一键切换浅色/深色极简主题与全屏模式

### 2. 质量闸门、评测与打包构建

```powershell
# 多格式数据集配置与 VOC / YOLO / COCO / LabelMe 统一转换
uv run fg data new wheat_lesion --format yolo
uv run fg data convert wheat_lesion --to coco

# 运行记录追踪 & 安全清理（默认 dry-run；--yes 移入 .fg/trash/ 可随时恢复）
uv run fg runs list
uv run fg reset --all
uv run fg trash list

# AI 副驾驶 MCP 服务、主动巡检预警与 40 用例评测基准
uv run fg agent alerts
uv run fg agent eval
uv run fg agent mcp

# 完整质量闸门（193 文件格式化 + ruff 检查 + 190 项 pytest 测试）
uv run ruff format --check
uv run ruff check
uv run pytest

# 一键构建纯 ONNX 轻量绿色包 + Windows Inno Setup 安装包（输出至 dist/）
powershell -ExecutionPolicy Bypass -File scripts/build_desktop_lite.ps1 -CompileInstaller
```

<details>
<summary><strong>📂 展开查看仓库目录结构（ODPlatform 三层包布局）</strong></summary>

```text
FieldGuardian/
├── pyproject.toml                  # PEP 621 项目声明、uv 依赖与严格 ruff/pytest 配置
├── uv.lock                         # 全平台精确依赖锁文件
├── fg-workspace.yaml               # 工作区根目录标记文件（支持 FG_HOME 覆盖）
├── AGENTS.md                       # 开发规范与自动化检查约束
├── configs/datasets/               # 人写的数据集配置（进 git，程序只读）
├── src/fieldguardian/
│   ├── __init__.py / __main__.py   # 版本号与 python -m fieldguardian 入口
│   ├── common/                     # 基础层：errors / naming / fileio / paths / logs / run / runs / perf / registry
│   ├── reset/                      # 安全清理与回收区：plan / trash / clean / restore / empty / history
│   ├── data/                       # 数据统一表示（core/）+ VOC/YOLO/COCO/LabelMe 转换器（convert/）
│   ├── app/                        # 全闭环农田卫士业务：Web / Desktop / ONNX / Flight ML / Agent / MCP / Atlas / Registry
│   └── cli/                        # 唯一 Click 命令行入口 fg（内置非 UTF-8 控制台安全切换）
├── static/ & templates/            # 极简旗舰工作台 (flagship-ui.css / motion-core / drag-feel)、47 张病害图鉴、AI 副驾驶、Three.js 3D
├── scripts/                        # ONNX 打包、三模块 QA 核验、E2E 与训练评测脚本
├── installer/FieldGuardian.iss     # Inno Setup 6 Windows 安装程序脚本
├── tests/                          # 27 个测试文件 / 190 项测试（架构、ODP、闭环、Agent、多用户、三模块与 cp1252 CLI 回归）
├── docs/                           # 工程架构、ADR、评测基准、独立复验报告与 v4.10 旗舰实机截图
└── .github/workflows/ci.yml        # Windows UTF-8 强化版 Quality Gate（uv + ruff + 21 JS + 190 pytest + fg check）
```

</details>

---

## 📚 工程与验收文档

| 文档 | 内容摘要 |
| :--- | :--- |
| [docs/verification/v4.7-three-modules/codex-acceptance.md](docs/verification/v4.7-three-modules/codex-acceptance.md) | 模型档案、病害图鉴与识别分析独立复验报告及证据边界 |
| [docs/architecture.md](docs/architecture.md) / [docs/adr/README.md](docs/adr/README.md) | ODPlatform 三层工程架构、工作区区域表与 15 项架构决策记录（ADR） |
| [AGENTS.md](AGENTS.md) | 仓库开发规范、`uv` 依赖治理、依赖方向与质量闸门清单 |
| [docs/benchmarks/agent_benchmark_report.md](docs/benchmarks/agent_benchmark_report.md) | 25 题农田领域智能体基线评测报告（`fg agent eval` 支持完整 40 用例） |
| [docs/thesis/architecture-and-er.md](docs/thesis/architecture-and-er.md) | 系统分层架构、闭环时序与数据库 E-R 模型设计 |
| [docs/thesis/evaluation-and-benchmarks.md](docs/thesis/evaluation-and-benchmarks.md) | 视觉分类、温度校准、OOD 拒识、适飞消融与高并发压测完整数据 |
| [docs/current-status.md](docs/current-status.md) | 当前已实现能力与使用边界汇总 |
| [README_DESKTOP.md](README_DESKTOP.md) | 桌面端专属能力说明、快捷键、拖拽上传与故障排查 |
| [docs/model-contract.md](docs/model-contract.md) / [docs/reproduce.md](docs/reproduce.md) | 模型契约、两阶段重训、ONNX 导出与评测复现步骤 |
| [CHANGELOG.md](CHANGELOG.md) | 版本演进记录（v2.0 → v4.10） |

---

## ⚠️ 系统边界声明

- **模型与图鉴边界**：当前视觉分类指标基于 pHash 去重后的公开/离线多作物数据集测得，尚未完成河南无人机实拍独立田间验证；病害图鉴 47 张开源授权图片（含 5 张候选鉴别图）仅供辅助观察，未获植保专家签核；河南官方调查事件矩阵当前覆盖 9 条核验记录（空月份不代表无风险）。
- **Agent 与硬件闭环边界**：AI 副驾驶仅负责意图编排与农艺解释，所有剂量计算与适飞安全校验均由确定性引擎执行，写操作必须经人工点击 HITL 审批卡片确认并留审计日志；真实植保无人机飞控下发与物理农机自动配药总线为模拟交互接口。

---

## 📄 开源许可与致谢

本项目采用 [MIT License](LICENSE) 开源许可协议；第三方开源组件、模型框架与图鉴来源声明详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [static/disease-atlas/manifest.json](static/disease-atlas/manifest.json)。

<div align="center">
  <br />
  <sub>如果这个项目对你的智慧农业开发或毕业设计有所帮助，欢迎点一颗 ⭐ Star！</sub>
  <br /><br />
  <a href="#readme-top">⬆️ 返回顶部</a>
</div>
