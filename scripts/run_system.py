"""Own the processes started for this demo; never stop unrelated Python processes."""
import argparse
import json
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime,timedelta,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
RUNTIME=ROOT/'runtime'
PUBLIC=RUNTIME/'public-phone.json'
STOP=RUNTIME/'stop.request'
PROCESSES=RUNTIME/'processes.json'


def free_port(port):
    with socket.socket() as probe:
        return probe.connect_ex(('127.0.0.1',port))!=0


def run(public=False):
    RUNTIME.mkdir(exist_ok=True)
    for port in [5000,5001]:
        if not free_port(port):raise RuntimeError(f'Port {port} is in use. Stop the existing FarmGuard window before starting this launcher.')
    tunnel_file=ROOT/'tools'/'cloudflared.exe'
    if public and not tunnel_file.exists():raise RuntimeError('tools/cloudflared.exe is missing; see docs/phone-public.md')
    STOP.unlink(missing_ok=True)
    PUBLIC.unlink(missing_ok=True)
    children=[];logs=[]
    env=os.environ.copy();env['FARMGUARD_PHONE_MODE']='1';env['PYTHONUNBUFFERED']='1'
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    lock=None
    try:
        lock=(RUNTIME/'launcher.lock').open('x')
        for label, extra in [('app', ['serve']), ('phone_gateway', ['serve', '--phone-gateway'])]:
            log=(RUNTIME/(label+'.log')).open('a',encoding='utf-8');logs.append(log)
            children.append(subprocess.Popen([sys.executable,'-m','fieldguardian',*extra],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags))
        print('Desktop: http://127.0.0.1:5000',flush=True)
        for _ in range(100):
            if all(not free_port(p) for p in (5000,5001)):break
            if any(c.poll() is not None for c in children):raise RuntimeError('Application startup failed. Check runtime/*.log')
            time.sleep(.1)
        else:raise RuntimeError('Application startup timed out')
        if public:
            events=queue.Queue()
            tunnel=subprocess.Popen([str(tunnel_file),'tunnel','--url','http://127.0.0.1:5001','--no-autoupdate','--protocol','http2'],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=flags)
            children.append(tunnel)
            def read_log():
                with (RUNTIME/'cloudflared.log').open('w',encoding='utf-8') as out:
                    for line in tunnel.stdout:
                        out.write(line);out.flush();events.put(line)
            threading.Thread(target=read_log,daemon=True).start()
            url=None;registered=False;deadline=time.monotonic()+90
            while time.monotonic()<deadline and not (url and registered):
                if tunnel.poll() is not None:raise RuntimeError('Temporary tunnel exited; see runtime/cloudflared.log')
                try:line=events.get(timeout=.5)
                except queue.Empty:continue
                match=re.search(r'https://[a-z0-9-]+\.trycloudflare\.com',line)
                if match:url=match[0]
                if 'Registered tunnel connection' in line:registered=True
            if not (url and registered):raise RuntimeError('Temporary public connection unavailable. Check runtime/cloudflared.log and network access.')
            PUBLIC.write_text(json.dumps({'url':url,'expires_at':(datetime.now(timezone.utc)+timedelta(hours=12)).isoformat()}),encoding='utf-8')
            print('Public phone gateway connected. Refresh the upload page to generate a QR link.',flush=True)
        PROCESSES.write_text(json.dumps({'root':str(ROOT),'supervisor':os.getpid(),'children':[c.pid for c in children],'started_at':datetime.now(timezone.utc).isoformat(),'public':public}),encoding='utf-8')
        print('Press Ctrl+C or run stop-system.ps1 to stop only this instance.',flush=True)
        while not STOP.exists():
            if any(c.poll() is not None for c in children):raise RuntimeError('A service exited; see runtime logs.')
            time.sleep(.5)
    finally:
        PUBLIC.unlink(missing_ok=True)
        for child in reversed(children):
            if child.poll() is None:child.terminate()
        for child in reversed(children):
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:child.kill();child.wait(timeout=5)
        for log in logs:log.close()
        if lock:
            lock.close()
            (RUNTIME/'launcher.lock').unlink(missing_ok=True)
            PROCESSES.unlink(missing_ok=True)
        STOP.unlink(missing_ok=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--public',action='store_true')
    args=parser.parse_args()
    try:run(args.public)
    except KeyboardInterrupt:print('FarmGuard stopped.')
    except Exception as exc:print(str(exc),file=sys.stderr);sys.exit(1)
