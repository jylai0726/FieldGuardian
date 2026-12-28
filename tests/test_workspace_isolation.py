"""Batch 1 Acceptance Tests:
1. Persistent user settings isolation (user_config/) from cleanable runtime caches & safe legacy migration.
2. Unified FG_HOME workspace path resolution across CLI, Web, Desktop, and Agent (A/B isolation + invalid FG_HOME error).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from fieldguardian.app.desktop_config import (
    legacy_settings_path,
    load_desktop_settings,
    save_desktop_settings,
    settings_path,
)
from fieldguardian.app.desktop_runtime import writable_base_dir
from fieldguardian.app.llm_router import load_llm_config, save_llm_config
from fieldguardian.app.web import create_app
from fieldguardian.common import paths
from fieldguardian.common.errors import WorkspaceError
from fieldguardian.reset import clean, plan


def _login_csrf(client, username="404", password="123456"):
    tok = re.search(
        r'name="csrf_token" value="([^"]+)"', client.get("/login").get_data(as_text=True)
    ).group(1)
    r = client.post("/login", data={"username": username, "password": password, "csrf_token": tok})
    assert r.status_code == 303
    csrf = re.search(
        r'name="csrf-token" content="([^"]+)"', client.get("/").get_data(as_text=True)
    ).group(1)
    return {"X-CSRF-Token": csrf}


def test_persistent_config_isolated_from_reset_all_and_legacy_migration(workspace: Path):
    # 1. Seed legacy runtime configs (simulating pre-migration user data)
    legacy_desk = legacy_settings_path(workspace)
    legacy_desk.parent.mkdir(parents=True, exist_ok=True)
    legacy_desk.write_text(
        json.dumps({"preferred_port": 15432, "minimize_to_tray": True}),
        encoding="utf-8",
    )
    legacy_llm = workspace / "runtime" / "llm_config.json"
    legacy_llm.write_text(
        json.dumps(
            {
                "enabled": True,
                "base_url": "https://legacy.example.com/v1",
                "model": "legacy-model",
                "api_key": "sk-legacy-secret-key",
            }
        ),
        encoding="utf-8",
    )

    # Legacy read compatibility works before any new save
    assert load_desktop_settings(workspace)["preferred_port"] == 15432
    assert load_llm_config(workspace / "runtime")["model"] == "legacy-model"

    # 2. Save new settings -> atomic write to user_config/, never overwritten by legacy
    save_desktop_settings(workspace, {"preferred_port": 15999})
    assert settings_path(workspace) == workspace / "user_config" / "desktop_settings.json"
    assert load_desktop_settings(workspace)["preferred_port"] == 15999
    assert load_desktop_settings(workspace)["minimize_to_tray"] is True  # inherited on migration!

    save_llm_config(
        workspace / "user_config",
        {
            "enabled": True,
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key": "sk-new-secret-9999",
        },
    )
    assert (workspace / "user_config" / "llm_config.json").is_file()
    assert load_llm_config(workspace / "runtime")["model"] == "deepseek-chat"

    # Mutate legacy files again: new user_config must STILL win (migration never overwrites existing settings)
    legacy_desk.write_text(json.dumps({"preferred_port": 11111}), encoding="utf-8")
    assert load_desktop_settings(workspace)["preferred_port"] == 15999

    # 3. Seed cleanable caches & run outputs alongside persistent configs
    (workspace / "runtime" / "cache" / "yolo").mkdir(parents=True, exist_ok=True)
    (workspace / "runtime" / "cache" / "yolo" / "settings.tmp").write_text("tmp", encoding="utf-8")
    (workspace / "runtime" / "diagnostics").mkdir(parents=True, exist_ok=True)
    (workspace / "runtime" / "diagnostics" / "diag.zip").write_bytes(b"PK")
    (workspace / "runtime" / "exports").mkdir(parents=True, exist_ok=True)
    (workspace / "runtime" / "exports" / "export.zip").write_bytes(b"PK")

    # 4. Dry-run plan(all_areas=True) MUST ONLY select cleanable caches, NEVER configs!
    p = plan.build_plan(all_areas=True)
    rels = {item.rel for item in p.items}
    assert "runtime/cache/yolo" in rels
    assert "runtime/diagnostics/diag.zip" in rels
    assert "runtime/exports/export.zip" in rels
    for rel in rels:
        assert "user_config" not in rel
        assert "desktop_settings.json" not in rel
        assert "llm_config.json" not in rel

    # 5. Execute actual move_to_trash -> caches removed, all user settings survive restart!
    clean.move_to_trash(p, command="fg reset --all --yes")
    assert not (workspace / "runtime" / "cache" / "yolo").exists()
    assert not (workspace / "runtime" / "diagnostics" / "diag.zip").exists()
    assert not (workspace / "runtime" / "exports" / "export.zip").exists()
    assert load_desktop_settings(workspace)["preferred_port"] == 15999
    assert load_llm_config(workspace / "user_config")["model"] == "deepseek-chat"
    assert paths.is_protected(workspace / "user_config")
    assert paths.is_protected(workspace / "runtime" / "desktop_settings.json")
    assert paths.is_protected(workspace / "runtime" / "llm_config.json")


def test_all_entrypoints_respect_fg_home_workspace_a_b_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    ws_a, _ = paths.init_workspace(tmp_path / "ws_a")
    ws_b, _ = paths.init_workspace(tmp_path / "ws_b")
    monkeypatch.delenv("FARMGUARD_DATA_DIR", raising=False)

    # --- Workspace A ---
    monkeypatch.setenv(paths.ENV_HOME, str(ws_a))
    paths.clear_cache()
    assert paths.get_workspace() == ws_a
    assert paths.resolve_app_workspace() == ws_a
    assert writable_base_dir() == ws_a

    app_a = create_app({"TESTING": True, "MODEL_AUTOLOAD": False, "ANALYSIS_BACKGROUND": False})
    assert Path(app_a.config["DATABASE"]) == ws_a / "data" / "farmguard.sqlite3"
    assert Path(app_a.config["UPLOAD_DIR"]) == ws_a / "data" / "uploads"
    assert Path(app_a.config["RUNTIME_DIR"]) == ws_a / "runtime"
    assert Path(app_a.config["USER_CONFIG_DIR"]) == ws_a / "user_config"
    assert Path(app_a.config["REGISTRY_DIR"]) == ws_a / "models" / "registry"
    assert (
        Path(app_a.config["MODEL_RELEASE_DIR"])
        == paths.resolve_resource_root() / "models" / "release"
    )

    client_a = app_a.test_client()
    hdr_a = _login_csrf(client_a)
    r_cfg_a = client_a.put(
        "/api/agent/llm-config",
        headers=hdr_a,
        json={"enabled": True, "base_url": "https://ws-a.example.com/v1", "model": "model-a"},
    )
    assert r_cfg_a.status_code == 200
    save_desktop_settings(writable_base_dir(), {"preferred_port": 15101})

    db_a_bytes_before = (ws_a / "data" / "farmguard.sqlite3").read_bytes()
    llm_a_before = (ws_a / "user_config" / "llm_config.json").read_text(encoding="utf-8")
    desk_a_before = (ws_a / "user_config" / "desktop_settings.json").read_text(encoding="utf-8")

    # --- Switch to Workspace B ---
    monkeypatch.setenv(paths.ENV_HOME, str(ws_b))
    paths.clear_cache()
    assert paths.get_workspace() == ws_b
    assert paths.resolve_app_workspace() == ws_b
    assert writable_base_dir() == ws_b

    app_b = create_app({"TESTING": True, "MODEL_AUTOLOAD": False, "ANALYSIS_BACKGROUND": False})
    assert Path(app_b.config["DATABASE"]) == ws_b / "data" / "farmguard.sqlite3"
    assert Path(app_b.config["UPLOAD_DIR"]) == ws_b / "data" / "uploads"
    assert Path(app_b.config["USER_CONFIG_DIR"]) == ws_b / "user_config"
    assert Path(app_b.config["REGISTRY_DIR"]) == ws_b / "models" / "registry"
    assert Path(app_b.config["REGISTRY_DIR"]) != Path(app_a.config["REGISTRY_DIR"])

    # Creating models/registry inside ws_b MUST NOT trick preflight_check into treating ws_b as read-only assets_root
    from fieldguardian.app.desktop_runtime import preflight_check

    (ws_b / "models" / "registry").mkdir(parents=True, exist_ok=True)
    pf_b = preflight_check(ws_b, mode="source")
    assert pf_b["passed"] is True, pf_b["checks"]
    assert Path(pf_b["assets_root"]) == paths.resolve_resource_root()

    client_b = app_b.test_client()
    hdr_b = _login_csrf(client_b)
    r_cfg_b = client_b.put(
        "/api/agent/llm-config",
        headers=hdr_b,
        json={"enabled": True, "base_url": "https://ws-b.example.com/v1", "model": "model-b"},
    )
    assert r_cfg_b.status_code == 200
    save_desktop_settings(writable_base_dir(), {"preferred_port": 15202})

    # Verify B has its own isolated data & settings
    assert load_llm_config()["model"] == "model-b"
    assert load_desktop_settings(ws_b)["preferred_port"] == 15202
    assert (ws_b / "data" / "farmguard.sqlite3").is_file()

    # Verify A remained 100% untouched!
    assert (ws_a / "data" / "farmguard.sqlite3").read_bytes() == db_a_bytes_before
    assert (ws_a / "user_config" / "llm_config.json").read_text(encoding="utf-8") == llm_a_before
    assert (ws_a / "user_config" / "desktop_settings.json").read_text(
        encoding="utf-8"
    ) == desk_a_before

    # --- Invalid FG_HOME MUST raise WorkspaceError across all entrypoints ---
    bad_ws = tmp_path / "not_a_workspace"
    bad_ws.mkdir()
    monkeypatch.setenv(paths.ENV_HOME, str(bad_ws))
    paths.clear_cache()
    with pytest.raises(WorkspaceError):
        paths.resolve_app_workspace()
    with pytest.raises(WorkspaceError):
        writable_base_dir()
    with pytest.raises(WorkspaceError):
        create_app({"TESTING": True, "MODEL_AUTOLOAD": False, "ANALYSIS_BACKGROUND": False})
