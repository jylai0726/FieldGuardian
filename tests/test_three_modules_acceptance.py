"""Comprehensive automated acceptance suite for M (Model Registry), D (Disease Atlas & Calendar), A (Recognition Analytics & A4 Fixture), and G (P1 Extensions).

Strictly isolated: every test uses a temporary workspace/database and never touches real data/farmguard.sqlite3 or models/ weights.
"""

from __future__ import annotations

import copy
import csv
import io
import json
import re
import sqlite3
from pathlib import Path

import pytest

from fieldguardian.app.db import SCHEMA, get_db
from fieldguardian.app.disease_atlas import sync_disease_atlas
from fieldguardian.app.migrations import MIGRATIONS, MIGRATIONS_TABLE_DDL
from fieldguardian.app.model_archives import (
    default_archive_path,
    import_model_archive_bundle,
    sync_model_archives,
)
from fieldguardian.app.web import create_app


def _make_isolated_app(tmp_path: Path):
    cfg = {
        "TESTING": True,
        "DATABASE": str(tmp_path / "test.sqlite3"),
        "UPLOAD_DIR": str(tmp_path / "uploads"),
        "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
        "REGISTRY_DIR": str(tmp_path / "registry"),
        "BACKUP_DIR": str(tmp_path / "backups"),
        "RUNTIME_DIR": str(tmp_path / "runtime"),
        "MODEL_AUTOLOAD": False,
        "ANALYSIS_BACKGROUND": False,
    }
    return create_app(cfg)


def _login(client, username: str = "404", password: str = "123456") -> dict[str, str]:
    tok = re.search(
        r'name="csrf_token" value="([^"]+)"', client.get("/login").get_data(as_text=True)
    ).group(1)
    r = client.post("/login", data={"username": username, "password": password, "csrf_token": tok})
    assert r.status_code == 303, r.get_data(as_text=True)
    csrf = re.search(
        r'name="csrf-token" content="([^"]+)"', client.get("/").get_data(as_text=True)
    ).group(1)
    return {"X-CSRF-Token": csrf}


def _create_user_and_login(
    app, admin_client, admin_hdr, *, username: str, password: str, role: str
):
    r = admin_client.post(
        "/api/users",
        headers=admin_hdr,
        json={"username": username, "password": password, "role": role},
    )
    assert r.status_code in (200, 201), r.get_data(as_text=True)
    c = app.test_client()
    hdr = _login(c, username=username, password=password)
    return c, hdr


# =========================================================================
# M-01 / M-02 / M-03: Model Registry Center & Versioned Archives
# =========================================================================


def test_m_baseline_metrics_exact_and_no_fabrication(tmp_path: Path):
    # 1. Static offline bundle contains ZERO absolute local paths
    bundle_path = default_archive_path()
    assert bundle_path.is_file(), f"Missing lightweight archive bundle: {bundle_path}"
    raw_text = bundle_path.read_text(encoding="utf-8")
    for forbidden in ("C:\\", "D:\\", "C:/Users", "D:/UserData", "/Users/", "/home/"):
        assert forbidden not in raw_text, f"Absolute path leaked in bundle: {forbidden}"

    app = _make_isolated_app(tmp_path)
    c = app.test_client()
    _login(c)

    # 2. Default 4 models ordered 2x2: wheat, corn, soybean, wheat_lesion_det_v1
    res = c.get("/api/registry/models")
    assert res.status_code == 200
    models = res.get_json()
    assert len(models) >= 4
    first_four = [m["model_id"] for m in models[:4]]
    assert first_four == [
        "wheat_disease_v2",
        "corn_disease_v2",
        "soybean_disease_v2",
        "wheat_lesion_det_v1",
    ]

    # 3. Verify exact M3 baseline metrics per classifier
    expected_cls = {
        "wheat_disease_v2": (9, 224, 1838, 394, 395, 0.8177, 0.8203),
        "corn_disease_v2": (4, 224, 840, 180, 180, 0.8944, 0.8965),
        "soybean_disease_v2": (7, 224, 1444, 309, 310, 0.8742, 0.8731),
    }
    train_sum = val_sum = test_sum = demo_sum = 0
    for mid, (n_cls, imgsz, tr, va, te, acc, mf1) in expected_cls.items():
        det = c.get(f"/api/registry/models/{mid}/archive").get_json()
        assert det["linked"] is True
        ov = det["overview"]
        assert ov["class_count"] == n_cls
        assert ov["image_size"] == imgsz
        assert ov["data_captured_status"] == "暂无记录"
        assert ov["data_location_status"] == "暂无记录"
        assert ov["data_captured_at"] is None
        assert ov["data_location"] is None

        splits = det["training_data"]["split_totals"]
        assert splits["train"]["image_count"] == tr
        assert splits["val"]["image_count"] == va
        assert splits["test"]["image_count"] == te
        train_sum += tr
        val_sum += va
        test_sum += te
        demo_sum += splits.get("demo", {}).get("image_count", 0)

        # Class breakdown sums equal split totals (no double counting)
        cb = det["training_data"]["class_breakdown"]
        assert len(cb) == n_cls
        assert sum(x["train"] for x in cb) == tr
        assert sum(x["val"] for x in cb) == va
        assert sum(x["test"] for x in cb) == te

        # Independent test evaluation matches M3
        ind_evals = [e for e in det["evaluations"] if e["is_independent_human_test"]]
        assert len(ind_evals) == 1
        ev = ind_evals[0]
        assert ev["sample_count"] == te
        assert ev["top1"] == pytest.approx(acc, abs=0.0005)
        assert ev["macro_f1"] == pytest.approx(mf1, abs=0.0005)

    # 3-classifier total: 4,122 + 883 + 885 + 100 demo = 5,990 (router NOT added)
    assert (train_sum, val_sum, test_sum, demo_sum) == (4122, 883, 885, 100)
    assert train_sum + val_sum + test_sum + demo_sum == 5990

    # Pipeline cascade Top-1 = 84.52% lives in pipeline_overview, never on a single model card
    pipe = c.get("/api/registry/pipeline").get_json()
    assert pipe["cascade"]["top1"] == pytest.approx(0.8452, abs=0.0005)

    # 4. Detector card: weakly supervised, 320px, 12 epochs, NO independent classification accuracy
    det_arch = c.get("/api/registry/models/wheat_lesion_det_v1/archive").get_json()
    assert det_arch["overview"]["is_weakly_supervised"] is True
    assert det_arch["overview"]["image_size"] == 320
    assert det_arch["overview"]["independent_eval_status"] == "暂无独立评测"
    assert len(det_arch["training_history"]) == 12
    assert all(not e["is_independent_human_test"] for e in det_arch["evaluations"])


