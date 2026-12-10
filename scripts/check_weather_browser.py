"""Isolated interactive acceptance, with controlled adverse weather and real dataset reads."""
import json
import logging
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree

from PIL import Image
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'.vendor'))
from farmguard.scheduling import SHANGHAI
from farmguard.weather import WeatherUnavailable
from farmguard.web import create_app

FORMAL=ROOT


class ControlledWeather:
    def __init__(self):self.offline=False;self.bad=False;self.forces=[]
    def forecast(self,latitude,longitude,force=False):
        self.forces.append(force)
        if self.offline:raise WeatherUnavailable('测试：网络暂不可用')
        now=datetime.now(SHANGHAI)
        start=now.replace(hour=0,minute=0,second=0,microsecond=0)
        return {'provider':'Controlled browser test','cached':False,'latitude':latitude,'longitude':longitude,
                'fetched_at':now.isoformat(),'note':'Controlled verification fixture, not an observation',
                'hours':[{'at':(start+timedelta(hours=h)).isoformat(timespec='minutes'),'temperature':22,
                          'wind':2,'gust':30 if self.bad else 3,'rain':0,'visibility':10000,'code':0,
                          'is_day':int(7<=h%24<18),'weather':'晴','missing':[]} for h in range(96)]}


def run():
    output=ROOT/'artifacts/weather-browser'/uuid4().hex;output.mkdir(parents=True)
    provider=ControlledWeather()
    app=create_app({'DATABASE':str(output/'isolated.sqlite3'),'UPLOAD_DIR':str(output/'uploads'),
                    'DATASET_SOURCE':str(FORMAL/'datasets/original'),
                    'DATASET_CATALOG':str(FORMAL/'datasets/metadata/catalog.sqlite3'), 'WEATHER_ADAPTER':provider})
    server=make_server('127.0.0.1',0,app,threaded=True)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{server.server_port}'
    errors=[]
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True,args=['--no-proxy-server'])
            page=browser.new_page(viewport={'width':1440,'height':1040},accept_downloads=True)
            expect.set_options(timeout=15000)
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(url,wait_until='domcontentloaded',timeout=45000)
            page.locator('#username').fill('404');page.locator('#password').fill('123456')
            page.get_by_role('button',name='登录工作台').click()
            page.goto(url+'#overview')
            expect(page.locator('#main h1')).to_have_text('监测总览')
            print('Logged in; checking fullscreen and class legends.',flush=True)
            page.locator('#fullscreen-toggle').click()
            expect(page.locator('#fullscreen-toggle')).to_have_attribute('aria-pressed','true')
            assert page.evaluate('Boolean(document.fullscreenElement)')
            page.goto(url+'#dataset')
            expect(page.locator('#main h1')).to_have_text('数据集概览')
            expect(page.locator('.treemap-legend>div')).to_have_count(20)
            expect(page.locator('.treemap-legend')).to_contain_text('大豆 · 猝死综合征')
            expect(page.locator('.treemap-legend')).to_contain_text('大豆 · 健康')
            soybean=page.locator('.treemap-legend [data-dataset-crop=soybean]')
            assert soybean.count()==7
            assert sum(int(s.locator('strong').inner_text().replace(',','')) for s in soybean.all())==21
            page.locator('[data-tree-crop=soybean]').click()
            expect(page.locator('.treemap-legend>div')).to_have_count(7)
            expect(page.locator('svg.treemap')).to_contain_text('猝死综合征 310')
            page.locator('[data-tree-crop=""]').click()
            page.locator('#chart-export-format').select_option('svg')
            with page.expect_download() as download:page.locator('[data-viz-export=dataset]').click()
            dest=output/'all-class-legends.svg';download.value.save_as(dest)
            ElementTree.parse(dest)
            svg=dest.read_text(encoding='utf-8')
            for label in ['耙点病','猝死综合征','黄化花叶病','蛙眼病','细菌性斑点病','锈病','健康']:
                assert '大豆 · '+label in svg
            page.locator('#chart-export-format').select_option('png')
            with page.expect_download() as download:page.locator('[data-viz-export=dataset]').click()
            dest=output/'all-class-legends.png';download.value.save_as(dest)
            with Image.open(dest) as exported:assert exported.width==2880 and exported.height>1800
            soybean.first.click()
            expect(page.locator('#dataset-filters [name=crop]')).to_have_value('soybean')
            page.locator('[data-dataset-reset]').click()
            # Escape must update the button even though the button itself was not clicked.
            page.keyboard.press('Escape')
            expect(page.locator('#fullscreen-toggle')).to_have_attribute('aria-pressed','false')
            page.locator('#fullscreen-toggle').click()
            page.locator('#fullscreen-toggle').click()
            expect(page.locator('#fullscreen-toggle')).to_have_attribute('aria-pressed','false')
            # Permission refusal must restore a usable button and show a clear message.
            page.evaluate("() => {window.savedRequestFullscreen=document.documentElement.requestFullscreen; document.documentElement.requestFullscreen=()=>Promise.reject(new Error('denied'));}")
            page.locator('#fullscreen-toggle').click()
            expect(page.locator('#toast')).to_contain_text('未允许进入全屏')
            expect(page.locator('#fullscreen-toggle')).to_be_enabled()
            page.evaluate('() => {document.documentElement.requestFullscreen=window.savedRequestFullscreen;}')
            print('Fullscreen and chart exports passed; checking weather interactions.',flush=True)
            # Fill the real field dialog, rather than bypassing coordinate form handling.
            page.goto(url+'#fields')
            page.get_by_role('button',name='新建田块').first.click()
            page.locator('#field-form [name=name]').fill('浏览器验收田块')
            page.locator('#field-form [name=crop]').select_option('wheat')
            page.locator('#field-form [name=latitude]').fill('34.75')
            page.locator('#field-form [name=longitude]').fill('113.63')
            page.get_by_role('button',name='保存田块').click()
            expect(page.locator('#dialog')).not_to_be_visible()
            page.goto(url+'#capture')
            expect(page.locator('#capture-evaluate')).to_be_visible()
            page.locator('#capture-evaluate [name=field_id]').select_option(index=1)
            tomorrow=(datetime.now(SHANGHAI)+timedelta(days=1)).replace(hour=9,minute=0,second=0,microsecond=0)
            page.locator('#capture-evaluate [name=at]').fill(tomorrow.strftime('%Y-%m-%dT%H:%M'))
            # Make this test independent of the calendar month.
            page.locator('#capture-rules [name=months_wheat]').fill(','.join(map(str,range(1,13))))
            page.locator('#capture-rules [type=submit]').click()
            expect(page.locator('#toast')).to_contain_text('拍摄规则已保存')
            print('Coordinate dialog and rules passed.',flush=True)
            page.locator('[data-capture-windows]').click()
            expect(page.locator('.weather-hour')).to_have_count(48)
            assert page.locator('.weather-hour.eligible').count()>0
            page.locator('.window-card').first.click()
            expect(page.locator('#capture-result .capture-assessment')).to_contain_text('条件满足')
            expect(page.locator('.assessment-check')).to_have_count(13)
            print('Recommendations and assessment passed.',flush=True)
            page.get_by_role('button',name='评估并创建拍摄单').click()
            expect(page.locator('#capture-result')).to_contain_text('已派发拍摄单')
            assert True in provider.forces
            page.get_by_role('button',name='评估并创建拍摄单').click()
            expect(page.locator('#capture-result')).to_contain_text('未重复派发')
            page.get_by_role('button',name='刷新派发记录').click()
            expect(page.locator('[data-capture-recheck]')).to_have_count(1)
            provider.bad=True
            page.locator('[data-capture-recheck]').click()
            expect(page.locator('#dialog')).to_be_visible()
            expect(page.locator('#dialog .capture-assessment')).to_contain_text('暂不派发')
            page.locator('#dialog [aria-label=关闭详情]').click()
            page.locator('#capture-evaluate [name=field_id]').select_option(index=1)
            page.locator('#capture-evaluate [name=at]').fill(tomorrow.strftime('%Y-%m-%dT%H:%M'))
            provider.offline=True
            page.locator('[data-capture-preview]').click()
            expect(page.locator('#capture-result .capture-assessment')).to_contain_text('资料不足')
            expect(page.locator('#capture-result')).to_contain_text('网络暂不可用')
            page.locator('[data-capture-windows]').click()
            expect(page.locator('#capture-windows')).to_contain_text('资料不足')
            provider.offline=False;provider.bad=False
            print('Dispatch, recheck, and unavailable weather passed.',flush=True)
            page.locator('#capture-evaluate [name=weather_source]').select_option('manual_input')
            expect(page.locator('#capture-manual')).to_be_visible()
            for key,value in {'temperature':'22','wind':'2','gust':'3','rain':'0','visibility':'10000'}.items():
                page.locator(f'#capture-evaluate [name={key}]').fill(value)
            page.locator('#capture-evaluate [name=is_day]').select_option('1')
            page.locator('#capture-evaluate [name=manual_confirmed]').check()
            page.locator('[data-capture-preview]').click()
            expect(page.locator('#capture-result .capture-assessment')).to_contain_text('条件满足')
            page.locator('#capture-evaluate [name=weather]').select_option('雷雨')
            page.locator('[data-capture-preview]').click()
            expect(page.locator('#capture-result .capture-assessment')).to_contain_text('暂不派发')
            for width in [390,768,1440,1920]:
                print(f'Checking responsive width {width}.',flush=True)
                page.set_viewport_size({'width':width,'height':900})
                for route in ['dataset','capture','fields','upload','photos','calendar','models','notifications']:
                    page.goto(url+'#'+route)
                    expect(page.locator('#main .loading')).to_have_count(0)
                    expect(page.locator('#main h1')).to_be_visible()
                    assert not page.evaluate('document.documentElement.scrollWidth>innerWidth'),(route,width)
                page.goto(url+'#capture')
                page.locator('#capture-evaluate [name=field_id]').select_option(index=1)
                page.locator('[data-capture-windows]').click()
                expect(page.locator('.weather-hour')).to_have_count(48)
                assert not page.evaluate('document.documentElement.scrollWidth>innerWidth'),('windows',width)
            assert not errors,errors
            browser.close()
        report={'passed':True,'checks':['soybean labels/counts','focused crop tree','clickable class legend','complete SVG/PNG export',
                 'fullscreen enter/exit/Escape/denied','coordinate dialog','48-hour recommendations','whole-window checks',
                 'dispatch refetch/deduplication','pre-execution recheck','offline unknown','manual weather and thunderstorm',
                 '390/768/1440/1920 widths'], 'uses_controlled_weather':True,'formal_business_data_modified':False,
                 'artifacts':str(output)}
        (ROOT.parent/'weather-browser-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=True))
    except Exception:
        print(json.dumps({'browser_errors':errors,'output':str(output)},ensure_ascii=True),flush=True)
        raise
    finally:server.shutdown();server.server_close()


if __name__=='__main__':run()
