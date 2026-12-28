import io
import re
from pathlib import Path

import pytest
from PIL import Image

from fieldguardian.app.db import get_db
from fieldguardian.app.web import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "test.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )


@pytest.fixture
def client(app):
    client = app.test_client()
    login_client(client)
    return client


def login_client(client):
    page = client.get("/login")
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    assert (
        client.post(
            "/login", data={"username": "404", "password": "123456", "csrf_token": token}
        ).status_code
        == 303
    )
    with client.session_transaction() as session:
        client.environ_base["HTTP_X_CSRF_TOKEN"] = session["csrf_token"]
    return client


def image_bytes(color="green"):
    out = io.BytesIO()
    Image.new("RGB", (48, 32), color).save(out, format="PNG")
    return out.getvalue()


def task(client, **kwargs):
    response = client.post("/api/tasks", json=kwargs)
    assert response.status_code == 201, response.json
    return response.json["id"]


def upload(client, task_id, data=None, name="田间照片.png", **kwargs):
    return client.post(
        f"/api/tasks/{task_id}/photos",
        data={"file": (io.BytesIO(image_bytes() if data is None else data), name), **kwargs},
    )


def test_upload_persists_without_prediction_and_survives_restart(client, app):
    task_id = task(client)
    response = upload(client, task_id)
    assert response.status_code == 201
    photo_id = response.json["id"]
    photo = client.get(f"/api/photos/{photo_id}").json
    assert photo["analysis_status"] == "waiting_model"
    assert photo["predictions"] == []
    assert photo["captured_at"] is None and photo["registered_crop"] is None
    assert (Path(app.config["UPLOAD_DIR"]) / photo["storage_key"]).read_bytes() == image_bytes()
    assert client.get(f"/api/photos/{photo_id}/image").data == image_bytes()
    assert client.post(f"/api/photos/{photo_id}/analyze").json["analysis_status"] == "waiting_model"
    restarted = create_app(
        {
            "TESTING": True,
            "DATABASE": app.config["DATABASE"],
            "UPLOAD_DIR": app.config["UPLOAD_DIR"],
        }
    )
    assert (
        login_client(restarted.test_client()).get(f"/api/photos/{photo_id}").json["predictions"]
        == []
    )


def test_corrupt_image_records_failure_retry_keeps_same_task(client):
    task_id = task(client)
    failed = upload(client, task_id, b"this is not an image")
    assert failed.status_code == 422
    photo_id = failed.json["id"]
    assert client.get(f"/api/photos/{photo_id}").json["upload_status"] == "failed"
    repaired = upload(client, task_id, retry_id=str(photo_id))
    assert repaired.status_code == 201 and repaired.json["id"] == photo_id
    task_data = client.get(f"/api/tasks/{task_id}").json
    assert len(task_data["photos"]) == 1
    assert task_data["photos"][0]["upload_status"] == "success"
    assert {e["kind"] for e in task_data["events"]} >= {"upload_failed", "uploaded"}


def test_bad_file_does_not_block_other_photos(client):
    task_id = task(client)
    assert upload(client, task_id, b"bad", "fake.jpg").status_code == 422
    assert upload(client, task_id).status_code == 201
    rows = client.get("/api/tasks").json
    assert rows[0]["saved"] == 1 and rows[0]["upload_failed"] == 1


def test_dedupe_within_task_reuses_blob_but_retains_other_task_origin(client, app):
    first = task(client, source="manual")
    original = upload(client, first)
    repeated = upload(client, first)
    assert repeated.json["duplicate"] is True
    assert repeated.json["id"] == original.json["id"]
    second = task(client, source="drone", import_type="drone_import")
    assert upload(client, second).json["id"] != original.json["id"]
    assert len(list(Path(app.config["UPLOAD_DIR"]).iterdir())) == 1
    assert client.get("/api/summary").json["saved"] == 2


def test_demo_separation_defaults_to_real(client):
    upload(client, task(client, name="真实任务"))
    demo_id = task(client, is_demo=True, source="drone", import_type="drone_import")
    upload(client, demo_id, image_bytes("blue"))
    assert client.get("/api/summary").json["saved"] == 1
    assert client.get("/api/summary?scope=demo").json["saved"] == 1
    assert client.get("/api/summary?scope=all").json["saved"] == 2
    assert len(client.get("/api/photos").json["items"]) == 1
    assert client.get("/api/photos?scope=demo").json["items"][0]["is_demo"] == 1
    assert client.get("/api/config").json["device_connected"] is False
    assert client.get(f"/api/tasks/{demo_id}").json["drone_id"] is None