def test_m_migration_idempotent_upgrade_rollback_and_custom_plugin(tmp_path: Path):
    # 1. Construct a legacy V007 database with existing business records
    db_path = tmp_path / "legacy_v007.sqlite3"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.execute(MIGRATIONS_TABLE_DDL)
    for ver, name, fn in MIGRATIONS:
        if ver <= 7:
            fn(conn)
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, name, checksum, applied_at) VALUES (?, ?, 'legacy', '2026-12-28T00:00:00+08:00')",
                (ver, name),
            )
    conn.execute(
        "INSERT INTO fields(name, crop, region, created_at) VALUES ('老库保留麦田', 'wheat', '郑州', '2026-12-28T08:00:00+08:00')"
    )
    fid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        "INSERT INTO tasks(name, channel, source, import_type, field_id, crop, is_demo, created_at) VALUES ('老库巡检任务', 'local', 'drone', 'drone_import', ?, 'wheat', 0, '2026-12-28T08:05:00+08:00')",
        (fid,),
    )
    conn.commit()
    conn.close()

    # Boot app on legacy V007 DB -> runs V008 migration automatically
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(db_path),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
            "REGISTRY_DIR": str(tmp_path / "registry"),
            "BACKUP_DIR": str(tmp_path / "backups"),
            "RUNTIME_DIR": str(tmp_path / "runtime"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )
    with app.app_context():
        db = get_db()
        max_ver = db.execute("SELECT MAX(version) v FROM schema_migrations").fetchone()["v"]
        assert max_ver >= 8
        # Legacy business rows fully preserved!
        assert (
            db.execute("SELECT COUNT(*) c FROM fields WHERE name='老库保留麦田'").fetchone()["c"]
            == 1
        )
        assert (
            db.execute("SELECT COUNT(*) c FROM tasks WHERE name='老库巡检任务'").fetchone()["c"]
            == 1
        )

        # 2. Idempotent re-sync produces ZERO duplicate rows
        before_counts = {
            tbl: db.execute(f"SELECT COUNT(*) c FROM {tbl}").fetchone()["c"]
            for tbl in (
                "model_versions",
                "dataset_versions",
                "model_dataset_splits",
                "model_evaluations",
                "model_training_history",
            )
        }
        sync_model_archives(db)
        sync_model_archives(db)
        db.commit()
        after_counts = {
            tbl: db.execute(f"SELECT COUNT(*) c FROM {tbl}").fetchone()["c"]
            for tbl in before_counts
        }
        assert after_counts == before_counts

    c = app.test_client()
    hdr = _login(c)

    # 3. Version upgrade keeps previous version queryable
    base_bundle = json.loads(default_archive_path().read_text(encoding="utf-8"))
    wheat_v3 = copy.deepcopy(
        next(m for m in base_bundle["model_versions"] if m["model_id"] == "wheat_disease_v2")
    )
    wheat_v3["id"] = "wheat_disease_v2:test-v3.0"
    wheat_v3["version"] = "test-v3.0"
    wheat_v3["release_batch"] = "test-upgrade-v3"
    wheat_v3["splits"] = []
    wheat_v3["evaluations"] = []
    wheat_v3["training_history"] = []
    wheat_v3["inference_examples"] = []
    r_up = c.post(
        "/api/registry/archives/import",
        headers=hdr,
        json={"schema_version": 1, "dataset_versions": [], "model_versions": [wheat_v3]},
    )
    assert r_up.status_code in (200, 201), r_up.get_data(as_text=True)

    vers = c.get("/api/registry/models/wheat_disease_v2/versions").get_json()
    ver_names = [v["version"] for v in vers]
    assert "wheat-yolov8n-cls-v2-img224" in ver_names
    assert "test-v3.0" in ver_names
    # Old version remains fully queryable with exact 1,838 train count
    old_arch = c.get(
        "/api/registry/models/wheat_disease_v2/archive?version=wheat-yolov8n-cls-v2-img224"
    ).get_json()
    assert old_arch["training_data"]["split_totals"]["train"]["image_count"] == 1838

    # 4. Corrupted bundle rolls back atomically, preserving existing archives
    bad_payload = {
        "schema_version": 1,
        "dataset_versions": [],
        "model_versions": [
            {
                "id": "corrupt_v1",
                "model_id": "wheat_disease_v2",
                "version": "corrupt-1",
                "display_name": "Corrupt",
                "task_type": "classify",
                # Trigger NOT NULL / FK failure inside splits after inserting model_version
                "splits": [{"id": "bad_split", "dataset_version_id": "non_existent_ds"}],
            }
        ],
    }
    with app.app_context():
        db = get_db()
        before_mv = db.execute("SELECT COUNT(*) c FROM model_versions").fetchone()["c"]
        with pytest.raises((sqlite3.Error, ValueError, KeyError)):
            import_model_archive_bundle(db, bad_payload)
        after_mv = db.execute("SELECT COUNT(*) c FROM model_versions").fetchone()["c"]
        assert after_mv == before_mv

    r_bad_api = c.post("/api/registry/archives/import", headers=hdr, json={"models": "not-a-list"})
    assert r_bad_api.status_code == 400

    # 5. Custom 5th plugin without archive shows '版本资料待关联' and remains manageable
    r_reg = c.post(
        "/api/registry/models",
        headers=hdr,
        json={
            "model_id": "custom_test_plugin_v1",
            "name": "第五测试插件",
            "version": "0.1-test",
            "task_type": "classify",
            "target_type": "disease",
            "applicable_crops": ["wheat"],
            "labels": ["条锈病"],
        },
    )
    assert r_reg.status_code in (200, 201), r_reg.get_data(as_text=True)

    all_models = c.get("/api/registry/models").get_json()
    assert len(all_models) >= 5
    fifth = next(m for m in all_models if m["model_id"] == "custom_test_plugin_v1")
    assert fifth["archive_summary"]["link_label"] == "版本资料待关联"
    # Toggle still works cleanly
    r_tog = c.patch(
        "/api/registry/models/custom_test_plugin_v1",
        headers=hdr,
        json={"enabled": False},
    )
    assert r_tog.status_code == 200
    assert r_tog.get_json()["enabled"] in (0, False)


