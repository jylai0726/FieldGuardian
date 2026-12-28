"""Automated dispensing adapter, unmanned spraying state machine, and 24h closed-loop efficacy evaluation."""

import json
from datetime import datetime, timedelta, timezone

from fieldguardian.app.flight_ml import assess_zone_flight, execute_dispatch
from fieldguardian.app.severity import level_from_di

TZ = timezone(timedelta(hours=8))

DISPENSE_FLOW = [
    ("queued", 10),
    ("dosing", 40),
    ("mixing", 70),
    ("verifying", 90),
    ("ready", 100),
]

SPRAY_FLOW = [
    ("preflight_check", 15),
    ("loading", 35),
    ("spraying", 75),
    ("returning", 92),
    ("completed", 100),
]


def now_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def start_dispense_order(db, prescription_id, adapter_type="sim_robot"):
    pr = db.execute(
        """SELECT pr.*, c.name pesticide_name, c.active_ingredient, c.moa_group, z.name zone_name
        FROM prescriptions pr
        JOIN pesticide_catalog c ON c.id=pr.pesticide_id
        JOIN sensor_zones z ON z.id=pr.zone_id
        WHERE pr.id=?""",
        (prescription_id,),
    ).fetchone()
    if not pr:
        raise ValueError("配药处方不存在")
    if pr["approval_status"] != "approved":
        raise ValueError("请先审核签发处方后再启动自动配药系统")

    existing = db.execute(
        "SELECT * FROM dispense_orders WHERE prescription_id=?", (prescription_id,)
    ).fetchone()
    if existing:
        return existing

    command = {
        "protocol": "fieldguardian-dispense/v1",
        "adapter_type": adapter_type,
        "prescription_id": pr["id"],
        "zone_id": pr["zone_id"],
        "zone_name": pr["zone_name"],
        "pesticide_id": pr["pesticide_id"],
        "pesticide_name": pr["pesticide_name"],
        "active_ingredient": pr["active_ingredient"],
        "target_concentrate_ml": pr["concentrate_ml"],
        "target_water_liters": pr["water_liters"],
        "dilution_ratio": pr["dilution_ratio"],
        "total_liquid_liters": pr["total_liquid_liters"],
        "mix_rpm": 320,
        "mix_duration_sec": 90,
        "embodied_robot_ready": True,
    }
    stamp = now_iso()
    cur = db.execute(
        """INSERT INTO dispense_orders
        (prescription_id, adapter_type, command_payload, state, progress_pct,
         actual_concentrate_ml, actual_water_liters, updated_at, created_at)
        VALUES (?, ?, ?, 'dosing', 40, ?, ?, ?, ?)""",
        (
            prescription_id,
            adapter_type,
            json.dumps(command, ensure_ascii=False),
            pr["concentrate_ml"],
            pr["water_liters"],
            stamp,
            stamp,
        ),
    )
    return db.execute("SELECT * FROM dispense_orders WHERE id=?", (cur.lastrowid,)).fetchone()


def advance_dispense_order(db, order_id, complete_now=False):
    order = db.execute("SELECT * FROM dispense_orders WHERE id=?", (order_id,)).fetchone()
    if not order:
        raise ValueError("配药工单不存在")
    if order["state"] == "ready":
        return order
    if complete_now:
        next_state, next_pct = "ready", 100
    else:
        states = [s for s, _ in DISPENSE_FLOW]
        idx = states.index(order["state"]) if order["state"] in states else 0
        next_state, next_pct = DISPENSE_FLOW[min(idx + 1, len(DISPENSE_FLOW) - 1)]
    db.execute(
        "UPDATE dispense_orders SET state=?, progress_pct=?, updated_at=? WHERE id=?",
        (next_state, next_pct, now_iso(), order_id),
    )
    return db.execute("SELECT * FROM dispense_orders WHERE id=?", (order_id,)).fetchone()


