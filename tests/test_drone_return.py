import io
import re
import time
from pathlib import Path

import pytest
from PIL import Image

from fieldguardian.app.db import get_db
from fieldguardian.app.web import create_app


def image_bytes(color="green"):
    output = io.BytesIO()
    Image.new("RGB", (60, 40), color).save(output, "JPEG")
    return output.getvalue()


@pytest.fixture
def setup(tmp_path):
    settings = dict(
        TESTING=True,
        DATABASE=str(tmp_path / "db.sqlite3"),
        UPLOAD_DIR=str(tmp_path / "uploads"),
        DRONE_RETURN_DIR=str(tmp_path / "receiver"),
        DRONE_DEMO_LEG_SECONDS=1,
        DRONE_FILE_SETTLE_SECONDS=0,
    )
    app = create_app(settings)
    client = app.test_client()
    token = re.search(r'name="csrf_token" value="([^"]+)"', client.get("/login").text)[1]
    assert (
        client.post(
            "/login", data=dict(username="404", password="123456", csrf_token=token)
        ).status_code
        == 303
    )
    with client.session_transaction() as session:
        client.environ_base["HTTP_X_CSRF_TOKEN"] = session["csrf_token"]
    return app, client, settings


def create(client):
    response = client.post(
        "/api/drone-returns",
        json=dict(
            name="返航测试",
            crop="soybean",
            is_demo=False,
            source="manual",
            import_type="local",
            auto_analyze=True,
        ),
    )
    assert response.status_code == 201, response.text
    return response.json


def stage(client, mid, blob, name="a.jpg"):
    return client.post(f"/api/drone-returns/{mid}/stage", data={"file": (io.BytesIO(blob), name)})


def tick(app, clock=None):
    with app.app_context():
        app.extensions["drone_receiver"].tick(clock)


def test_return_import_happens_after_landing_and_deduplicates(setup):
    app, c, _ = setup
    m = create(c)
    assert stage(c, m["id"], image_bytes()).status_code == 200
    assert stage(c, m["id"], image_bytes(), "duplicate.jpg").status_code == 200
    assert c.get(f"/api/tasks/{m['task_id']}").json["photos"] == []
    task = c.get(f"/api/tasks/{m['task_id']}").json
    assert (
        task["channel"] == "base_return_sim" and task["is_demo"] == 1 and task["source"] == "drone"
    )
    assert c.post(f"/api/drone-returns/{m['id']}/start").status_code == 200
    now = time.time()
    tick(app, now + 1.2)
    assert c.get("/api/drone-returns").json["missions"][0]["state"] == "returning"
    assert c.get(f"/api/tasks/{m['task_id']}").json["photos"] == []
    for i in range(5):
        tick(app, now + 3 + i)
    result = c.get("/api/drone-returns").json["missions"][0]
    assert result["state"] == "completed", result
    assert sorted(f["state"] for f in result["files"]) == ["duplicate", "saved"]
    photos = c.get(f"/api/tasks/{m['task_id']}").json["photos"]
    assert len(photos) == 1 and photos[0]["analysis_status"] == "waiting_model"
    assert not c.get("/api/tasks?scope=real").json
    assert len(c.get("/api/tasks?scope=demo").json) == 1
    for i in range(3):
        tick(app, now + 10 + i)
    assert len(c.get(f"/api/tasks/{m['task_id']}").json["photos"]) == 1


def test_directory_receives_without_browser_and_survives_restart(setup):
    _app, c, settings = setup
    m = create(c)
    c.post(f"/api/drone-returns/{m['id']}/watch")
    path = Path(m["inbox"]) / "landed.jpg"
    path.write_bytes(image_bytes("blue"))
    # Recreate app to represent local service restart; no UI or request triggers tick.
    second = create_app(settings)
    tick(second, 100)
    tick(second, 101)
    tick(second, 102)
    with second.app_context():
        assert (
            get_db()
            .execute("SELECT COUNT(*) FROM photos WHERE upload_status='success'")
            .fetchone()[0]
            == 1
        )
        assert get_db().execute("SELECT state FROM drone_returns").fetchone()[0] == "completed"


def test_bad_image_does_not_block_good_image_and_retry_reuses_failure(setup):
    app, c, _ = setup
    m = create(c)
    c.post(f"/api/drone-returns/{m['id']}/watch")
    bad = Path(m["inbox"]) / "bad.jpg"
    bad.write_bytes(b"not an image")
    (Path(m["inbox"]) / "good.jpg").write_bytes(image_bytes())
    for i in range(5):
        tick(app, 100 + i)
    result = c.get("/api/drone-returns").json["missions"][0]
    assert result["state"] == "attention" and result["failed"] == 1 and result["saved"] == 1
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM photos").fetchone()[0] == 2
    bad.write_bytes(image_bytes("red"))
    assert c.post(f"/api/drone-returns/{m['id']}/retry").status_code == 200
    for i in range(5):
        tick(app, 110 + i)
    result = c.get("/api/drone-returns").json["missions"][0]
    assert result["state"] == "completed" and result["saved"] == 2 and result["failed"] == 0
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM photos").fetchone()[0] == 2


def test_pause_resume_and_access_controls(setup):
    app, c, _ = setup
    m = create(c)
    anonymous = app.test_client()
    assert anonymous.get("/api/drone-returns").status_code == 401
    assert c.post("/api/drone-returns", json={}, headers={"X-CSRF-Token": ""}).status_code == 403
    assert c.post(f"/api/drone-returns/{m['id']}/start").status_code == 400
    assert stage(c, m["id"], image_bytes(), "no.txt").status_code == 400
    c.post(f"/api/drone-returns/{m['id']}/watch")
    c.post(f"/api/drone-returns/{m['id']}/pause")
    (Path(m["inbox"]) / "later.jpg").write_bytes(image_bytes())
    tick(app, 100)
    tick(app, 101)
    assert c.get(f"/api/tasks/{m['task_id']}").json["photos"] == []
    c.post(f"/api/drone-returns/{m['id']}/watch")
    tick(app, 102)
    tick(app, 103)
    tick(app, 104)
    assert len(c.get(f"/api/tasks/{m['task_id']}").json["photos"]) == 1


def test_scene_is_local_and_workbench_security_unchanged(setup):
    _, c, _ = setup
    page = c.get("/")
    assert "/static/workflow.js" in page.text
    assert "'unsafe-inline'" not in page.headers["Content-Security-Policy"]
    scene = c.get("/workflow-scene")
    assert "three-r128.min.js" in scene.text
    assert "frame-ancestors 'self'" in scene.headers["Content-Security-Policy"]
    assert "'unsafe-inline'" not in scene.headers["Content-Security-Policy"]
