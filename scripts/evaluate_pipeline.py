"""Evaluate the released router+specialist cascade on the independent test split."""
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from fieldguardian.app.yolo_adapter import YoloCropAdapter
from sklearn.metrics import accuracy_score,confusion_matrix,precision_recall_fscore_support
import numpy as np


def main():
    model=YoloCropAdapter(ROOT/'models/release')
    dataset=json.loads((ROOT/'training/manifest.json').read_text(encoding='utf-8'))
    labels=[c+' / '+l for c,values in dataset['classes'].items() for l in values.values()]
    truth=[];pred=[];crop_correct=[];records=[]
    start=time.perf_counter()
    for row in dataset['samples']:
        if row['split']!='test':continue
        result=model.predict(ROOT/'training'/row['prepared_path'])
        top=max(result['disease_candidates'],key=lambda c:c['confidence'])
        a=row['crop']+' / '+row['label'];b=result['crop']+' / '+top['label']
        truth.append(a);pred.append(b);crop_correct.append(row['crop']==result['crop'])
        records.append(dict(sample_id=row['id'],truth=a,prediction=b,score=top.get('raw_confidence', top['confidence']),
                            calibrated_score=top['confidence'],
                            inference_ms=result['inference_ms'],needs_review=result['analysis_status']=='needs_review'))
    precision,recall,f1,support=precision_recall_fscore_support(truth,pred,labels=labels,zero_division=0)
    report=dict(samples=len(truth),top1=float(accuracy_score(truth,pred)),crop_accuracy=float(np.mean(crop_correct)),
                macro_f1=float(np.mean(f1)),labels=labels,confusion=confusion_matrix(truth,pred,labels=labels).tolist(),
                per_class=[dict(label=l,precision=float(precision[i]),recall=float(recall[i]),f1=float(f1[i]),support=int(support[i])) for i,l in enumerate(labels)],
                elapsed_seconds=time.perf_counter()-start,records=records,
                scope='Full router+specialist cascade, independent held-out existing dataset images')
    release=ROOT/'models/release/manifest.json'
    manifest=json.loads(release.read_text(encoding='utf-8'));manifest['pipeline']=report
    release.write_text(json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    (ROOT/'models/release/pipeline.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:report[k] for k in ['samples','top1','macro_f1','crop_accuracy','elapsed_seconds']}),flush=True)


if __name__=='__main__':main()
