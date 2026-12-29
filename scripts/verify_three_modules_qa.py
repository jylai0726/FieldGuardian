"""Reproducible browser, offline delivery, and performance verification harness for FieldGuardian M/D/A/Q/G acceptance.

Strictly isolated: uses temporary directories and temporary SQLite databases only.
Never modifies real data/farmguard.sqlite3, data/uploads/, or models/ weights.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import platform
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PIL import Image
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from fieldguardian.app.db import get_db
from fieldguardian.app.web import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
LOGGER = logging.getLogger("verify_three_modules_qa")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
OUT_DIR = REPO_ROOT / "docs" / "verification" / "v4.7-three-modules"
SHOT_DIR = OUT_DIR / "screenshots"
TZ = timezone(timedelta(hours=8))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _LocalServer:
    def __init__(self, app, port: int):
        self.server = make_server("127.0.0.1", port, app, threaded=True)
        self.port = port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> str:
        self.thread.start()
        return f"http://127.0.0.1:{self.port}"

    def __exit__(self, *_args):
        self.server.shutdown()
        self.server.server_close()


def _create_sample_image(path: Path, color: tuple[int, int, int] = (72, 140, 62)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (320, 240), color=color)
    img.save(path, format="JPEG", quality=85)


def _seed_qa_dataset(app, upload_dir: Path) -> dict[str, Any]:
    """Seed realistic synthetic multi-crop records (including A4 cases + pagination > 24 rows + real image files)."""
    ts_base = datetime(2026, 5, 10, 9, 0, tzinfo=TZ)
    with app.app_context():
        db = get_db()
        f1 = db.execute(
            "INSERT INTO fields(name, crop, region, created_at) VALUES ('郑州东区麦田1号', 'wheat', '郑州', ?)",
            (ts_base.isoformat(),),
        ).lastrowid
        f2 = db.execute(
            "INSERT INTO fields(name, crop, region, created_at) VALUES ('郑州西区玉米2号', 'corn', '郑州', ?)",
            (ts_base.isoformat(),),
        ).lastrowid
        f3 = db.execute(
            "INSERT INTO fields(name, crop, region, created_at) VALUES ('许昌大豆示范田', 'soybean', '许昌', ?)",
            (ts_base.isoformat(),),
        ).lastrowid

        t_real = db.execute(
            "INSERT INTO tasks(name, channel, source, import_type, field_id, crop, captured_at, is_demo, created_at) VALUES ('QA真实巡检任务', 'local', 'drone', 'drone_import', ?, 'wheat', ?, 0, ?)",
            (f1, ts_base.isoformat(), ts_base.isoformat()),
        ).lastrowid
        t_corn = db.execute(
            "INSERT INTO tasks(name, channel, source, import_type, field_id, crop, captured_at, is_demo, created_at) VALUES ('QA玉米巡检任务', 'local', 'drone', 'drone_import', ?, 'corn', NULL, 0, ?)",
            (f2, ts_base.isoformat()),
        ).lastrowid
        t_soy = db.execute(
            "INSERT INTO tasks(name, channel, source, import_type, field_id, crop, captured_at, is_demo, created_at) VALUES ('QA大豆巡检任务', 'local', 'drone', 'drone_import', ?, 'soybean', ?, 0, ?)",
            (f3, ts_base.isoformat(), ts_base.isoformat()),
        ).lastrowid
        t_demo = db.execute(
            "INSERT INTO tasks(name, channel, source, import_type, field_id, crop, captured_at, is_demo, created_at) VALUES ('QA演示任务', 'local', 'drone', 'drone_import', ?, 'wheat', ?, 1, ?)",
            (f1, ts_base.isoformat(), ts_base.isoformat()),
        ).lastrowid

        _create_sample_image(upload_dir / "qa_wheat.jpg", (94, 148, 66))
        _create_sample_image(upload_dir / "qa_corn.jpg", (128, 152, 54))
        _create_sample_image(upload_dir / "qa_soy.jpg", (68, 134, 82))

        photo_ids: list[int] = []
        samples = [
            (t_real, "wheat", "条锈病", 0.88, "confirmed", "条锈病", True, "qa_wheat.jpg"),
            (t_real, "wheat", "条锈病", 0.56, "corrected", "叶锈病", False, "qa_wheat.jpg"),
            (t_real, "wheat", "白粉病", 0.77, None, None, False, "qa_wheat.jpg"),
            (t_real, "wheat", "健康", 0.94, "confirmed", "健康", False, "qa_wheat.jpg"),
            (t_corn, "corn", "普通锈病", 0.84, "confirmed", "普通锈病", True, "qa_corn.jpg"),
            (t_corn, "corn", "北方叶枯病", 0.62, "corrected", "灰斑病", False, "qa_corn.jpg"),
            (t_soy, "soybean", "蛙眼病", 0.81, "confirmed", "蛙眼病", True, "qa_soy.jpg"),
            (t_soy, "soybean", "霜霉病", 0.48, None, None, False, "qa_soy.jpg"),
        ]
        # Insert 30 real photos so pagination (page_size=24 -> 2 pages) is visibly exercised
        for i in range(30):
            tid, crop, pred_lbl, conf, rev_act, rev_lbl, notify, img_name = samples[
                i % len(samples)
            ]
            created = (ts_base + timedelta(hours=i * 3)).isoformat()
            pid = db.execute(
                """INSERT INTO photos(task_id, filename, storage_key, sha256, size, width, height,
                     upload_status, analysis_status, review_status, created_at)
                   VALUES (?, ?, ?, ?, 4096, 320, 240, 'success', 'completed', ?, ?)""",
                (
                    tid,
                    f"qa_{i + 1:02d}_{crop}.jpg",
                    img_name,
                    f"sha_qa_{i}",
                    rev_act or "pending",
                    created,
                ),
            ).lastrowid
            photo_ids.append(pid)
            payload = json.dumps(
                {
                    "crop_confidence": 0.97,
                    "inference_ms": 14.5 + (i % 5),
                    "model_family": "YOLOv8n-cls ONNX",
                    "task_type": "classify",
                    "disease_candidates": [
                        {"label": pred_lbl, "confidence": conf},
                        {"label": "健康", "confidence": round(max(0.01, 1.0 - conf), 3)},
                    ],
                },
                ensure_ascii=False,
            )
            pr_id = db.execute(
                """INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at)
                   VALUES (?, ?, 0.97, ?, ?, 'completed', ?)""",
                (pid, crop, f"{crop}-yolov8n-cls-v2-img224", payload, created),
            ).lastrowid
            if rev_act:
                rv_id = db.execute(
                    """INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, created_at)
                       VALUES (?, ?, ?, ?, ?, '404', ?)""",
                    (pid, pr_id, rev_act, crop, rev_lbl, created),
                ).lastrowid
                if notify:
                    db.execute(
                        """INSERT INTO notifications(photo_id, review_id, status, created_at, updated_at)
                           VALUES (?, ?, 'sent', ?, ?)""",
                        (pid, rv_id, created, created),
                    )

        # Also add 1 real wheat detector photo with real bounding boxes for A-03 layer switching
        det_pid = db.execute(
            """INSERT INTO photos(task_id, filename, storage_key, sha256, size, width, height,
                 upload_status, analysis_status, review_status, created_at)
               VALUES (?, 'qa_det_bbox.jpg', 'qa_wheat.jpg', 'sha_qa_det', 4096, 320, 240, 'success', 'completed', 'pending', ?)""",
            (t_real, (ts_base + timedelta(days=2)).isoformat()),
        ).lastrowid
        det_payload = json.dumps(
            {
                "crop_confidence": 0.98,
                "inference_ms": 26.4,
                "model_family": "YOLOv8n-det Weakly-Supervised ONNX",
                "task_type": "detect",
                "severity_method": "yolo_detect_onnx",
                "disease_candidates": [{"label": "病斑区域", "confidence": 0.71}],
                "detections": [
                    {"label": "lesion", "confidence": 0.71, "bbox": [48, 42, 168, 148]},
                    {"label": "lesion", "confidence": 0.63, "bbox": [182, 95, 275, 190]},
                ],
            },
            ensure_ascii=False,
        )
        db.execute(
            """INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at)
               VALUES (?, 'wheat', 0.98, 'wheat-lesion-det-v1-320', ?, 'completed', ?)""",
            (det_pid, det_payload, (ts_base + timedelta(days=2)).isoformat()),
        )

        # Demo photos (isolated)
        for j in range(3):
            dpid = db.execute(
                """INSERT INTO photos(task_id, filename, storage_key, sha256, size, width, height,
                     upload_status, analysis_status, review_status, created_at)
                   VALUES (?, ?, 'qa_wheat.jpg', ?, 4096, 320, 240, 'success', 'completed', 'confirmed', ?)""",
                (t_demo, f"demo_{j + 1}.jpg", f"sha_demo_{j}", ts_base.isoformat()),
            ).lastrowid
            dpr = db.execute(
                """INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at)
                   VALUES (?, 'wheat', 0.95, 'wheat-yolov8n-cls-v2-img224', '{"task_type":"classify","disease_candidates":[{"label":"条锈病","confidence":0.91}]}', 'completed', ?)""",
                (dpid, ts_base.isoformat()),
            ).lastrowid
            db.execute(
                """INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, created_at)
                   VALUES (?, ?, 'confirmed', 'wheat', '条锈病', '404', ?)""",
                (dpid, dpr, ts_base.isoformat()),
            )

        db.commit()
    return {"cls_photo_id": photo_ids[0], "det_photo_id": det_pid, "field_id": f1}


def _login_browser(page, base_url: str) -> None:
    page.goto(f"{base_url}/login", wait_until="domcontentloaded")
    page.fill('input[name="username"]', "404")
    page.fill('input[name="password"]', "123456")
    page.click('button[type="submit"]')
    page.wait_for_selector("#navigation", timeout=15000)


def _check_no_page_overflow(page) -> dict[str, Any]:
    return page.evaluate(
        """() => ({
            scrollWidth: document.documentElement.scrollWidth,
            clientWidth: document.documentElement.clientWidth,
            overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth + 2
        })"""
    )


def _set_theme(page, theme: str) -> None:
    current = page.evaluate("() => document.documentElement.getAttribute('data-theme') || 'dark'")
    if current != theme:
        page.click("#theme-toggle")
        page.wait_for_timeout(250)


def run_ui_and_responsive_qa() -> dict[str, Any]:
    LOGGER.info("=== Part 1: Multi-Viewport, Dark/Light, Interactive & G4 QA ===")
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    results: dict[str, Any] = {"console_errors": [], "page_errors": [], "checks": {}}

    with tempfile.TemporaryDirectory(prefix="fg_ui_qa_") as td:
        tmp = Path(td)
        uploads = tmp / "uploads"
        app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(tmp / "ui_qa.sqlite3"),
                "UPLOAD_DIR": str(uploads),
                "DRONE_RETURN_DIR": str(tmp / "drone_return"),
                "REGISTRY_DIR": str(tmp / "registry"),
                "BACKUP_DIR": str(tmp / "backups"),
                "RUNTIME_DIR": str(tmp / "runtime"),
                "MODEL_AUTOLOAD": False,
                "ANALYSIS_BACKGROUND": False,
            }
        )
        seeded = _seed_qa_dataset(app, uploads)

        with _LocalServer(app, _free_port()) as base_url, sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 768})
            page = context.new_page()
            page.on(
                "console",
                lambda msg: (
                    results["console_errors"].append(msg.text) if msg.type == "error" else None
                ),
            )
            page.on("pageerror", lambda err: results["page_errors"].append(str(err)))

            _login_browser(page, base_url)
            _set_theme(page, "dark")

            # ---------------- M-01 & M-02: Model Registry ----------------
            page.goto(f"{base_url}/#registry", wait_until="domcontentloaded")
            page.wait_for_selector(".mr-card", timeout=15000)
            page.wait_for_timeout(400)

            cards_1366 = page.evaluate(
                """() => Array.from(document.querySelectorAll('.mr-card')).map(el => {
                    const r = el.getBoundingClientRect();
                    return { id: el.dataset.mrCard || '', x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
                })"""
            )
            is_2x2_1366 = (
                len(cards_1366) >= 4
                and abs(cards_1366[0]["y"] - cards_1366[1]["y"]) <= 8
                and abs(cards_1366[2]["y"] - cards_1366[3]["y"]) <= 8
                and cards_1366[0]["x"] < cards_1366[1]["x"]
                and cards_1366[2]["y"] > cards_1366[0]["y"]
            )
            page.screenshot(path=str(SHOT_DIR / "after_registry_1366_dark.png"))

            # Light theme screenshot
            _set_theme(page, "light")
            page.screenshot(path=str(SHOT_DIR / "after_registry_1366_light.png"))
            _set_theme(page, "dark")

            # Register 5th test plugin via API -> reload -> verify row 3 & toggle does NOT open drawer
            csrf = page.locator('meta[name="csrf-token"]').get_attribute("content")
            reg_status = page.evaluate(
                """async (csrf) => {
                    const r = await fetch('/api/registry/models', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
                        body: JSON.stringify({
                            model_id: 'qa_fifth_plugin_v1',
                            name: '第五自定义测试插件',
                            version: '0.1-qa',
                            task_type: 'classify',
                            target_type: 'disease',
                            applicable_crops: ['wheat'],
                            labels: ['条锈病']
                        })
                    });
                    return r.status;
                }""",
                csrf,
            )
            page.reload(wait_until="domcontentloaded")
            page.wait_for_selector(".mr-card", timeout=15000)
            page.wait_for_timeout(400)
            card_count_after_fifth = page.locator(".mr-card").count()

            # Click management toggle button on 5th card -> drawer MUST remain closed
            toggle_btn = page.locator('[data-v2="toggle-model"][data-model="qa_fifth_plugin_v1"]')
            toggle_btn.click()
            page.wait_for_timeout(450)
            drawer_open_after_mgmt = page.locator("#mr-drawer-backdrop").count() > 0

            # Open wheat archive drawer via keyboard Enter on card -> cycle all 5 tabs -> press Esc & verify focus restoration
            wheat_card = page.locator('.mr-card[data-mr-card="wheat_disease_v2"]')
            wheat_card.focus()
            page.keyboard.press("Enter")
            page.wait_for_selector("#mr-drawer-backdrop", timeout=10000)
            page.wait_for_timeout(400)
            page.screenshot(path=str(SHOT_DIR / "after_registry_drawer_1366.png"))

            tabs_visited = []
            for tab_key in ("overview", "data", "training", "evaluation", "examples"):
                btn = page.locator(f'#mr-drawer-backdrop [data-mr-tab="{tab_key}"]')
                if btn.count():
                    btn.click()
                    page.wait_for_timeout(200)
                    tabs_visited.append(tab_key)

            page.keyboard.press("Escape")
            page.wait_for_timeout(250)
            drawer_closed_after_esc = page.locator("#mr-drawer-backdrop").count() == 0
            focus_restored = page.evaluate(
                "() => Boolean(document.activeElement && document.activeElement.getAttribute && document.activeElement.getAttribute('data-mr-card') === 'wheat_disease_v2')"
            )

            # G2 Version comparison modal check
            cmp_btn = page.locator('[data-mr="open-compare"]')
            g2_ui_ok = False
            if cmp_btn.count():
                cmp_btn.click()
                page.wait_for_timeout(350)
                g2_ui_ok = page.locator("#dialog[open]").count() > 0
                page.keyboard.press("Escape")
                page.wait_for_timeout(200)

            results["checks"]["M_01_02"] = {
                "is_2x2_1366": is_2x2_1366,
                "cards_1366": cards_1366[:4],
                "fifth_plugin_status": reg_status,
                "card_count_after_fifth": card_count_after_fifth,
                "drawer_open_after_mgmt_click": drawer_open_after_mgmt,
                "tabs_visited": tabs_visited,
                "drawer_closed_after_esc": drawer_closed_after_esc,
                "focus_restored_after_esc": focus_restored,
                "g2_compare_modal_ok": g2_ui_ok,
                "overflow_1366": _check_no_page_overflow(page),
            }

            # ---------------- D-01 & D-02: Disease Atlas, Compare & 12-Month Calendar ----------------
            page.goto(f"{base_url}/#calendar", wait_until="domcontentloaded")
            page.wait_for_selector(".da-card", timeout=15000)
            page.wait_for_timeout(500)
            atlas_total_cards = page.locator(".da-card").count()
            atlas_healthy_cards = page.locator('.da-card .mr-chip:has-text("健康对照")').count()
            atlas_disease_cards = atlas_total_cards - atlas_healthy_cards
            page.screenshot(path=str(SHOT_DIR / "after_calendar_atlas_1366_dark.png"))

            _set_theme(page, "light")
            page.screenshot(path=str(SHOT_DIR / "after_calendar_atlas_1366_light.png"))
            _set_theme(page, "dark")

            # Open detail modal for wheat:条锈病 + test lightbox + Esc
            page.locator('[data-da="open-detail"][data-did="wheat:条锈病"]').click()
            page.wait_for_selector("#dialog[open]", timeout=10000)
            page.wait_for_timeout(300)
            detail_has_img = page.locator("#dialog-content img").count() > 0
            page.keyboard.press("Escape")
            page.wait_for_timeout(200)

            # Switch to Compare tab
            page.locator('[data-da="tab"][data-tab="compare"]').click()
            page.wait_for_selector(".da-compare-grid", timeout=10000)
            page.wait_for_timeout(300)
            page.screenshot(path=str(SHOT_DIR / "after_calendar_compare_1366.png"))

            # Switch to 12-Month Matrix Calendar tab -> select Zhengzhou 2026
            page.locator('[data-da="tab"][data-tab="matrix"]').click()
            page.wait_for_selector(".da-matrix", timeout=10000)
            page.select_option('#da-matrix-form select[name="region"]', "郑州")
            page.click('#da-matrix-form button[type="submit"]')
            page.wait_for_timeout(450)
            page.screenshot(path=str(SHOT_DIR / "after_calendar_matrix_1366.png"))

            # Verify March 0 events, April coexisting forecast + not_detected on wheat:条锈病
            mar_text = page.locator(
                '[data-da="select-cell"][data-did="wheat:条锈病"][data-month="3"]'
            ).inner_text()
            apr_text = page.locator(
                '[data-da="select-cell"][data-did="wheat:条锈病"][data-month="4"]'
            ).inner_text()
            # Click April cell to verify month detail panel below matrix
            page.locator('[data-da="select-cell"][data-did="wheat:条锈病"][data-month="4"]').click()
            page.wait_for_timeout(350)
            apr_panel_text = page.locator("#main").inner_text()

            # Switch region to 洛阳 -> click empty cell -> verify unknown message
            page.select_option('#da-matrix-form select[name="region"]', "洛阳")
            page.click('#da-matrix-form button[type="submit"]')
            page.wait_for_timeout(450)
            page.locator('[data-da="select-cell"][data-did="wheat:条锈病"][data-month="4"]').click()
            page.wait_for_timeout(350)
            ly_panel_text = page.locator("#main").inner_text()

            results["checks"]["D_01_02"] = {
                "atlas_disease_cards": atlas_disease_cards,
                "atlas_healthy_cards": atlas_healthy_cards,
                "detail_has_verified_img": detail_has_img,
                "zz_2026_mar_text": mar_text.strip(),
                "zz_2026_apr_has_forecast_and_not_detected": (
                    "预报" in apr_text and "未发现" in apr_text
                ),
                "apr_detail_mentions_zhengzhou": "郑州" in apr_panel_text,
                "ly_empty_cell_unknown_msg": "暂无已核实资料" in ly_panel_text,
                "overflow_1366": _check_no_page_overflow(page),
            }

            # ---------------- A-01 & A-03: Recognition Analytics ----------------
            page.goto(f"{base_url}/#analytics", wait_until="domcontentloaded")
            page.wait_for_selector("#ml-trend canvas", timeout=15000)
            page.wait_for_selector("#ml-ranking canvas", timeout=15000)
            page.wait_for_timeout(500)

            # Check 1366x768 first screen: both hero charts visible above fold (scrollY == 0)!
            fold_check = page.evaluate(
                """() => {
                    window.scrollTo(0, 0);
                    const c1 = document.getElementById('ml-trend')?.closest('.ml-chart-card')?.getBoundingClientRect();
                    const c2 = document.getElementById('ml-ranking')?.closest('.ml-chart-card')?.getBoundingClientRect();
                    return {
                        vh: window.innerHeight,
                        trend_top: c1 ? Math.round(c1.top) : null,
                        trend_bottom: c1 ? Math.round(c1.bottom) : null,
                        ranking_top: c2 ? Math.round(c2.top) : null,
                        ranking_bottom: c2 ? Math.round(c2.bottom) : null,
                        both_visible_above_fold: Boolean(c1 && c2 && c1.top < window.innerHeight - 120 && c2.top < window.innerHeight - 120)
                    };
                }"""
            )
            page.screenshot(path=str(SHOT_DIR / "after_analytics_1366_dark.png"))

            _set_theme(page, "light")
            page.screenshot(path=str(SHOT_DIR / "after_analytics_1366_light.png"))
            _set_theme(page, "dark")

            # Test pagination (page 1 -> page 2 on 31 real photos)
            page_info_1 = page.locator(".ml-table .panel-head h2").inner_text()
            page.locator('[data-ml-page="2"]').click()
            page.wait_for_timeout(450)
            page_info_2 = page.locator(".ml-table .panel-head h2").inner_text()
            page.locator('[data-ml-page="1"]').click()
            page.wait_for_timeout(350)

            # Filter crop=wheat, open photo detail (A-03), test layer toggles, jump to atlas & return restoring crop=wheat!
            page.select_option('#ml-filter-form select[name="crop"]', "wheat")
            page.click('#ml-filter-form button[type="submit"]')
            page.wait_for_timeout(500)

            # Open detector photo detail to verify real bbox toggle + Grad-CAM + atlas jump + return filter restoration
            page.evaluate(f"() => showPhoto({seeded['det_photo_id']})")
            page.wait_for_selector("#dialog[open] .ml-detail-layer-bar", timeout=10000)
            page.wait_for_timeout(300)
            det_bbox_enabled = not page.locator('[data-ml-layer="bbox"]').is_disabled()
            page.locator('[data-ml-layer="bbox"]').click()
            page.wait_for_timeout(200)
            page.screenshot(path=str(SHOT_DIR / "after_analytics_photo_detail_1366.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(250)

            # Open classifier photo detail -> bbox disabled, Grad-CAM clickable -> jump to atlas -> return restores wheat filter!
            page.evaluate(f"() => showPhoto({seeded['cls_photo_id']})")
            page.wait_for_selector("#dialog[open] .ml-detail-atlas-links", timeout=10000)
            cls_bbox_disabled = page.locator('[data-ml-layer="bbox"]').is_disabled()
            page.locator('[data-ml-layer="gradcam"]').click()
            page.wait_for_timeout(250)
            page.locator("[data-ml-jump-atlas]").click()
            page.wait_for_selector(".da-return-bar", timeout=10000)
            page.wait_for_timeout(350)
            # Deep-link automatically opens the wheat:条锈病 detail dialog — verify & close via Esc
            if page.locator("#dialog[open]").count() > 0:
                page.keyboard.press("Escape")
                page.wait_for_timeout(200)
            # Click return button
            page.locator('[data-da="return-prev"]').click()
            page.wait_for_selector("#ml-filter-form", timeout=10000)
            page.wait_for_timeout(450)
            restored_crop = page.locator('#ml-filter-form select[name="crop"]').input_value()

            # G3 Field Reinspection Timeline Modal
            page.locator("[data-ml-timeline]").click()
            page.wait_for_selector("#dialog[open] .ml-timeline-guard", timeout=10000)
            page.wait_for_timeout(300)
            g3_modal_text = page.locator("#dialog-content").inner_text()
            g3_ok = (
                "实采/巡检时间" in g3_modal_text
                and "仅上传时间" in g3_modal_text
                and "严禁自动推断" in g3_modal_text
            )
            page.keyboard.press("Escape")
            page.wait_for_timeout(200)

            results["checks"]["A_01_03_G3"] = {
                "fold_check_1366": fold_check,
                "pagination_page1": page_info_1,
                "pagination_page2": page_info_2,
                "det_bbox_enabled": det_bbox_enabled,
                "cls_bbox_disabled_with_reason": cls_bbox_disabled,
                "return_restored_crop_filter": restored_crop == "wheat",
                "g3_timeline_modal_ok": g3_ok,
                "overflow_1366": _check_no_page_overflow(page),
            }

            # ---------------- G4: 7-Step Read-Only Guided Demo ----------------
            mutating_requests: list[str] = []

            def _track_req(req):
                if req.method in ("POST", "PUT", "PATCH", "DELETE"):
                    mutating_requests.append(f"{req.method} {req.url}")

            page.on("request", _track_req)
            page.click("#guided-demo-toggle")
            page.wait_for_selector("#gd-dock:not(.is-hidden)", timeout=8000)
            page.click("[data-gd-toggle-pause]")  # Pause auto timer
            # Jump to Step 6 (Agent read-only) and capture screenshot
            page.click('[data-gd-jump="5"]')
            page.wait_for_timeout(500)
            step6_agent_open = page.locator("#agent-drawer.is-open").count() > 0
            page.screenshot(path=str(SHOT_DIR / "after_guided_demo_step6_1366.png"))
            # Advance to Step 7 then exit with Escape
            page.click("[data-gd-next]")
            page.wait_for_timeout(350)
            page.keyboard.press("Escape")
            page.wait_for_timeout(250)
            gd_exited = page.locator("#gd-dock.is-hidden").count() > 0
            page.remove_listener("request", _track_req)

            results["checks"]["G4_guided_demo"] = {
                "step6_opened_agent_drawer": step6_agent_open,
                "exited_on_esc": gd_exited,
                "mutating_requests_count": len(mutating_requests),
                "mutating_requests": mutating_requests,
            }

            # ---------------- Multi-Viewport Matrix (1920x1080, 2560x1440, 390x844) ----------------
            vp_report: dict[str, Any] = {}
            for vp_name, w, h in [
                ("1920x1080", 1920, 1080),
                ("2560x1440", 2560, 1440),
                ("390x844", 390, 844),
            ]:
                page.set_viewport_size({"width": w, "height": h})
                vp_info: dict[str, Any] = {}

                # Registry
                page.goto(f"{base_url}/#registry", wait_until="domcontentloaded")
                page.wait_for_selector(".mr-card", timeout=15000)
                page.wait_for_timeout(350)
                vp_info["registry_overflow"] = _check_no_page_overflow(page)
                if vp_name == "390x844":
                    xs = page.evaluate(
                        "() => Array.from(document.querySelectorAll('.mr-card')).slice(0,4).map(e => Math.round(e.getBoundingClientRect().x))"
                    )
                    vp_info["mobile_single_col_registry"] = len(set(xs)) == 1
                page.screenshot(path=str(SHOT_DIR / f"after_registry_{vp_name}.png"))

                # Calendar matrix
                page.goto(f"{base_url}/#calendar", wait_until="domcontentloaded")
                page.wait_for_selector('[data-da="tab"][data-tab="matrix"]', timeout=15000)
                page.locator('[data-da="tab"][data-tab="matrix"]').click()
                page.wait_for_selector(".da-matrix", timeout=10000)
                page.wait_for_timeout(350)
                vp_info["calendar_overflow"] = _check_no_page_overflow(page)
                if vp_name == "390x844":
                    vp_info["mobile_matrix_local_scroll"] = page.evaluate(
                        """() => {
                            const wrap = document.querySelector('.da-matrix-scroll');
                            return wrap ? wrap.scrollWidth > wrap.clientWidth : false;
                        }"""
                    )
                    page.screenshot(path=str(SHOT_DIR / "after_calendar_matrix_390_mobile.png"))

                # Analytics
                page.goto(f"{base_url}/#analytics", wait_until="domcontentloaded")
                page.wait_for_selector("#ml-trend canvas", timeout=15000)
                page.wait_for_timeout(450)
                vp_info["analytics_overflow"] = _check_no_page_overflow(page)
                page.screenshot(path=str(SHOT_DIR / f"after_analytics_{vp_name}.png"))

                vp_report[vp_name] = vp_info

            results["checks"]["viewports"] = vp_report
            browser.close()

    return results


def run_offline_lightweight_qa() -> dict[str, Any]:
    LOGGER.info("=== Part 2: Q-03 Isolated Offline Lightweight Delivery Check ===")
    with tempfile.TemporaryDirectory(prefix="fg_offline_qa_") as td:
        tmp = Path(td)
        # Verify NO training/ or datasets/ directory exists in isolated runtime root
        isolated_root = tmp / "runtime_bundle"
        isolated_root.mkdir(parents=True, exist_ok=True)
        for rel in ("models/release", "models/onnx", "models/registry"):
            src = REPO_ROOT / rel
            if src.exists():
                shutil.copytree(src, isolated_root / rel)
        assert not (isolated_root / "training").exists()
        assert not (isolated_root / "datasets").exists()

        app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(tmp / "offline.sqlite3"),
                "UPLOAD_DIR": str(tmp / "uploads"),
                "DRONE_RETURN_DIR": str(tmp / "drone_return"),
                "REGISTRY_DIR": str(isolated_root / "models" / "registry"),
                "BACKUP_DIR": str(tmp / "backups"),
                "RUNTIME_DIR": str(tmp / "runtime"),
                "MODEL_DIR": str(isolated_root / "models" / "release"),
                "MODEL_AUTOLOAD": False,
                "ANALYSIS_BACKGROUND": False,
            }
        )
        _seed_qa_dataset(app, tmp / "uploads")

        external_blocked: list[str] = []
        failed_local: list[str] = []
        console_errors: list[str] = []

        with _LocalServer(app, _free_port()) as base_url, sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 768})
            page = context.new_page()

            def _offline_route(route):
                url = route.request.url
                if url.startswith(base_url) or url.startswith("data:") or url.startswith("blob:"):
                    route.continue_()
                else:
                    external_blocked.append(url)
                    route.abort("internetdisconnected")

            page.route("**/*", _offline_route)
            page.on(
                "requestfailed",
                lambda req: failed_local.append(req.url) if req.url.startswith(base_url) else None,
            )
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )

            _login_browser(page, base_url)

            # 1. Registry offline
            page.goto(f"{base_url}/#registry", wait_until="domcontentloaded")
            page.wait_for_selector(".mr-card", timeout=15000)
            page.wait_for_timeout(400)
            reg_cards = page.locator(".mr-card").count()

            # 2. Atlas + local verified images offline
            page.goto(f"{base_url}/#calendar", wait_until="domcontentloaded")
            page.wait_for_selector(".da-card", timeout=15000)
            page.wait_for_timeout(700)
            img_stats = page.evaluate(
                """async () => {
                    const imgs = Array.from(document.querySelectorAll('.da-card img'));
                    await Promise.all(imgs.map(i => { i.loading = 'eager'; return i.decode(); }));
                    const loaded = imgs.filter(i => i.complete && i.naturalWidth > 0).length;
                    return { total: imgs.length, loaded };
                }"""
            )
            assert img_stats["total"] > 0 and img_stats["loaded"] == img_stats["total"]
            page.screenshot(path=str(SHOT_DIR / "offline_delivery_calendar_1366.png"))

            # 3. Analytics offline (local ECharts bundle)
            page.goto(f"{base_url}/#analytics", wait_until="domcontentloaded")
            page.wait_for_selector("#ml-trend canvas", timeout=15000)
            page.wait_for_timeout(500)
            echarts_canvases = page.locator(".ml-chart canvas").count()
            page.screenshot(path=str(SHOT_DIR / "offline_delivery_analytics_1366.png"))

            browser.close()

        return {
            "training_dir_present": (isolated_root / "training").exists(),
            "datasets_dir_present": (isolated_root / "datasets").exists(),
            "registry_cards_loaded": reg_cards,
            "atlas_local_images": img_stats,
            "analytics_echarts_canvases": echarts_canvases,
            "external_requests_blocked": external_blocked,
            "failed_local_requests": failed_local,
            "console_errors": console_errors,
        }


def _bulk_seed_photos(app, count: int) -> None:
    """Fast bulk SQLite insert of N isolated synthetic photos + latest predictions + reviews."""
    ts = datetime(2026, 5, 1, 8, 0, tzinfo=TZ)
    crops = ["wheat", "corn", "soybean"]
    labels_by_crop = {
        "wheat": ["条锈病", "白粉病", "叶锈病", "健康"],
        "corn": ["普通锈病", "北方叶枯病", "灰斑病", "健康"],
        "soybean": ["蛙眼病", "霜霉病", "健康"],
    }
    with app.app_context():
        _create_sample_image(Path(app.config["UPLOAD_DIR"]) / "perf.jpg", (84, 142, 68))
        db = get_db()
        fid = db.execute(
            "INSERT INTO fields(name, crop, region, created_at) VALUES ('性能测试田块', 'wheat', '郑州', ?)",
            (ts.isoformat(),),
        ).lastrowid
        tid = db.execute(
            "INSERT INTO tasks(name, channel, source, import_type, field_id, crop, is_demo, created_at) VALUES ('性能基准任务', 'local', 'drone', 'drone_import', ?, 'wheat', 0, ?)",
            (fid, ts.isoformat()),
        ).lastrowid

        photo_rows = []
        for i in range(count):
            day = (ts + timedelta(minutes=i * 3)).isoformat()
            photo_rows.append(
                (
                    tid,
                    f"perf_{i:05d}.jpg",
                    "perf.jpg",
                    f"sha_p_{i}",
                    2048,
                    224,
                    224,
                    "success",
                    "completed",
                    "confirmed" if i % 3 == 0 else "pending",
                    day,
                )
            )
        db.executemany(
            """INSERT INTO photos(task_id, filename, storage_key, sha256, size, width, height,
                 upload_status, analysis_status, review_status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            photo_rows,
        )
        pids = [
            r["id"]
            for r in db.execute(
                "SELECT id FROM photos WHERE task_id=? ORDER BY id ASC", (tid,)
            ).fetchall()
        ]
        pred_rows = []
        for idx, pid in enumerate(pids):
            c = crops[idx % 3]
            lbl = labels_by_crop[c][idx % len(labels_by_crop[c])]
            conf = round(0.45 + (idx % 55) * 0.01, 2)
            day = (ts + timedelta(minutes=idx * 3)).isoformat()
            payload = json.dumps(
                {
                    "task_type": "classify",
                    "inference_ms": 12.0,
                    "disease_candidates": [{"label": lbl, "confidence": conf}],
                },
                ensure_ascii=False,
            )
            pred_rows.append(
                (pid, c, 0.96, f"{c}-yolov8n-cls-v2-img224", payload, "completed", day)
            )
        db.executemany(
            """INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            pred_rows,
        )
        preds = db.execute("SELECT id, photo_id, crop FROM predictions ORDER BY id ASC").fetchall()
        rev_rows = []
        for idx, pr in enumerate(preds):
            if idx % 3 == 0:
                c = pr["crop"]
                lbl = labels_by_crop[c][idx % len(labels_by_crop[c])]
                rev_rows.append(
                    (
                        pr["photo_id"],
                        pr["id"],
                        "confirmed" if idx % 6 == 0 else "corrected",
                        c,
                        lbl,
                        "404",
                        ts.isoformat(),
                    )
                )
        db.executemany(
            """INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            rev_rows,
        )
        db.commit()