# =========================================================================
# D-01 / D-02 / D-03: Crop Disease Atlas, Compare & 12-Month Matrix Calendar
# =========================================================================


def test_d_atlas_17_diseases_3_healthy_verified_images_and_compare(tmp_path: Path):
    app = _make_isolated_app(tmp_path)
    c = app.test_client()
    _login(c)

    atlas = c.get("/api/diseases/atlas").get_json()
    diseases = atlas["diseases"]
    healthy = atlas["healthy_controls"]
    assert len(diseases) == 17
    assert len(healthy) == 3
    assert sum(1 for d in diseases if d["crop"] == "wheat") == 8
    assert sum(1 for d in diseases if d["crop"] == "corn") == 3
    assert sum(1 for d in diseases if d["crop"] == "soybean") == 6

    # Every published image is verified_redistributable with author, license, source URL, and existing disk file
    static_root = Path(app.static_folder)
    total_imgs = 0
    zero_img_classes = 0
    for item in diseases + healthy:
        imgs = item["images"]
        if not imgs:
            zero_img_classes += 1
            assert item["image_status_label"].startswith("待补实拍图")
        else:
            for im in imgs:
                total_imgs += 1
                assert im["license_status"] == "verified_redistributable"
                assert im["license"]
                assert im["author_or_org"]
                assert im["source_url"].startswith("https://")
                rel = im["image_url"].removeprefix("/static/")
                assert (static_root / rel).is_file(), f"Missing image file on disk: {rel}"
    assert total_imgs == 47
    assert sum(d["verified_image_count"] for d in diseases + healthy) == 42
    assert sum(d["reference_image_count"] for d in diseases + healthy) == 5
    assert zero_img_classes == 0  # Honest gap reporting (no placeholder counted!)

    # Alias search works (both English & common Chinese alias)
    alias_res = c.get("/api/diseases/atlas?q=Stripe rust").get_json()
    assert any(d["disease_id"] == "wheat:条锈病" for d in alias_res["diseases"])
    alias_cn = c.get("/api/diseases/atlas?q=黄疸病").get_json()
    assert any(d["disease_id"] == "wheat:条锈病" for d in alias_cn["diseases"])

    # Side-by-side disease comparison
    cmp_res = c.get("/api/diseases/compare?a=wheat:条锈病&b=wheat:叶锈病")
    assert cmp_res.status_code == 200
    cmp_data = cmp_res.get_json()
    assert cmp_data["left"]["disease_id"] == "wheat:条锈病"
    assert cmp_data["right"]["disease_id"] == "wheat:叶锈病"
    assert len(cmp_data["comparison_fields"]) >= 5

    # Non-fabrication of unconfirmed labels: Yellow M & smut stay honest
    ym = c.get("/api/diseases/soybean:黄化花叶病").get_json()
    assert ym["mapping_status"] != "confirmed_exact"
    corn_rust = c.get("/api/diseases/corn:普通锈病").get_json()
    assert "南方锈病" in (corn_rust.get("lookalikes") or "")


