"""Phase 2 Enterprise Core Capabilities Tests: Migrations, Hot Backups, RBAC, Audit Trail, PDF Report, Desktop Mutex/Tray/Config."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

from PIL import Image

from fieldguardian.app.desktop_config import (
    export_diagnostic_bundle,
    load_desktop_settings,
    save_desktop_settings,
)
from fieldguardian.app.desktop_single_instance import SingleInstanceGuard
from fieldguardian.app.desktop_tray import build_brand_tray_icon
from fieldguardian.app.web import create_app


def _make_app(tmp_path):
    return create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "p2.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
            "REGISTRY_DIR": str(tmp_path / "registry"),
            "BACKUP_DIR": str(tmp_path / "backups"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )


def _login_as(app, username: str, password: str):
    c = app.test_client()
    html = c.get("/login").get_data(as_text=True)
    tok = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    r = c.post("/login", data={"username": username, "password": password, "csrf_token": tok})
    assert r.status_code == 303, f"Login failed for {username}: {r.status_code}"
    page = c.get("/").get_data(as_text=True)
    csrf = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
    return c, {"X-CSRF-Token": csrf}


def _sample_leaf_png() -> bytes:
    img = Image.new("RGB", (200, 200), (60, 145, 55))
    # Draw orange-brown rust patch so severity segmentation finds lesions
    for x in range(60, 140):
        for y in range(60, 130):
            img.putpixel((x, y), (195, 115, 35))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_versioned_migrations_and_sqlite_hot_backup(tmp_path):
    app = _make_app(tmp_path)
    c, hdrs = _login_as(app, "404", "123456")

    r_mig = c.get("/api/system/migrations")
    assert r_mig.status_code == 200
    mig = r_mig.get_json()
    assert mig["current_version"] >= 5
    names = [m["name"] for m in mig["migrations"]]
    assert "V003_rbac_users_and_lockout" in names
    assert "V004_immutable_audit_logs" in names
    assert "V005_sqlite_backup_records" in names

    r_bak = c.post("/api/system/backups", headers=hdrs)
    assert r_bak.status_code == 201
    rec = r_bak.get_json()
    assert rec["filename"].endswith(".sqlite3")
    assert rec["size_bytes"] > 0 and len(rec["sha256"]) == 64

    r_list = c.get("/api/system/backups")
    assert r_list.status_code == 200
    assert any(
        b["filename"] == rec["filename"] and b["exists"] for b in r_list.get_json()["backups"]
    )

    r_dl = c.get(f"/api/system/backups/{rec['filename']}/download")
    assert r_dl.status_code == 200
    assert r_dl.data.startswith(b"SQLite format 3\x00")


def test_rbac_four_roles_audit_trail_and_last_admin_guard(tmp_path):
    app = _make_app(tmp_path)
    admin_c, admin_h = _login_as(app, "404", "123456")

    # Cannot disable or demote the sole active admin
    r_guard = admin_c.patch("/api/users/404", headers=admin_h, json={"role": "viewer"})
    assert r_guard.status_code == 409

    # Create agronomist, operator, viewer accounts
    for uname, role, name in (
        ("expert_1", "agronomist", "李农艺师"),
        ("pilot_1", "operator", "张飞手"),
        ("guest_1", "viewer", "评审访客"),
    ):
        r = admin_c.post(
            "/api/users",
            headers=admin_h,
            json={"username": uname, "password": "secret123", "role": role, "display_name": name},
        )
        assert r.status_code == 201, r.get_data(as_text=True)

    # 1. Viewer: read-only access, all writes & sensitive admin reads blocked (403)
    guest_c, guest_h = _login_as(app, "guest_1", "secret123")
    assert guest_c.get("/api/auth/me").get_json()["role"] == "viewer"
    assert guest_c.get("/api/v2/cockpit").status_code == 200
    assert guest_c.get("/api/users").status_code == 403
    assert guest_c.get("/api/audit-logs").status_code == 403
    assert (
        guest_c.post(
            "/api/tasks",
            headers=guest_h,
            json={"name": "t", "source": "drone", "import_type": "local"},
        ).status_code
        == 403
    )

    # 2. Operator: can create tasks & upload photos, cannot approve prescriptions / delete photos / manage users
    pilot_c, pilot_h = _login_as(app, "pilot_1", "secret123")
    t_resp = pilot_c.post(
        "/api/tasks",
        headers=pilot_h,
        json={
            "name": "飞手巡检任务",
            "zone_id": "zone_1",
            "crop": "wheat",
            "source": "drone",
            "import_type": "local",
        },
    )
    assert t_resp.status_code == 201
    tid = t_resp.get_json()["id"]
    up = pilot_c.post(
        f"/api/tasks/{tid}/photos",
        headers=pilot_h,
        data={"file": (io.BytesIO(_sample_leaf_png()), "rust_leaf.png")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    pid = up.get_json()["id"]
    assert pilot_c.delete(f"/api/photos/{pid}", headers=pilot_h).status_code == 403
    assert (
        pilot_c.post(
            "/api/prescriptions/generate", headers=pilot_h, json={"severity_report_id": 1}
        ).status_code
        == 403
    )
    assert pilot_c.get("/api/users").status_code == 403

    # 3. Agronomist: can view audit logs & change own password, cannot manage users or backups
    exp_c, exp_h = _login_as(app, "expert_1", "secret123")
    assert exp_c.get("/api/audit-logs").status_code == 200
    assert exp_c.post("/api/system/backups", headers=exp_h).status_code == 403
    assert (
        exp_c.post(
            "/api/auth/password",
            headers=exp_h,
            json={"current_password": "secret123", "new_password": "newpass456"},
        ).status_code
        == 200
    )
    # Re-login with new password works
    _login_as(app, "expert_1", "newpass456")

    # 4. Audit trail contains login, user.create, rbac.denied, password_change, and exports valid UTF-8 BOM CSV
    logs = admin_c.get("/api/audit-logs?limit=100").get_json()["logs"]
    actions = {item["action"] for item in logs}
    assert {"auth.login", "user.create", "rbac.denied", "auth.password_change"} <= actions

    csv_resp = admin_c.get("/api/audit-logs/export")
    assert csv_resp.status_code == 200
    assert csv_resp.data.startswith(b"\xef\xbb\xbf")
    assert "rbac.denied" in csv_resp.data.decode("utf-8-sig")


def test_persistent_login_lockout_survives_restart(tmp_path):
    app1 = _make_app(tmp_path)
    c1 = app1.test_client()
    tok1 = re.search(
        r'name="csrf_token" value="([^"]+)"', c1.get("/login").get_data(as_text=True)
    ).group(1)
    for _ in range(5):
        assert (
            c1.post(
                "/login", data={"username": "404", "password": "wrong", "csrf_token": tok1}
            ).status_code
            == 401
        )

    # Brand-new Flask app instance sharing the same SQLite DB must still enforce 429 lockout
    app2 = _make_app(tmp_path)
    c2 = app2.test_client()
    tok2 = re.search(
        r'name="csrf_token" value="([^"]+)"', c2.get("/login").get_data(as_text=True)
    ).group(1)
    assert (
        c2.post(
            "/login", data={"username": "404", "password": "wrong", "csrf_token": tok2}
        ).status_code
        == 429
    )


def test_standard_pdf_prescription_report_export(tmp_path):
    app = _make_app(tmp_path)
    c, hdrs = _login_as(app, "404", "123456")

    # Create task + photo + severity report + smart prescription
    tid = c.post(
        "/api/tasks",
        headers=hdrs,
        json={
            "name": "PDF测试巡检批次",
            "zone_id": "zone_1",
            "crop": "wheat",
            "source": "drone",
            "import_type": "local",
        },
    ).get_json()["id"]
    c.post(
        f"/api/tasks/{tid}/photos",
        headers=hdrs,
        data={"file": (io.BytesIO(_sample_leaf_png()), "wheat_rust_sample.png")},
        content_type="multipart/form-data",
    )

    # Seed a batch severity report cleanly and generate prescription
    from fieldguardian.app.db import get_db
    from fieldguardian.app.severity import upsert_photo_severity

    with app.app_context():
        db = get_db()
        task_row = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        photo_row = db.execute("SELECT id FROM photos WHERE task_id=? LIMIT 1", (tid,)).fetchone()
        upsert_photo_severity(
            db,
            task_row,
            photo_row["id"],
            "wheat_disease_v2",
            "条锈病",
            {
                "severity_level": 3,
                "grade_label": "重度",
                "lesion_area_ratio": 0.28,
                "detection_count": 4,
                "detections": [
                    {"label": "条锈病", "confidence": 0.91, "bbox": [0.25, 0.25, 0.72, 0.68]}
                ],
                "severity_method": "color_texture_seg",
            },
        )
        db.commit()
        batch_sev = db.execute(
            "SELECT id FROM severity_reports WHERE task_id=? AND photo_id IS NULL ORDER BY id DESC LIMIT 1",
            (tid,),
        ).fetchone()
        sev_id = batch_sev["id"]

    rx_resp = c.post(
        "/api/prescriptions/generate", headers=hdrs, json={"severity_report_id": sev_id}
    )
    assert rx_resp.status_code == 201
    rx_id = rx_resp.get_json()["id"]
    assert c.post(f"/api/prescriptions/{rx_id}/approve", headers=hdrs).status_code == 200

    pdf_resp = c.get(f"/api/prescriptions/{rx_id}/report.pdf?download=1")
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    assert pdf_resp.data.startswith(b"%PDF-")
    assert b"%%EOF" in pdf_resp.data[-128:]
    assert len(pdf_resp.data) > 5000


def test_desktop_single_instance_tray_settings_and_diagnostics(tmp_path):
    # 1. Single-instance named mutex
    mutex_name = f"Local\\FieldGuardian_TestMutex_{tmp_path.name}"
    g1 = SingleInstanceGuard(mutex_name)
    g2 = SingleInstanceGuard(mutex_name)
    assert g1.acquire() is True
    try:
        assert g2.acquire() is False
        assert g2.already_running is True
    finally:
        g1.release()
    g3 = SingleInstanceGuard(mutex_name)
    assert g3.acquire() is True
    g3.release()

    # 2. Brand tray icon builder
    icon_img = build_brand_tray_icon(64)
    assert icon_img.size == (64, 64) and icon_img.mode == "RGBA"

    # 3. Persistent desktop settings & diagnostic zip exporter
    saved = save_desktop_settings(
        tmp_path,
        {"minimize_to_tray": True, "preferred_port": 15020, "camera_default_backend": "msmf"},
    )
    assert saved["minimize_to_tray"] is True
    reloaded = load_desktop_settings(tmp_path)
    assert reloaded["preferred_port"] == 15020 and reloaded["camera_default_backend"] == "msmf"

    (tmp_path / "runtime").mkdir(parents=True, exist_ok=True)
    (tmp_path / "runtime" / "farmguard.log").write_text(
        '{"level":"INFO","msg":"ok"}\n', encoding="utf-8"
    )
    bundle = export_diagnostic_bundle(tmp_path, {"mode": "desktop", "port": 15020})
    assert bundle["ok"] is True
    with zipfile.ZipFile(bundle["path"], "r") as zf:
        names = set(zf.namelist())
        assert "runtime_snapshot.json" in names
        assert "farmguard.log" in names


def test_governance_js_has_zero_csp_inline_styles():
    root = Path(__file__).resolve().parents[1]
    text = (root / "static" / "governance.js").read_text(encoding="utf-8")
    assert 'style="' not in text
    assert ".style." not in text