def _stats_ms(samples: list[float]) -> dict[str, float]:
    return {
        "cold_ms": round(samples[0], 1),
        "hot_runs_ms": [round(x, 1) for x in samples[1:]],
        "hot_median_ms": round(statistics.median(samples[1:]), 1),
        "hot_max_ms": round(max(samples[1:]), 1),
    }


def run_performance_and_race_qa() -> dict[str, Any]:
    LOGGER.info("=== Part 3: Q-04 Performance Benchmark (1k & 10k) + Rapid Filter Race Guard ===")
    env_info = {
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
        "cpu": platform.processor(),
        "python": platform.python_version(),
        "viewport": "1366x768",
        "browser": "Microsoft Edge (Chromium Headless via Playwright)",
    }

    # 1. Registry, Atlas, and 1,000-row Analytics filter + Rapid consecutive filter race guard
    with tempfile.TemporaryDirectory(prefix="fg_perf1k_") as td:
        tmp = Path(td)
        app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(tmp / "perf1k.sqlite3"),
                "UPLOAD_DIR": str(tmp / "uploads"),
                "DRONE_RETURN_DIR": str(tmp / "drone_return"),
                "REGISTRY_DIR": str(tmp / "registry"),
                "BACKUP_DIR": str(tmp / "backups"),
                "RUNTIME_DIR": str(tmp / "runtime"),
                "MODEL_AUTOLOAD": False,
                "ANALYSIS_BACKGROUND": False,
            }
        )
        _bulk_seed_photos(app, 1000)

        reg_times: list[float] = []
        atlas_times: list[float] = []
        filter_1k_times: list[float] = []
        race_guard_ok = False

        with _LocalServer(app, _free_port()) as base_url, sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 768})
            page = context.new_page()
            _login_browser(page, base_url)

            # Registry cold + 5 hot
            for _ in range(6):
                page.goto(f"{base_url}/#cockpit", wait_until="domcontentloaded")
                page.wait_for_timeout(150)
                t0 = time.perf_counter()
                page.click('a[href="#registry"]')
                page.wait_for_selector(
                    ".mr-card[data-mr-card='wheat_lesion_det_v1']", timeout=15000
                )
                reg_times.append((time.perf_counter() - t0) * 1000.0)

            # Atlas cold + 5 hot
            for _ in range(6):
                page.goto(f"{base_url}/#cockpit", wait_until="domcontentloaded")
                page.wait_for_timeout(150)
                t0 = time.perf_counter()
                page.click('a[href="#calendar"]')
                page.wait_for_selector(".da-card", timeout=15000)
                atlas_times.append((time.perf_counter() - t0) * 1000.0)

            # 1,000-row Analytics filter switch cold + 5 hot
            page.goto(f"{base_url}/#analytics", wait_until="domcontentloaded")
            page.wait_for_selector("#ml-trend canvas", timeout=15000)
            cycle = ["wheat", "corn", "soybean", "wheat", "corn", "soybean"]
            for crop_val in cycle:
                page.select_option('#ml-filter-form select[name="crop"]', crop_val)
                t0 = time.perf_counter()
                with page.expect_response(
                    lambda r: "/api/ml/insights" in r.url and r.status == 200
                ):
                    page.click('#ml-filter-form button[type="submit"]')
                page.wait_for_selector("#ml-trend canvas", timeout=10000)
                filter_1k_times.append((time.perf_counter() - t0) * 1000.0)

            # Rapid consecutive filter race guard: delay 'wheat' response by 400ms, fire wheat -> corn -> soybean
            def _delay_wheat(route):
                if "crop=wheat" in route.request.url:
                    time.sleep(0.45)
                route.continue_()

            page.route("**/api/ml/insights*", _delay_wheat)
            for crop_val in ("wheat", "corn", "soybean"):
                page.select_option('#ml-filter-form select[name="crop"]', crop_val)
                page.click('#ml-filter-form button[type="submit"]')
                page.wait_for_timeout(40)
            page.wait_for_timeout(900)
            page.unroute("**/api/ml/insights*", _delay_wheat)

            final_state = page.evaluate(
                """() => ({
                    selectVal: document.querySelector('#ml-filter-form select[name="crop"]')?.value,
                    snapCropCount: (typeof mlSnapshot !== 'undefined' && mlSnapshot?.paged_items)
                        ? [...new Set(mlSnapshot.paged_items.map(x => x.crop))] : []
                })"""
            )
            race_guard_ok = final_state["selectVal"] == "soybean" and final_state[
                "snapCropCount"
            ] == ["soybean"]
            browser.close()

    # 2. 10,000-row Analytics load cold + 5 hot
    with tempfile.TemporaryDirectory(prefix="fg_perf10k_") as td:
        tmp = Path(td)
        app10k = create_app(
            {
                "TESTING": True,
                "DATABASE": str(tmp / "perf10k.sqlite3"),
                "UPLOAD_DIR": str(tmp / "uploads"),
                "DRONE_RETURN_DIR": str(tmp / "drone_return"),
                "REGISTRY_DIR": str(tmp / "registry"),
                "BACKUP_DIR": str(tmp / "backups"),
                "RUNTIME_DIR": str(tmp / "runtime"),
                "MODEL_AUTOLOAD": False,
                "ANALYSIS_BACKGROUND": False,
            }
        )
        _bulk_seed_photos(app10k, 10000)

        load_10k_times: list[float] = []
        with _LocalServer(app10k, _free_port()) as base_url, sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 768})
            page = context.new_page()
            _login_browser(page, base_url)
            for _ in range(6):
                page.goto(f"{base_url}/#cockpit", wait_until="domcontentloaded")
                page.wait_for_timeout(150)
                t0 = time.perf_counter()
                page.click('a[href="#analytics"]')
                page.wait_for_selector("#ml-trend canvas", timeout=20000)
                page.wait_for_selector("#ml-ranking canvas", timeout=20000)
                load_10k_times.append((time.perf_counter() - t0) * 1000.0)
            browser.close()

    return {
        "environment": env_info,
        "registry_4_cards_target_1000ms": _stats_ms(reg_times),
        "atlas_first_screen_target_1500ms": _stats_ms(atlas_times),
        "analytics_filter_1k_target_500ms": _stats_ms(filter_1k_times),
        "analytics_load_10k_target_2000ms": _stats_ms(load_10k_times),
        "rapid_consecutive_filter_race_guard": {
            "passed": race_guard_ok,
            "final_state": final_state,
        },
    }