def test_d_calendar_zhengzhou_2026_isolation_coexistence_dedupe_and_retraction(tmp_path: Path):
    app = _make_isolated_app(tmp_path)
    c = app.test_client()
    hdr = _login(c)

    # 1. Zhengzhou 2026: forecasts ONLY in months 4 & 5, NEVER month 3 (publish date only!)
    zz_2026 = c.get("/api/diseases/calendar/matrix?year=2026&region=郑州").get_json()
    stripe = next(r for r in zz_2026["rows"] if r["disease_id"] == "wheat:条锈病")
    powdery = next(r for r in zz_2026["rows"] if r["disease_id"] == "wheat:白粉病")
    leaf_rust = next(r for r in zz_2026["rows"] if r["disease_id"] == "wheat:叶锈病")

    assert stripe["cells"]["3"]["count"] == 0
    assert powdery["cells"]["3"]["count"] == 0
    assert leaf_rust["cells"]["3"]["count"] == 0

    # April Zhengzhou stripe rust has BOTH forecast AND not_detected survey coexisting!
    assert stripe["cells"]["4"]["has_forecast"] is True
    assert stripe["cells"]["4"]["has_survey_not_detected"] is True
    assert stripe["cells"]["4"]["count"] == 2
    assert stripe["cells"]["5"]["has_forecast"] is True
    # Multi-month forecast (Apr+May) + Apr survey = 2 unique events (NOT 3!)
    assert stripe["annual_unique_event_count"] == 2

    # May Zhengzhou powdery mildew & leaf rust have BOTH forecast AND detected survey coexisting!
    assert powdery["cells"]["5"]["has_forecast"] is True
    assert powdery["cells"]["5"]["has_survey_detected"] is True
    assert leaf_rust["cells"]["5"]["has_forecast"] is True
    assert leaf_rust["cells"]["5"]["has_survey_detected"] is True

    # 2. Region & Year isolation: Luoyang/Zhoukou or 2025/2027 MUST NOT inherit Zhengzhou 2026
    for qs in (
        "year=2026&region=洛阳",
        "year=2026&region=周口",
        "year=2025&region=郑州",
        "year=2027&region=郑州",
    ):
        mat = c.get(f"/api/diseases/calendar/matrix?{qs}").get_json()
        assert mat["annual_unique_event_count"] == 0, f"Leaked events for {qs}"
        assert mat["empty_cell_message"] == "暂无已核实资料，无法据此判断风险"

    # 3. Henan 5-city survey (Nanyang/Xinyang/Zhumadian/Pingdingshan/Xuchang) matches 许昌, NOT 郑州
    xc = c.get("/api/diseases/calendar/matrix?year=2026&region=许昌").get_json()
    xc_stripe = next(r for r in xc["rows"] if r["disease_id"] == "wheat:条锈病")
    assert xc_stripe["cells"]["4"]["has_survey_detected"] is True
    assert xc_stripe["cells"]["4"]["has_forecast"] is False

    # 4. Local verified cases vs unreviewed predictions vs demo isolation
    with app.app_context():
        db = get_db()
        fid = db.execute(
            "INSERT INTO fields(name, crop, region, created_at) VALUES ('洛阳核验田', 'wheat', '洛阳', '2026-06-05T09:00:00+08:00')"
        ).lastrowid
        # Real verified task (with captured_at + confirmed review -> enters local_verified_case!)
        t_real = db.execute(
            "INSERT INTO tasks(name, channel, source, import_type, field_id, crop, captured_at, is_demo, created_at) VALUES ('real_t', 'local', 'drone', 'drone_import', ?, 'wheat', '2026-06-08T10:00:00+08:00', 0, '2026-06-08T10:05:00+08:00')",
            (fid,),
        ).lastrowid
        p_real = db.execute(
            "INSERT INTO photos(task_id, filename, storage_key, sha256, size, upload_status, analysis_status, review_status, created_at) VALUES (?, 'v.jpg', 'v.jpg', 'h_v', 100, 'success', 'completed', 'confirmed', '2026-06-08T10:05:00+08:00')",
            (t_real,),
        ).lastrowid
        pr_real = db.execute(
            "INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at) VALUES (?, 'wheat', 0.9, 'v2', '{\"disease_candidates\":[{\"label\":\"条锈病\",\"confidence\":0.9}]}', 'completed', '2026-06-08T10:06:00+08:00')",
            (p_real,),
        ).lastrowid
        db.execute(
            "INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, created_at) VALUES (?, ?, 'confirmed', 'wheat', '条锈病', '404', '2026-06-08T11:00:00+08:00')",
            (p_real, pr_real),
        )
        # Unreviewed real prediction in July -> MUST NOT enter calendar!
        t_unrev = db.execute(
            "INSERT INTO tasks(name, channel, source, import_type, field_id, crop, captured_at, is_demo, created_at) VALUES ('unrev_t', 'local', 'drone', 'drone_import', ?, 'wheat', '2026-07-08T10:00:00+08:00', 0, '2026-07-08T10:05:00+08:00')",
            (fid,),
        ).lastrowid
        p_unrev = db.execute(
            "INSERT INTO photos(task_id, filename, storage_key, sha256, size, upload_status, analysis_status, review_status, created_at) VALUES (?, 'u.jpg', 'u.jpg', 'h_u', 100, 'success', 'completed', 'pending', '2026-07-08T10:05:00+08:00')",
            (t_unrev,),
        ).lastrowid
        db.execute(
            "INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at) VALUES (?, 'wheat', 0.9, 'v2', '{\"disease_candidates\":[{\"label\":\"白粉病\",\"confidence\":0.9}]}', 'completed', '2026-07-08T10:06:00+08:00')",
            (p_unrev,),
        )
        # Demo reviewed photo in August -> excluded by default, visible ONLY with include_demo=1
        t_demo = db.execute(
            "INSERT INTO tasks(name, channel, source, import_type, field_id, crop, captured_at, is_demo, created_at) VALUES ('demo_t', 'local', 'drone', 'drone_import', ?, 'wheat', '2026-08-08T10:00:00+08:00', 1, '2026-08-08T10:05:00+08:00')",
            (fid,),
        ).lastrowid
        p_demo = db.execute(
            "INSERT INTO photos(task_id, filename, storage_key, sha256, size, upload_status, analysis_status, review_status, created_at) VALUES (?, 'd.jpg', 'd.jpg', 'h_d', 100, 'success', 'completed', 'confirmed', '2026-08-08T10:05:00+08:00')",
            (t_demo,),
        ).lastrowid
        pr_demo = db.execute(
            "INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at) VALUES (?, 'wheat', 0.9, 'v2', '{\"disease_candidates\":[{\"label\":\"叶锈病\",\"confidence\":0.9}]}', 'completed', '2026-08-08T10:06:00+08:00')",
            (p_demo,),
        ).lastrowid
        db.execute(
            "INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, created_at) VALUES (?, ?, 'confirmed', 'wheat', '叶锈病', '404', '2026-08-08T11:00:00+08:00')",
            (p_demo, pr_demo),
        )
        db.commit()

    ly_default = c.get("/api/diseases/calendar/matrix?year=2026&region=洛阳").get_json()
    ly_stripe = next(r for r in ly_default["rows"] if r["disease_id"] == "wheat:条锈病")
    ly_powdery = next(r for r in ly_default["rows"] if r["disease_id"] == "wheat:白粉病")
    ly_leaf = next(r for r in ly_default["rows"] if r["disease_id"] == "wheat:叶锈病")
    assert ly_stripe["cells"]["6"]["has_local_case"] is True
    assert ly_powdery["cells"]["7"]["count"] == 0  # Unreviewed prediction blocked!
    assert ly_leaf["cells"]["8"]["count"] == 0  # Demo excluded by default!

    ly_demo = c.get("/api/diseases/calendar/matrix?year=2026&region=洛阳&include_demo=1").get_json()
    ly_leaf_demo = next(r for r in ly_demo["rows"] if r["disease_id"] == "wheat:叶锈病")
    assert ly_leaf_demo["cells"]["8"]["has_demo"] is True

    # 5. Retraction synchronizes across calendar, disease detail, AND Agent + writes review history
    target_ev = stripe["cells"]["4"]["events"][0]["event_id"]
    # Viewer cannot retract (403)
    vc, vhdr = _create_user_and_login(
        app, c, hdr, username="v_user", password="v_pass_123", role="viewer"
    )
    assert (
        vc.post(
            f"/api/diseases/events/{target_ev}/retract", headers=vhdr, json={"note": "unauthorized"}
        ).status_code
        == 403
    )
    # Admin retracts
    r_ret = c.post(
        f"/api/diseases/events/{target_ev}/retract", headers=hdr, json={"note": "测试撤回同步"}
    )
    assert r_ret.status_code == 200
    zz_after = c.get("/api/diseases/calendar/matrix?year=2026&region=郑州").get_json()
    stripe_after = next(r for r in zz_after["rows"] if r["disease_id"] == "wheat:条锈病")
    assert all(e["event_id"] != target_ev for e in stripe_after["cells"]["4"]["events"])

    # Agent query_disease_calendar reflects retraction immediately (no stale cache!)
    ag = c.post(
        "/api/agent/chat",
        headers=hdr,
        json={"message": "郑州 2026 年 4 月小麦条锈病历史日历证据有哪些？"},
    ).get_json()
    assert ag["trace"]
    assert target_ev not in str(ag)
    from fieldguardian.app.agent_read_tools import tool_query_disease_calendar

    with app.app_context():
        result = tool_query_disease_calendar(
            get_db(), app, {"region": "郑州", "year": 2026, "month": 4, "disease": "条锈病"}
        )
        assert result["events"]
        assert all(ev["event_id"] != target_ev for ev in result["events"])
    with app.app_context():
        db = get_db()
        hist = db.execute(
            "SELECT * FROM disease_review_history WHERE target_id=? ORDER BY id DESC LIMIT 1",
            (target_ev,),
        ).fetchone()
        assert hist is not None and hist["action"] == "retract"
        # Re-syncing atlas respects retracted flag (does not silently resurrect!)
        sync_disease_atlas(db)
        db.commit()
    zz_after_sync = c.get("/api/diseases/calendar/matrix?year=2026&region=郑州").get_json()
    stripe_after_sync = next(r for r in zz_after_sync["rows"] if r["disease_id"] == "wheat:条锈病")
    assert all(e["event_id"] != target_ev for e in stripe_after_sync["cells"]["4"]["events"])

    # Restore works cleanly
    assert (
        c.post(f"/api/diseases/events/{target_ev}/restore", headers=hdr, json={}).status_code == 200
    )


