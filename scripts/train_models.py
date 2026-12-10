"""CPU-sized real YOLOv8 classification training, evaluation and release manifest."""
import argparse
from collections import Counter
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
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support, accuracy_score
from farmguard.catalog import CROPS

settings.update({'sync': False, 'tensorboard': False, 'wandb': False, 'mlflow': False, 'comet': False})


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def probabilities(model, paths):
    out = []
    for start in range(0, len(paths), 32):
        results = model.predict([str(p) for p in paths[start:start+32]], imgsz=128,
                                device='cpu', verbose=False)
        out.extend(r.probs.data.cpu().numpy().tolist() for r in results)
    return np.asarray(out)


def evaluate(model, folder, labels, split):
    keys = [model.names[i] for i in range(len(model.names))]
    paths, truth = [], []
    for i, key in enumerate(keys):
        for path in sorted((folder / split / key).glob('*.jpg')):
            paths.append(path); truth.append(i)
    begin = time.perf_counter()
    probs = probabilities(model, paths)
    elapsed = time.perf_counter() - begin
    pred = probs.argmax(axis=1)
    confidence = probs.max(axis=1)
    precision, recall, f1, support = precision_recall_fscore_support(truth, pred, labels=list(range(len(keys))), zero_division=0)
    report = dict(split=split, samples=len(paths), top1=float(accuracy_score(truth, pred)),
                  macro_f1=float(np.mean(f1)), mean_inference_ms=elapsed*1000/len(paths),
                  labels=[labels[k] for k in keys],
                  confusion=confusion_matrix(truth, pred, labels=list(range(len(keys)))).tolist(),
                  per_class=[dict(label=labels[k], precision=float(precision[i]), recall=float(recall[i]),
                                  f1=float(f1[i]), support=int(support[i])) for i,k in enumerate(keys)])
    if split == 'val':
        # A validation operating point, not a calibrated disease probability.
        options = []
        for threshold in [0.50,0.55,0.60,0.65,0.70,0.75,0.80,0.85,0.90,0.95]:
            mask = confidence >= threshold
            kept = int(mask.sum())
            options.append(dict(threshold=threshold, accepted=kept,
                                coverage=kept/len(paths),
                                precision=float(np.mean(pred[mask] == np.asarray(truth)[mask])) if kept else None))
        eligible = [o for o in options if o['accepted'] >= max(10, len(paths)*.2) and o['precision'] >= .9]
        chosen = max(eligible, key=lambda o:o['coverage']) if eligible else next(o for o in options if o['threshold']==.8)
        report['operating_point'] = chosen
        report['threshold_candidates'] = options
    return report


