"""真实预测适配器协议。默认 None，不包含模拟预测器。"""

import math
from pathlib import Path
from typing import Protocol

from fieldguardian.app.catalog import CROPS


class ModelAdapter(Protocol):
    # 只有独立评估后才能设置；基础版没有默认阈值。
    review_threshold: float

    def predict(self, image_path: Path, crop_hint: str | None) -> dict:
        """返回 docs/model-contract.md 中的结果；应先识别作物再路由专用模型。"""
        ...


def validate_prediction(result, threshold, registered_crop):
    if not isinstance(result, dict):
        raise ValueError("模型结果必须为对象")
    if (
        not isinstance(threshold, (int, float))
        or isinstance(threshold, bool)
        or not 0 <= threshold <= 1
    ):
        raise ValueError("请先配置经评估的人工复核阈值")
    if result.get("analysis_status") not in ("completed", "needs_review"):
        raise ValueError("模型返回了不支持的分析状态")
    version = result.get("model_version")
    if not isinstance(version, str) or not version.strip() or len(version) > 200:
        raise ValueError("模型结果缺少有效版本")
    confidence = result.get("confidence")

    def valid_conf(value):
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and 0 <= value <= 1
        )

    if not valid_conf(confidence):
        raise ValueError("置信度应为 0 到 1 的有限数值")
    crop = result.get("crop")
    if crop is not None and (not isinstance(crop, str) or len(crop) > 100):
        raise ValueError("作物类别格式错误")
    candidates = result.get("disease_candidates")
    if not isinstance(candidates, list) or len(candidates) > 100:
        raise ValueError("模型必须返回病害候选列表")
    reasons = []
    if crop not in CROPS:
        reasons.append("未知作物")
    if registered_crop and registered_crop != crop:
        reasons.append("与登记作物冲突")
    if confidence < threshold:
        reasons.append("作物置信度低于评估阈值")
    if not candidates:
        reasons.append("未提供病害候选")
    for candidate in candidates:
        if (
            not isinstance(candidate, dict)
            or not isinstance(candidate.get("label"), str)
            or not valid_conf(candidate.get("confidence"))
        ):
            raise ValueError("病害候选必须包含类别及有效置信度")
        if candidate["label"] not in CROPS.get(crop, {}).get("labels", []):
            reasons.append("未知病害类别")
    if candidates and max(item["confidence"] for item in candidates) < threshold:
        reasons.append("病害置信度低于评估阈值")
    if result["analysis_status"] == "needs_review":
        reasons.append("模型要求人工复核")
    return "；".join(dict.fromkeys(reasons))