# =========================================================================
# A-01 / A-02 / A-03: Exact A4 Minimal Acceptance Dataset + Edge Cases
# =========================================================================


def _seed_a4_fixture(app) -> dict[str, int]:
    """Seed the exact A4 minimal acceptance dataset (R1..R5, E1) into isolated temp DB."""
    ts = "2026-05-10T10:00:00+08:00"
    ids: dict[str, int] = {}
    with app.app_context():
        db = get_db()
        fid = db.execute(
            "INSERT INTO fields(name, crop, region, created_at) VALUES ('A4测试田块', 'wheat', '郑州', ?)",
            (ts,),
        ).lastrowid
        t_real = db.execute(
            "INSERT INTO tasks(name, channel, source, import_type, field_id, crop, is_demo, created_at) VALUES ('A4真实任务', 'local', 'drone', 'drone_import', ?, 'wheat', 0, ?)",
            (fid, ts),
        ).lastrowid
        t_demo = db.execute(
            "INSERT INTO tasks(name, channel, source, import_type, field_id, crop, is_demo, created_at) VALUES ('A4演示任务', 'local', 'drone', 'drone_import', ?, 'wheat', 1, ?)",
            (fid, ts),
        ).lastrowid

        def add_photo(key: str, task_id: int, *, deleted_at: str | None = None) -> int:
            pid = db.execute(
                """INSERT INTO photos(task_id, filename, storage_key, sha256, size, upload_status,
                     analysis_status, review_status, deleted_at, created_at)
                   VALUES (?, ?, ?, ?, 1024, 'success', 'completed', 'pending', ?, ?)""",
                (task_id, f"{key}.jpg", f"{key}.jpg", f"sha_{key}", deleted_at, ts),
            ).lastrowid
            ids[key] = pid
            return pid

        def add_pred(pid: int, ver: str, label: str, conf: float, created: str = ts) -> int:
            payload = json.dumps(
                {
                    "crop_confidence": 0.99,
                    "task_type": "classify",
                    "disease_candidates": [{"label": label, "confidence": conf}],
                },
                ensure_ascii=False,
            )
            return db.execute(
                """INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at)
                   VALUES (?, 'wheat', 0.99, ?, ?, 'completed', ?)""",
                (pid, ver, payload, created),
            ).lastrowid

        def add_review(pid: int, pred_id: int | None, action: str, label: str) -> int:
            return db.execute(
                """INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, created_at)
                   VALUES (?, ?, ?, 'wheat', ?, '404', ?)""",
                (pid, pred_id, action, label, ts),
            ).lastrowid

        def add_notif(pid: int, rev_id: int) -> None:
            db.execute(
                """INSERT INTO notifications(photo_id, review_id, status, created_at, updated_at)
                   VALUES (?, ?, 'pending', ?, ?)""",
                (pid, rev_id, ts, ts),
            )

        # R1: real, v2 甲 0.80, current confirmed 甲, notified
        r1 = add_photo("R1", t_real)
        p1 = add_pred(r1, "v2", "甲", 0.80)
        rv1 = add_review(r1, p1, "confirmed", "甲")
        add_notif(r1, rv1)

        # R2: real, v2 甲 0.50, current corrected 乙, no notification
        r2 = add_photo("R2", t_real)
        p2 = add_pred(r2, "v2", "甲", 0.50)
        add_review(r2, p2, "corrected", "乙")

        # R3: real, old v1 甲 confirmed+notified -> re-predicted v2 乙 0.79 (stale review & stale notif!)
        r3 = add_photo("R3", t_real)
        p3_old = add_pred(r3, "v1", "甲", 0.88, "2026-05-10T09:00:00+08:00")
        rv3_old = add_review(r3, p3_old, "confirmed", "甲")
        add_notif(r3, rv3_old)
        add_pred(r3, "v2", "乙", 0.79, "2026-05-10T10:30:00+08:00")

        # R4: real, no prediction, no review, no notification
        add_photo("R4", t_real)

        # R5: real, v2 甲 0.95, soft-deleted!
        r5 = add_photo("R5", t_real, deleted_at="2026-05-10T11:00:00+08:00")
        add_pred(r5, "v2", "甲", 0.95)

        # E1: demo, v2 乙 0.90, current confirmed 乙, no notification
        e1 = add_photo("E1", t_demo)
        pe1 = add_pred(e1, "v2", "乙", 0.90)
        add_review(e1, pe1, "confirmed", "乙")

        db.commit()
    return ids