def main():
    p=argparse.ArgumentParser();p.add_argument('--epochs',type=int,default=20);p.add_argument('--smoke',action='store_true');args=p.parse_args()
    manifest=json.loads((ROOT/'training/manifest.json').read_text(encoding='utf-8'))
    seed_weights=ROOT/'models/pretrained/yolov8n-cls.pt'
    if not seed_weights.exists(): raise RuntimeError('Download official pretrained weights first')
    release=ROOT/'models/release';release.mkdir(parents=True,exist_ok=True)
    router=ROOT/'training/datasets/router'
    # Same global split as disease classifiers, balanced at crop level.
    for split in ('train','val','test'):
        grouped={crop:[r for r in manifest['samples'] if r['crop']==crop and r['split']==split] for crop in CROPS}
        limit=min(len(rows) for rows in grouped.values())
        for crop,rows in grouped.items():
            rows=sorted(rows,key=lambda r:hashlib.sha256(('router'+r['id']).encode()).hexdigest())[:limit]
            folder=router/split/crop;folder.mkdir(parents=True,exist_ok=True)
            for row in rows:
                target=folder/(row['id']+'.jpg')
                if not target.exists(): shutil.copy2(ROOT/'training'/row['prepared_path'],target)
    jobs=[('router',{c:CROPS[c]['name'] for c in CROPS})]+list(manifest['classes'].items())
    released={}
    for name,labels in jobs:
        result_path=release/(name+'.json')
        if result_path.exists() and not args.smoke:
            released[name]=json.loads(result_path.read_text(encoding='utf-8'))
            print(f'Already trained: {name}',flush=True);continue
        data=ROOT/'training/datasets'/name
        if args.smoke:
            smoke=ROOT/'training/smoke'/name
            for split in ('train','val','test'):
                for key in labels:
                    target=smoke/split/key;target.mkdir(parents=True,exist_ok=True)
                    for image in sorted((data/split/key).glob('*.jpg'))[:20 if split=='train' else 4]:
                        shutil.copy2(image,target/image.name)
            data=smoke
        run_name=name+('-smoke' if args.smoke else '-v1')
        log=ROOT/'training/logs'/(run_name+'.log');log.parent.mkdir(exist_ok=True)
        begin=time.perf_counter()
        with log.open('w',encoding='utf-8') as stream, contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            model=YOLO(str(seed_weights))
            def progress(trainer):
                print(f'{run_name}: epoch {trainer.epoch+1}, elapsed {time.perf_counter()-begin:.0f}s',file=sys.__stdout__,flush=True)
            model.add_callback('on_fit_epoch_end',progress)
            model.train(data=str(data),epochs=2 if args.smoke else args.epochs,imgsz=128,batch=32,
                        device='cpu',workers=0,project=str(ROOT/'training/runs'),name=run_name,
                        exist_ok=True,pretrained=True,optimizer='AdamW',lr0=.0015,lrf=.1,
                        freeze=9,patience=6,seed=271126,deterministic=True,amp=False,
                        cache='ram',plots=True,verbose=False,save=True,
                        fliplr=.5,flipud=0,erasing=.1,auto_augment='randaugment')
            if args.smoke:
                print('Smoke training passed',file=sys.__stdout__,flush=True)
                break
            best=Path(model.trainer.best)
            destination=release/(name+'.pt');shutil.copy2(best,destination)
            trained=YOLO(str(destination))
            torch.set_num_threads(6)
            val=evaluate(trained,data,labels,'val')
            test=evaluate(trained,data,labels,'test')
            with (model.trainer.save_dir/'results.csv').open(encoding='utf-8-sig') as csvfile:
                history=[{k.strip():float(v) for k,v in row.items()} for row in csv.DictReader(csvfile)]
            info=dict(id=name,architecture='YOLOv8n-cls',version=name+'-yolov8n-cls-v1',
                      weights=name+'.pt',sha256=hashlib.sha256(destination.read_bytes()).hexdigest(),
                      names=labels,image_size=128,epochs=len(history),freeze=9,history=history,
                      train_samples=sum(1 for k in labels for _ in (data/'train'/k).glob('*.jpg')),
                      val=val,test=test,training_seconds=time.perf_counter()-begin,
                      operating_threshold=val['operating_point']['threshold'])
            write_json(result_path,info);released[name]=info
        print(json.dumps(dict(model=name,test_accuracy=info['test']['top1'],macro_f1=info['test']['macro_f1'],seconds=round(info['training_seconds'])),ensure_ascii=False),flush=True)
    if args.smoke:return
    report=dict(schema_version=1,release='henan-yolov8-cls-20261127-v1',
                created_at=datetime.now(timezone.utc).isoformat(),device='cpu',
                torch_version=torch.__version__,ultralytics_version='8.3.162',
                image_size=128,models=released,
                review_threshold=max(i['operating_threshold'] for i in released.values()),
                dataset_audit=manifest['audit'],
                evaluation_scope='Independent grouped holdout from existing dataset; not a Henan aerial field trial',
                limitations=['Image-level single-label classification','No lesion localization or severity estimation',
                             'Unknown crops are not explicitly trained','Confidence is not calibrated probability',
                             'Context dates/regions/weather excluded from all model inputs'])
    write_json(release/'manifest.json',report)
    print('RELEASE COMPLETE',flush=True)


if __name__=='__main__':main()