def dispatch_spray_mission(db, dispense_order_id, operator, model_dir=None, force_override=False):
    order = db.execute("SELECT * FROM dispense_orders WHERE id=?", (dispense_order_id,)).fetchone()
    if not order:
        raise ValueError("配药工单不存在")
    if order["state"] != "ready":
        raise ValueError("药液尚未配制完成（需处于 ready 就绪状态）")

    pr = db.execute(
        "SELECT * FROM prescriptions WHERE id=?", (order["prescription_id"],)
    ).fetchone()
    zone = db.execute("SELECT * FROM sensor_zones WHERE id=?", (pr["zone_id"],)).fetchone()

    # Mandatory pre-flight secondary weather check for SPRAYING (stricter drift/rain/temp/dew rules)
    assess_row, assess_dict = assess_zone_flight(
        db, zone, mission_type="spray", model_dir=model_dir
    )
    spray_safe = bool(assess_dict["hard_gate_passed"] and assess_dict["grade"] in ("A", "B", "C"))
    if not spray_safe and not force_override:
        raise ValueError(
            f"起飞前二次适喷气象校验未通过（{assess_dict['grade']}级·{assess_dict['ml_score']}分）："
            + "；".join(assess_dict["hard_gate_reasons"] or [assess_dict["summary"]])
        )

    existing = db.execute(
        "SELECT * FROM spray_missions WHERE dispense_order_id=?", (dispense_order_id,)
    ).fetchone()
    if existing:
        return existing, assess_dict

    stamp = now_iso()
    cur = db.execute(
        """INSERT INTO spray_missions
        (zone_id, prescription_id, dispense_order_id, preflight_assessment_id,
         state, progress_pct, sprayed_area_mu, liquid_used_liters, started_at, created_at)
        VALUES (?, ?, ?, ?, 'spraying', 50, ?, ?, ?, ?)""",
        (
            zone["id"],
            pr["id"],
            order["id"],
            assess_row["id"],
            round(float(pr["area_mu"]) * 0.5, 2),
            round(float(pr["total_liquid_liters"]) * 0.5, 2),
            stamp,
            stamp,
        ),
    )
    mission = db.execute("SELECT * FROM spray_missions WHERE id=?", (cur.lastrowid,)).fetchone()
    return mission, assess_dict


def advance_spray_mission(db, mission_id, complete_now=False):
    mission = db.execute("SELECT * FROM spray_missions WHERE id=?", (mission_id,)).fetchone()
    if not mission:
        raise ValueError("喷洒作业单不存在")
    if mission["state"] == "completed":
        return mission, db.execute(
            "SELECT * FROM followup_schedules WHERE spray_mission_id=? ORDER BY id DESC LIMIT 1",
            (mission_id,),
        ).fetchone()

    pr = db.execute(
        "SELECT * FROM prescriptions WHERE id=?", (mission["prescription_id"],)
    ).fetchone()
    if complete_now:
        next_state, next_pct = "completed", 100
    else:
        states = [s for s, _ in SPRAY_FLOW]
        idx = states.index(mission["state"]) if mission["state"] in states else 0
        next_state, next_pct = SPRAY_FLOW[min(idx + 1, len(SPRAY_FLOW) - 1)]

    sprayed_area = round(float(pr["area_mu"]) * (next_pct / 100.0), 2)
    liquid_used = round(float(pr["total_liquid_liters"]) * (next_pct / 100.0), 2)
    completed_at = now_iso() if next_state == "completed" else None

    db.execute(
        """UPDATE spray_missions SET state=?, progress_pct=?, sprayed_area_mu=?,
        liquid_used_liters=?, completed_at=COALESCE(completed_at, ?) WHERE id=?""",
        (next_state, next_pct, sprayed_area, liquid_used, completed_at, mission_id),
    )

    followup = None
    if next_state == "completed":
        followup = _ensure_24h_followup(db, mission, pr)
    updated = db.execute("SELECT * FROM spray_missions WHERE id=?", (mission_id,)).fetchone()
    return updated, followup


