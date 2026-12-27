<a id="readme-top"></a>

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/banner-light.svg" />
  <img src="docs/assets/banner-light.svg" alt="农田卫士 FieldGuardian v4.0 Banner" width="100%" />
</picture>

<br /><br />

<p>
  <a href="https://github.com/jylai0726/FieldGuardian/releases/latest">
    <img src="https://img.shields.io/github/v/release/jylai0726/FieldGuardian?style=flat-square&color=1f883d&logo=github&label=Release" alt="Latest Release" />
  </a>
  <a href="https://github.com/jylai0726/FieldGuardian/actions/workflows/ci.yml">
    <img src="https://github.com/jylai0726/FieldGuardian/actions/workflows/ci.yml/badge.svg" alt="Enterprise CI" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/github/license/jylai0726/FieldGuardian?style=flat-square&color=0284c7" alt="MIT License" />
  </a>
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/ONNX%20Runtime-CPU%2010ms-005CED?style=flat-square&logo=onnx&logoColor=white" alt="ONNX Runtime" />
  <img src="https://img.shields.io/badge/YOLOv8-cls%20%2B%20det-7C3AED?style=flat-square" alt="YOLOv8" />
  <img src="https://img.shields.io/badge/Pytest-114%20Passed-16A34A?style=flat-square&logo=pytest&logoColor=white" alt="114 Tests Passed" />
  <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11%20%7C%20Web-0EA5E9?style=flat-square&logo=windows11&logoColor=white" alt="Windows & Web" />
</p>

<p>
  <a href="#-桌面版一键下载"><strong>📦 桌面版下载</strong></a> ·
  <a href="#-核心能力矩阵"><strong>✨ 核心亮点</strong></a> ·
  <a href="#️-系统界面画廊"><strong>🖥️ 界面预览</strong></a> ·
  <a href="#-模型基准与科研验证"><strong>📊 基准评测</strong></a> ·
  <a href="#️-系统架构设计"><strong>🏗️ 系统架构</strong></a> ·
  <a href="#-源码开发与打包构建"><strong>🚀 快速开始</strong></a> ·
  <a href="#-工程与论文文档"><strong>📚 文档导航</strong></a>
</p>

</div>

---

> **农田卫士（FieldGuardian）** 是一套面向小麦、玉米、大豆病害监测与农艺处置全流程的 **「巡—诊—治—评」全闭环智能农田工作台**（Web + 原生 Windows 桌面端单仓统一架构）。
>
> v4.0 版本全面升级至 **纯 ONNX Runtime 轻量推理 + 224×224 两阶段重训视觉模型 + 温度校准与 OOD 拒识 + 真实气象融合适飞集成模型**，并正式发布 **139.5 MB 免 Python/PyTorch 独立桌面安装包**。

---

## 📦 桌面版一键下载

面向 Windows 10 / 11（64 位）提供**零 Python / Anaconda / PyTorch 依赖**的独立发行版，内置全部视觉与适飞 ONNX/ML 模型及示例数据库，安装或解压后双击即用：

