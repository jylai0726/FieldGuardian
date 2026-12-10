"""Isolated visual and interaction acceptance for workflow and base return."""
import io
import json
import logging
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

from PIL import Image
from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from farmguard.web import create_app


def run():
    output=ROOT/'artifacts'/'workflow-return'/uuid4().hex
    output.mkdir(parents=True)
    app=create_app(dict(DATABASE=str(output/'isolated.sqlite3'),UPLOAD_DIR=str(output/'uploads'),
                       DRONE_RETURN_DIR=str(output/'receiver'),DRONE_DEMO_LEG_SECONDS=1.5,
                       DRONE_FILE_SETTLE_SECONDS=.5,
                       DATASET_SOURCE=str((ROOT if (ROOT/'datasets/original').is_dir() else ROOT.parent.parent/'代码实现')/'datasets/original'),
                       DATASET_CATALOG=str((ROOT if (ROOT/'datasets/original').is_dir() else ROOT.parent.parent/'代码实现')/'datasets/metadata/catalog.sqlite3')))
    server=make_server('127.0.0.1',0,app,threaded=True)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    url=f'http://127.0.0.1:{server.server_port}'
    errors=[];console=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True,args=['--no-proxy-server','--enable-webgl','--use-angle=swiftshader'])
            page=browser.new_page(viewport={'width':1600,'height':1120},device_scale_factor=1)
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.on('console',lambda m:console.append(m.text) if m.type=='error' else None)
            expect.set_options(timeout=20000)
            page.goto(url)
            page.locator('#username').fill('404');page.locator('#password').fill('123456')
            page.get_by_role('button',name='登录工作台').click()
            expect(page.locator('#main h1')).to_have_text('从田间采集，到植保协作')
            frame=page.frame_locator('iframe')
            expect(frame.locator('#sName')).to_have_text('田块与种植季')
            expect(frame.locator('#fail')).not_to_be_visible()
            assert page.frames[1].evaluate('!!window.THREE')
            page.screenshot(path=str(output/'01-workflow-desktop.png'),full_page=True)
            # Stage switching, pause and scope text.
            frame.locator('#timeline .chip').nth(3).click()
            expect(frame.locator('#sName')).to_have_text('返航自动回传')
            expect(frame.locator('#sDesc')).to_contain_text('后台校验与去重后入库')
            frame.locator('#bPlay').click()
            page.locator('[data-workflow-expand]').click()
            assert page.evaluate('!!document.fullscreenElement')
            page.screenshot(path=str(output/'02-workflow-fullscreen.png'))
            page.locator('[data-workflow-close]').click()
            page.goto(url+'#upload')
            expect(page.locator('#main h1')).to_have_text('上传与航拍导入')
            page.locator('[data-type=drone_import]').click()
            expect(page.locator('.base-receiver-head h2')).to_have_text('拍摄结束，归航即归档')
            page.locator('#return-create-form [name=name]').fill('河南夏大豆巡田 · 回传演示')
            page.locator('#return-create-form [name=crop]').select_option('soybean')
            page.locator('#return-create-form button[type=submit]').click()
            expect(page.locator('#return-stage-files')).to_be_attached()
            photo=output/'leaf.jpg'
            Image.new('RGB',(200,160),'#6c914b').save(photo)
            page.locator('#return-stage-files').set_input_files(str(photo))
            expect(page.locator('#return-mission-detail')).to_contain_text('机载暂存区已有 1 张')
            page.screenshot(path=str(output/'03-return-prepared.png'),full_page=True)
            page.locator('[data-return-action=start]').click()
            # Changing route should not interrupt receiver.
            page.goto(url+'#overview')
            expect(page.locator('#main h1')).to_have_text('监测总览')
            page.wait_for_timeout(9000)
            page.goto(url+'#upload')
            if page.locator('[data-type=drone_import]').get_attribute('aria-selected')!='true':
                page.locator('[data-type=drone_import]').click()
            expect(page.locator('#return-mission-detail')).to_contain_text('回传完成')
            expect(page.locator('#return-mission-detail')).to_contain_text('leaf.jpg')
            page.screenshot(path=str(output/'04-return-completed.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'05-return-mobile.png'),full_page=True)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            page.goto(url+'#showcase')
            expect(page.locator('#main h1')).to_have_text('从田间采集，到植保协作')
            expect(page.frame_locator('iframe').locator('#sName')).to_have_text('田块与种植季')
            page.screenshot(path=str(output/'06-workflow-mobile.png'),full_page=True)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            # WebGL unavailable still gives readable flow and working workbench.
            context=browser.new_context(viewport={'width':1280,'height':900})
            context.add_init_script("const original=HTMLCanvasElement.prototype.getContext;HTMLCanvasElement.prototype.getContext=function(t,...a){return /webgl/i.test(t)?null:original.call(this,t,...a)}")
            fallback=context.new_page()
            fallback.goto(url)
            fallback.locator('#username').fill('404');fallback.locator('#password').fill('123456')
            fallback.get_by_role('button',name='登录工作台').click()
            expect(fallback.frame_locator('iframe').locator('#fail')).to_be_visible()
            fallback.locator('.workflow-accessible summary').click()
            expect(fallback.locator('.workflow-accessible')).to_contain_text('模型待训练接入')
            browser.close()
        assert not errors, errors
        assert not console, console
        (output/'result.json').write_text(json.dumps({'passed':True,'page_errors':errors,'console_errors':console},ensure_ascii=False,indent=2),encoding='utf-8')
        print(output)
    finally:
        app.extensions['drone_receiver'].stop_event.set()
        server.shutdown()

if __name__=='__main__':run()
