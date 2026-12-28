"""Real local concurrency & latency load benchmark against Waitress WSGI server."""
from __future__ import annotations

import concurrent.futures
import http.cookiejar
import json
import os
import re
import statistics
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fieldguardian.app.desktop_runtime import DesktopServerManager  # noqa: E402


def _bench_endpoint(url: str, opener, total_requests: int, concurrency: int) -> dict:
    latencies_ms: list[float] = []
    errors = 0

    def _one(_idx: int) -> tuple[bool, float]:
        t0 = time.perf_counter()
        try:
            with opener.open(url, timeout=10.0) as resp:
                resp.read()
                ok = 200 <= resp.status < 300
        except Exception:
            ok = False
        return ok, (time.perf_counter() - t0) * 1000.0

    wall0 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        for ok, ms in pool.map(_one, range(total_requests)):
            latencies_ms.append(ms)
            if not ok:
                errors += 1
    wall = max(time.perf_counter() - wall0, 1e-6)
    latencies_ms.sort()

    def _pct(p: float) -> float:
        idx = min(len(latencies_ms) - 1, max(0, int(round((p / 100.0) * (len(latencies_ms) - 1)))))
        return round(latencies_ms[idx], 2)

    return {
        "requests": total_requests,
        "concurrency": concurrency,
        "errors": errors,
        "error_rate_pct": round((errors / total_requests) * 100.0, 2),
        "qps": round(total_requests / wall, 2),
        "p50_ms": _pct(50),
        "p95_ms": _pct(95),
        "p99_ms": _pct(99),
        "mean_ms": round(statistics.mean(latencies_ms), 2),
    }


def main() -> int:
    out_dir = ROOT / "docs" / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="fg_load_") as tmp:
        tmp_path = Path(tmp)
        mgr = DesktopServerManager(
            host="127.0.0.1",
            port=0,
            enable_phone_gateway=False,
            app_config={
                "DATABASE": str(tmp_path / "bench.sqlite3"),
                "UPLOAD_DIR": str(tmp_path / "uploads"),
                "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
                "REGISTRY_DIR": str(tmp_path / "registry"),
                "BACKUP_DIR": str(tmp_path / "backups"),
                "MODEL_AUTOLOAD": False,
                "ANALYSIS_BACKGROUND": False,
            },
        )
        base_url = mgr.start()
        try:
            assert mgr.wait_until_ready(timeout=15.0), "Waitress server failed to start"
            cj = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
            login_html = opener.open(f"{base_url}/login").read().decode("utf-8")
            tok = re.search(r'name="csrf_token" value="([^"]+)"', login_html).group(1)
            opener.open(
                urllib.request.Request(
                    f"{base_url}/login",
                    data=urllib.parse.urlencode({"username": "404", "password": "123456", "csrf_token": tok}).encode(),
                )
            ).read()

            # Warmup
            opener.open(f"{base_url}/api/v2/cockpit").read()

            targets = [
                ("GET /api/health/ready", f"{base_url}/api/health/ready", 240, 12),
                ("GET /api/v2/cockpit", f"{base_url}/api/v2/cockpit", 120, 8),
                ("GET /api/camera/status", f"{base_url}/api/camera/status", 240, 12),
                ("GET /api/registry/models", f"{base_url}/api/registry/models", 180, 10),
                ("GET /api/openapi.json", f"{base_url}/api/openapi.json", 120, 8),
            ]
            results = {}
            for label, url, n_req, conc in targets:
                results[label] = _bench_endpoint(url, opener, n_req, conc)
        finally:
            mgr.shutdown()

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "server": "Waitress 3.x (threads=12, SQLite WAL)",
        "endpoints": results,
    }
    (out_dir / "load_benchmark_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Waitress 生产服务器并发性能与响应时延基准报告",
        "",
        f"- 服务端配置：`Waitress WSGI (threads=12)` + `SQLite WAL`",
        f"- 采集时间：`{report['generated_at']}`",
        "",
        "| 接口端点 | 总请求数 | 并发线程 | 吞吐 QPS | P50 (ms) | P95 (ms) | P99 (ms) | 错误率 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for label, m in results.items():
        lines.append(
            f"| `{label}` | {m['requests']} | {m['concurrency']} | **{m['qps']}** | {m['p50_ms']} | {m['p95_ms']} | {m['p99_ms']} | {m['error_rate_pct']}% |"
        )
    (out_dir / "load_benchmark_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
