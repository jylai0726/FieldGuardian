"""Tests for multi-user self-registration, demo role accounts, role-aware workbench, and homepage dashboard UX."""

from __future__ import annotations

import re
from pathlib import Path

from fieldguardian.app.web import create_app


def _make_app(tmp_path: Path):
    return create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "farmguard.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "RUNTIME_DIR": str(tmp_path / "runtime"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )


def _extract_csrf(html: str) -> str:
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m, "csrf_token missing from page"
    return m.group(1)


def _login_as(app, username: str, password: str = "123456"):
    client = app.test_client()
    login_html = client.get("/login").get_data(as_text=True)
    tok = _extract_csrf(login_html)
    res = client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": tok},
        follow_redirects=False,
    )
    assert res.status_code == 303, f"Login failed for {username}: {res.status_code}"
    home_html = client.get("/").get_data(as_text=True)
    page_csrf = re.search(r'name="csrf-token" content="([^"]+)"', home_html)
    assert page_csrf
    return client, {"X-CSRF-Token": page_csrf.group(1)}, home_html


def test_login_page_exposes_demo_accounts_and_all_four_roles_sign_in(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    html = c.get("/login").get_data(as_text=True)

    # New thesis title & demo switcher + registration UI present
    assert "<title>基于YOLO的农田卫士影像自动分析系统的设计与实现</title>" in html
    assert 'data-auth-tab="register"' in html
    for uname, label in (
        ("404", "系统管理员"),
        ("tech", "植保技术师"),
        ("pilot", "飞手运维员"),
        ("viewer", "只读访客"),
    ):
        assert f'data-demo-user="{uname}"' in html
        assert label in html

    # All 4 built-in demo accounts can sign in immediately and receive tailored workbench markup
    for uname, expected_role, expected_label in (
        ("404", "admin", "系统管理员"),
        ("tech", "agronomist", "植保技术师"),
        ("pilot", "operator", "飞手运维员"),
        ("viewer", "viewer", "只读访客"),
    ):
        cli, _hdr, home_html = _login_as(app, uname, "123456")
        assert f'data-role="{expected_role}"' in home_html
        assert 'id="fg-agent-fab"' in home_html
        assert "dashboard.js" in home_html
        assert "dashboard.css" in home_html
        cfg = cli.get("/api/config").get_json()
        assert cfg["user"]["username"] == uname
        assert cfg["user"]["role"] == expected_role
        assert cfg["user"]["role_label"] == expected_label


def test_self_registration_html_and_api_with_admin_escalation_guard(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    reg_html = c.get("/register").get_data(as_text=True)
    tok = _extract_csrf(reg_html)

    # 1. Hard guard: cannot self-register as admin via HTML form
    r_bad_admin = c.post(
        "/register",
        data={
            "csrf_token": tok,
            "username": "fake_boss",
            "display_name": "伪管理员",
            "role": "admin",
            "password": "password123",
            "confirm_password": "password123",
        },
    )
    assert r_bad_admin.status_code == 403
    assert "禁止自助注册系统管理员" in r_bad_admin.get_data(as_text=True)

    # 2. Password mismatch rejected (400)
    r_mismatch = c.post(
        "/register",
        data={
            "csrf_token": tok,
            "username": "new_tech_a",
            "display_name": "赵技术师",
            "role": "agronomist",
            "password": "password123",
            "confirm_password": "different123",
        },
    )
    assert r_mismatch.status_code == 400

    # 3. Valid HTML registration as agronomist immediately creates account & signs in
    r_ok = c.post(
        "/register",
        data={
            "csrf_token": tok,
            "username": "new_tech_a",
            "display_name": "赵技术师",
            "role": "agronomist",
            "password": "password123",
            "confirm_password": "password123",
        },
        follow_redirects=False,
    )
    assert r_ok.status_code == 303
    me = c.get("/api/auth/me").get_json()
    assert me["username"] == "new_tech_a"
    assert me["role"] == "agronomist"
    assert me["role_label"] == "植保技术师"
    assert me["display_name"] == "赵技术师"
    # Agronomist cannot access admin-only user list
    assert c.get("/api/users").status_code == 403

    # 4. JSON API registration (/api/auth/register) works for operator & blocks admin / duplicates
    c2 = app.test_client()
    tok2 = _extract_csrf(c2.get("/login").get_data(as_text=True))
    hdr2 = {"X-CSRF-Token": tok2}
    assert (
        c2.post(
            "/api/auth/register",
            headers=hdr2,
            json={"username": "bad_adm", "role": "admin", "password": "password123"},
        ).status_code
        == 403
    )
    assert (
        c2.post(
            "/api/auth/register",
            headers=hdr2,
            json={"username": "new_tech_a", "role": "operator", "password": "password123"},
        ).status_code
        == 409
    )
    r_api = c2.post(
        "/api/auth/register",
        headers=hdr2,
        json={
            "username": "field_pilot_2",
            "display_name": "孙飞手",
            "role": "operator",
            "password": "password123",
        },
    )
    assert r_api.status_code == 201
    assert r_api.get_json()["role"] == "operator"
    assert c2.get("/api/auth/me").get_json()["username"] == "field_pilot_2"

    # 5. Admin can delete newly created non-self account, but cannot delete self
    admin_c, admin_h, _ = _login_as(app, "404", "123456")
    assert admin_c.delete("/api/users/404", headers=admin_h).status_code == 409
    assert admin_c.delete("/api/users/field_pilot_2", headers=admin_h).status_code == 200
    assert admin_c.delete("/api/users/field_pilot_2", headers=admin_h).status_code == 404