def test_manual_review_notify_and_revision_audit(client):
    photo_id = upload(client, task(client)).json["id"]
    review_data = {
        "action": "corrected",
        "crop": "wheat",
        "label": "白粉病",
        "reviewer": "测试人员",
        "note": "仅供测试",
    }
    assert client.post(f"/api/photos/{photo_id}/notifications").status_code == 400
    assert (
        client.post(
            f"/api/photos/{photo_id}/reviews", json={**review_data, "action": "confirmed"}
        ).status_code
        == 400
    )
    first = client.post(f"/api/photos/{photo_id}/reviews", json=review_data)
    assert first.status_code == 201
    notice = client.post(f"/api/photos/{photo_id}/notifications")
    assert notice.status_code == 201
    assert client.post(f"/api/photos/{photo_id}/notifications").json["duplicate"] is True
    notice_id = notice.json["id"]
    for status in ("viewed", "processing", "completed"):
        assert (
            client.patch(
                f"/api/notifications/{notice_id}",
                json={"status": status, "assignee": "测试处理员", "note": status},
            ).status_code
            == 200
        )
    assert client.get("/api/summary").json["notifications"] == 0
    assert (
        client.post(
            f"/api/photos/{photo_id}/reviews", json={**review_data, "label": "健康"}
        ).status_code
        == 201
    )
    assert client.post(f"/api/photos/{photo_id}/notifications").status_code == 400
    photo = client.get(f"/api/photos/{photo_id}").json
    assert len(photo["reviews"]) == 2 and photo["predictions"] == []
    assert client.get("/api/notifications").json[0]["review_current"] == 0
    assert client.get("/api/notifications").json[0]["label"] == "白粉病"


@pytest.mark.parametrize("action", ["uncertain", "reshoot"])
def test_uncertain_and_reshoot_no_disease_or_notification(client, action):
    photo_id = upload(client, task(client)).json["id"]
    assert (
        client.post(
            f"/api/photos/{photo_id}/reviews",
            json={"action": action, "crop": "wheat", "label": "白粉病", "reviewer": "测试"},
        ).status_code
        == 201
    )
    photo = client.get(f"/api/photos/{photo_id}").json
    assert photo["reviews"][0]["label"] is None
    assert client.post(f"/api/photos/{photo_id}/notifications").status_code == 400


def test_wrong_crop_label_rejected(client):
    photo_id = upload(client, task(client)).json["id"]
    response = client.post(
        f"/api/photos/{photo_id}/reviews",
        json={"action": "corrected", "crop": "corn", "label": "白粉病", "reviewer": "测试"},
    )
    assert response.status_code == 400
    assert client.get(f"/api/photos/{photo_id}").json["reviews"] == []


class AdapterFixture:
    """测试夹具，仅存在测试模块中，不向业务服务注册。"""

    review_threshold = 0.8

    def __init__(self, **overrides):
        self.result = {
            "crop": "wheat",
            "confidence": 0.95,
            "disease_candidates": [{"label": "白粉病", "confidence": 0.9}],
            "model_version": "test-fixture-v1",
            "analysis_status": "completed",
            **overrides,
        }

    def predict(self, image_path, crop_hint):
        assert image_path.is_file()
        return self.result


def test_future_adapter_versions_and_human_corrections_separate(client, app):
    photo_id = upload(client, task(client, crop="wheat")).json["id"]
    app.config["MODEL_ADAPTER"] = AdapterFixture()
    assert client.post(f"/api/photos/{photo_id}/analyze").json["analysis_status"] == "completed"
    assert (
        client.post(
            f"/api/photos/{photo_id}/reviews",
            json={"action": "corrected", "crop": "wheat", "label": "条锈病", "reviewer": "测试"},
        ).status_code
        == 201
    )
    app.config["MODEL_ADAPTER"] = AdapterFixture(model_version="test-fixture-v2")
    client.post(f"/api/photos/{photo_id}/analyze")
    photo = client.get(f"/api/photos/{photo_id}").json
    assert [p["model_version"] for p in photo["predictions"]] == [
        "test-fixture-v2",
        "test-fixture-v1",
    ]
    assert photo["predictions"][1]["payload"]["disease_candidates"][0]["label"] == "白粉病"
    assert photo["reviews"][0]["label"] == "条锈病"
    assert photo["review_status"] == "unreviewed"
    assert client.post(f"/api/photos/{photo_id}/notifications").status_code == 400


