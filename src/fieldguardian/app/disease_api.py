"""Authenticated REST API blueprint for Disease Atlas, Comparison, 12-Month Matrix Calendar & Retraction Audit (D1-D4)."""

from __future__ import annotations

from flask import Blueprint, abort, g, jsonify, request

from fieldguardian.app.audit import record_audit
from fieldguardian.app.catalog import CROPS
from fieldguardian.app.db import get_db
from fieldguardian.app.disease_atlas import (
    MONTHLY_AUDIT_LOG,
    compare_diseases,
    get_calendar_matrix,
    get_disease_detail,
    list_disease_atlas,
    set_event_retraction,
    set_reference_retraction,
    sync_disease_atlas,
)


def setup_disease_atlas(app) -> None:
    bp = Blueprint("disease_atlas", __name__)

    with app.app_context():
        sync_disease_atlas(get_db())

    @bp.get("/api/diseases/atlas")
    def api_disease_atlas():
        crop = (request.args.get("crop") or "").strip()
        if crop and crop not in CROPS:
            abort(400, description="作物筛选无效")
        q = (request.args.get("q") or "").strip()
        include_healthy = (request.args.get("include_healthy") or "1").lower() not in (
            "0",
            "false",
            "no",
        )
        return jsonify(
            list_disease_atlas(get_db(), crop=crop, query=q, include_healthy=include_healthy)
        )

    @bp.get("/api/diseases/compare")
    def api_disease_compare():
        a = (request.args.get("a") or "").strip()
        b = (request.args.get("b") or "").strip()
        if not a or not b:
            abort(400, description="请提供两个病害标识参数 a 与 b")
        try:
            return jsonify(compare_diseases(get_db(), a, b))
        except ValueError as exc:
            abort(404, description=str(exc))

    @bp.get("/api/diseases/calendar/matrix")
    def api_calendar_matrix():
        year = request.args.get("year", 2026, type=int) or 2026
        if not 2000 <= year <= 2100:
            abort(400, description="年份参数无效")
        region = (request.args.get("region") or "all").strip()
        crop = (request.args.get("crop") or "").strip()
        if crop and crop not in CROPS:
            abort(400, description="作物筛选无效")
        raw_types = (request.args.get("evidence_types") or "").strip()
        ev_types = [t.strip() for t in raw_types.split(",") if t.strip()] if raw_types else None
        include_demo = (request.args.get("include_demo") or "0").lower() in ("1", "true", "yes")
        return jsonify(
            get_calendar_matrix(
                get_db(),
                year=year,
                region=region,
                crop=crop,
                evidence_types=ev_types,
                include_demo=include_demo,
            )
        )

    @bp.get("/api/diseases/audit-log")
    def api_monthly_audit_log():
        return jsonify(months=MONTHLY_AUDIT_LOG)

    @bp.post("/api/diseases/events/<event_id>/retract")
    @bp.post("/api/diseases/events/<event_id>/restore")
    def api_toggle_event_retraction(event_id: str):
        retracted = request.path.endswith("/retract")
        body = request.get_json(silent=True) or {}
        note = str(body.get("note") or "")[:500]
        try:
            res = set_event_retraction(
                get_db(),
                event_id,
                retracted=retracted,
                reviewer=g.user["username"],
                note=note,
            )
            record_audit(
                "disease_event.retract" if retracted else "disease_event.restore",
                "disease_calendar_event",
                event_id,
                detail={"note": note},
            )
            get_db().commit()
            return jsonify(res)
        except ValueError as exc:
            abort(404, description=str(exc))

    @bp.post("/api/diseases/references/<ref_id>/retract")
    @bp.post("/api/diseases/references/<ref_id>/restore")
    def api_toggle_reference_retraction(ref_id: str):
        retracted = request.path.endswith("/retract")
        body = request.get_json(silent=True) or {}
        note = str(body.get("note") or "")[:500]
        try:
            res = set_reference_retraction(
                get_db(),
                ref_id,
                retracted=retracted,
                reviewer=g.user["username"],
                note=note,
            )
            record_audit(
                "disease_ref.retract" if retracted else "disease_ref.restore",
                "disease_reference",
                ref_id,
                detail={"note": note},
            )
            get_db().commit()
            return jsonify(res)
        except ValueError as exc:
            abort(404, description=str(exc))

    @bp.get("/api/diseases/<path:disease_id>")
    def api_disease_detail(disease_id: str):
        detail = get_disease_detail(get_db(), disease_id)
        if detail is None:
            abort(404, description="病害档案不存在")
        return jsonify(detail)

    app.register_blueprint(bp)
