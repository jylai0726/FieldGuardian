"""FieldGuardian v2 closed-loop treatment routes: severity, prescriptions, dispensing, spray, followups, efficacy."""

from flask import g, jsonify, request

from fieldguardian.app.audit import record_audit
from fieldguardian.app.closed_loop import (
    advance_dispense_order,
    advance_spray_mission,
    dispatch_spray_mission,
    evaluate_efficacy_closed_loop,
    fast_forward_followup,
    start_dispense_order,
    trigger_followup_recheck,
)
from fieldguardian.app.db import get_db
from fieldguardian.app.prescription import approve_prescription, generate_prescription
from fieldguardian.app.severity import GRADE_LABELS, recompute_batch_severity
from fieldguardian.app.v2 import _body, _decode, _reject


def register_v2_closedloop_routes(bp, app):
    """Register severity, prescription, dispensing, spraying, followup, and efficacy routes on *bp*."""

    @bp.get("/api/severity")
    def list_all_severity():
        rows = (
            get_db()
            .execute(
                """SELECT s.*, t.name task_name, z.name zone_name, z.crop zone_crop, z.area_mu, p.filename
            FROM severity_reports s
            JOIN tasks t ON t.id=s.task_id
            LEFT JOIN sensor_zones z ON z.id=s.zone_id
            LEFT JOIN photos p ON p.id=s.photo_id
            ORDER BY s.photo_id IS NOT NULL, s.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

    @bp.get("/api/severity/tasks/<int:tid>")
    def list_task_severity(tid):
        rows = (
            get_db()
            .execute(
                "SELECT * FROM severity_reports WHERE task_id=? ORDER BY photo_id IS NOT NULL, id DESC",
                (tid,),
            )
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

    @bp.patch("/api/severity/<int:rid>")
    def override_severity(rid):
        d = _body()
        level = d.get("severity_level")
        if type(level) is not int or not 0 <= level <= 4:
            _reject("严重度等级须为 0 至 4 的整数")
        db = get_db()
        row = db.execute("SELECT * FROM severity_reports WHERE id=?", (rid,)).fetchone()
        if not row:
            _reject("分级报告不存在", 404)
        db.execute(
            "UPDATE severity_reports SET manual_override_level=?, severity_level=?, grade_label=?, disease_index=? WHERE id=?",
            (level, level, GRADE_LABELS[level], round(level * 25.0, 2), rid),
        )
        if row["photo_id"] is not None:
            recompute_batch_severity(db, row["task_id"], row["zone_id"])
        db.commit()
        return jsonify(
            _decode(db.execute("SELECT * FROM severity_reports WHERE id=?", (rid,)).fetchone())
        )

    @bp.get("/api/pesticides")
    def list_pesticides():
        rows = (
            get_db()
            .execute("SELECT * FROM pesticide_catalog WHERE enabled=1 ORDER BY id")
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

    @bp.get("/api/prescriptions")
    def list_prescriptions():
        rows = (
            get_db()
            .execute(
                """SELECT pr.*, z.name zone_name, c.name pesticide_name, c.moa_group,
              s.primary_target, s.disease_index, s.grade_label
            FROM prescriptions pr
            JOIN sensor_zones z ON z.id=pr.zone_id
            JOIN pesticide_catalog c ON c.id=pr.pesticide_id
            JOIN severity_reports s ON s.id=pr.severity_report_id
            ORDER BY pr.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

    @bp.post("/api/prescriptions/generate")
    def create_prescription():
        d = _body()
        db = get_db()
        try:
            row = generate_prescription(
                db, d.get("severity_report_id"), force_rotate_moa=d.get("force_rotate_moa")
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 400)
        return jsonify(_decode(row)), 201

    @bp.post("/api/prescriptions/<int:pid>/approve")
    def sign_prescription(pid):
        db = get_db()
        try:
            row = approve_prescription(db, pid, g.user["username"])
            record_audit(
                "prescription.approve",
                "prescription",
                pid,
                detail={"zone_id": row["zone_id"], "pesticide_id": row["pesticide_id"]},
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 400)
        return jsonify(_decode(row))

    @bp.get("/api/dispense")
    def list_dispense():
        rows = (
            get_db()
            .execute(
                """SELECT o.*, pr.zone_id, z.name zone_name, c.name pesticide_name, pr.dilution_ratio, pr.total_liquid_liters
            FROM dispense_orders o
            JOIN prescriptions pr ON pr.id=o.prescription_id
            JOIN sensor_zones z ON z.id=pr.zone_id
            JOIN pesticide_catalog c ON c.id=pr.pesticide_id
            ORDER BY o.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

    @bp.post("/api/dispense/<int:pid>/start")
    def start_dispense(pid):
        d = request.get_json(silent=True) or {}
        db = get_db()
        try:
            row = start_dispense_order(db, pid, adapter_type=d.get("adapter_type", "sim_robot"))
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 409)
        return jsonify(_decode(row)), 201

    @bp.post("/api/dispense/<int:oid>/advance")
    def step_dispense(oid):
        d = request.get_json(silent=True) or {}
        db = get_db()
        try:
            row = advance_dispense_order(db, oid, complete_now=bool(d.get("complete", False)))
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 404)
        return jsonify(_decode(row))

    @bp.get("/api/spray")
    def list_spray():
        rows = (
            get_db()
            .execute(
                """SELECT sm.*, z.name zone_name, pr.total_liquid_liters, pr.area_mu, c.name pesticide_name,
              fa.grade preflight_grade, fa.ml_score preflight_score
            FROM spray_missions sm
            JOIN sensor_zones z ON z.id=sm.zone_id
            JOIN prescriptions pr ON pr.id=sm.prescription_id
            JOIN pesticide_catalog c ON c.id=pr.pesticide_id
            LEFT JOIN flight_assessments fa ON fa.id=sm.preflight_assessment_id
            ORDER BY sm.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([dict(r) for r in rows])

    @bp.post("/api/spray/dispatch")
    def create_spray():
        d = _body()
        db = get_db()
        try:
            mission, assess_dict = dispatch_spray_mission(
                db,
                d.get("dispense_order_id"),
                g.user["username"],
                model_dir=app.config["FLIGHT_MODEL_DIR"],
                force_override=bool(d.get("force_override", False)),
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 409)
        return jsonify(mission=dict(mission), preflight_assessment=assess_dict), 201

    @bp.post("/api/spray/<int:mid>/advance")
    def step_spray(mid):
        d = request.get_json(silent=True) or {}
        db = get_db()
        try:
            mission, followup = advance_spray_mission(
                db, mid, complete_now=bool(d.get("complete", False))
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 404)
        return jsonify(mission=dict(mission), followup=dict(followup) if followup else None)

    @bp.get("/api/followups")
    def list_followups():
        rows = (
            get_db()
            .execute(
                """SELECT f.*, z.name zone_name, sm.completed_at sprayed_at, pr.pesticide_id,
              c.name pesticide_name, s.primary_target, s.disease_index before_di
            FROM followup_schedules f
            JOIN sensor_zones z ON z.id=f.zone_id
            JOIN spray_missions sm ON sm.id=f.spray_mission_id
            JOIN prescriptions pr ON pr.id=sm.prescription_id
            JOIN pesticide_catalog c ON c.id=pr.pesticide_id
            JOIN severity_reports s ON s.id=pr.severity_report_id
            ORDER BY f.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([dict(r) for r in rows])

    @bp.post("/api/followups/<int:fid>/fast-forward")
    def advance_followup_clock(fid):
        db = get_db()
        try:
            row = fast_forward_followup(db, fid)
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 404)
        return jsonify(
            followup=dict(row), message="已模拟快进至 24 小时复检窗口，可立即触发闭环复飞检查"
        )

    @bp.post("/api/followups/<int:fid>/trigger")
    def trigger_followup(fid):
        d = request.get_json(silent=True) or {}
        db = get_db()
        try:
            row, disp, assess = trigger_followup_recheck(
                db,
                fid,
                operator=g.user["username"],
                model_dir=app.config["FLIGHT_MODEL_DIR"],
                force_override=bool(d.get("force_override", False)),
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 409)
        return jsonify(followup=dict(row), dispatch=disp, assessment=assess)

    @bp.get("/api/efficacy")
    def list_efficacy():
        rows = (
            get_db()
            .execute(
                """SELECT e.*, z.name zone_name, c.name pesticide_name, c.moa_group,
              c.measured_efficacy_score, c.efficacy_samples,
              sb.primary_target, sb.grade_label before_grade, sa.grade_label after_grade,
              sb.photo_id before_photo_id, sa.photo_id after_photo_id,
              sb.lesion_area_ratio before_ratio, sa.lesion_area_ratio after_ratio
            FROM efficacy_evaluations e
            JOIN spray_missions sm ON sm.id=e.spray_mission_id
            JOIN sensor_zones z ON z.id=sm.zone_id
            JOIN prescriptions pr ON pr.id=sm.prescription_id
            JOIN pesticide_catalog c ON c.id=pr.pesticide_id
            JOIN severity_reports sb ON sb.id=e.before_report_id
            JOIN severity_reports sa ON sa.id=e.after_report_id
            ORDER BY e.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([dict(r) for r in rows])

    @bp.post("/api/efficacy/evaluate")
    def evaluate_efficacy():
        d = _body()
        db = get_db()
        try:
            row = evaluate_efficacy_closed_loop(
                db,
                d.get("followup_id"),
                after_report_id=d.get("after_report_id"),
                simulated_after_di=d.get("simulated_after_di"),
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 409)
        return jsonify(dict(row)), 201
