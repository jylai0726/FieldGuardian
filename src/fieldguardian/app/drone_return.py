"""Local base-station simulator and restart-safe background photo receiver.

Only the managed inbox is read. A mission owns one directory; onboard preparation
is separate from importing, so the demonstration really reads photos after return.
"""

import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from flask import jsonify, request
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import HTTPException

from fieldguardian.app.db import get_db

SCHEMA = """
CREATE TABLE IF NOT EXISTS drone_returns (
 id TEXT PRIMARY KEY, task_id INTEGER NOT NULL UNIQUE REFERENCES tasks(id),
 state TEXT NOT NULL DEFAULT 'preparing', started_at REAL, updated_at TEXT NOT NULL,
 error TEXT, expected INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS drone_return_files (
 mission_id TEXT NOT NULL REFERENCES drone_returns(id), filename TEXT NOT NULL,
 signature TEXT NOT NULL, state TEXT NOT NULL, photo_id INTEGER REFERENCES photos(id),
 error TEXT, updated_at TEXT NOT NULL, PRIMARY KEY (mission_id, filename)
);
"""
STATE_LABELS = dict(
    preparing="待准备照片",
    flying="巡田拍摄中",
    returning="正在返航",
    waiting="基地等待接收",
    importing="正在回传入库",
    completed="回传完成",
    attention="部分文件待处理",
    paused="已暂停",
)
ALLOWED = {".jpg", ".jpeg", ".png", ".webp"}


