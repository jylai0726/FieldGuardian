"""Persistent SQLite-backed local inference queue shared with phone gateway."""

import threading

from fieldguardian.app.db import get_db


class AnalysisQueue:
    def __init__(self, app, run_prediction):
        self.app, self.run_prediction = app, run_prediction
        self.stop_event = threading.Event()
        self.thread = None

    def enqueue(self, photo_id):
        db = get_db()
        # Repeated clicks must not schedule the same in-flight photo twice.
        row = db.execute("SELECT analysis_status FROM photos WHERE id=?", (photo_id,)).fetchone()
        if row and row["analysis_status"] not in ("queued", "analyzing"):
            db.execute(
                "UPDATE photos SET analysis_status='queued',error=NULL WHERE id=?", (photo_id,)
            )
            db.commit()

    def tick(self):
        with self.app.app_context():
            db = get_db()
            row = db.execute(
                "SELECT id FROM photos WHERE analysis_status='queued' AND upload_status='success' AND deleted_at IS NULL ORDER BY id LIMIT 1"
            ).fetchone()
            if not row:
                return False
            cursor = db.execute(
                "UPDATE photos SET analysis_status='analyzing' WHERE id=? AND analysis_status='queued'",
                (row["id"],),
            )
            db.commit()
            if cursor.rowcount:
                self.run_prediction(row["id"])
            return True

    def start(self):
        if self.thread and self.thread.is_alive():
            return

        def work():
            while not self.stop_event.is_set():
                try:
                    busy = self.tick()
                except Exception:
                    self.app.logger.exception("后台分析失败，可重新提交")
                    busy = False
                self.stop_event.wait(0.1 if busy else 0.7)

        self.thread = threading.Thread(target=work, daemon=True, name="farmguard-inference")
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=10)


def setup(app, runner):
    if not app.config.get("ANALYSIS_BACKGROUND") or app.config.get("MODEL_ADAPTER") is None:
        return
    queue = AnalysisQueue(app, runner)
    app.extensions["analysis_queue"] = queue
    if not app.config.get("PHONE_GATEWAY_ONLY") and app.config.get("ANALYSIS_WORKER_ENABLED", True):
        with app.app_context():
            db = get_db()
            db.execute("""UPDATE photos SET analysis_status='queued',error=NULL WHERE
                analysis_status='waiting_model' AND upload_status='success' AND deleted_at IS NULL
                AND task_id IN (SELECT id FROM tasks WHERE auto_analyze=1 AND
                    (crop IS NULL OR crop IN ('wheat','corn','soybean')))""")
            db.commit()
        queue.start()
