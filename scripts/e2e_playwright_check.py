"""Playwright Headless E2E Regression Verification (Zero Console Error / Zero CSP Violation Gate)."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402
from fieldguardian.app.desktop_runtime import DesktopServerManager  # noqa: E402


def main() -> int:
    console_errors: list[str] = []
    page_errors: list[str] = []
    visited: list[str] = []

    with tempfile.TemporaryDirectory(prefix="fg_e2e_") as tmp:
        tmp_path = Path(tmp)
        mgr = DesktopServerManager(
            host="127.0.0.1",
            port=0,
            enable_phone_gateway=False,
            app_config={
                "DATABASE": str(tmp_path / "e2e.sqlite3"),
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
            assert mgr.wait_until_ready(timeout=15.0), "Waitress failed to start for E2E"
            with sync_playwright() as pw:
                browser = None
                for channel in ("msedge", "chrome", None):
                    try:
                        browser = pw.chromium.launch(headless=True, channel=channel) if channel else pw.chromium.launch(headless=True)
                        break
                    except Exception:
                        continue
                if browser is None:
                    raise RuntimeError("No Chromium/Edge browser available for Playwright E2E")

                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()
                failed_responses: list[str] = []
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.on("response", lambda resp: failed_responses.append(f"{resp.status} {resp.url}") if resp.status >= 400 else None)

                # 1. Login page & sign in
                page.goto(f"{base_url}/login", wait_until="domcontentloaded")
                page.fill("#username", "404")
                page.fill("#password", "123456")
                page.click("#login-submit")
                page.wait_for_url(f"{base_url}/", timeout=10000)
                page.wait_for_selector(".role-badge", timeout=10000)
                page.wait_for_selector(".v2-card", timeout=10000)
                visited.append("cockpit")

                # 2. Live Camera Tab (verify zero overlap & clean form controls)
                page.goto(f"{base_url}/#upload", wait_until="domcontentloaded")
                live_tab = page.locator('button[data-action="upload-tab"][data-type="live_camera"]')
                live_tab.wait_for(state="visible", timeout=8000)
                live_tab.click()
                page.wait_for_selector("#cam-config-form", timeout=8000)
                visited.append("live_camera")

                # 3. Routes & Registry & Closed Loop & Governance
                for h in ("routes", "registry", "closedloop", "governance"):
                    page.goto(f"{base_url}/#{h}", wait_until="domcontentloaded")
                    page.wait_for_selector(".v2-card", timeout=10000)
                    visited.append(h)

                # 4. 3D Workflow Scene New <-> Legacy switch
                page.goto(f"{base_url}/workflow-scene", wait_until="domcontentloaded")
                page.wait_for_selector(".btn.switch-ver", timeout=8000)
                page.click(".btn.switch-ver")
                page.wait_for_url(f"{base_url}/workflow-scene/legacy", timeout=8000)
                page.wait_for_selector(".btn.switch-ver.to-new", timeout=8000)
                visited.append("workflow_new_and_legacy")

                # 5. Offline OpenAPI 3.0 Docs Explorer
                page.goto(f"{base_url}/api/docs", wait_until="domcontentloaded")
                page.wait_for_selector(".docs-group", timeout=8000)
                visited.append("openapi_docs")

                context.close()
                browser.close()
        finally:
            mgr.shutdown()

    # Ignore only WebGL software context failure in headless CI if any; strict zero CSP/JS errors
    real_console_errors = [e for e in console_errors if "WebGL" not in e and "Three.js" not in e]
    report = {
        "passed": len(real_console_errors) == 0 and len(page_errors) == 0,
        "visited": visited,
        "failed_responses": failed_responses,
        "console_errors": real_console_errors,
        "page_errors": page_errors,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