def test_a4_minimal_acceptance_dataset_and_csv_consistency(tmp_path: Path):
    app = _make_isolated_app(tmp_path)
    ids = _seed_a4_fixture(app)
    c = app.test_client()
    _login(c)

    # 1. Real scope summary metrics
    real = c.get("/api/ml/insights?scope=real").get_json()
    assert real["total"] == 4
    assert real["predicted"] == 3
    assert real["reviewed"] == 2
    assert real["review_coverage"] == pytest.approx(2 / 3, abs=1e-4)  # 66.7%
    assert real["notifications"] == 1  # Only R1! R3's old notification excluded from current chain
    assert real["historical_notifications"] == 1  # R3 tracked separately as historical

    # R5 must NEVER appear in real, demo, or all
    real_pids = {it["id"] for it in real["items"]}
    assert real_pids == {ids["R1"], ids["R2"], ids["R3"], ids["R4"]}
    assert ids["R5"] not in real_pids

    # Predicted disease ranking: 甲=2, 乙=1
    agg = real["aggregations"]
    pred_rank = {x["label"]: x["count"] for x in agg["disease_ranking"]["predicted"]}
    assert pred_rank["甲"] == 2
    assert pred_rank["乙"] == 1

    # Prediction-review matrix: 甲->甲 = 1, 甲->乙 = 1, all other cells 0
    prm = agg["prediction_review_matrix"]
    assert prm["included_count"] == 2
    cell_map = {(cell["pred_label"], cell["review_label"]): cell["count"] for cell in prm["cells"]}
    assert cell_map == {("甲", "甲"): 1, ("甲", "乙"): 1}

    # Clicking cell '甲 -> 乙': BOTH API drilldown AND CSV export contain ONLY R2!
    drill_qs = "scope=real&matrix_crop=wheat&matrix_pred=甲&matrix_review=乙"
    drill = c.get(f"/api/ml/insights?{drill_qs}").get_json()
    assert [it["id"] for it in drill["items"]] == [ids["R2"]]

    exp = c.get(f"/api/ml/insights/export?{drill_qs}")
    assert exp.status_code == 200
    csv_text = exp.data.decode("utf-8-sig")
    csv_rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert len(csv_rows) == 1
    assert int(csv_rows[0]["id"]) == ids["R2"]
    assert csv_rows[0]["label"] == "甲"
    assert csv_rows[0]["review_label"] == "乙"
    assert csv_rows[0]["review_current"] == "是"

    # Score distribution bins: 0.50 in [0.5,0.6), 0.79 in [0.7,0.8) unreviewed_current (R3 only!), 0.80 in [0.8,1]
    sd = agg["score_distribution"]
    assert len(sd) == 1
    b_idx = {name: i for i, name in enumerate(sd[0]["bins"])}
    assert sd[0]["corrected"][b_idx["[0.5,0.6)"]] == 1
    assert sd[0]["unreviewed_current"][b_idx["[0.7,0.8)"]] == 1
    assert sd[0]["confirmed"][b_idx["[0.8,1]"]] == 1
    assert sum(sd[0]["unreviewed_current"]) == 1

    # Latest-prediction-first rule: filtering model_version=v1 MUST NOT resurrect R3!
    v1_res = c.get("/api/ml/insights?scope=real&model_version=v1").get_json()
    assert v1_res["total"] == 0
    assert v1_res["items"] == []

    # Demo scope contains ONLY E1 with 100% review coverage
    demo = c.get("/api/ml/insights?scope=demo").get_json()
    assert [it["id"] for it in demo["items"]] == [ids["E1"]]
    assert demo["total"] == 1
    assert demo["predicted"] == 1
    assert demo["reviewed"] == 1
    assert demo["review_coverage"] == pytest.approx(1.0)

    # All scope separates real vs demo cleanly and NEVER leaks R5
    all_res = c.get("/api/ml/insights?scope=all").get_json()
    assert all_res["scope_split"]["real"]["total"] == 4
    assert all_res["scope_split"]["demo"]["total"] == 1
    assert ids["R5"] not in {it["id"] for it in all_res["items"]}