def _ensure_24h_followup(db, mission, prescription):
    existing = db.execute(
        "SELECT * FROM followup_schedules WHERE spray_mission_id=? ORDER BY id DESC LIMIT 1",
        (mission["id"],),
    ).fetchone()
    if existing:
        return existing
    sev = db.execute(
        "SELECT model_id FROM severity_reports WHERE id=?", (prescription["severity_report_id"],)
    ).fetchone()
    target_model = sev["model_id"] if sev and sev["model_id"] else None
    due = (datetime.now(TZ) + timedelta(hours=24)).isoformat(timespec="seconds")
    cur = db.execute(
        """INSERT INTO followup_schedules
        (spray_mission_id, zone_id, target_model_id, delay_hours, due_at, status, created_at)
        VALUES (?, ?, ?, 24, ?, 'scheduled', ?)""",
        (mission["id"], mission["zone_id"], target_model, due, now_iso()),
    )
    return db.execute("SELECT * FROM followup_schedules WHERE id=?", (cur.lastrowid,)).fetchone()


def fast_forward_followup(db, followup_id):
    row = db.execute("SELECT * FROM followup_schedules WHERE id=?", (followup_id,)).fetchone()
    if not row:
        raise ValueError("24h 复检计划不存在")
    db.execute(
        "UPDATE followup_schedules SET due_at=?, status='scheduled' WHERE id=?",
        (now_iso(), followup_id),
    )
    return db.execute("SELECT * FROM followup_schedules WHERE id=?", (followup_id,)).fetchone()


def trigger_followup_recheck(
    db, followup_id, operator="scheduler", model_dir=None, force_override=False
):
    row = db.execute("SELECT * FROM followup_schedules WHERE id=?", (followup_id,)).fetchone()
    if not row:
        raise ValueError("24h 复检计划不存在")
    due_dt = datetime.fromisoformat(row["due_at"])
    if due_dt.tzinfo is None:
        due_dt = due_dt.replace(tzinfo=TZ)
    if datetime.now(TZ) < due_dt and not force_override:
        remain_h = round((due_dt - datetime.now(TZ)).total_seconds() / 3600.0, 1)
        raise ValueError(
            f"尚未到达 24h 复检时间（剩余 {remain_h} 小时），演示时可先点击「模拟快进 24 小时」"
        )

    zone = db.execute("SELECT * FROM sensor_zones WHERE id=?", (row["zone_id"],)).fetchone()
    assess_row, assess_dict = assess_zone_flight(
        db, zone, mission_type="recheck", model_dir=model_dir
    )
    mode = "auto" if operator == "scheduler" else "manual"
    disp = execute_dispatch(
        db,
        zone,
        assess_row,
        assess_dict,
        mode=mode,
        operator=operator,
        mission_type="recheck",
        reason="施药 24h 药效复检闭环自动派发",
        force_override=force_override,
        linked_spray_id=row["spray_mission_id"],
    )
    if disp["status"] == "dispatched":
        db.execute(
            "UPDATE followup_schedules SET status='dispatched', recheck_dispatch_id=? WHERE id=?",
            (disp["id"], followup_id),
        )
    else:
        db.execute(
            "UPDATE followup_schedules SET status='waiting_weather' WHERE id=?", (followup_id,)
        )
    updated = db.execute("SELECT * FROM followup_schedules WHERE id=?", (followup_id,)).fetchone()
    return updated, disp, assess_dict