| 发行格式 | 体积 | 适用场景 | 下载入口 |
| :--- | :---: | :--- | :---: |
| **Windows 安装包（推荐）** | **139.54 MB** | 免管理员权限向导安装，自动创建桌面与开始菜单快捷方式 | [⬇️ 下载 Setup-4.0.0.exe](https://github.com/jylai0726/FieldGuardian/releases/download/v4.0.0/FieldGuardian-Desktop-Setup-4.0.0.exe) |
| **绿色免安装压缩包** | **184.54 MB** | 解压即运行 `FieldGuardian.exe`（解压体积 397.69 MB），适合 U 盘与答辩演示 | [⬇️ 下载 Portable-v4.0.zip](https://github.com/jylai0726/FieldGuardian/releases/download/v4.0.0/FieldGuardian-Desktop-Lite-v4.0-win64-portable.zip) |
| **SHA-256 校验清单** | 219 B | 校验安装包文件完整性 | [🔍 查看 SHA256SUMS.txt](https://github.com/jylai0726/FieldGuardian/releases/download/v4.0.0/SHA256SUMS.txt) |

> **开箱说明**：默认本地演示账号 `404` / 密码 `123456`；首次启动自动释放内置示例数据至可写用户目录（`%LOCALAPPDATA%\FieldGuardian`），不污染安装目录。查看完整发布说明请前往 [GitHub Releases v4.0.0](https://github.com/jylai0726/FieldGuardian/releases/tag/v4.0.0)。

---

## ✨ 核心能力矩阵

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>🛰️ 「巡—诊—治—评」8 大全闭环模块</h3>
      <p>打通 <strong>3D 数字孪生流程演示</strong>（支持新旧两版 Three.js 动效一键切换）、气象土壤适飞总览、航拍/手机/摄像头采集、智能路由与人工复核、分级配药工单、模拟喷洒记录与 7/14 天复检防效评估。</p>
    </td>
    <td width="50%" valign="top">
      <h3>🧠 视觉 v2 级联引擎 + ONNX 加速</h3>
      <p>基于 pHash 去重的 5,990 张多作物图像两阶段微调 4 组 <code>YOLOv8n-cls</code>（224×224），20 类端到端 Top-1 达 <strong>84.52%</strong>；内置在线温度缩放校准（T=1.325）、熵阈值 <strong>OOD 拒识</strong>及 <code>YOLOv8n-det</code> 病斑检测插件。</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>🌦️ 无人机适飞集成模型 v3.0</h3>
      <p>「物理安全硬阈值 + <code>HistGradientBoosting + MLP (96-48)</code> 软投票集成」双层决策，融合 5,878 条 Open-Meteo 郑州逐时真实气象观测与 14 维微气候/预报特征，测试准确率 <strong>94.19%</strong>，支持 1 分钟自动同步与土壤微量元素评估。</p>
    </td>
    <td width="50%" valign="top">
      <h3>📹 零拷贝实时巡检与原生桌面端</h3>
      <p>基于 PyWebView（Edge WebView2）与 Waitress 并发服务，支持 <strong>零磁盘 I/O 内存直推</strong>实时摄像头识别、滑动窗口防抖、RTSP/USB 断线指数退避重连、MP4 录像、重度病害自动抓拍、窗口记忆与系统托盘通知。</p>
    </td>
  </tr>
</table>

---

## 🖥️ 系统界面画廊

| 3D 闭环流程演示（支持新旧动效切换） | 环境感知与适飞总览（1min 气象同步 + 土壤评估） |
| :---: | :---: |
| ![3D 闭环流程演示](docs/screenshots/screen_showcase3d.png) | ![环境感知与适飞总览](docs/screenshots/screen_cockpit.png) |

| 航拍采集与零拷贝实时摄像头识别 | 智能路由、温度校准与人工复核 |
| :---: | :---: |
| ![航拍采集与实时摄像头识别](docs/screenshots/screen_camera.png) | ![智能路由与人工复核](docs/screenshots/screen_routes.png) |

| 分级配药工单与 7/14 天闭环复检 | 数据统计、模型中心与闭环分析看板 |
| :---: | :---: |
| ![分级配药与闭环复检](docs/screenshots/screen_closedloop.png) | ![数据与闭环分析看板](docs/screenshots/screen_analytics.png) |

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
| **服务并发压测与质量门禁** | Waitress 3.x（12 线程 + SQLite WAL） | 峰值 **377.72 QPS**（`/api/health/ready`，P95 `58.6 ms`，0 错误） | 自动化回归测试 **114/114 通过**，CI 自动门禁 |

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
        A2["本地航拍图 / 手机扫码上传"]
        A3["Open-Meteo 气象 + 土壤传感"]
    end

    subgraph Core["AI 决策与推理内核 (ONNX Runtime / Sklearn)"]
        B1["作物路由器<br/>YOLOv8n-cls ONNX (98.76%)"]
        B2["病害分类 + 病斑检测插件<br/>温度校准 (T=1.325) + OOD 拒识"]
        B3["适飞决策引擎 v3.0<br/>硬安全规则 + HGB+MLP 软投票"]
        B1 --> B2
    end

    subgraph App["全闭环业务与持久化层 (Flask + Waitress + SQLite WAL)"]
        C1["智能路由与人工复核<br/>主动学习纠偏导出"]
        C2["分级处方与配药工单<br/>7/14 天复检防效闭环"]
        C3["24 张业务表 + 审计日志<br/>OpenAPI / 备份与健康探针"]
        C1 --> C2 --> C3
    end

    subgraph Client["双端展示与分发层"]
        D1["Windows 原生桌面端<br/>PyWebView + 托盘 + 139.5MB 安装包"]
        D2["Web 工作台<br/>Three.js 3D 孪生 + ECharts 看板"]
    end

    A1 --> B1
    A2 --> B1
    A3 --> B3
    B2 --> C1
    B3 --> C2
    C3 --> D1
    C3 --> D2
```

---

## 🚀 源码开发与打包构建

### 1. 环境准备与本地启动

> 推荐 **Windows 10 / 11（64 位）+ Python 3.12**。若仅运行纯 ONNX 桌面/Web 推理，无需安装体积庞大的 PyTorch（安装 `requirements-desktop.txt` 即可）；如需重新训练模型再额外安装 `requirements-ml.txt`。

```powershell
# 1. 克隆仓库并创建虚拟环境
git clone https://github.com/jylai0726/FieldGuardian.git
cd FieldGuardian
py -3.12 -m venv .venv

# 2. 安装轻量运行时依赖（含 ONNX Runtime + PyWebView + Flask + Waitress）
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt

# 3. 执行启动前环境与权重自检（22 项校验）
.\.venv\Scripts\python.exe desktop_app.py --check

# 4. 启动原生桌面应用（或运行 python app.py 启动纯 Web 模式）
.\.venv\Scripts\python.exe desktop_app.py
```

- Web 访问地址：`http://127.0.0.1:5000`（桌面端默认使用内置 Waitress 端口 `15000` 并支持单实例唤醒）
- 默认演示账号：`404` / 密码：`123456`

### 2. 测试验证与一键打包轻量安装包

```powershell
# 运行 114 项全量自动化测试与静态检查
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q

# 一键构建纯 ONNX 轻量绿色包 + Windows Inno Setup 安装包（输出至 dist/）
powershell -ExecutionPolicy Bypass -File scripts/build_desktop_lite.ps1 -CompileInstaller
```

<details>
<summary><strong>📂 展开查看仓库目录结构</strong></summary>

```text
FieldGuardian/
├── desktop_app.py                 # 原生 Windows 桌面端入口（PyWebView + 托盘 + 单实例 + 几何持久化）
├── app.py                         # Flask Web 应用与 Waitress 服务入口
├── phone_gateway.py               # 手机扫码上传网关入口
├── farmguard/                     # 核心后端包
│   ├── onnx_engine.py             # 纯 ONNX Runtime CPU 推理、温度缩放与 OOD 熵拒识引擎
│   ├── flight_ml.py               # HGB + MLP v3.0 无人机适飞集成模型与硬阈值决策
│   ├── camera_service.py          # 零拷贝内存直推摄像头、RTSP 断线退避重连、MP4 录像与抓拍
│   ├── desktop_runtime.py         # 冻结模式可写目录策略、首次启动种子数据释放与 22 项预检
│   ├── active_learning.py         # 人工复核纠偏样本导出与主动学习回流
│   ├── registry.py / router.py    # 多模型插件注册中心与智能路由编排
│   └── closed_loop.py / db.py     # 分级配药处方、7/14 天复检闭环与 SQLite WAL 数据库
├── models/
│   ├── onnx/                      # 已导出 4 组 YOLOv8n-cls ONNX 模型与校准元数据
│   ├── registry/                  # 弱监督 YOLOv8n-det 病斑检测插件（wheat_lesion_det_v1.onnx）
│   ├── flight/                    # 适飞集成模型（flight_suitability.joblib）与评估报告
│   └── release/                   # 对应 PyTorch 权重与训练报告
├── static/ & templates/           # 前端工作台页面、Three.js 新旧 3D 动效、ECharts 看板与桌面桥接
├── scripts/                       # 纯 ONNX 打包脚本（build_desktop_lite.ps1）、训练、导出与压测脚本
├── installer/FieldGuardian.iss    # Inno Setup 6 Windows 安装程序脚本
├── tests/                         # 114 项单元、API、冻结运行与集成回归测试
├── docs/                          # 架构 ER 图、评测基准报告、复现指南与界面截图
└── .github/                       # Enterprise CI 工作流与 Issue/PR 规范模板
```

</details>

---

## 📚 工程与论文文档

| 文档 | 内容摘要 |
| :--- | :--- |
| [docs/thesis/architecture-and-er.md](docs/thesis/architecture-and-er.md) | 系统分层架构、闭环时序与 SQLite 24 表 E-R 模型设计 |
| [docs/thesis/evaluation-and-benchmarks.md](docs/thesis/evaluation-and-benchmarks.md) | 视觉分类、温度校准、OOD 拒识、适飞消融与高并发压测完整论文级数据 |
| [README_DESKTOP.md](README_DESKTOP.md) | 桌面端专属能力说明、快捷键、拖拽上传与故障排查 |
| [docs/model-contract.md](docs/model-contract.md) | 视觉模型、插件接口与适飞评估输入输出契约 |
| [docs/reproduce.md](docs/reproduce.md) | 数据准备、两阶段重训、ONNX 导出与评测复现步骤 |
| [CHANGELOG.md](CHANGELOG.md) | 版本演进记录（v2.0 → v4.0.0） |

---

## ⚠️ 系统边界声明

- **模型精度边界**：当前视觉分类与病斑检测指标基于 pHash 去重后的公开/离线多作物数据集测得，在复杂田间逆光、遮挡或高空航拍场景下，建议结合内置 **OOD 拒识 + 人工复核 + 主动学习导出** 持续微调迭代。
- **硬件闭环边界**：系统已打通图像采集、AI 诊断、适飞决策、处方配药工单、喷洒任务记录与复检评估的**全软件闭环及外接 USB/RTSP 摄像头实时接入**；真实植保无人机飞控指令下发与物理农机自动配药/喷洒总线为模拟交互接口。

---

## 📄 开源许可与致谢

本项目采用 [MIT License](LICENSE) 开源许可协议；第三方开源组件、模型框架与数据来源声明详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

<div align="center">
  <br />
  <sub>如果这个项目对你的智慧农业开发或毕业设计有所帮助，欢迎点一颗 ⭐ Star！</sub>
  <br /><br />
  <a href="#readme-top">⬆️ 返回顶部</a>
</div>
