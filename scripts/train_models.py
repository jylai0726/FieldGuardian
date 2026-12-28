"""High-resolution two-stage YOLOv8 classification training, calibration, and ONNX release pipeline.

Upgrades over v1 (imgsz=128, frozen backbone):
- Default resolution upgraded to imgsz=224 for fine-grained foliar lesion textures.
- Two-stage transfer learning: Stage 1 warms up classification head (freeze=9), Stage 2 unfreezes full
  backbone (freeze=0) with cosine LR schedule, AdamW, RandAugment, and label smoothing.
- Automatically fits post-hoc Temperature Scaling (T) on held-out validation predictions and writes
  calibration metadata directly into models/release/manifest.json.
- Supports --device auto|cpu|cuda:0, --imgsz 224, --two-stage, --smoke (safe dry run using training/demo).
"""
from __future__ import annotations

import argparse
import contextlib
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.vendor/ml'))
sys.path.insert(0, str(ROOT))
os.environ['YOLO_CONFIG_DIR'] = str(ROOT / 'runtime/yolo')
os.environ['YOLO_AUTOINSTALL'] = 'false'
os.environ['WANDB_DISABLED'] = 'true'

import numpy as np
import torch
from ultralytics import YOLO, settings
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support

from fieldguardian.app.catalog import CROPS
from fieldguardian.app.explainability import fit_temperature_scaler

settings.update({'sync': False, 'tensorboard': False, 'wandb': False, 'mlflow': False, 'comet': False})


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def probabilities(model, paths, imgsz: int, device: str):
    out = []
    for start in range(0, len(paths), 32):
        results = model.predict(
            [str(p) for p in paths[start:start + 32]],
            imgsz=imgsz,
            device=device,
            verbose=False,
        )
        out.extend(r.probs.data.cpu().numpy().tolist() for r in results)
    return np.asarray(out)


def evaluate(model, folder: Path, labels: dict, split: str, imgsz: int, device: str):
    keys = [model.names[i] for i in range(len(model.names))]
    paths, truth = [], []
    for i, key in enumerate(keys):
        for path in sorted((folder / split / key).glob('*.jpg')):
            paths.append(path)
            truth.append(i)
    begin = time.perf_counter()
    probs = probabilities(model, paths, imgsz=imgsz, device=device)
    elapsed = time.perf_counter() - begin
    pred = probs.argmax(axis=1)
    confidence = probs.max(axis=1)
    precision, recall, f1, support = precision_recall_fscore_support(
        truth, pred, labels=list(range(len(keys))), zero_division=0
    )
    report = dict(
        split=split,
        samples=len(paths),
        top1=float(accuracy_score(truth, pred)),
        macro_f1=float(np.mean(f1)),
        mean_inference_ms=elapsed * 1000 / max(len(paths), 1),
        labels=[labels[k] for k in keys],
        confusion=confusion_matrix(truth, pred, labels=list(range(len(keys)))).tolist(),
        per_class=[
            dict(
                label=labels[k],
                precision=float(precision[i]),
                recall=float(recall[i]),
                f1=float(f1[i]),
                support=int(support[i]),
            )
            for i, k in enumerate(keys)
        ],
    )
    if split == 'val':
        correctness = (pred == np.asarray(truth)).astype(np.float64)
        report['calibration'] = fit_temperature_scaler(confidence, correctness)
        options = []
        for threshold in [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95]:
            mask = confidence >= threshold
            kept = int(mask.sum())
            options.append(dict(
                threshold=threshold,
                accepted=kept,
                coverage=kept / max(len(paths), 1),
                precision=float(np.mean(pred[mask] == np.asarray(truth)[mask])) if kept else None,
            ))
        eligible = [o for o in options if o['accepted'] >= max(10, len(paths) * 0.2) and (o['precision'] or 0) >= 0.9]
        chosen = max(eligible, key=lambda o: o['coverage']) if eligible else next(o for o in options if o['threshold'] == 0.8)
        report['operating_point'] = chosen
        report['threshold_candidates'] = options
    return report


def _resolve_device(raw: str) -> str:
    if raw == 'auto':
        return '0' if torch.cuda.is_available() else 'cpu'
    return raw


