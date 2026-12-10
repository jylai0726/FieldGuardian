import sqlite3
from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_sessions (
 token_hash TEXT PRIMARY KEY, username TEXT NOT NULL REFERENCES users(username),
 expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS crops (
 id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, supported INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fields (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, region TEXT, crop TEXT REFERENCES crops(id),
 season TEXT, growth_stage TEXT, sown_at TEXT, note TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, channel TEXT NOT NULL DEFAULT 'local',
 source TEXT NOT NULL, import_type TEXT NOT NULL, field_id INTEGER REFERENCES fields(id),
 crop TEXT REFERENCES crops(id), captured_at TEXT, drone_id TEXT, batch TEXT,
 is_demo INTEGER NOT NULL DEFAULT 0, auto_analyze INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS photos (
 id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id),
 filename TEXT NOT NULL, storage_key TEXT, sha256 TEXT, size INTEGER, width INTEGER, height INTEGER,
 upload_status TEXT NOT NULL, analysis_status TEXT NOT NULL DEFAULT 'waiting_model',
 review_status TEXT NOT NULL DEFAULT 'unreviewed', error TEXT, review_reason TEXT,
 created_at TEXT NOT NULL, analyzed_at TEXT, deleted_at TEXT, deleted_by TEXT
);
CREATE INDEX IF NOT EXISTS photo_task ON photos(task_id);
CREATE INDEX IF NOT EXISTS photo_hash ON photos(sha256);
CREATE TABLE IF NOT EXISTS predictions (
 id INTEGER PRIMARY KEY, photo_id INTEGER NOT NULL REFERENCES photos(id),
 crop TEXT, confidence REAL, model_version TEXT NOT NULL, payload TEXT NOT NULL,
 status TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews (
 id INTEGER PRIMARY KEY, photo_id INTEGER NOT NULL REFERENCES photos(id),
 prediction_id INTEGER REFERENCES predictions(id), action TEXT NOT NULL,
 crop TEXT REFERENCES crops(id), label TEXT, reviewer TEXT NOT NULL, note TEXT,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
 id INTEGER PRIMARY KEY, photo_id INTEGER NOT NULL REFERENCES photos(id),
 review_id INTEGER NOT NULL UNIQUE REFERENCES reviews(id), status TEXT NOT NULL DEFAULT 'pending',
 assignee TEXT, note TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY, photo_id INTEGER REFERENCES photos(id),
 task_id INTEGER REFERENCES tasks(id), kind TEXT NOT NULL, detail TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS phone_pairings (
 id INTEGER PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, task_id INTEGER NOT NULL REFERENCES tasks(id),
 created_by TEXT NOT NULL REFERENCES users(username), created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
 revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS phone_pairing_task ON phone_pairings(task_id);

CREATE TABLE IF NOT EXISTS sensor_zones (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, region TEXT DEFAULT '', crop TEXT,
 growth_stage TEXT, area_mu REAL NOT NULL DEFAULT 10.0,
 latitude REAL NOT NULL, longitude REAL NOT NULL,
 scout_interval_hours INTEGER NOT NULL DEFAULT 48,
 microclimate_offset_json TEXT NOT NULL DEFAULT '{}',
 soil_type TEXT NOT NULL DEFAULT '潮土',
 soil_ph REAL NOT NULL DEFAULT 7.1,
 soil_n_mgkg REAL NOT NULL DEFAULT 92.0,
 soil_zn_mgkg REAL NOT NULL DEFAULT 1.35,
 soil_b_mgkg REAL NOT NULL DEFAULT 0.65,
 soil_fe_mgkg REAL NOT NULL DEFAULT 14.5,
 enabled INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sensor_readings (
 id INTEGER PRIMARY KEY, zone_id TEXT NOT NULL REFERENCES sensor_zones(id),
 recorded_at TEXT NOT NULL, source TEXT NOT NULL,
 air_temp_c REAL NOT NULL, air_humidity_pct REAL NOT NULL,
 wind_speed_ms REAL NOT NULL, wind_gust_ms REAL NOT NULL,
 illuminance_lux REAL NOT NULL, soil_moisture_pct REAL NOT NULL,
 leaf_wetness_pct REAL NOT NULL, rainfall_mm REAL NOT NULL,
 weather_api_json TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sensor_zone_time ON sensor_readings(zone_id, recorded_at DESC);
CREATE TABLE IF NOT EXISTS flight_assessments (
 id INTEGER PRIMARY KEY, zone_id TEXT NOT NULL REFERENCES sensor_zones(id),
 reading_id INTEGER REFERENCES sensor_readings(id),
 mission_type TEXT NOT NULL DEFAULT 'scout',
 hard_gate_passed INTEGER NOT NULL, hard_gate_reasons TEXT NOT NULL DEFAULT '[]',
 ml_score REAL NOT NULL, ml_probability REAL NOT NULL,
 grade TEXT NOT NULL, feature_contributions TEXT NOT NULL,
 model_version TEXT NOT NULL, assessed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS flight_dispatches (
 id INTEGER PRIMARY KEY, zone_id TEXT NOT NULL REFERENCES sensor_zones(id),
 assessment_id INTEGER REFERENCES flight_assessments(id),
 mission_type TEXT NOT NULL, trigger_mode TEXT NOT NULL,
 interval_check_passed INTEGER NOT NULL, hours_since_last REAL,
 required_interval_hours REAL, status TEXT NOT NULL,
 task_id INTEGER REFERENCES tasks(id), linked_spray_id INTEGER,
 operator TEXT NOT NULL, reason TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS registered_models (
 model_id TEXT PRIMARY KEY, name TEXT NOT NULL, version TEXT NOT NULL,
 task_type TEXT NOT NULL, target_type TEXT NOT NULL,
 runtime TEXT NOT NULL DEFAULT 'ultralytics_yolo',
 weights_path TEXT NOT NULL DEFAULT '', weights_sha256 TEXT NOT NULL DEFAULT '',
 image_size INTEGER NOT NULL DEFAULT 640,
 applicable_crops TEXT NOT NULL DEFAULT '[]',
 applicable_months TEXT NOT NULL DEFAULT '[]',
 climate_profile TEXT NOT NULL DEFAULT '{}',
 labels_json TEXT NOT NULL DEFAULT '{}',
 severity_mode TEXT NOT NULL DEFAULT 'color_texture_seg',
 review_threshold REAL NOT NULL DEFAULT 0.65,
 metrics_json TEXT NOT NULL DEFAULT '{}',
 enabled INTEGER NOT NULL DEFAULT 1, is_builtin INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS route_decisions (
 id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id),
 photo_id INTEGER REFERENCES photos(id), strategy TEXT NOT NULL,
 context_snapshot TEXT NOT NULL, agent_trace TEXT NOT NULL,
 candidates_json TEXT NOT NULL,
 recommended_model_id TEXT REFERENCES registered_models(model_id),
 selected_model_id TEXT REFERENCES registered_models(model_id),
 approval_status TEXT NOT NULL DEFAULT 'pending',
 reviewer TEXT, review_note TEXT, created_at TEXT NOT NULL, reviewed_at TEXT
);
CREATE TABLE IF NOT EXISTS severity_reports (
 id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id),
 zone_id TEXT NOT NULL REFERENCES sensor_zones(id),
 photo_id INTEGER REFERENCES photos(id),
 model_id TEXT REFERENCES registered_models(model_id),
 primary_target TEXT NOT NULL, lesion_area_ratio REAL,
 detection_count INTEGER DEFAULT 0, severity_level INTEGER NOT NULL,
 disease_index REAL, grade_label TEXT NOT NULL,
 manual_override_level INTEGER, overlay_json TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pesticide_catalog (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, active_ingredient TEXT NOT NULL DEFAULT '',
 moa_group TEXT NOT NULL DEFAULT '', target_crops TEXT NOT NULL DEFAULT '[]',
 target_labels TEXT NOT NULL DEFAULT '[]', dosage_by_level TEXT NOT NULL DEFAULT '{}',
 max_temp_c REAL DEFAULT 30.0, safety_interval_days INTEGER DEFAULT 14,
 base_efficacy_score REAL DEFAULT 0.80, measured_efficacy_score REAL,
 efficacy_samples INTEGER NOT NULL DEFAULT 0,
 verified_source TEXT, enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS prescriptions (
 id INTEGER PRIMARY KEY, zone_id TEXT NOT NULL REFERENCES sensor_zones(id),
 severity_report_id INTEGER NOT NULL REFERENCES severity_reports(id),
 pesticide_id TEXT NOT NULL REFERENCES pesticide_catalog(id),
 severity_level INTEGER NOT NULL, area_mu REAL NOT NULL,
 concentrate_ml REAL NOT NULL, water_liters REAL NOT NULL,
 dilution_ratio TEXT NOT NULL, total_liquid_liters REAL NOT NULL,
 decision_basis TEXT NOT NULL, approval_status TEXT NOT NULL DEFAULT 'pending',
 approved_by TEXT, created_at TEXT NOT NULL, approved_at TEXT
);
CREATE TABLE IF NOT EXISTS dispense_orders (
 id INTEGER PRIMARY KEY, prescription_id INTEGER NOT NULL UNIQUE REFERENCES prescriptions(id),
 adapter_type TEXT NOT NULL DEFAULT 'sim_robot', command_payload TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'queued', progress_pct INTEGER NOT NULL DEFAULT 0,
 actual_concentrate_ml REAL, actual_water_liters REAL,
 updated_at TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spray_missions (
 id INTEGER PRIMARY KEY, zone_id TEXT NOT NULL REFERENCES sensor_zones(id),
 prescription_id INTEGER NOT NULL REFERENCES prescriptions(id),
 dispense_order_id INTEGER NOT NULL REFERENCES dispense_orders(id),
 preflight_assessment_id INTEGER REFERENCES flight_assessments(id),
 state TEXT NOT NULL DEFAULT 'waiting_liquid', progress_pct INTEGER NOT NULL DEFAULT 0,
 sprayed_area_mu REAL DEFAULT 0.0, liquid_used_liters REAL DEFAULT 0.0,
 started_at TEXT, completed_at TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS followup_schedules (
 id INTEGER PRIMARY KEY, spray_mission_id INTEGER NOT NULL REFERENCES spray_missions(id),
 zone_id TEXT NOT NULL REFERENCES sensor_zones(id),
 target_model_id TEXT REFERENCES registered_models(model_id),
 delay_hours INTEGER NOT NULL DEFAULT 24, due_at TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'scheduled',
 recheck_dispatch_id INTEGER REFERENCES flight_dispatches(id),
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS efficacy_evaluations (
 id INTEGER PRIMARY KEY, spray_mission_id INTEGER NOT NULL REFERENCES spray_missions(id),
 followup_id INTEGER NOT NULL REFERENCES followup_schedules(id),
 before_report_id INTEGER NOT NULL REFERENCES severity_reports(id),
 after_report_id INTEGER NOT NULL REFERENCES severity_reports(id),
 before_di REAL NOT NULL, after_di REAL NOT NULL,
 reduction_rate_pct REAL NOT NULL, verdict TEXT NOT NULL,
 feedback_applied INTEGER NOT NULL DEFAULT 0, next_action TEXT,
 evaluated_at TEXT NOT NULL
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=20)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
        g.db.execute("PRAGMA journal_mode=WAL")
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db:
        db.close()

