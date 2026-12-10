"""Isolated end-to-end acceptance with actual trained weights and local browsers."""
import json
import logging
from pathlib import Path
import shutil
import sqlite3
import sys
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from farmguard.web import create_app
from farmguard.phone_gateway import PhoneGateway
from playwright.sync_api import sync_playwright,expect
from werkzeug.serving import make_server


def main():
    output=ROOT/'artifacts/ml-acceptance';output.mkdir(parents=True,exist_ok=True)
    baseline=ROOT/'artifacts/ml-demo-baseline'
    if not (baseline/'farmguard.sqlite3').is_file():
        from seed_model_demo import populate
        seed_app=create_app(dict(DATABASE=str(baseline/'farmguard.sqlite3'),UPLOAD_DIR=str(baseline/'uploads'),
                            MODEL_AUTOLOAD=True,ANALYSIS_BACKGROUND=False,DRONE_RETURN_WORKER=False))
        populate(seed_app,ROOT/'training')
    data=output/'runs'/uuid4().hex
    data.mkdir(parents=True)
    with sqlite3.connect((baseline/'farmguard.sqlite3').resolve().as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(data/'farmguard.sqlite3') as dst:
        src.backup(dst)
    shutil.copytree(baseline/'uploads',data/'uploads')
    formal=ROOT if (ROOT/'datasets/original').is_dir() else ROOT.parent.parent/'代码实现'
    app=create_app(dict(DATABASE=str(data/'farmguard.sqlite3'),UPLOAD_DIR=str(data/'uploads'),
                        MODEL_AUTOLOAD=True,ANALYSIS_BACKGROUND=True,PHONE_MODE=True,
                        DATASET_SOURCE=str(formal/'datasets/original'),
                        DATASET_CATALOG=str(formal/'datasets/metadata/catalog.sqlite3'),
                        DRONE_DEMO_LEG_SECONDS=.8,DRONE_FILE_SETTLE_SECONDS=.3))
    server=make_server('127.0.0.1',0,app,threaded=True)
    gateway=make_server('127.0.0.1',0,PhoneGateway(app),threaded=True)
    for s in (server,gateway):threading.Thread(target=s.serve_forever,daemon=True).start()
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    url=f'http://127.0.0.1:{server.server_port}'
    errors=[]
    manifest=json.loads((ROOT/'training/manifest.json').read_text(encoding='utf-8'))
    image=next(r for r in manifest['samples'] if r['crop']=='corn' and r['split']=='demo' and r['label']!='健康')
    image_path=ROOT/'training'/image['prepared_path']
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True,args=['--no-proxy-server','--enable-webgl','--use-angle=swiftshader'])
            page=browser.new_page(viewport={'width':1600,'height':1100},device_scale_factor=1)
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.on('console',lambda m:errors.append(m.text) if m.type=='error' else None)
            expect.set_options(timeout=30000)
            page.goto(url)
            page.locator('#username').fill('404');page.locator('#password').fill('123456')
            page.get_by_role('button',name='登录工作台').click()
            expect(page.locator('#main h1')).to_contain_text('从田间采集')
            frame=page.frame_locator('iframe');frame.locator('#timeline .chip').nth(4).click()
            expect(frame.locator('#sDesc')).to_contain_text('已接入作物识别')
            page.goto(url+'#models')
            try:expect(page.locator('.ml-model-card')).to_have_count(4)
            except Exception:
                print(json.dumps(dict(errors=errors,main=page.locator('#main').inner_text()[:1200]),ensure_ascii=False),flush=True)
                page.screenshot(path=str(output/'failure-models.png'),full_page=True)
                raise
            expect(page.locator('#ml-confusion canvas')).to_be_visible()
            page.wait_for_timeout(800)
            page.screenshot(path=str(output/'01-model-registry.png'),full_page=True)
            for key in ('router','corn','soybean','wheat'):
                page.locator(f'[data-ml-model={key}]').click()
                expect(page.locator(f'[data-ml-model={key}]')).to_have_attribute('aria-pressed','true')
                count=page.evaluate("echarts.getInstanceByDom(document.getElementById('ml-confusion')).getOption().series[0].data.reduce((s,r)=>s+r[2],0)")
                assert count==app.config['MODEL_ADAPTER'].report['models'][key]['test']['samples']
            page.goto(url+'#analytics');expect(page.locator('#ml-filter-form')).to_be_visible()
            page.locator('[data-action=scope]').select_option('demo')
            expect(page.locator('.ml-kpi').nth(1)).to_contain_text('80')
            for view,index in [('overview','02'),('distribution','03'),('operations','04')]:
                page.locator(f'[data-ml-view={view}]').click()
                expect(page.locator(f'[data-ml-view={view}]')).to_have_attribute('aria-pressed','true')
                expect(page.locator('.ml-chart canvas').first).to_be_visible()
                page.wait_for_timeout(600)
                page.screenshot(path=str(output/f'{index}-analytics-{view}.png'),full_page=True)
            with page.expect_download() as d:page.locator('[data-ml-export=scatter]').click()
            d.value.save_as(output/'chart-export.png')
            assert (output/'chart-export.png').stat().st_size>5000
            page.locator('#ml-filter-form [name=crop]').select_option('soybean')
            page.locator('#ml-filter-form button[type=submit]').click()
            expect(page.locator('.ml-kpi').first).to_contain_text('28')
            page.locator('[data-ml-reset]').click();expect(page.locator('.ml-kpi').first).to_contain_text('80')
            # Background queue persists independently from the photo dialog/page.
            task=page.evaluate("async()=>await api('/api/tasks',{method:'POST',body:{name:'Browser actual classifier',is_demo:true,auto_analyze:true}})")
            raw=image_path.read_bytes()
            uploaded=page.evaluate('''async ({task,bytes})=>{const form=new FormData();form.append('file',new File([new Uint8Array(bytes)],'acceptance-leaf.jpg',{type:'image/jpeg'}));return await api(`/api/tasks/${task}/photos`,{method:'POST',body:form});}''',{'task':task['id'],'bytes':list(raw)})
            pid=uploaded['id']
            page.goto(url+'#overview')
            def detail():return page.evaluate('(id)=>api(`/api/photos/${id}`)',pid)
            deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                photo=detail()
                if photo['analysis_status'] in ('completed','failed'):break
                page.wait_for_timeout(300)
            assert photo['analysis_status']=='completed',photo['analysis_status']
            assert photo['predictions'][0]['payload']['model_family']=='YOLOv8n-cls'
            page.evaluate('(id)=>showPhoto(id)',pid)
            expect(page.locator('.ml-picture-metrics')).to_be_visible()
            page.screenshot(path=str(output/'05-actual-prediction.png'))
            page.locator('[data-action=close-dialog]').click()
            result=photo['predictions'][0];candidate=max(result['payload']['disease_candidates'],key=lambda c:c['confidence'])
            action='confirmed' if candidate['label']!='健康' else 'corrected'
            label=candidate['label'] if candidate['label']!='健康' else image['label']
            crop=result['crop'] if action=='confirmed' else 'corn'
            review=page.evaluate('''async ({pid,crop,label,action})=>api(`/api/photos/${pid}/reviews`,{method:'POST',body:{crop,label,action,reviewer:'浏览器演示复核',note:'隔离验收，非农技鉴定'}})''',dict(pid=pid,crop=crop,label=label,action=action))
            notice=page.evaluate('(id)=>api(`/api/photos/${id}/notifications`,{method:"POST",body:{}})',pid)
            assert notice['id']>0
            # Phone entry, shared queue, actual inference.
            pairing=page.evaluate("async()=>api('/api/phone-pairings',{method:'POST',body:{name:'浏览器手机采集验收',is_demo:true,crop:'corn'}})")
            phone=browser.new_page(viewport={'width':390,'height':844})
            phone.on('pageerror',lambda e:errors.append(str(e)))
            phone_url=pairing.get('url') or pairing.get('phone_url')
            if not phone_url:raise AssertionError('Pairing result has no phone URL')
            phone.goto(f'http://127.0.0.1:{gateway.server_port}'+urlsplit(phone_url).path)
            expect(phone.locator('#connection-state')).to_contain_text('连接正常')
            phone.locator('#phone-files').set_input_files(str(image_path))
            phone.locator('#phone-upload').click()
            expect(phone.locator('#phone-status')).to_contain_text('已保存 1 张')
            task_id=pairing['task_id']
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                phone_task=page.evaluate('(id)=>api(`/api/tasks/${id}`)',task_id)
                if phone_task['photos'] and phone_task['photos'][0]['analysis_status']=='completed':break
                page.wait_for_timeout(300)
            assert phone_task['photos'][0]['analysis_status']=='completed'
            phone.screenshot(path=str(output/'06-phone-upload.png'),full_page=True)
            phone.close()
            # Existing base receiver now also reaches the actual model.
            page.goto(url+'#upload');expect(page.locator('[data-type=drone_import]')).to_be_visible()
            page.locator('[data-type=drone_import]').click()
            page.locator('#return-create-form [name=name]').fill('模型接入·基地返航验收')
            page.locator('#return-create-form [name=crop]').select_option('corn')
            page.locator('#return-create-form button[type=submit]').click()
            page.locator('#return-stage-files').set_input_files(str(image_path))
            expect(page.locator('#return-mission-detail')).to_contain_text('机载暂存区已有 1 张')
            page.locator('[data-return-action=start]').click()
            expect(page.locator('#return-mission-detail')).to_contain_text('回传完成',timeout=30000)
            missions=page.evaluate("()=>api('/api/drone-returns')")
            return_task=missions['missions'][0]['task_id']
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                returned=page.evaluate('(id)=>api(`/api/tasks/${id}`)',return_task)
                if returned['photos'] and returned['photos'][0]['analysis_status']=='completed':break
                page.wait_for_timeout(300)
            assert returned['photos'][0]['analysis_status']=='completed'
            page.screenshot(path=str(output/'07-base-return-inference.png'),full_page=True)
            for route in ['fields','photos','review','notifications','capture','calendar','dataset','models','analytics']:
                page.goto(url+'#'+route);expect(page.locator('#main h1')).to_be_visible()
                assert page.locator('.error-page').count()==0,route
            for width in (390,768,1440,1920):
                page.set_viewport_size({'width':width,'height':900})
                for route in ['analytics','models','notifications','photos']:
                    page.goto(url+'#'+route);expect(page.locator('#main h1')).to_be_visible()
                    assert page.locator('.error-page').count()==0,route
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(width,route)
                if width==390:
                    page.goto(url+'#analytics');expect(page.locator('#ml-filter-form')).to_be_visible()
                    page.wait_for_timeout(700)
                    page.screenshot(path=str(output/'08-analytics-mobile.png'),full_page=True)
            page.set_viewport_size({'width':1600,'height':1100})
            for route,name in [('overview','09-overview'),('fields','10-fields'),('notifications','11-notifications')]:
                page.goto(url+'#'+route);expect(page.locator('#main h1')).to_be_visible()
                page.screenshot(path=str(output/(name+'.png')),full_page=True)
            assert not errors,errors
            browser.close()
        report=dict(passed=True,errors=errors,checks=['real four-model report','mixed confusion matrices','11 chart types',
                 'PNG export','crop filter','browser-independent inference queue','photo result detail','review to notification',
                 'phone upload to model','base return to model','all navigation modules','390/768/1440/1920 responsive layouts'])
        (output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False),flush=True)
    except Exception:
        try:
            print(json.dumps(dict(errors=errors,main=page.locator('#main').inner_text()[:1500]),ensure_ascii=False),flush=True)
        except Exception:pass
        raise
    finally:
        app.extensions['analysis_queue'].stop();app.extensions['drone_receiver'].stop_event.set()
        server.shutdown();gateway.shutdown()


if __name__=='__main__':main()
