# 适飞评估模型五算法横向对比与特征消融实验报告

- 样本总量：`6000`（训练 `4800` / 独立测试 `1200`，5 折分层交叉验证）

## 1. 五算法性能对比

| 算法模型 | 5折 CV Macro-F1 | 测试集准确率 | 测试集 Macro-F1 | 单次推理耗时 (ms) | 训练耗时 (s) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| LogisticRegression (Linear) | 0.7867 ± 0.0095 | 86.00% | 0.7902 | 0.068 | 0.12 |
| DecisionTree (Depth=12) | 0.8209 ± 0.0073 | 88.58% | 0.8401 | 0.028 | 0.17 |
| RandomForest (Production 120T) | 0.8408 ± 0.0058 | 90.17% | 0.8625 | 1.739 | 3.38 |
| HistGradientBoosting (GBDT) | 0.8752 ± 0.0156 | 94.17% | 0.9089 | 8.263 | 8.98 |
| MLPClassifier (64-32 Neural) | 0.8857 ± 0.0162 | 93.58% | 0.9032 | 0.082 | 8.11 |

## 2. 特征组消融实验（RandomForest 基线）

| 特征配置 | 特征数 | 5折 CV Macro-F1 | 测试集准确率 | 测试集 Macro-F1 |
| :--- | :---: | :---: | :---: | :---: |
| Full 14 Features (Sensors + Forecast + Mission) | 14 | 0.8408 ± 0.0058 | 90.17% | 0.8625 |
| w/o 2h Forecast (11 Features) | 11 | 0.8380 ± 0.0133 | 89.50% | 0.8513 |
| w/o Canopy Microclimate (11 Features) | 11 | 0.8567 ± 0.0069 | 90.42% | 0.8630 |
| Wind & Rain Only Baseline (6 Features) | 6 | 0.7409 ± 0.0119 | 80.50% | 0.7597 |