@pytest.mark.parametrize(
    "overrides,reason",
    [
        ({"confidence": 0.3}, "置信度"),
        ({"crop": "unrecognized"}, "未知作物"),
        ({"disease_candidates": [{"label": "未知类别", "confidence": 0.9}]}, "未知病害"),
        ({"disease_candidates": [{"label": "白粉病", "confidence": 0.2}]}, "病害置信度"),
        (
            {"crop": "corn", "disease_candidates": [{"label": "普通锈病", "confidence": 0.9}]},
            "登记作物冲突",
        ),
    ],
)
def test_review_routing(client, app, overrides, reason):
    photo_id = upload(client, task(client, crop="wheat")).json["id"]
    app.config["MODEL_ADAPTER"] = AdapterFixture(**overrides)
    client.post(f"/api/photos/{photo_id}/analyze")
    photo = client.get(f"/api/photos/{photo_id}").json
    assert reason in photo["review_reason"]
    assert photo["review_status"] == "unreviewed"
    assert photo["predictions"][0]["status"] == "needs_review"


@pytest.mark.parametrize(
    "bad",
    [
        {"model_version": ""},
        {"confidence": float("nan")},
        {"confidence": 1.5},
        {"disease_candidates": "invalid"},
    ],
)
def test_malformed_model_output_failure_retry(client, app, bad):
    photo_id = upload(client, task(client)).json["id"]
    app.config["MODEL_ADAPTER"] = AdapterFixture(**bad)
    assert client.post(f"/api/photos/{photo_id}/analyze").json["analysis_status"] == "failed"
    assert client.get(f"/api/photos/{photo_id}").json["predictions"] == []
    app.config["MODEL_ADAPTER"] = AdapterFixture()
    assert client.post(f"/api/photos/{photo_id}/analyze").json["analysis_status"] == "completed"


def test_draft_crop_archive_without_inference(client, app):
    crop = client.post("/api/crops", json={"name": "测试草稿"}).json["id"]
    app.config["MODEL_ADAPTER"] = AdapterFixture()
    photo_id = upload(client, task(client, crop=crop)).json["id"]
    photo = client.get(f"/api/photos/{photo_id}").json
    assert photo["analysis_status"] == "waiting_model" and not photo["predictions"]
    assert client.post("/api/crops", json={"name": "测试草稿"}).status_code == 400


def test_fields_auto_fill_and_filters(client):
    field_id = client.post(
        "/api/fields", json={"name": "测试田块", "crop": "wheat", "region": "郑州"}
    ).json["id"]
    first_task = task(client, field_id=field_id)
    first_photo = upload(client, first_task).json["id"]
    assert client.get(f"/api/photos/{first_photo}").json["registered_crop"] == "wheat"
    upload(client, task(client, crop="corn", source="manual"), image_bytes("red"))
    assert client.get("/api/photos?crop=wheat&region=郑州&source=unknown").json["total"] == 1
    assert client.get("/api/photos?captured_from=2026-01-01").json["total"] == 0
    assert client.get("/api/photos?captured_from=invalid").status_code == 400
    assert (
        client.patch(f"/api/fields/{field_id}", json={"name": "新名称", "crop": "corn"}).status_code
        == 200
    )
    assert client.get(f"/api/photos/{first_photo}").json["registered_crop"] == "wheat"


def test_calendar_catalog_has_sourced_history_and_explicit_missing(client):
    crops = client.get("/api/config").json["crops"]
    assert [len(c["labels"]) for c in crops] == [9, 4, 7]
    records = client.get("/api/calendar").json
    assert len(records) == 17
    sourced = [r for r in records if r["source"]]
    assert len(sourced) == 3
    assert all(r["region"] == "郑州" and r["valid_year"] == 2026 for r in sourced)
    assert all(
        r["window"] is None and r["status"] == "待补充资料" for r in records if not r["source"]
    )


def test_disease_profiles_preserve_dataset_labels_without_inventing_time(client):
    records = client.get("/api/calendar").json
    crops = client.get("/api/config").json["crops"]
    expected = {(c["id"], label) for c in crops for label in c["labels"] if label != "健康"}
    assert {(r["crop"], r["label"]) for r in records} == expected
    assert sum(r["profile"]["sample_count"] for r in records) == 12620
    for r in records:
        profile = r["profile"]
        assert profile["symptoms"] and profile["parts"] and profile["capture_tip"]
        assert profile["lookalikes"] and profile["mapping_note"] and profile["sources"]
        assert all(s["url"].startswith("https://") and s["publisher"] for s in profile["sources"])
        if not r["source"]:
            assert all(
                r[key] is None
                for key in ("region", "valid_year", "window", "start", "end", "growth_stage")
            )
    profiles = {r["label"]: r["profile"] for r in records}
    assert "候选" in profiles["耙点病"]["reference_name"]
    assert "Bacterial pustule" in profiles["细菌性斑点病"]["reference_name"]
    assert "未明确病原" in profiles["叶枯病"]["reference_name"]