def test_a4_additional_edge_cases_and_rbac(tmp_path: Path):
    app = _make_isolated_app(tmp_path)
    c = app.test_client()
    hdr = _login(c)

    # 1. Empty scope -> review_coverage is None (rendered as '—')
    empty = c.get("/api/ml/insights?scope=real").get_json()
    assert empty["total"] == 0
    assert empty["predicted"] == 0
    assert empty["review_coverage"] is None

    # 2. Seed edge cases:
    #    - Unpredicted photo with manual review (NULL == NULL must NOT be valid!)
    #    - Prediction with empty candidates -> '无候选'
    #    - Cross-crop same-name label (wheat:健康 vs corn:健康)
    #    - Boundary scores 0.0 and 1.0
    #    - Multiple consecutive reviews on same photo (only latest counts!)
    ts = "2026-05-12T10:00:00+08:00"
    with app.app_context():
        db = get_db()
        t = db.execute(
            "INSERT INTO tasks(name, channel, source, import_type, crop, is_demo, created_at) VALUES ('edge_t', 'local', 'drone', 'drone_import', 'wheat', 0, ?)",
            (ts,),
        ).lastrowid

        # Edge A: unpredicted + manual review
        pa = db.execute(
            "INSERT INTO photos(task_id, filename, storage_key, sha256, size, upload_status, analysis_status, review_status, created_at) VALUES (?, 'a.jpg', 'a.jpg', 'sa', 100, 'success', 'waiting', 'confirmed', ?)",
            (t, ts),
        ).lastrowid
        db.execute(
            "INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, created_at) VALUES (?, NULL, 'confirmed', 'wheat', '条锈病', '404', ?)",
            (pa, ts),
        )

        # Edge B: empty candidates -> 无候选
        pb = db.execute(
            "INSERT INTO photos(task_id, filename, storage_key, sha256, size, upload_status, analysis_status, review_status, created_at) VALUES (?, 'b.jpg', 'b.jpg', 'sb', 100, 'success', 'completed', 'pending', ?)",
            (t, ts),
        ).lastrowid
        db.execute(
            "INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at) VALUES (?, 'wheat', 0.9, 'v2', '{\"disease_candidates\":[]}', 'completed', ?)",
            (pb, ts),
        )

        # Edge C: wheat:健康 score 0.0 with two consecutive reviews (first confirmed -> second corrected!)
        pc = db.execute(
            "INSERT INTO photos(task_id, filename, storage_key, sha256, size, upload_status, analysis_status, review_status, created_at) VALUES (?, 'c.jpg', 'c.jpg', 'sc', 100, 'success', 'completed', 'corrected', ?)",
            (t, ts),
        ).lastrowid
        prc = db.execute(
            "INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at) VALUES (?, 'wheat', 0.9, 'v2', '{\"disease_candidates\":[{\"label\":\"健康\",\"confidence\":0.0}]}', 'completed', ?)",
            (pc, ts),
        ).lastrowid
        db.execute(
            "INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, created_at) VALUES (?, ?, 'confirmed', 'wheat', '健康', '404', '2026-05-12T10:01:00+08:00')",
            (pc, prc),
        )
        db.execute(
            "INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, created_at) VALUES (?, ?, 'corrected', 'wheat', '条锈病', '404', '2026-05-12T10:02:00+08:00')",
            (pc, prc),
        )

        # Edge D: corn:健康 score 1.0 confirmed
        pd = db.execute(
            "INSERT INTO photos(task_id, filename, storage_key, sha256, size, upload_status, analysis_status, review_status, created_at) VALUES (?, 'd.jpg', 'd.jpg', 'sd', 100, 'success', 'completed', 'confirmed', ?)",
            (t, ts),
        ).lastrowid
        prd = db.execute(
            "INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at) VALUES (?, 'corn', 0.9, 'v2', '{\"disease_candidates\":[{\"label\":\"健康\",\"confidence\":1.0}]}', 'completed', ?)",
            (pd, ts),
        ).lastrowid
        db.execute(
            "INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, created_at) VALUES (?, ?, 'confirmed', 'corn', '健康', '404', ?)",
            (pd, prd, ts),
        )
        db.commit()

    res = c.get("/api/ml/insights?scope=real").get_json()
    by_id = {it["id"]: it for it in res["items"]}
    assert by_id[pa]["review_current"] is False  # NULL == NULL fixed!
    assert by_id[pb]["pred_display_label"] == "无候选"
    assert by_id[pc]["review_action"] == "corrected"
    assert by_id[pc]["effective_review_label"] == "条锈病"

    # Cross-crop same-name '健康' stays separated by crop!
    rank_keys = {
        (x["crop"], x["label"]) for x in res["aggregations"]["disease_ranking"]["predicted"]
    }
    assert ("wheat", "健康") in rank_keys
    assert ("corn", "健康") in rank_keys

    # Boundary scores 0.0 -> [0,0.5) and 1.0 -> [0.8,1]
    sd_by_crop = {g["crop"]: g for g in res["aggregations"]["score_distribution"]}
    w_idx = {name: i for i, name in enumerate(sd_by_crop["wheat"]["bins"])}
    c_idx = {name: i for i, name in enumerate(sd_by_crop["corn"]["bins"])}
    assert sd_by_crop["wheat"]["corrected"][w_idx["[0,0.5)"]] == 1
    assert sd_by_crop["corn"]["confirmed"][c_idx["[0.8,1]"]] == 1

    # RBAC check: viewer can read all 3 modules, blocked from archive import (403)
    vc, vhdr = _create_user_and_login(
        app, c, hdr, username="viewer_a", password="viewer_pass_123", role="viewer"
    )
    assert vc.get("/api/ml/insights?scope=real").status_code == 200
    assert vc.get("/api/registry/models").status_code == 200
    assert vc.get("/api/diseases/atlas").status_code == 200
    assert vc.post("/api/registry/archives/import", headers=vhdr, json={}).status_code == 403


# =========================================================================
# G-01: P1 Extensions (G1 Read-Only Agent, G2 Compare, G3 Timeline)
# =========================================================================


