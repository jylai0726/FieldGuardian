"""Isolated browser acceptance: reference theme, charts, schedule and mobile camera upload."""
import io
import json
import logging
import re
import sys
import threading
from pathlib import Path
from uuid import uuid4

from PIL import Image
from playwright.sync_api import expect,sync_playwright
from werkzeug.serving import make_server

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from farmguard.web import create_app
from farmguard.phone_gateway import PhoneGateway


def run():
    folder=ROOT/'artifacts'/'upgrade-browser'/uuid4().hex
    folder.mkdir(parents=True)
    previews=ROOT/'artifacts'/'screenshots'
    previews.mkdir(parents=True,exist_ok=True)
    Image.new('RGB',(900,620),'#709b54').save(folder/'field.png')
    # SHA differs from the camera output, so both paths retain distinct photos.
    Image.new('RGB',(900,620),'#b29c54').save(folder/'field2.png')
    app=create_app({'DATABASE':str(folder/'test.sqlite3'),'UPLOAD_DIR':str(folder/'uploads'),'PHONE_MODE':True,
       'DATASET_SOURCE':str(ROOT/'datasets/original'),
       'DATASET_CATALOG':str(ROOT/'datasets/metadata/catalog.sqlite3')})
    server=make_server('127.0.0.1',0,app,threaded=True)
    gateway=make_server('127.0.0.1',0,PhoneGateway(app),threaded=True)
    for service in (server,gateway):threading.Thread(target=service.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{server.server_port}'
    errors=[]
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True,args=['--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream'])
            page=browser.new_page(viewport={'width':1440,'height':1040})
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.on('console',lambda m:errors.append({'text':m.text,'location':m.location}) if m.type=='error' else None)
            page.goto(url)
            page.locator('#toast').evaluate_all("els=>els.forEach(e=>e.classList.remove('show'))")
            page.screenshot(path=str(previews/'login-gradient-desktop.png'),full_page=True,animations='disabled')
            page.locator('#username').fill('404');page.locator('#password').fill('123456');page.get_by_role('button',name='登录工作台').click()
            page.goto(url+'#overview')
            expect(page.locator('h1')).to_have_text('监测总览')
            for route in ['overview','dataset','analytics','capture','calendar','upload','models','fields','review','notifications']:
                page.goto(url+'#'+route)
                expect(page.locator('#main .loading')).to_have_count(0)
                expect(page.locator('#main h1')).to_be_visible()
                controls=page.locator('#main input:not([type=file]):not([type=checkbox]),#main select,#main textarea')
                for control in controls.all():
                    if control.is_visible():
                        color=control.evaluate('e=>getComputedStyle(e).backgroundColor')
                        assert color not in ('rgb(255, 255, 255)','rgb(246, 248, 250)'),(route,color)
                assert page.locator('.error-page').count()==0,route
                assert not page.evaluate('document.documentElement.scrollWidth>innerWidth'),route
                if route in ['overview','dataset','capture','analytics']:
                    page.locator('#toast').evaluate_all("els=>els.forEach(e=>e.classList.remove('show'))")
                    page.screenshot(path=str(previews/f'{route}-new-desktop.png'),full_page=True,animations='disabled')
            page.goto(url+'#dataset')
            expect(page.locator('.sample-card')).to_have_count(12)
            page.locator('.sample-card').last.scroll_into_view_if_needed()
            for image in page.locator('.sample-card img').all():
                expect(image).to_have_js_property('complete',True)
                assert image.evaluate('image => image.naturalWidth > 0')
            page.evaluate('scrollTo(0,0)')
            page.locator('#toast').evaluate_all("els=>els.forEach(e=>e.classList.remove('show'))")
            page.screenshot(path=str(previews/'dataset-new-desktop.png'),full_page=True,animations='disabled')
            expect(page.locator('#dataset-charts svg.viz')).to_have_count(4)
            page.locator('#dataset-filters [name=crop]').select_option('corn');page.get_by_role('button',name='筛选',exact=True).click()
            expect(page.locator('.sample-card').first).to_contain_text('玉米')
            page.locator('#chart-export-format').select_option('svg')
            with page.expect_download() as download:page.get_by_role('button',name='导出图表',exact=True).click()
            saved=folder/'charts.svg';download.value.save_as(saved)
            assert '<svg' in saved.read_text(encoding='utf-8')
            page.get_by_role('button',name='重置',exact=True).click()
            for view,expected in [('overview',4),('structure',3),('environment',6),('quality',3)]:
                page.locator(f'[data-dataset-view={view}]').click()
                expect(page.locator('#dataset-charts svg.viz')).to_have_count(expected)
                assert not page.evaluate('document.documentElement.scrollWidth>innerWidth'),view
                page.locator('#toast').evaluate_all("els=>els.forEach(e=>e.classList.remove('show'))")
                page.screenshot(path=str(previews/f'dataset-{view}-gradient-desktop.png'),full_page=True,animations='disabled')
                page.locator('#chart-export-format').select_option('svg')
                with page.expect_download() as download:page.get_by_role('button',name='导出图表',exact=True).click()
                target=folder/f'{view}.svg';download.value.save_as(target)
                from xml.etree import ElementTree
                ElementTree.parse(target)
            page.locator('#chart-export-format').select_option('png')
            with page.expect_download() as download:page.get_by_role('button',name='导出图表',exact=True).click()
            png=folder/'charts.png';download.value.save_as(png)
            with Image.open(png) as exported:assert exported.width==2880 and exported.height>1000
            page.locator('[data-dataset-view=structure]').click()
            page.locator('.class-filter').first.click()
            expect(page.locator('#dataset-filters [name=label]')).not_to_have_value('')
            page.get_by_role('button',name='重置',exact=True).click()
            page.set_viewport_size({'width':1920,'height':1080})
            page.goto(url+'#dataset')
            assert page.evaluate('getComputedStyle(document.body).padding')=='0px'
            page.set_viewport_size({'width':390,'height':844})
            for view in ['overview','structure','environment','quality']:
                page.locator(f'[data-dataset-view={view}]').click()
                expect(page.locator('#main .loading')).to_have_count(0)
                assert not page.evaluate('document.documentElement.scrollWidth>innerWidth'),view
                page.locator('#toast').evaluate_all("els=>els.forEach(e=>e.classList.remove('show'))")
                page.screenshot(path=str(previews/f'dataset-{view}-gradient-mobile.png'),full_page=True,animations='disabled')
            for route in ['dataset','capture','analytics','upload','overview','calendar']:
                page.set_viewport_size({'width':390,'height':844});page.goto(url+'#'+route)
                expect(page.locator('#main h1')).to_be_visible()
                assert not page.evaluate('document.documentElement.scrollWidth>innerWidth'),route
                page.locator('#toast').evaluate_all("els=>els.forEach(e=>e.classList.remove('show'))")
                page.screenshot(path=str(previews/f'{route}-new-mobile.png'),full_page=True,animations='disabled')
            page.set_viewport_size({'width':1440,'height':1040})
            # Create a field through the application API using the authenticated desktop.
            field=page.evaluate("""async()=>{const r=await fetch('/api/fields',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':document.querySelector('meta[name=csrf-token]').content},body:JSON.stringify({name:'河南试验麦田',crop:'wheat',region:'河南省周口市'})});return r.json();}""")
            page.goto(url+'#capture')
            page.locator('#capture-evaluate [name=field_id]').select_option(str(field['id']))
            page.locator('#capture-evaluate [name=at]').fill('2027-04-20T09:00')
            page.locator('#capture-evaluate [name=weather_source]').select_option('manual_input')
            for key,value in {'temperature':'22','wind':'2','gust':'3','rain':'0','visibility':'10000'}.items():
                page.locator(f'#capture-evaluate [name={key}]').fill(value)
            page.locator('#capture-evaluate [name=is_day]').select_option('1')
            page.locator('#capture-evaluate [name=manual_confirmed]').check()
            page.get_by_role('button',name='评估并创建拍摄单',exact=True).click()
            expect(page.locator('#capture-result')).to_contain_text('已派发拍摄单')
            page.get_by_role('button',name='评估并创建拍摄单',exact=True).click()
            expect(page.locator('#capture-result')).to_contain_text('未重复派发')
            page.locator('#capture-evaluate [name=weather]').select_option('雷雨')
            page.get_by_role('button',name='仅评估',exact=True).click()
            expect(page.locator('#capture-result')).to_contain_text('暂不派发')
            pairing=page.evaluate("""async()=>{const r=await fetch('/api/phone-pairings',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':document.querySelector('meta[name=csrf-token]').content},body:JSON.stringify({name:'浏览器手机验证',crop:'wheat'})});return r.json();}""")
            mobile=browser.new_context(viewport={'width':390,'height':844},permissions=['camera'])
            # A deterministic browser canvas tests the capture path without depending on hardware.
            # Actual phone/browser camera permissions still require a physical device check.
            mobile.add_init_script("""(() => {
              const original = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
              navigator.mediaDevices.getUserMedia = async constraints => {
                if(!constraints.video) return original(constraints);
                const canvas=document.createElement('canvas');canvas.width=640;canvas.height=480;
                const ctx=canvas.getContext('2d');
                setInterval(()=>{ctx.fillStyle='#658944';ctx.fillRect(0,0,640,480);ctx.fillStyle='#d6bd77';ctx.fillRect(100,80,70,200);},100);
                return canvas.captureStream(10);
              };
            })();""")
            phone=mobile.new_page();phone.on('pageerror',lambda e:errors.append(str(e)))
            phone.on('console',lambda m:errors.append({'text':m.text,'location':m.location}) if m.type=='error' else None)
            phone.goto(f'http://127.0.0.1:{gateway.server_port}'+pairing['path'])
            expect(phone.locator('#connection-state')).to_contain_text('连接正常')
            assert not phone.evaluate('document.documentElement.scrollWidth>innerWidth')
            phone.locator('#phone-files').set_input_files(str(folder/'field.png'))
            phone.locator('#camera-picker').set_input_files(str(folder/'field2.png'))
            expect(phone.locator('.file')).to_have_count(2)
            phone.get_by_role('button',name='上传照片',exact=True).click()
            expect(phone.locator('#phone-status')).to_contain_text('已保存 2 张')
            expect(phone.locator('.file')).to_have_count(0)
            phone.get_by_role('button',name='开启实时取景',exact=True).click()
            expect(phone.locator('#camera-panel')).to_be_visible(timeout=20000)
            expect(phone.locator('#viewfinder')).to_have_js_property('readyState',4,timeout=20000)
            phone.get_by_role('button',name='拍摄并加入队列',exact=True).click()
            expect(phone.locator('.file')).to_have_count(1)
            phone.get_by_role('button',name='关闭相机',exact=True).click()
            phone.get_by_role('button',name='上传照片',exact=True).click()
            expect(phone.locator('#phone-status')).to_contain_text('已保存 1 张')
            phone.screenshot(path=str(previews/'phone-new-mobile.png'),full_page=True)
            assert not errors,errors
            browser.close()
        report={'passed':True,'checks':['all desktop routes','mobile overflow','data filters','SVG and PNG export','four analysis perspectives','dark form controls','1920px layout','capture dispatch and deduplication','thunderstorm rejection','phone CSP','camera-file and album upload','live snapshot with browser canvas test camera','gateway separation'],'physical_phone_camera_tested':False,'screenshots':str(previews)}
        (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=True))
    finally:server.shutdown();gateway.shutdown()


if __name__=='__main__':run()