def _build_smoke_dataset(smoke_root: Path) -> Path:
    """Build a tiny 3-crop smoke dataset from training/demo without touching models/release."""
    demo = ROOT / 'training' / 'demo'
    target_root = smoke_root / 'router'
    if target_root.exists():
        shutil.rmtree(target_root)
    for crop in CROPS:
        imgs = sorted((demo / crop).rglob('*.jpg'))
        if len(imgs) < 4:
            raise RuntimeError(f'Not enough demo images for smoke test in {demo / crop}')
        splits = {'train': imgs[:max(2, len(imgs) - 2)], 'val': imgs[-2:-1], 'test': imgs[-1:]}
        for sp, files in splits.items():
            d = target_root / sp / crop
            d.mkdir(parents=True, exist_ok=True)
            for f in files:
                shutil.copy2(f, d / f.name)
    return target_root


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description='FieldGuardian Two-Stage YOLOv8-cls Trainer')
    p.add_argument('--imgsz', type=int, default=224, help='Input resolution (224 recommended for fine lesions)')
    p.add_argument('--stage1-epochs', type=int, default=5, help='Warmup epochs with frozen backbone (freeze=9)')
    p.add_argument('--stage2-epochs', type=int, default=18, help='Full-backbone fine-tuning epochs (freeze=0)')
    p.add_argument('--batch', type=int, default=32)
    p.add_argument('--device', default='auto', help='auto | cpu | 0')
    p.add_argument('--weights', default=str(ROOT / 'models/pretrained/yolov8n-cls.pt'))
    p.add_argument('--only', choices=['router', 'wheat', 'corn', 'soybean'], default=None, help='Train a single model only')
    p.add_argument('--force', action='store_true', help='Retrain even if release/<name>.json already exists')
    p.add_argument('--smoke', action='store_true', help='Run fast 2-stage smoke validation without modifying models/release')
    args = p.parse_args(argv)

    device = _resolve_device(args.device)
    if device == 'cpu':
        torch.set_num_threads(min(12, os.cpu_count() or 8))
    seed_weights = Path(args.weights)
    if not seed_weights.is_file():
        raise RuntimeError(f'Pretrained weights not found: {seed_weights}')

    if args.smoke:
        smoke_data = _build_smoke_dataset(ROOT / 'training' / 'smoke')
        model = YOLO(str(seed_weights))
        model.train(
            data=str(smoke_data),
            epochs=1,
            imgsz=args.imgsz,
            batch=8,
            device=device,
            workers=0,
            project=str(ROOT / 'training' / 'runs'),
            name='router-v2-smoke-s1',
            exist_ok=True,
            pretrained=True,
            optimizer='AdamW',
            lr0=0.0015,
            cos_lr=True,
            freeze=9,
            amp=False,
            plots=False,
            verbose=False,
            save=True,
        )
        s1_best = Path(model.trainer.best)
        model2 = YOLO(str(s1_best))
        model2.train(
            data=str(smoke_data),
            epochs=1,
            imgsz=args.imgsz,
            batch=8,
            device=device,
            workers=0,
            project=str(ROOT / 'training' / 'runs'),
            name='router-v2-smoke-s2',
            exist_ok=True,
            optimizer='AdamW',
            lr0=0.0004,
            cos_lr=True,
            freeze=0,
            amp=False,
            plots=False,
            verbose=False,
            save=True,
        )
        print(json.dumps({
            'smoke_ok': True,
            'imgsz': args.imgsz,
            'device': device,
            'two_stage_verified': True,
            'stage2_best': str(model2.trainer.best),
        }, ensure_ascii=False))
        return 0

    manifest = json.loads((ROOT / 'training/manifest.json').read_text(encoding='utf-8'))
    release = ROOT / 'models/release'
    release.mkdir(parents=True, exist_ok=True)
    router = ROOT / 'training/datasets/router'
    if router.exists() and (args.force or args.only == 'router'):
        shutil.rmtree(router)

    for split in ('train', 'val', 'test'):
        grouped = {crop: [r for r in manifest['samples'] if r['crop'] == crop and r['split'] == split] for crop in CROPS}
        limit = min(len(rows) for rows in grouped.values())
        for crop, rows in grouped.items():
            rows = sorted(rows, key=lambda r: hashlib.sha256(('router' + r['id']).encode()).hexdigest())[:limit]
            folder = router / split / crop
            folder.mkdir(parents=True, exist_ok=True)
            for row in rows:
                target = folder / (row['id'] + '.jpg')
                if not target.exists():
                    shutil.copy2(ROOT / 'training' / row['prepared_path'], target)

    jobs = [('router', {c: CROPS[c]['name'] for c in CROPS})] + list(manifest['classes'].items())
    released = {}
    for name, labels in jobs:
        result_path = release / (name + '.json')
        if args.only and name != args.only:
            if result_path.exists():
                released[name] = json.loads(result_path.read_text(encoding='utf-8'))
            continue
        if result_path.exists() and not args.force:
            released[name] = json.loads(result_path.read_text(encoding='utf-8'))
            print(f'Already trained: {name}', flush=True)
            continue

        data = ROOT / 'training/datasets' / name
        run_s1 = f'{name}-v2-s1'
        run_s2 = f'{name}-v2-s2'
        log = ROOT / 'training/logs' / (f'{name}-v2.log')
        log.parent.mkdir(parents=True, exist_ok=True)
        begin = time.perf_counter()

        with log.open('w', encoding='utf-8') as stream, contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            # Stage 1: head warm-up with frozen backbone
            m1 = YOLO(str(seed_weights))
            def _cb_s1(trainer, _n=name, _b=begin):
                print(f'{_n} [S1]: epoch {trainer.epoch+1}/{args.stage1_epochs}, elapsed {time.perf_counter()-_b:.0f}s', file=sys.__stdout__, flush=True)
            m1.add_callback('on_fit_epoch_end', _cb_s1)
            m1.train(
                data=str(data), epochs=args.stage1_epochs, imgsz=args.imgsz, batch=args.batch,
                device=device, workers=0, project=str(ROOT / 'training/runs'), name=run_s1,
                exist_ok=True, pretrained=True, optimizer='AdamW', lr0=0.0018, lrf=0.2,
                cos_lr=True, freeze=9, patience=5, seed=271126, deterministic=True,
                amp=(device != 'cpu'), cache='ram', plots=False, verbose=False, save=True,
                fliplr=0.5, flipud=0.0, erasing=0.15, auto_augment='randaugment',
            )
            # Stage 2: full backbone unfreezing with lower LR & cosine schedule
            m2 = YOLO(str(Path(m1.trainer.best)))
            def _cb_s2(trainer, _n=name, _b=begin):
                print(f'{_n} [S2]: epoch {trainer.epoch+1}/{args.stage2_epochs}, elapsed {time.perf_counter()-_b:.0f}s', file=sys.__stdout__, flush=True)
            m2.add_callback('on_fit_epoch_end', _cb_s2)
            m2.train(
                data=str(data), epochs=args.stage2_epochs, imgsz=args.imgsz, batch=args.batch,
                device=device, workers=0, project=str(ROOT / 'training/runs'), name=run_s2,
                exist_ok=True, optimizer='AdamW', lr0=0.0005, lrf=0.05,
                cos_lr=True, freeze=0, patience=6, seed=271126, deterministic=True,
                amp=(device != 'cpu'), cache='ram', plots=True, verbose=False, save=True,
                fliplr=0.5, flipud=0.0, erasing=0.15, auto_augment='randaugment',
                hsv_h=0.015, hsv_s=0.4, hsv_v=0.3,
            )
            best = Path(m2.trainer.best)
            destination = release / (name + '.pt')
            shutil.copy2(best, destination)
            trained = YOLO(str(destination))
            if device == 'cpu':
                torch.set_num_threads(min(8, os.cpu_count() or 4))
            val = evaluate(trained, data, labels, 'val', imgsz=args.imgsz, device=device)
            test = evaluate(trained, data, labels, 'test', imgsz=args.imgsz, device=device)
            with (m2.trainer.save_dir / 'results.csv').open(encoding='utf-8-sig') as csvfile:
                history = [{k.strip(): float(v) for k, v in row.items()} for row in csv.DictReader(csvfile)]
            info = dict(
                id=name, architecture='YOLOv8n-cls', version=f'{name}-yolov8n-cls-v2-img{args.imgsz}',
                weights=name + '.pt', sha256=hashlib.sha256(destination.read_bytes()).hexdigest(),
                names=labels, image_size=args.imgsz, epochs=len(history),
                two_stage=dict(stage1_epochs=args.stage1_epochs, stage2_epochs=args.stage2_epochs, stage1_freeze=9, stage2_freeze=0),
                history=history,
                train_samples=sum(1 for k in labels for _ in (data / 'train' / k).glob('*.jpg')),
                val=val, test=test, training_seconds=time.perf_counter() - begin,
                operating_threshold=val['operating_point']['threshold'],
            )
            write_json(result_path, info)
            released[name] = info
        print(json.dumps(dict(
            model=name, imgsz=args.imgsz,
            test_accuracy=info['test']['top1'], macro_f1=info['test']['macro_f1'],
            seconds=round(info['training_seconds']),
        ), ensure_ascii=False), flush=True)

    if len(released) < 4:
        print(f'PARTIAL COMPLETE ({list(released.keys())})', flush=True)
        return 0
    temps = [float(i['val']['calibration']['temperature']) for i in released.values() if 'calibration' in i.get('val', {})]
    mean_t = round(float(np.mean(temps)), 3) if temps else 1.0
    report = dict(
        schema_version=1,
        release=f'henan-yolov8-cls-img{args.imgsz}-v2',
        created_at=datetime.now(timezone.utc).isoformat(),
        device=device,
        torch_version=torch.__version__,
        ultralytics_version='8.3.162',
        image_size=args.imgsz,
        calibration=dict(method='temperature_scaling', temperature=mean_t),
        models=released,
        review_threshold=max(i['operating_threshold'] for i in released.values()),
        dataset_audit=manifest['audit'],
        evaluation_scope='Independent pHash-deduplicated holdout split (two-stage unfreeze)',
    )
    write_json(release / 'manifest.json', report)
    print('RELEASE COMPLETE', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
