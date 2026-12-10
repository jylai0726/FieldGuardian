"""Start the existing local supervisor and open the browser after readiness."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
APP_URL = 'http://127.0.0.1:5000/'
READY_FILE = 'static/launcher-ready.svg'


def preflight(root=ROOT):
    vendor = root / '.vendor/ml'
    if vendor.is_dir() and str(vendor) not in sys.path:
        sys.path.insert(0, str(vendor))
    required = ('flask', 'PIL', 'torch', 'torchvision', 'ultralytics')
    missing = [name for name in required if importlib.util.find_spec(name) is None]
    release = root / 'models/release'
    files = ['manifest.json', 'router.pt', 'wheat.pt', 'corn.pt', 'soybean.pt']
    absent = [f'models/release/{name}' for name in files if not (release / name).is_file()]
    return {'passed': not missing and not absent, 'missing_dependencies': missing,
            'missing_files': absent, 'python': sys.executable}


def owned_supervisor(root=ROOT):
    try:
        record = json.loads((root / 'runtime/processes.json').read_text(encoding='utf-8'))
        return record['supervisor'] == os.getpid() and Path(record['root']).resolve() == root.resolve()
    except (OSError, ValueError, KeyError, TypeError):
        return False


def service_ready(root=ROOT, url=APP_URL):
    """Check the application marker, bypassing machine-wide HTTP proxies."""
    try:
        expected = (root / READY_FILE).read_bytes()
        with build_opener(ProxyHandler({})).open(url + READY_FILE, timeout=1) as response:
            return response.status == 200 and response.read(len(expected) + 1) == expected
    except (OSError, URLError, ValueError):
        return False


def open_when_ready(stop, root=ROOT, url=APP_URL, opener=webbrowser.open, timeout=45):
    deadline = time.monotonic() + timeout
    while not stop.is_set() and time.monotonic() < deadline:
        if owned_supervisor(root) and service_ready(root, url):
            try:
                opened = opener(url)
            except Exception:
                opened = False
            print('浏览器已打开。' if opened else '请在浏览器中打开 ' + url, flush=True)
            return
        stop.wait(.25)
    if not stop.is_set():
        print('尚未自动打开浏览器，请查看启动日志；服务就绪后可双击“打开农田卫士.html”。', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Check prerequisites without starting services')
    parser.add_argument('--no-browser', action='store_true', help='Start without opening a browser')
    args = parser.parse_args()
    report = preflight()
    if args.check:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report['passed'] else 1
    if not report['passed']:
        print('启动条件尚未满足：', flush=True)
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        print('请先按 README.md 安装 Python 和依赖，或检查解压文件是否完整。', flush=True)
        print('安装命令：python -m pip install -r requirements.txt -r requirements-ml.txt', flush=True)
        return 1
    print('正在启动农田卫士。请保留此窗口，服务就绪后会自动打开网页。', flush=True)
    print('如需停止，按 Ctrl+C，或运行 stop-system.ps1。', flush=True)
    sys.path.insert(0, str(ROOT / 'scripts'))
    from run_system import run
    stop = threading.Event()
    worker = None
    if not args.no_browser:
        worker = threading.Thread(target=open_when_ready, args=(stop,), daemon=True)
        worker.start()
    try:
        run(public=False)
        return 0
    except KeyboardInterrupt:
        print('农田卫士已停止。', flush=True)
        return 0
    except Exception as exc:
        print('启动失败：' + str(exc), flush=True)
        print('请检查5000/5001端口及 runtime 中的日志。', flush=True)
        return 1
    finally:
        stop.set()
        if worker is not None:
            worker.join(timeout=2)


if __name__ == '__main__':
    raise SystemExit(main())
