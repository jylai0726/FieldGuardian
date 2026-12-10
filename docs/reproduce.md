# 数据和模型复现说明

本包是精简演示版：附60张分类样本、80张业务演示照片、少量上传候选、已发布权重及历史实验记录。完整14971张原始数据和训练用预处理图片未附带；无需重新训练即可完成系统演示。

## 数据口径

小麦9285张、玉米3511张、大豆2175张，共14971张；17种病害加3种健康类，共20类。指纹审查得到12098个内容组，289组跨标签近似内容保守排除；这些分组表示待核查相似内容，不等于人工确认标签错误。

每原始类别选150张，共3000张；训练2100、验证440、测试460。展示候选与上述划分独立，附带80张业务演示图片的真实预测。样本来源和分组见training/manifest.json、fingerprints.json、audit-report.json。补充日期/地点/温度/天气不参与模型输入、划分或成绩计算。

## 复现路径

以下操作仅在补回原完整数据之后执行。当前精简包不能单独重现原3000张实验和460张测试。先将完整20类原始压缩包放回datasets/original，运行python scripts/build_dataset.py重建全量索引，再按原样本清单和指纹记录核对划分。不要用本包60张图片重训后沿用历史指标。

先复制整个项目建立新的实验副本，再在副本中进行以下操作，以免覆盖交付权重和报告。默认训练脚本发现models/release中的单模型报告会跳过已有训练，并不代表重新跑了一次实验。

```powershell
python scripts/prepare_training.py --source datasets/original --catalog datasets/metadata/catalog.sqlite3 --per-class 150
python scripts/evaluate_pipeline.py
```

第二条命令会重写副本models/release的pipeline.json和manifest.json中的链路评估；相同环境下应核对460张测试数量和预测记录，而非要求耗时一致。

需要实际重新训练时，在新副本中将原models/release文件夹改名留存，建立空models/release目录，再执行：

```powershell
python scripts/train_models.py --epochs 24
python scripts/evaluate_pipeline.py
```

本包保留训练脚本、配置、指纹、划分清单和逐轮曲线，省略训练图片及runs内重复权重。训练会使用本地models/pretrained/yolov8n-cls.pt，不要求云服务器；CPU也可运行，耗时与机器相关。--smoke用于排查训练流程，只产生小样本短轮实验，不作为正式指标。不同PyTorch版本和硬件环境的数值可能变化，见models/release/environment.json和requirements-ml.txt。

## 可核验结果

完整链路460张测试准确率78.91%、宏F1为0.7881。独立单模型测试准确率：作物路由98.91%、小麦75.85%、玉米86.96%、大豆81.99%。路由独立测试276张，完整链路作物识别正确率98.26%，二者不是同一测试口径。

训练策略为128像素输入、预训练、冻结前9层、AdamW、批量32、最多24轮、验证集早停。小麦20轮、玉米13轮、大豆22轮、路由19轮。保存训练与验证损失曲线、验证准确率、混淆矩阵和类别Precision/Recall/F1。测试集不用于选择权重或阈值。

源码包仅规范化报告的源目录说明和测试脚本路径，没有重训、改写预测或变更权重。原始权重SHA256可在发布清单中逐个核验。