def test_complete_disease_catalog_distinguishes_henan_claims_from_calendar_rules(client):
    records = client.get("/api/calendar").json
    for record in records:
        profile = record["profile"]
        assert len(profile["symptoms"]) >= 2
        assert profile["observation_stage"] and profile["henan_time"]["summary"]
        assert profile["henan_time"]["status"] == "待核实河南原文"
        assert profile["henan_time"]["submitted_claim"]
        assert profile["submission"]["source_titles"]
        assert profile["submission"]["status"] == "用户提供线索；未作来源核验"
    profiles = {(r["crop"], r["label"]): r["profile"] for r in records}
    assert "大斑病" in profiles["corn", "北方叶枯病"]["reference_name"]
    assert "小斑病" not in profiles["corn", "北方叶枯病"]["reference_name"]
    assert "开花" in "".join(profiles["wheat", "黑穗病"]["symptoms"])
    assert "脓疱" in profiles["soybean", "细菌性斑点病"]["reference_name"]
    assert "不能直接等同" in profiles["soybean", "黄化花叶病"]["mapping_note"]
    # 旧进程能提供静态文件；新版前端可从该快照恢复完整档案，无须伪造0张。
    snapshot = client.get("/static/disease-catalog.json").json
    assert snapshot["schema_version"] == 2
    assert snapshot["records"] == records
    assert sum(r["profile"]["sample_count"] for r in snapshot["records"]) == 12620