def evaluate_efficacy_closed_loop(db, followup_id, after_report_id=None, simulated_after_di=None):
    """Compare before-spray DI and after-24h-recheck DI, rate efficacy, and write back to pesticide history."""
    fup = db.execute("SELECT * FROM followup_schedules WHERE id=?", (followup_id,)).fetchone()
    if not fup:
        raise ValueError("复检计划不存在")
    spray = db.execute(
        "SELECT * FROM spray_missions WHERE id=?", (fup["spray_mission_id"],)
    ).fetchone()
    pr = db.execute(
        "SELECT * FROM prescriptions WHERE id=?", (spray["prescription_id"],)
    ).fetchone()
    before_rep = db.execute(
        "SELECT * FROM severity_reports WHERE id=?", (pr["severity_report_id"],)
    ).fetchone()
    if not before_rep:
        raise ValueError("未找到施药前严重度基准报告")

    before_di = float(
        before_rep["disease_index"]
        if before_rep["disease_index"] is not None
        else before_rep["severity_level"] * 25.0
    )

    after_rep = None
    if after_report_id:
        after_rep = db.execute(
            "SELECT * FROM severity_reports WHERE id=?", (after_report_id,)
        ).fetchone()
    elif fup["recheck_dispatch_id"]:
        disp = db.execute(
            "SELECT task_id FROM flight_dispatches WHERE id=?", (fup["recheck_dispatch_id"],)
        ).fetchone()
        if disp and disp["task_id"]:
            after_rep = db.execute(
                "SELECT * FROM severity_reports WHERE task_id=? AND photo_id IS NULL ORDER BY id DESC LIMIT 1",
                (disp["task_id"],),
            ).fetchone()
            if not after_rep and simulated_after_di is not None:
                # Demo mode: create a comparative after-recheck severity report on the recheck task
                di_val = round(max(0.0, min(100.0, float(simulated_after_di))), 2)
                lv, gl = level_from_di(di_val)
                cur = db.execute(
                    """INSERT INTO severity_reports
                    (task_id, zone_id, photo_id, model_id, primary_target, lesion_area_ratio,
                     detection_count, severity_level, disease_index, grade_label, overlay_json, created_at)
                    VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        disp["task_id"],
                        fup["zone_id"],
                        fup["target_model_id"],
                        before_rep["primary_target"],
                        round(
                            float(before_rep["lesion_area_ratio"] or 0.15)
                            * (di_val / max(before_di, 1.0)),
                            4,
                        ),
                        max(
                            0,
                            round(
                                (before_rep["detection_count"] or 3)
                                * (di_val / max(before_di, 1.0))
                            ),
                        ),
                        lv,
                        di_val,
                        gl,
                        json.dumps(
                            {"source": "24h_recheck_eval", "linked_spray_id": spray["id"]},
                            ensure_ascii=False,
                        ),
                        now_iso(),
                    ),
                )
                after_rep = db.execute(
                    "SELECT * FROM severity_reports WHERE id=?", (cur.lastrowid,)
                ).fetchone()

    if not after_rep:
        raise ValueError("尚未生成复检严重度报告，请先上传复检图像完成推理或录入复检病情指数")

    after_di = float(
        after_rep["disease_index"]
        if after_rep["disease_index"] is not None
        else after_rep["severity_level"] * 25.0
    )
    reduction = round(((before_di - after_di) / max(before_di, 0.01)) * 100.0, 2)

    if reduction >= 70.0:
        verdict, next_action = "excellent", "closed"
    elif reduction >= 40.0:
        verdict, next_action = "effective", "schedule_72h"
    elif reduction >= 0.0:
        verdict, next_action = "poor", "rotate_pesticide_respray"
    else:
        verdict, next_action = "worsened", "rotate_pesticide_respray"

    cur = db.execute(
        """INSERT INTO efficacy_evaluations
        (spray_mission_id, followup_id, before_report_id, after_report_id,
         before_di, after_di, reduction_rate_pct, verdict, feedback_applied, next_action, evaluated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
        (
            spray["id"],
            fup["id"],
            before_rep["id"],
            after_rep["id"],
            before_di,
            after_di,
            reduction,
            verdict,
            next_action,
            now_iso(),
        ),
    )
    eval_id = cur.lastrowid
    db.execute("UPDATE followup_schedules SET status='evaluated' WHERE id=?", (fup["id"],))

    # Closed-loop write-back: update pesticide_catalog measured efficacy score!
    cat = db.execute(
        "SELECT measured_efficacy_score, efficacy_samples FROM pesticide_catalog WHERE id=?",
        (pr["pesticide_id"],),
    ).fetchone()
    if cat:
        obs = max(0.0, min(1.0, reduction / 100.0))
        old_n = int(cat["efficacy_samples"] or 0)
        old_avg = (
            float(cat["measured_efficacy_score"])
            if cat["measured_efficacy_score"] is not None
            else obs
        )
        new_n = old_n + 1
        new_avg = round((old_avg * old_n + obs) / new_n, 4)
        db.execute(
            "UPDATE pesticide_catalog SET measured_efficacy_score=?, efficacy_samples=? WHERE id=?",
            (new_avg, new_n, pr["pesticide_id"]),
        )

    return db.execute("SELECT * FROM efficacy_evaluations WHERE id=?", (eval_id,)).fetchone()