def redirected(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def timestamp():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def safe_files(directory):
    """Never follow user-created junctions, symlinks or directories."""
    if redirected(directory) or directory.resolve().parent != directory.parent.resolve():
        raise ValueError("接收目录不能是符号链接或重定向目录")
    result = []
    for entry in directory.iterdir():
        if redirected(entry) or not entry.is_file():
            continue
        if entry.suffix.lower() not in ALLOWED:
            continue
        result.append(entry)
        if len(result) > 50:
            break
    return sorted(result, key=lambda p: p.name.casefold())


class Receiver:
    def __init__(self, app, save_photo):
        self.app = app
        self.save_photo = save_photo
        self.root = Path(app.config["DRONE_RETURN_DIR"]).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.stability = {}

    def folder(self, mission_id, onboard=False):
        # IDs only originate from this service, but validate before touching disk.
        if len(mission_id) != 32 or any(c not in "0123456789abcdef" for c in mission_id):
            raise ValueError("回传任务编号不正确")
        base = self.root / ("onboard" if onboard else "inbox")
        base.mkdir(exist_ok=True)
        if redirected(base) or base.resolve().parent != self.root:
            raise ValueError("回传根目录不能重定向到其他位置")
        folder = base / mission_id
        folder.mkdir(exist_ok=True)
        if redirected(folder) or folder.resolve().parent != base:
            raise ValueError("回传任务目录不能重定向到其他位置")
        return folder

    def run(self):
        while not self.stop_event.wait(1.5):
            try:
                with self.app.app_context():
                    self.tick()
            except Exception:
                self.app.logger.exception("Base station receiver tick failed")

    def tick(self, clock=None):
        if not self.lock.acquire(blocking=False):
            return
        try:
            db = get_db()
            for row in db.execute(
                "SELECT * FROM drone_returns WHERE state NOT IN ('preparing','paused')"
            ).fetchall():
                try:
                    self.process(dict(row), time.time() if clock is None else clock)
                except Exception as exc:
                    db.rollback()
                    self.set_state(row["id"], "attention", str(exc)[:300])
        finally:
            self.lock.release()

    def set_state(self, mission_id, state, error=None):
        db = get_db()
        current = db.execute(
            "SELECT state,error FROM drone_returns WHERE id=?", (mission_id,)
        ).fetchone()
        if current and current["state"] == state and current["error"] == error:
            return
        db.execute(
            "UPDATE drone_returns SET state=?,error=?,updated_at=? WHERE id=?",
            (state, error, timestamp(), mission_id),
        )
        db.commit()

    def process(self, mission, clock):
        db = get_db()
        mid = mission["id"]
        inbox = self.folder(mid)
        duration = self.app.config.get("DRONE_DEMO_LEG_SECONDS", 4)
        if mission["state"] in ("flying", "returning"):
            elapsed = clock - (mission["started_at"] or clock)
            if elapsed < duration:
                return
            if elapsed < duration * 2:
                if mission["state"] != "returning":
                    self.set_state(mid, "returning")
                return
            for source in safe_files(self.folder(mid, onboard=True)):
                destination = inbox / source.name
                # Atomic replace means the receiver never reads a half-copied photo.
                temporary = inbox / (".transfer-" + uuid4().hex + ".part")
                try:
                    shutil.copyfile(source, temporary)
                    temporary.replace(destination)
                finally:
                    temporary.unlink(missing_ok=True)
            self.set_state(mid, "waiting")

        files = safe_files(inbox)
        if len(files) > 50:
            raise ValueError("每个回传任务最多50张图片，请将超出照片移到下一任务目录")
        records = {
            r["filename"]: dict(r)
            for r in db.execute("SELECT * FROM drone_return_files WHERE mission_id=?", (mid,))
        }
        for path in files:
            stat = path.stat()
            signature = f"{stat.st_size}:{stat.st_mtime_ns}"
            old = records.get(path.name)
            if old and old["signature"] == signature:
                continue
            key = (mid, path.name)
            stable = self.stability.get(key)
            if not stable or stable[0] != signature:
                self.stability[key] = (signature, clock)
                continue
            if clock - stable[1] < self.app.config.get("DRONE_FILE_SETTLE_SECONDS", 3):
                continue
            self.set_state(mid, "importing")
            try:
                # Shared importer retains image checks, 20 MB bound, hashing,
                # existing retries, model handoff, and event history.
                with path.open("rb") as stream:
                    result, code = self.save_photo(
                        mission["task_id"],
                        FileStorage(stream, filename=path.name),
                        old["photo_id"] if old and old["state"] == "failed" else None,
                    )
                state = (
                    "duplicate"
                    if result.get("duplicate")
                    else ("saved" if code < 400 else "failed")
                )
                error = result.get("error")
                photo_id = result.get("id")
            except HTTPException as exc:
                db.rollback()
                state, error, photo_id = (
                    "failed",
                    str(exc.description),
                    old["photo_id"] if old else None,
                )
            except OSError:
                # A file being written or temporarily locked is retried later.
                self.stability.pop(key, None)
                continue
            db.execute(
                """INSERT INTO drone_return_files(mission_id,filename,signature,state,photo_id,error,updated_at)
              VALUES(?,?,?,?,?,?,?) ON CONFLICT(mission_id,filename) DO UPDATE SET
              signature=excluded.signature,state=excluded.state,photo_id=excluded.photo_id,
              error=excluded.error,updated_at=excluded.updated_at""",
                (mid, path.name, signature, state, photo_id, error, timestamp()),
            )
            db.commit()
            self.stability.pop(key, None)
            # Bound work per tick. Other missions still get a turn.
            return
        saved = sum(r["state"] in ("saved", "duplicate") for r in records.values())
        failed = sum(r["state"] == "failed" for r in records.values())
        pending = any(
            not records.get(p.name)
            or records[p.name]["signature"] != f"{p.stat().st_size}:{p.stat().st_mtime_ns}"
            for p in files
        )
        if pending:
            self.set_state(mid, "waiting")
        elif failed:
            self.set_state(mid, "attention", "有照片未保存，可修正文件后重试")
        elif files and saved >= mission["expected"]:
            if mission["state"] != "completed":
                db.execute(
                    "INSERT INTO events(task_id,kind,detail,created_at) VALUES(?,?,?,?)",
                    (
                        mission["task_id"],
                        "drone_return_completed",
                        "基地接收目录照片已自动归档；模拟无人机回传",
                        timestamp(),
                    ),
                )
            self.set_state(mid, "completed")
        else:
            self.set_state(mid, "waiting")


def setup(app, save_photo, new_task):
    with app.app_context():
        get_db().executescript(SCHEMA)
    app.config.setdefault(
        "DRONE_RETURN_DIR", str(Path(app.config["DATABASE"]).parent / "drone_return")
    )
    receiver = Receiver(app, save_photo)
    app.extensions["drone_receiver"] = receiver
    if (
        not app.testing
        and not app.config.get("PHONE_GATEWAY_ONLY")
        and app.config.get("DRONE_RETURN_WORKER", True)
    ):
        threading.Thread(target=receiver.run, daemon=True, name="farmguard-base-receiver").start()

    def mission_or_404(mid):
        row = get_db().execute("SELECT * FROM drone_returns WHERE id=?", (mid,)).fetchone()
        if row is None:
            from fieldguardian.app.web import fail

            fail("回传任务不存在", 404)
        return dict(row)

    def payload(row):
        value = dict(row)
        db = get_db()
        task = db.execute(
            "SELECT name,crop,drone_id,field_id,zone_id FROM tasks WHERE id=?", (value["task_id"],)
        ).fetchone()
        value.update(dict(task))
        value["state_label"] = STATE_LABELS[value["state"]]
        value["inbox"] = str(receiver.folder(value["id"]))
        value["files"] = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM drone_return_files WHERE mission_id=? ORDER BY filename",
                (value["id"],),
            )
        ]
        value["saved"] = sum(f["state"] in ("saved", "duplicate") for f in value["files"])
        value["failed"] = sum(f["state"] == "failed" for f in value["files"])
        value["staged"] = len(safe_files(receiver.folder(value["id"], onboard=True)))
        return value

    @app.get("/api/drone-returns")
    def drone_returns():
        rows = (
            get_db().execute("SELECT * FROM drone_returns ORDER BY rowid DESC LIMIT 30").fetchall()
        )
        return jsonify(
            missions=[payload(r) for r in rows],
            receiver_active=not app.config.get("PHONE_GATEWAY_ONLY")
            and not receiver.stop_event.is_set(),
            note="本地基地回传模拟；实际飞控和无线传输设备未接入",
        )

    @app.post("/api/drone-returns")
    def drone_return_create():
        # The normal task validator enforces crop, field, name and date checks.
        from fieldguardian.app.web import body

        data = dict(body(), is_demo=True, source="drone", import_type="drone_import")
        result = app.make_response(new_task(data))
        if result.status_code >= 400:
            return result
        task_id = result.get_json()["id"]
        mid = uuid4().hex
        db = get_db()
        db.execute(
            "UPDATE tasks SET channel='base_return_sim',source='drone',import_type='drone_import',is_demo=1 WHERE id=?",
            (task_id,),
        )
        db.execute(
            "INSERT INTO drone_returns(id,task_id,updated_at) VALUES(?,?,?)",
            (mid, task_id, timestamp()),
        )
        db.execute(
            "INSERT INTO events(task_id,kind,detail,created_at) VALUES(?,?,?,?)",
            (
                task_id,
                "drone_return_created",
                "建立基地自动回传演示任务；无人机硬件未接入",
                timestamp(),
            ),
        )
        db.commit()
        return jsonify(payload(mission_or_404(mid))), 201

    @app.post("/api/drone-returns/<mid>/stage")
    def drone_return_stage(mid):
        from fieldguardian.app.web import MAX_FILE, fail

        with receiver.lock:
            mission = mission_or_404(mid)
            if mission["state"] != "preparing":
                fail("任务已启动，不能再修改机载照片", 409)
            files = request.files.getlist("file")
            if len(files) != 1 or not files[0].filename:
                fail("每次准备一张机载照片")
            file = files[0]
            name = file.filename.replace("\\", "/").rsplit("/", 1)[-1][:200]
            if Path(name).suffix.lower() not in ALLOWED:
                fail("请准备 JPG、JPEG、PNG 或 WebP 图片")
            onboard = receiver.folder(mid, onboard=True)
            if len(safe_files(onboard)) >= 50 and not (onboard / name).exists():
                fail("单个任务最多50张图片")
            blob = file.stream.read(MAX_FILE + 1)
            if not blob or len(blob) > MAX_FILE:
                fail("单张照片需大于0字节且不超过20MB")
            temporary = onboard / (".prepare-" + uuid4().hex + ".part")
            try:
                temporary.write_bytes(blob)
                temporary.replace(onboard / name)
            finally:
                temporary.unlink(missing_ok=True)
            return jsonify(
                staged=len(safe_files(onboard)),
                name=name,
                note="已准备到机载暂存区，尚未进入照片库",
            )

    @app.post("/api/drone-returns/<mid>/<action>")
    def drone_return_action(mid, action):
        from fieldguardian.app.web import fail

        with receiver.lock:
            mission = mission_or_404(mid)
            db = get_db()
            if action == "start":
                if mission["state"] != "preparing":
                    fail("任务已启动，无需重复开始", 409)
                count = len(safe_files(receiver.folder(mid, onboard=True)))
                if not count:
                    fail("请先准备至少一张机载照片；或选择开始监测接收目录")
                db.execute(
                    "UPDATE drone_returns SET state='flying',started_at=?,expected=?,updated_at=?,error=NULL WHERE id=?",
                    (time.time(), count, timestamp(), mid),
                )
            elif action == "watch":
                if mission["state"] not in ("preparing", "paused"):
                    fail("该任务已经开始监测", 409)
                db.execute(
                    "UPDATE drone_returns SET state='waiting',updated_at=?,error=NULL WHERE id=?",
                    (timestamp(), mid),
                )
            elif action == "pause":
                if mission["state"] in ("flying", "returning"):
                    fail("返航演示进行中，请等待抵达基地后再暂停", 409)
                db.execute(
                    "UPDATE drone_returns SET state='paused',updated_at=? WHERE id=?",
                    (timestamp(), mid),
                )
            elif action == "retry":
                if mission["state"] != "attention":
                    fail("只有待处理任务需要重试", 409)
                db.execute(
                    "UPDATE drone_return_files SET signature='' WHERE mission_id=? AND state='failed'",
                    (mid,),
                )
                db.execute(
                    "UPDATE drone_returns SET state='waiting',error=NULL,updated_at=? WHERE id=?",
                    (timestamp(), mid),
                )
            else:
                fail("未知回传操作", 404)
            db.commit()
            return jsonify(payload(mission_or_404(mid)))
