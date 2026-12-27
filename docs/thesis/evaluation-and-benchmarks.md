# 农田卫士 (FieldGuardian) 算法评测、消融实验与系统性能压测报告

> 本报告所有指标均为统一单仓 `D:\FieldGuardian` 在本机实测生成的真实数据，未做任何人工美化；所有脚本均可一键复现。

---

## 一、作物路由与病害识别模型评测及概率校准（460 张独立测试集）

复现命令：`python scripts/evaluate_calibration_and_thesis_charts.py`

| 指标项 | 实测结果 | 说明 |
| :--- | :---: | :--- |
| 独立测试样本数 | `460` 张 | 覆盖小麦、玉米、大豆 3 类作物共 20 个细分病害/健康类别 |
| 第一级作物路由准确率 | **98.26%** | `YOLOv8n-cls` 路由器自动分流至对应作物专用模型 |
| 端到端完整链路 Top-1 准确率 | **78.91%** | 路由 + 专用模型串行无提示独立评测 |
| 端到端 Macro-F1 | **0.7881** | 20 类宏平均 F1 |
| 后处理温度缩放最优温度 $T$ | `1.325` | 最小化负对数似然 (NLL) 拟合，已写入 `models/release/manifest.json` 并在推理期生效 |
| 期望校准误差 ECE（校准前 → 校准后） | `0.0386` → **`0.0278`** | **校准误差降低 28.0%** |
| Brier 分数（校准前 → 校准后） | `0.1287` → **`0.1270`** | 概率置信度可靠性进一步提升 |

