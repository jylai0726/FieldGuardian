"""Idempotently add linked demonstration records with actual model inference."""
import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from fieldguardian.app.web import create_app, now
from fieldguardian.app.db import get_db
from fieldguardian.app.catalog import CROPS
from werkzeug.datastructures import FileStorage

SEED='ml-demo-20261127-v1'


def populate(app, training):
    manifest=json.loads((training/'manifest.json').read_text(encoding='utf-8'))
    groups=defaultdict(list)
    for row in manifest['samples']:
        if row['split']=='demo':groups[(row['crop'],row['label'])].append(row)
    selected=[row for _,rows in sorted(groups.items()) for row in rows[:4]]
    if len(groups)!=20:raise RuntimeError('Demonstration pool must cover all 20 original classes')
    with app.test_request_context('/'):
        db=get_db()
        if db.execute('SELECT value FROM settings WHERE key=?',(SEED,)).fetchone():
            print('Demo already seeded; no duplicate records added',flush=True)
            return json.loads(db.execute('SELECT value FROM settings WHERE key=?',(SEED,)).fetchone()[0])
        created=now()
        coordinates={'wheat':[(114.68,33.62,'周口'),(113.85,34.03,'许昌'),(114.02,35.30,'新乡')],
                     'corn':[(115.65,34.41,'商丘'),(114.86,33.54,'周口'),(113.96,35.08,'新乡')],
                     'soybean':[(114.16,33.13,'驻马店'),(114.48,33.40,'周口'),(114.19,32.31,'信阳')]}
        field_ids={}
        for crop in CROPS:
            field_ids[crop]=[]
            for i,(lon,lat,region) in enumerate(coordinates[crop]):
                name=f'{region}·{CROPS[crop]["name"]}试验田 {i+1:02}'
                row=db.execute('SELECT id FROM fields WHERE name=? AND note LIKE ?',(name,'%'+SEED+'%')).fetchone()
                if row:fid=row[0]
                else:
                    fid=db.execute('''INSERT INTO fields(name,region,crop,season,growth_stage,sown_at,note,created_at,latitude,longitude)
                      VALUES(?,?,?,?,?,?,?,?,?,?)''',(name,region,crop,'2025—2026冬小麦' if crop=='wheat' else '2026夏播',
                      '已归档种植季','2025-10-15' if crop=='wheat' else '2026-06-12',
                      f'{SEED}；演示田块与示例坐标，并非实测试验田；照片来自独立展示子集。',created,lat,lon)).lastrowid
                field_ids[crop].append(fid)
        task_ids={}
        for crop in CROPS:
            task_ids[crop]=[]
            for i in range(5):
                timestamp=f'2026-11-{3+i*5:02}T{9+i:02}:15:00+08:00'
                capture=f'2026-{4 if crop=="wheat" else 8:02}-{10+i:02}T09:30:00+08:00'
                channel=['local','phone_sim','base_return_sim','local','base_return_sim'][i]
                tid=db.execute('''INSERT INTO tasks(name,channel,source,import_type,field_id,crop,captured_at,drone_id,batch,is_demo,auto_analyze,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,1,1,?)''',
                    (f'{CROPS[crop]["name"]}影像分析·第{i+1}批',channel,'manual' if channel=='local' else 'drone',
                     'local' if channel=='local' else 'drone_import',field_ids[crop][i%3],crop,capture,
                     None if channel=='local' else 'FG-DEMO-01',SEED+f'-{crop}-{i}',timestamp)).lastrowid
                task_ids[crop].append(tid)
        db.commit()
        crop_offsets=defaultdict(int);photos=[]
        save=app.extensions['drone_receiver'].save_photo
        for row in selected:
            crop=row['crop'];i=crop_offsets[crop];crop_offsets[crop]+=1
            tid=task_ids[crop][i%5]
            path=training/row['prepared_path']
            with path.open('rb') as stream:
                result,status=save(tid,FileStorage(stream,filename=f'{CROPS[crop]["name"]}_{row["id"][:10]}.jpg'))
            if status not in (200,201):raise RuntimeError(f'Demo upload failed: {result}')
            pid=result['id'];timestamp=f'2026-11-{3+(i%5)*5:02}T{9+i%5:02}:{16+i%40:02}:00+08:00'
            db.execute('UPDATE photos SET created_at=? WHERE id=?',(timestamp,pid))
            latest=db.execute('SELECT * FROM predictions WHERE photo_id=? ORDER BY id DESC LIMIT 1',(pid,)).fetchone()
            if latest is None:raise RuntimeError('A real model prediction is required before adding a demo record')
            payload=json.loads(latest['payload'])
            top=max(payload['disease_candidates'],key=lambda r:r['confidence'])
            photos.append(dict(photo_id=pid,prediction_id=latest['id'],crop=crop,label=row['label'],
                               predicted=top['label'],predicted_crop=latest['crop'],timestamp=timestamp,
                               sample_id=row['id'],source_sha256=row['sha256']))
            print(f'Demo actual inference {len(photos)}/{len(selected)}',flush=True)
        reviews=[]
        # Round-robin across crops; preserve source label as a demonstration review.
        ordered=[]
        for crop in CROPS:
            by_label=defaultdict(list)
            for row in photos:
                if row['crop']==crop:by_label[row['label']].append(row)
            crop_reviews=[]
            for level in range(4):
                crop_reviews.extend(rows[level] for rows in by_label.values() if len(rows)>level)
            ordered.extend(crop_reviews[:10])
        for item in ordered:
            action='confirmed' if item['label']==item['predicted'] and item['crop']==item['predicted_crop'] else 'corrected'
            rid=db.execute('''INSERT INTO reviews(photo_id,prediction_id,action,crop,label,reviewer,note,created_at)
                       VALUES(?,?,?,?,?,?,?,?)''',(item['photo_id'],item['prediction_id'],action,item['crop'],item['label'],
                       '演示复核员',f'{SEED}；依据原始数据标签生成的演示复核，非实际农技鉴定。',created)).lastrowid
            db.execute('UPDATE photos SET review_status=? WHERE id=?',(action,item['photo_id']))
            reviews.append((rid,item))
        disease_reviews=[]
        for crop in CROPS:
            labels=set()
            for r in reviews:
                if r[1]['crop']==crop and r[1]['label']!='健康' and r[1]['label'] not in labels:
                    disease_reviews.append(r);labels.add(r[1]['label'])
                    if len(labels)==3:break
        for i,(rid,item) in enumerate(disease_reviews):
            status=['pending','viewed','processing','completed'][i%4]
            db.execute('''INSERT INTO notifications(photo_id,review_id,status,assignee,note,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?)''',(item['photo_id'],rid,status,'演示值班人员',
                    '请结合田块、病害和生育期复核处理方案；药物品种与配比待人工确认。演示流程，不代表已施药。',created,created))
        for crop in CROPS:
            for i,fid in enumerate(field_ids[crop]):
                at=f'2026-11-{28+i:02}T09:00:00+08:00'
                status='pending' if i==0 else 'cancelled'
                payload=dict(is_demo=True,context_source=SEED,weather_source='demo_scenario',crop=crop,
                             notice='演示拍摄计划；未调用飞控、未实际出航',status='eligible' if i==0 else 'blocked' if i==1 else 'unknown',
                             eligible=i==0,at=at,field_id=fid,duration_minutes=20,
                             reasons=['演示：天气满足配置'] if i==0 else ['演示：降雨不适合采集'] if i==1 else ['演示：待获取现场天气'])
                db.execute('''INSERT OR IGNORE INTO capture_dispatches(field_id,slot,payload,rules,status,created_by,created_at)
                      VALUES(?,?,?,?,?,?,?)''',(fid,at,json.dumps(payload,ensure_ascii=False),json.dumps({'context_source':SEED}),status,'demo',created))
        report=dict(seed=SEED,fields=9,tasks=15,photos=len(photos),predictions=len(photos),reviews=len(reviews),
                    notifications=9,capture_plans=9,photo_sources=photos,
                    provenance='Independent demo image subset, actual model predictions; assigned business context and review workflow')
        db.execute('INSERT INTO settings(key,value) VALUES(?,?)',(SEED,json.dumps(report,ensure_ascii=False)))
        db.commit()
        return report


def main():
    p=argparse.ArgumentParser();p.add_argument('--data-dir',type=Path,required=True);p.add_argument('--training-dir',type=Path,default=ROOT/'training');args=p.parse_args()
    data=args.data_dir.resolve()
    app=create_app(dict(DATABASE=str(data/'farmguard.sqlite3'),UPLOAD_DIR=str(data/'uploads'),
                        MODEL_AUTOLOAD=True,ANALYSIS_BACKGROUND=False,DRONE_RETURN_WORKER=False))
    report=populate(app,args.training_dir.resolve())
    print(json.dumps({k:v for k,v in report.items() if k!='photo_sources'},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
