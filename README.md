# 农田卫士 FieldGuardian

面向小麦、玉米、大豆病害监测与处置全流程的 **「巡—诊—治—评」闭环智能农田工作台**（Flask + SQLite + Three.js + ECharts + YOLOv8n-cls + scikit-learn + OpenCV / `frame_source`）。

> 本仓库为 **农田卫士 v2 全闭环可运行源码**，支持本地一键启动、3D 闭环流程演示、气象与土壤适飞评估、本地/手机/外接摄像头实时采样与识别、智能路由与人工复核、分级配药与闭环复检全流程。

---

## 核心特性

### 1. 「巡—诊—治—评」全闭环 8 大工作台模块
- **系统工作流程（3D）**：基于 Three.js 构建的农田巡检与闭环处置 3D 动效演示，支持新旧动效视角切换与全流程节点联动。
- **环境感知与适飞总览**：实时监测近地风速、阵风峰值、降水、光照、能见度、冠层温湿度与叶面露水，并支持 **1 分钟自动同步天气变化** 与 **土壤种类 / pH / 氮・锌・硼・铁微量元素** 综合评估。采用「物理安全硬阈值 + `RandomForestClassifier`（`flight-rf-v2.0`）」双层适飞决策模型。
- **航拍采集与回传**：支持本地批量上传、手机扫码上传、基地回传演示，以及 **外接 USB 摄像头 / 本地演示视频源（`frame_source`）** 实时画面预览、抓拍与定时自动识别。
- **智能路由与复核**：自动识别作物类型（小麦 / 玉米 / 大豆）并路由至对应病害分类模型，支持置信度分流与人工复核确认。
- **分级配药与闭环复检**：结合识别病害、病斑严重度分级引擎、药剂知识库与处方引擎生成配药工单、模拟喷洒作业记录，并安排 7 天 / 14 天闭环复检与防效评估。
- **模型注册中心 / 病害知识档案 / 数据与闭环分析**：展示已发布模型版本、训练评估曲线、病害图谱与全链路闭环统计看板。

---

## 系统界面预览

| 3D 闭环流程演示 | 环境感知与适飞总览（含土壤与 1min 自动同步） |
| :---: | :---: |
| ![3D 闭环流程演示](docs/screenshots/screen_showcase3d.png) | ![环境感知与适飞总览](docs/screenshots/screen_cockpit.png) |

| 航拍采集与实时摄像头识别 | 智能路由与人工复核 |
| :---: | :---: |
| ![航拍采集与实时摄像头识别](docs/screenshots/screen_camera.png) | ![智能路由与人工复核](docs/screenshots/screen_routes.png) |

| 分级配药与闭环复检 | 数据与闭环分析看板 |
| :---: | :---: |
| ![分级配药与闭环复检](docs/screenshots/screen_closedloop.png) | ![数据与闭环分析看板](docs/screenshots/screen_analytics.png) |

### 2. 技术栈
- **后端框架**：Python 3.12 + Flask（`Flask>=3.0.3,<4`）+ SQLite（24 张核心业务与闭环表）
- **视觉与机器学习**：Ultralytics YOLOv8n-cls（`ultralytics==8.3.162`）、PyTorch、scikit-learn（RandomForest）、OpenCV、Pillow
- **前端可视化**：原生 HTML/CSS/JS + Three.js + ECharts
- **实时视频接入**：`frame_source` + OpenCV 摄像头/本地样本流采集服务

---

## 快速开始

### 环境要求
- Windows 10 / 11（64 位）推荐 **Python 3.12**
- 完整安装 PyTorch 与 Ultralytics 等依赖建议预留 **5 GB 以上**磁盘空间（无 GPU 也可 CPU 运行）

### 安装与启动

```powershell
# 1. 创建并激活虚拟环境
py -3.12 -m venv .venv

# 2. 安装基础与机器学习依赖
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-ml.txt

# 3. 执行交付自检（校验权重、环境与配置）
.\.venv\Scripts\python.exe scripts/delivery_check.py

# 4. 启动服务（或直接双击根目录「一键启动.bat」）
.\一键启动.bat
```

- 默认访问地址：`http://127.0.0.1:5000`
- 本地隔离演示账号：`404` / 密码：`123456`（仅用于本地演示环境，服务默认监听本机）
- 停止服务：运行 `.\stop-system.ps1` 或在启动终端按 `Ctrl+C`

> 注：首次运行会在本地自动生成隔离 `data/` 目录与会话密钥，不会覆盖源码文件。可在界面内切换「模拟资料」体验预置地块、任务、传感、处方与复检闭环数据。

---

## 仓库目录结构

```text
FieldGuardian/
├── app.py                      # Flask 应用主入口
├── phone_gateway.py            # 手机端上传网关入口
├── farmguard/                  # 核心后端模块（路由、数据库、ML推理、适飞评估、摄像头、处方与闭环）
├── models/
│   ├── release/                # 已发布作物路由与小麦/玉米/大豆病害分类权重（.pt）及评估报告
│   ├── flight/                 # 适飞评估 RandomForest 模型（flight_suitability.joblib）与报告
│   └── pretrained/             # 预训练基础权重（yolov8n-cls.pt）
├── static/ & templates/        # 前端工作台页面、3D 动效与交互脚本
├── scripts/                    # 交付自检、数据准备、模型训练与浏览器回归脚本
├── tests/                      # 单元与集成测试套件
├── training/                   # 历史训练划分记录、逐轮指标与演示样本
├── docs/                       # 本地运行、模型契约、复现说明与验收记录
├── 一键启动.bat / start.ps1    # Windows 一键启动与停止脚本
└── requirements*.txt           # 基础、ML 与测试依赖清单
```

---

## 模型与实验口径说明

1. **作物与病害分类模型（YOLOv8n-cls）**
   - 训练与独立测试集：3,000 张图片（训练 2,100 / 验证 440 / 测试 460）。
   - 完整「作物路由 + 病害分类」端到端链路测试准确率 **78.91%**，宏平均 F1 为 **0.7881**。
   - **边界说明**：当前 YOLOv8n-cls 输出作物与病害分类候选，该精度基于公开/离线整理数据集测得，不直接等同于复杂田间无人机航拍实测精度。
2. **适飞评估模型（`flight-rf-v2.0`）**
   - 算法：`RandomForestClassifier`（120 trees, balanced），基于 **6,000** 条仿真/综合气象与环境样本训练（4,800 训练 / 1,200 测试），5 折交叉验证宏平均 F1 为 **0.8383 ± 0.0063**，测试集准确率 **90.08%**，测试集宏平均 F1 为 **0.8622**；叠加上层硬安全规则与土壤因子评估。
3. **系统边界**
   - 本系统已打通图像采集、AI 识别、人工复核、气象土壤适飞评估、处方生成、配药工单、喷洒任务与闭环复检的 **软件全闭环与本地模拟硬件交互**；真实无人机飞控下发与物理农机自动配药/喷洒执行尚未接入真实硬件总线。

---

## 测试与验证

```powershell
# 安装开发与测试依赖
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# 运行全量自动化测试
.\.venv\Scripts\python.exe -m pytest -q

# 运行交付环境自检
.\.venv\Scripts\python.exe scripts/delivery_check.py
```

---

## 许可与致谢

第三方组件与数据来源声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。更多本地运行与复现细节请参阅 [docs/local-run.md](docs/local-run.md) 与 [docs/reproduce.md](docs/reproduce.md)。