- 配套论文高清图件：
  - [可靠性校准曲线 reliability_diagram.png](file:///D:/FieldGuardian/docs/benchmarks/reliability_diagram.png)
  - [20 类病害 F1 柱状图 per_class_f1.png](file:///D:/FieldGuardian/docs/benchmarks/per_class_f1.png)
  - [校准原始 JSON calibration_report.json](file:///D:/FieldGuardian/docs/benchmarks/calibration_report.json)
- **可视化可解释性**：`GET /api/photos/<id>/explain.jpg` 对 `YOLOv8n-cls` 末层 `Conv2d` 执行真实 PyTorch 反向梯度加权类激活映射（**Grad-CAM**），支持在照片详情弹窗一键切换原图与热力图叠加。
- **两阶段高分辨率升级管线**：[train_models.py](file:///D:/FieldGuardian/scripts/train_models.py) 已升级为 `imgsz=224` 两阶段解冻微调（`freeze=9` 暖机 → 全层解冻 + Cosine LR + 自动温度校准），[train_lesion_detector.py](file:///D:/FieldGuardian/scripts/train_lesion_detector.py) 支持病斑检测 `YOLOv8-det` 插件训练与 ONNX 导出。

---

## 二、ONNX Runtime 推理加速、OOD 分布外拦截与多骨干算力基准

复现命令：`python scripts/export_models_onnx.py` 与 `python scripts/benchmark_vision_runtime.py`

### 1. 端到端级联推理对比（99 张留出演示图像，Router + Specialist）

| 运行时后端 | 冷启动首帧 (ms) | 平均耗时 (ms) | P95 耗时 (ms) | 预测一致率 | 单模型加速比 | 端到端加速比 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| PyTorch (Ultralytics CPU) | 668.0 | 38.84 | 70.89 | 100.0% | 1.00× | 1.00× |
| **ONNX Runtime (CPUExecutionProvider)** | **356.7** | **19.79** | **31.33** | **97.98%** | **2.04×–2.34×** | **1.96×** |

### 2. 非农田分布外（OOD）样本拒识评估

- 20 张非农田 OOD 样本（噪声、UI 卡片、渐变、纯色）拦截进入人工复核率：**`80.0%`（16/20）**
- 99 张合法农田样本误报 OOD 率：**`4.0%`（4/99）**

### 3. 候选轻量视觉骨干网络 CPU 延迟与参数规模实测（Intel Core i9-13900H，4 线程）

| 骨干架构 | 输入分辨率 | 参数量 (M) | 单帧 CPU 延迟 (ms) |
| :--- | :---: | :---: | :---: |
| **YOLOv8n-cls (ONNX 128)** | 128×128 | **1.44** | **1.65** |
| YOLOv8n-cls (PyTorch 128) | 128×128 | 1.44 | 3.86 |
| MobileNetV3-Small (224) | 224×224 | 2.54 | 22.76 |
| MobileNetV3-Large (224) | 224×224 | 5.48 | 23.77 |
| EfficientNet-B0 (224) | 224×224 | 5.29 | 41.85 |
| ResNet18 (224) | 224×224 | 11.69 | 63.15 |
| ConvNeXt-Tiny (224) | 224×224 | 28.59 | 148.01 |

- 配套论文图表：[运行时加速与多骨干对比图 vision_runtime_comparison.png](file:///D:/FieldGuardian/docs/benchmarks/vision_runtime_comparison.png)

---

## 三、适飞评估 ML 模型六算法对比与特征消融实验（8000 样本，含 5878 条河南真实气象）

复现命令：`python scripts/train_flight_model.py && python scripts/benchmark_flight_ablation.py`

> 数据构成：融合 **Open-Meteo 2025 年 3–10 月郑州逐小时实测气象记录（5,878 条，占比 45%）** 与极端安全边界分层场景（占比 55%），总计 8,000 样本（6,400 训练 / 1,600 独立测试，5 折分层 CV）。

### 1. 六类机器学习算法横向对比

| 算法模型 | 5折 CV Macro-F1 | 测试集准确率 | 测试集 Macro-F1 | 单次推理耗时 (ms) | 训练耗时 (s) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| LogisticRegression (线性基线) | 0.7280 ± 0.0136 | 85.19% | 0.7170 | 0.062 | 0.22 |
| DecisionTree (单树深度 12) | 0.7959 ± 0.0087 | 87.88% | 0.8109 | 0.027 | 0.22 |
| RandomForest (v2.0 120 树) | 0.8453 ± 0.0124 | 90.69% | 0.8437 | 1.738 | 4.36 |
| MLPClassifier (96-48 神经网络) | 0.8572 ± 0.0127 | 92.31% | 0.8754 | 0.059 | 3.50 |
| HistGradientBoosting (GBDT) | 0.8836 ± 0.0052 | 93.50% | 0.8798 | 8.709 | 11.20 |
| **HGB+MLP Ensemble (v3.0 生产)** | **0.8952 ± 0.0031** | **94.19%** | **0.8937** | **7.806** | **14.61** |

> **工程升级收益**：v3.0 软投票集成（`HistGradientBoosting + MLP 96-48`）相较 v2.0 `RandomForest` 测试集准确率提升 **+3.50 个百分点（90.69% → 94.19%）**，Macro-F1 提升 **+5.00 个百分点（0.8437 → 0.8937）**，且跨折标准差收窄至 `±0.0031`。

### 2. 特征组消融实验（HistGradientBoosting 基线）

| 特征配置 | 特征数 | 5折 CV Macro-F1 | 测试集准确率 | 测试集 Macro-F1 | 相对完整特征变化 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **完整 14 维（传感 + 未来2h预报 + 任务）** | 14 | **0.8836 ± 0.0052** | **93.50%** | **0.8798** | 基准 |
| 去除冠层微气候（光照/土壤/露水） | 11 | 0.8607 ± 0.0108 | 93.19% | 0.8752 | -0.0046 |
| 去除未来 2 小时气象预报 | 11 | 0.8516 ± 0.0073 | 91.19% | 0.8477 | -0.0321 |
| 仅保留风速与降雨基线 | 6 | 0.6424 ± 0.0101 | 75.44% | 0.6574 | **-0.2224** |

- 配套论文图表：[六算法对比与消融图 flight_model_comparison.png](file:///D:/FieldGuardian/docs/benchmarks/flight_model_comparison.png)

---

## 四、生产服务器（Waitress WSGI）并发性能与时延压测报告

复现命令：`python scripts/benchmark_load.py`（环境：`Waitress 3.0.2, threads=12` + `SQLite WAL`）

| 接口端点 | 总请求数 | 并发线程 | 实测吞吐 QPS | P50 (ms) | P95 (ms) | P99 (ms) | 错误率 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `GET /api/health/ready` | 240 | 12 | **377.72** | 28.30 | 58.62 | 68.70 | **0.0%** |
| `GET /api/camera/status` | 240 | 12 | **331.42** | 34.27 | 66.22 | 85.19 | **0.0%** |
| `GET /api/registry/models` | 180 | 10 | **270.01** | 32.48 | 63.82 | 97.49 | **0.0%** |
| `GET /api/v2/cockpit` | 120 | 8 | **216.83** | 33.58 | 56.28 | 59.85 | **0.0%** |
| `GET /api/openapi.json` | 120 | 8 | **166.83** | 41.49 | 95.52 | 107.11 | **0.0%** |

---

## 五、企业级自动化质量门禁清单

1. **静态检查**：`ruff check`（Python 语法与未定义变量检查）+ `node --check`（8 个前端模块语法检查）。
2. **自动化单元与集成测试**：`python -m pytest --cov=farmguard`（14 个测试模块覆盖认证、RBAC、审计、迁移、热备份、PDF、Grad-CAM、ONNX 加速、温度校准、OOD 拒识、主动学习导出、摄像头零落盘/平滑/MP4 录像、LLM 降级、24h 闭环、桌面端几何记忆与生命周期）。
3. **浏览器全链路 E2E 回归**：`python scripts/e2e_playwright_check.py`（强制断言 **0 控制台错误、0 未捕获异常、0 CSP 拦截**）。
4. **桌面端原生自检**：`python desktop_app.py --check` + `python desktop_app.py --smoke-test`。
5. **CI 持续集成**：[.github/workflows/ci.yml](file:///D:/FieldGuardian/.github/workflows/ci.yml) 自动执行门禁检查。