def test_validation_and_local_write_protection(client, app):
    assert client.post("/api/tasks", json={}, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert (
        client.post("/api/tasks", json={}, headers={"Origin": "https://example.com"}).status_code
        == 403
    )
    assert client.get("/api/config", base_url="http://evil.example").status_code == 400
    assert client.post("/api/tasks", json={"is_demo": "false"}).status_code == 400
    assert client.post("/api/tasks", json={"crop": "invalid"}).status_code == 400
    assert client.post("/api/tasks", json={"captured_at": "2099-01-01T12:00"}).status_code == 400
    assert client.post("/api/tasks", json={"field_id": 999}).status_code == 400
    assert client.post("/api/fields", json={"name": ""}).status_code == 400
    assert client.post("/api/tasks", data="[]", content_type="application/json").status_code == 400
    assert client.get("/api/summary?scope=nonsense").status_code == 400


def test_limit_format_and_path_filename(client, app):
    task_id = task(client)
    assert upload(client, task_id, name="not-an-image.svg").status_code == 422
    assert upload(client, task_id, name="fake.jpg").status_code == 422
    response = upload(client, task_id, name="../../safe.png")
    photo = client.get(f"/api/photos/{response.json['id']}").json
    assert photo["filename"] == "safe.png" and "/" not in photo["storage_key"]
    with app.app_context():
        db = get_db()
        for i in range(47):
            db.execute(
                "INSERT INTO photos(task_id,filename,upload_status,created_at) VALUES(?,?,'failed','2026-01-01')",
                (task_id, str(i)),
            )
        db.commit()
    assert upload(client, task_id).status_code == 400


def test_incomplete_analysis_recovered_for_retry(client, app):
    photo_id = upload(client, task(client)).json["id"]
    with app.app_context():
        get_db().execute("UPDATE photos SET analysis_status='analyzing' WHERE id=?", (photo_id,))
        get_db().commit()
    new_app = create_app(
        {
            "TESTING": True,
            "DATABASE": app.config["DATABASE"],
            "UPLOAD_DIR": app.config["UPLOAD_DIR"],
        }
    )
    assert (
        login_client(new_app.test_client()).get(f"/api/photos/{photo_id}").json["analysis_status"]
        == "failed"
    )


def test_login_required_for_all_business_routes_and_images(app, client):
    photo_id = upload(client, task(client)).json["id"]
    anonymous = app.test_client()
    assert anonymous.get("/").status_code == 303
    assert anonymous.get("/login").status_code == 200
    for path in [
        "/api/config",
        "/api/fields",
        "/api/summary",
        "/api/tasks",
        "/api/calendar",
        "/api/notifications",
        f"/api/photos/{photo_id}",
        f"/api/photos/{photo_id}/image",
    ]:
        assert anonymous.get(path).status_code == 401
    assert anonymous.delete(f"/api/photos/{photo_id}").status_code == 401
    assert anonymous.get("/static/assets/login-farmland.webp").status_code == 200


def test_login_error_csrf_rotation_logout_and_revocation(app):
    client = app.test_client()
    page = client.get("/login")
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    assert client.post("/login", data={"username": "404", "password": "123456"}).status_code == 400
    assert (
        client.post(
            "/login", data={"username": "404", "password": "wrong", "csrf_token": token}
        ).status_code
        == 401
    )
    response = client.post(
        "/login",
        data={
            "username": "404",
            "password": "123456",
            "csrf_token": token,
            "next": "https://example.com",
        },
    )
    assert response.status_code == 303 and response.location == "/"
    with client.session_transaction() as session:
        assert session["csrf_token"] != token
        new_token = session["csrf_token"]
    cookie = client.get_cookie("farmguard_session").value
    assert (
        "HttpOnly" in response.headers["Set-Cookie"]
        and "SameSite=Lax" in response.headers["Set-Cookie"]
    )
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": token}).status_code == 403
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": new_token}).status_code == 200
    assert client.get("/api/config").status_code == 401
    stolen = app.test_client()
    stolen.set_cookie("farmguard_session", cookie)
    assert stolen.get("/api/config").status_code == 401


def test_login_rate_limit_and_password_hashed(app):
    client = app.test_client()
    page = client.get("/login")
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    for _ in range(5):
        assert (
            client.post(
                "/login", data={"username": "404", "password": "bad", "csrf_token": token}
            ).status_code
            == 401
        )
    assert (
        client.post(
            "/login", data={"username": "404", "password": "bad", "csrf_token": token}
        ).status_code
        == 429
    )
    with app.app_context():
        value = (
            get_db().execute("SELECT password_hash FROM users WHERE username='404'").fetchone()[0]
        )
        assert value.startswith("scrypt:") and value != "123456"


def test_delete_hides_photo_and_notice_but_retains_audit_and_shared_file(client, app):
    task_id = task(client)
    first = upload(client, task_id).json["id"]
    second = upload(client, task(client)).json["id"]
    photo = client.get(f"/api/photos/{first}").json
    client.post(
        f"/api/photos/{first}/reviews",
        json={"action": "corrected", "crop": "wheat", "label": "白粉病", "reviewer": "测试"},
    )
    notification = client.post(f"/api/photos/{first}/notifications").json["id"]
    assert client.delete(f"/api/photos/{first}", headers={"X-CSRF-Token": "bad"}).status_code == 403
    assert client.delete(f"/api/photos/{first}").json == {"deleted": 1}
    assert client.get("/api/photos").json["total"] == 1
    assert client.get("/api/summary").json["saved"] == 1
    assert client.get("/api/summary").json["notifications"] == 0
    assert client.get("/api/notifications").json == []
    assert client.get(f"/api/tasks/{task_id}").json["photos"] == []
    assert client.get(f"/api/photos/{first}").status_code == 404
    assert client.get(f"/api/photos/{first}/image").status_code == 404
    assert client.post(f"/api/photos/{first}/analyze").status_code == 404
    assert (
        client.patch(f"/api/notifications/{notification}", json={"status": "completed"}).status_code
        == 404
    )
    assert client.get(f"/api/photos/{second}/image").data == image_bytes()
    assert (Path(app.config["UPLOAD_DIR"]) / photo["storage_key"]).is_file()
    with app.app_context():
        db = get_db()
        assert (
            db.execute("SELECT deleted_by FROM photos WHERE id=?", (first,)).fetchone()[0] == "404"
        )
        assert (
            db.execute("SELECT COUNT(*) FROM reviews WHERE photo_id=?", (first,)).fetchone()[0] == 1
        )
        assert (
            db.execute(
                "SELECT COUNT(*) FROM events WHERE photo_id=? AND kind='photo_deleted'", (first,)
            ).fetchone()[0]
            == 1
        )
    # 同一任务可重新上传，被删除的旧照片不会作为重复项返回。
    replacement = upload(client, task_id)
    assert replacement.status_code == 201 and replacement.json["id"] != first


def test_batch_delete_atomic_validation_and_failed_upload(client):
    task_id = task(client)
    first = upload(client, task_id).json["id"]
    failed = upload(client, task_id, b"broken").json["id"]
    for ids in [[], ["1"], [True], list(range(1, 52))]:
        assert client.post("/api/photos/delete", json={"ids": ids}).status_code == 400
    assert client.post("/api/photos/delete", json={"ids": [first, 99999]}).status_code == 404
    assert client.get(f"/api/photos/{first}").status_code == 200
    assert client.post("/api/photos/delete", json={"ids": [first, failed, first]}).json == {
        "deleted": 2
    }
    assert client.get("/api/photos").json["total"] == 0
    assert client.get("/api/summary").json["failed"] == 0
