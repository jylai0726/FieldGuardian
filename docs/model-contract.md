# 模型接入协议 v1

基础版默认 `MODEL_ADAPTER=None`。没有权重或尚未通过评估时保持该值，不返回任何模拟预测。网站开发不依赖模型训练。

适配器实现 `farmguard.models.ModelAdapter`，由项目维护者在创建 Flask 应用时注入：

```python
from farmguard.web import create_app
from your_model_service import ReleasedAdapter

app = create_app({"MODEL_ADAPTER": ReleasedAdapter()})
```

`predict(image_path: pathlib.Path, crop_hint: str | None) -> dict` 的输入是已校验的本地原图和可选登记作物。作物键为 `wheat`、`corn`、`soybean`；空值表示先识别作物。未来服务实现负责“作物识别 → 对应病害模型”，登记作物用于校验，冲突不能静默覆盖。未知作物可返回 `null` 或显式未知键，网站转入复核。草稿作物不会调用适配器。

输出结构示意如下，示意数值只说明字段格式，不代表任何真实成绩：

```json
{
  "analysis_status": "completed",
  "crop": "wheat",
  "confidence": 0.9,
  "disease_candidates": [{"label": "白粉病", "confidence": 0.85}],
  "model_version": "crop-router-v1+wheat-v1"
}
```

- `analysis_status` 允许 `completed`、`needs_review`。调用失败应抛出异常，网站保存失败状态并允许重试，不创建无效预测。
- `confidence` 是作物置信度，各候选另有置信度，均为 `[0,1]` 有限数值，不解释为严重度。
- `model_version` 为必填字符串，包含路由与专用模型版本；原始 JSON 完整保存，额外的评估标识可随结果返回。
- 标签以 `farmguard/catalog.py` 为唯一字典，保留原始名称。英文标签必须先经审核映射。未知类别保留原始返回，标记人工复核，不能被归入健康。
- `review_threshold` 为适配器必需属性，必须由实际评估确定，网站没有预设生产阈值。作物或最高病害置信度低于此阈值、登记冲突、未知类别、空候选都转入人工复核。
- 每次有效输出新建预测记录；复核关联当次预测 ID。重新分析后恢复未复核，之前的预测和人工修正均保留。
- 无模型时即便人工登记了病害，预测列表仍为空、分析状态仍为等待模型。人工记录不会训练模型，也不会写成模型输出。

当前调用为同步本地适配接口，适合单机低吞吐试验。接入耗时服务前应由适配器设置请求超时并限制并发；多人和批量生产环境需另加持久队列、身份权限及部署方案。正式接入须提交评估记录，并使用河南无人机实拍图另行验证。



## 已发布的本地分类实验版本（2026-11-27）

已通过 `farmguard.yolo_adapter.YoloCropAdapter` 接入四个真实训练模型，详情见 `docs/model-training-and-integration.md`。标准启动自动加载本地发布清单，照片通过SQLite后台队列处理；无发布清单仍不生成预测。原有同步适配器协议保持兼容，测试注入适配器默认同步执行。额外输出包括 `inference_ms`、`disease_confidence`、`model_family`、`review_reasons` 和使用范围说明。全部业务预测与复核继续独立保存。