def test_g1_g2_g3_p1_extensions(tmp_path: Path):
    app = _make_isolated_app(tmp_path)
    _seed_a4_fixture(app)
    c = app.test_client()
    hdr = _login(c)

    # G1: Viewer account can invoke all read-only tools with ZERO write cards and clickable links
    vc, vhdr = _create_user_and_login(
        app, c, hdr, username="viewer_g1", password="viewer_pass_123", role="viewer"
    )

    r_mod = vc.post(
        "/api/agent/chat",
        headers=vhdr,
        json={"message": "小麦分类模型用了多少张训练图？版本号和采集地点有吗？"},
    ).get_json()
    assert "query_model_archive" in [t["tool"] for t in r_mod["trace"]]
    assert "1,838" in r_mod["reply"] or "1838" in r_mod["reply"]
    assert "wheat-yolov8n-cls-v2-img224" in r_mod["reply"]
    assert "暂无记录" in r_mod["reply"]
    assert "#registry" in r_mod["reply"]
    assert r_mod["actions"] == []

    r_cal = vc.post(
        "/api/agent/chat",
        headers=vhdr,
        json={"message": "洛阳 2026 年 9 月有什么已核实的小麦病害历史日历证据？"},
    ).get_json()
    assert "query_disease_calendar" in [t["tool"] for t in r_cal["trace"]]
    assert "暂无已核实资料" in r_cal["reply"]
    assert "#calendar" in r_cal["reply"]
    assert r_cal["actions"] == []

    r_ana_real = vc.post(
        "/api/agent/chat",
        headers=vhdr,
        json={"message": "查询当前真实范围识别统计和复核覆盖率"},
    ).get_json()
    assert "query_recognition_analytics" in [t["tool"] for t in r_ana_real["trace"]]
    assert "66.7%" in r_ana_real["reply"]
    assert "#analytics" in r_ana_real["reply"]
    assert r_ana_real["actions"] == []

    r_ana_demo = vc.post(
        "/api/agent/chat",
        headers=vhdr,
        json={"message": "查询演示记录范围的识别统计与复核覆盖率"},
    ).get_json()
    assert "100.0%" in r_ana_demo["reply"]
    assert r_ana_demo["actions"] == []

    # G2: Version comparison flags non-comparable scope between classifier & weakly-supervised detector
    vers = c.get("/api/registry/versions").get_json()
    wheat_cls_vid = next(v["id"] for v in vers if v["model_id"] == "wheat_disease_v2")
    wheat_det_vid = next(v["id"] for v in vers if v["model_id"] == "wheat_lesion_det_v1")
    cmp_res = c.get(f"/api/registry/compare?v1={wheat_cls_vid}&v2={wheat_det_vid}").get_json()
    assert cmp_res["directly_comparable"] is False
    assert len(cmp_res["non_comparable_reasons"]) >= 1

    # G3: Field reinspection timeline distinguishes captured_at vs upload_time_only, NEVER infers progression
    with app.app_context():
        db = get_db()
        fid = db.execute("SELECT id FROM fields WHERE name='A4测试田块'").fetchone()["id"]
        t_cap = db.execute(
            "INSERT INTO tasks(name, channel, source, import_type, field_id, crop, captured_at, is_demo, created_at) VALUES ('实采任务', 'local', 'drone', 'drone_import', ?, 'wheat', '2026-05-09T08:00:00+08:00', 0, '2026-05-10T12:00:00+08:00')",
            (fid,),
        ).lastrowid
        db.execute(
            "INSERT INTO photos(task_id, filename, storage_key, sha256, size, upload_status, analysis_status, review_status, created_at) VALUES (?, 'cap.jpg', 'cap.jpg', 'scap', 100, 'success', 'completed', 'pending', '2026-05-10T12:00:00+08:00')",
            (t_cap,),
        )
        db.commit()

    tl = vc.get(f"/api/agent/reinspection/timeline?scope=real&field_id={fid}").get_json()
    assert tl["inferred_progression"] is None
    assert "严禁自动推断" in tl["progression_guard_note"]
    # First chronologically is the 2026-05-09 captured_at photo, followed by upload_time_only A4 photos
    assert tl["items"][0]["time_basis"] == "captured_at"
    assert tl["items"][0]["time_basis_label"] == "实采/巡检时间"
    assert any(it["time_basis"] == "upload_time_only" for it in tl["items"])
    assert any(it["time_basis_label"] == "仅上传时间（无实采时间）" for it in tl["items"])


def test_xichuan_calendar_dates_and_filters(tmp_path: Path):
    app = _make_isolated_app(tmp_path)
    c = app.test_client()
    _login(c)
    for year, month, day, publication in [
        (2025, 3, "2025-03-12", "2025-04-23"),
        (2026, 12, "2026-12-04", "2026-12-15"),
    ]:
        path = f"/api/diseases/calendar/matrix?year={year}&region=淅川"
        result = c.get(path).get_json()
        assert result["annual_unique_event_count"] == 1
        row = next(r for r in result["rows"] if r["disease_id"] == "wheat:条锈病")
        (event,) = row["cells"][str(month)]["events"]
        assert event["start_date"] == day and event["published_at"] == publication
        assert event["survey_result"] == "detected"
        assert result["monthly_audit_log"][month - 1]["verified_events"] == 1
        for extra in ["&crop=corn", "&evidence_types=official_forecast"]:
            other = c.get(path + extra).get_json()
            assert other["annual_unique_event_count"] == 0
            assert not any(r["verified_events"] for r in other["monthly_audit_log"])


def test_image_archive_and_snapshot_integrity():
    import hashlib
    import json

    from PIL import Image

    from fieldguardian.app.disease_atlas import OFFICIAL_CALENDAR_EVENTS, OFFICIAL_REFERENCES

    static = Path(__file__).resolve().parents[1] / "static"
    manifest = json.loads((static / "disease-atlas/manifest.json").read_text(encoding="utf8"))
    snapshot = json.loads((static / "disease-catalog.json").read_text(encoding="utf8"))
    assert snapshot["calendar_events"] == OFFICIAL_CALENDAR_EVENTS
    assert snapshot["official_references"] == OFFICIAL_REFERENCES
    assert snapshot["verified_images"] == manifest["images"]
    assert manifest["total_images"] == len({item["sha256"] for item in manifest["images"]})
    for item in manifest["images"]:
        path = static / item["image_url"].removeprefix("/static/")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"], path
        with Image.open(path) as image:
            assert image.size == (item["width"], item["height"])
            image.verify()
        with Image.open(static / item["thumb_url"].removeprefix("/static/")) as thumb:
            thumb.verify()