def export_a4_sanitized_csv_sample() -> dict[str, Any]:
    """Generate the exact sanitized A4 drilldown CSV sample (甲 -> 乙 => R2 only) for delivery report."""
    from tests.test_three_modules_acceptance import _login, _make_isolated_app, _seed_a4_fixture

    with tempfile.TemporaryDirectory(prefix="fg_a4_csv_") as td:
        app = _make_isolated_app(Path(td))
        ids = _seed_a4_fixture(app)
        c = app.test_client()
        _login(c)
        real_full = c.get("/api/ml/insights/export?scope=real").data.decode("utf-8-sig")
        drill_r2 = c.get(
            "/api/ml/insights/export?scope=real&matrix_crop=wheat&matrix_pred=甲&matrix_review=乙"
        ).data.decode("utf-8-sig")

        (OUT_DIR / "a4_real_full_export.csv").write_text(real_full, encoding="utf-8-sig")
        (OUT_DIR / "a4_matrix_drilldown_R2_export.csv").write_text(drill_r2, encoding="utf-8-sig")
        rows_full = list(csv.DictReader(io.StringIO(real_full)))
        rows_drill = list(csv.DictReader(io.StringIO(drill_r2)))
        return {
            "ids": ids,
            "real_full_rows": len(rows_full),
            "drilldown_R2_rows": len(rows_drill),
            "drilldown_R2_id": int(rows_drill[0]["id"]) if rows_drill else None,
        }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    SHOT_DIR.mkdir(parents=True, exist_ok=True)

    report = {
        "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "git_head": subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True
        ).strip(),
        "ui_responsive_qa": run_ui_and_responsive_qa(),
        "offline_lightweight_qa": run_offline_lightweight_qa(),
        "performance_and_race_qa": run_performance_and_race_qa(),
        "a4_csv_sample": export_a4_sanitized_csv_sample(),
    }
    out_json = OUT_DIR / "qa_results.json"
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    LOGGER.info("QA verification complete! Results written to %s", out_json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
