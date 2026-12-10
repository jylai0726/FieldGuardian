"""Versioned, lazy, CPU-only classifier cascade using trusted local weights."""
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

from PIL import Image, ImageOps, ImageStat
from .catalog import CROPS


def load_report(directory):
    path = Path(directory) / 'manifest.json'
    if not path.is_file(): return None
    result = json.loads(path.read_text(encoding='utf-8'))
    if result.get('schema_version') != 1 or set(result.get('models', {})) != {'router', *CROPS}:
        raise ValueError('模型发布清单不完整')
    for key, model in result['models'].items():
        expected = set(CROPS) if key == 'router' else set(CROPS[key]['labels'])
        actual = set(model.get('names', {})) if key == 'router' else set(model.get('names', {}).values())
        if actual != expected: raise ValueError('模型标签与系统字典不一致')
        name = model.get('weights', '')
        if Path(name).name != name or not name.endswith('.pt'):
            raise ValueError('无效权重路径')
        if not (Path(directory) / name).is_file(): raise ValueError('缺少模型权重')
    return result


class YoloCropAdapter:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.report = load_report(self.directory)
        if self.report is None: raise ValueError('模型尚未发布')
        self.review_threshold = float(self.report['review_threshold'])
        self._models = {}
        self._lock = threading.RLock()

    def _load(self, key):
        if key not in self._models:
            spec = self.report['models'][key]
            path = self.directory / spec['weights']
            if hashlib.sha256(path.read_bytes()).hexdigest() != spec['sha256']:
                raise ValueError('模型权重摘要不匹配')
            root = Path(__file__).resolve().parents[1]
            vendor = root / '.vendor/ml'
            if vendor.is_dir() and str(vendor) not in sys.path:
                sys.path.insert(0, str(vendor))
            os.environ.setdefault('YOLO_CONFIG_DIR', str(root / 'runtime/yolo'))
            os.environ['YOLO_AUTOINSTALL'] = 'false'
            from ultralytics import YOLO, settings
            settings.update({'sync': False, 'wandb': False, 'tensorboard': False,
                             'mlflow': False, 'comet': False})
            import torch
            torch.set_num_threads(4)
            model = YOLO(str(path), task='classify')
            if set(model.names.values()) != set(spec['names']):
                raise ValueError('权重内置标签与发布清单不一致')
            self._models[key] = model
        return self._models[key]

    def predict(self, image_path, crop_hint=None, selected_crop=None):
        begin = time.perf_counter()
        # Ultralytics predictor is stateful. Serialize local calls across workers.
        with self._lock:
            with Image.open(image_path) as original:
                image = ImageOps.exif_transpose(original).convert('RGB')
                image.load()
            low_quality = min(image.size) < 96 or sum(ImageStat.Stat(image.resize((64,64))).stddev) < 12
            router = self._load('router')
            r = router.predict(image, imgsz=self.report['image_size'], device='cpu', verbose=False)[0]
            visual_crop = router.names[r.probs.top1]
            crop = selected_crop if selected_crop in self.report['models'] else visual_crop
            crop_idx = next((i for i, name in router.names.items() if name == crop), r.probs.top1)
            crop_confidence = float(r.probs.data[crop_idx])
            specialist = self._load(crop)
            result = specialist.predict(image, imgsz=self.report['image_size'], device='cpu', verbose=False)[0]
            scores = result.probs.data.cpu().tolist()
            top = sorted(range(len(scores)), key=lambda i:scores[i], reverse=True)[:3]
            candidates = [dict(label=self.report['models'][crop]['names'][specialist.names[i]],
                               confidence=float(scores[i])) for i in top]
            reasons = []
            if low_quality: reasons.append('图片尺寸或内容变化不足，请补拍清晰作物近景')
            if crop_hint and crop_hint != crop: reasons.append('识别作物与登记作物不一致')
            if crop_confidence < self.review_threshold: reasons.append('作物分数低于验证集复核阈值')
            if candidates[0]['confidence'] < self.review_threshold: reasons.append('病害分数低于验证集复核阈值')
            if len(top) > 1 and scores[top[0]]-scores[top[1]] < .1: reasons.append('前两类病害分数接近')
            return dict(analysis_status='needs_review' if reasons else 'completed',crop=crop,
                        confidence=crop_confidence,crop_confidence=crop_confidence,
                        disease_confidence=candidates[0]['confidence'],disease_candidates=candidates,
                        model_version=self.report['release']+':'+crop,
                        model_family='YOLOv8n-cls',inference_ms=round((time.perf_counter()-begin)*1000,2),
                        review_reasons=reasons,image_quality='needs_review' if low_quality else 'unchecked',
                        score_note='模型分数未经概率校准，不表示病情严重程度',
                        model_scope='现有数据集小样本实验，河南无人机实拍泛化尚待验证')

    def probe(self, image_path):
        with self._lock, Image.open(image_path) as original:
            image = ImageOps.exif_transpose(original).convert('RGB')
            image.load()
            router = self._load('router')
            result = router.predict(image, imgsz=self.report['image_size'], device='cpu', verbose=False)[0]
            return {name: round(float(result.probs.data[i]), 4) for i, name in router.names.items()}
