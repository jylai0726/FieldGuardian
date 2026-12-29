"""Authenticated model report, unified latest-per-photo analytics, 3 new charts & consistent CSV export (A1-A4)."""

from __future__ import annotations

import collections
import csv
import io
import json
import math
from datetime import date
from typing import Any

from flask import Blueprint, Response, abort, current_app, jsonify, request

from fieldguardian.app.catalog import CROPS
from fieldguardian.app.db import get_db

bp = Blueprint("ml", __name__)

SCORE_BINS: list[tuple[str, float, float, bool]] = [
    ("[0,0.5)", 0.0, 0.5, False),
    ("[0.5,0.6)", 0.5, 0.6, False),
    ("[0.6,0.7)", 0.6, 0.7, False),
    ("[0.7,0.8)", 0.7, 0.8, False),
    ("[0.8,1]", 0.8, 1.0, True),
]
MISSING_SCORE_BIN = "缺失分数"
VALID_SCORE_BINS = {b[0] for b in SCORE_BINS} | {MISSING_SCORE_BIN}


def setup(app):
    app.register_blueprint(bp)
    with app.app_context():
        db = get_db()
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_predictions_photo_id ON predictions(photo_id, id DESC)"
        )
        db.execute("CREATE INDEX IF NOT EXISTS idx_reviews_photo_id ON reviews(photo_id, id DESC)")
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_notifications_photo_id ON notifications(photo_id, id DESC)"
        )
        db.commit()


def score_to_bin(score: Any) -> str:
    """Map numeric confidence score to canonical bin (inclusive 0.0 and 1.0)."""
    if score is None:
        return MISSING_SCORE_BIN
    try:
        val = float(score)
    except (TypeError, ValueError):
        return MISSING_SCORE_BIN
    if not math.isfinite(val):
        return MISSING_SCORE_BIN
    if val < 0.0:
        return "[0,0.5)"
    if val > 1.0:
        return "[0.8,1]"
    for name, lo, hi, inclusive_hi in SCORE_BINS:
        if inclusive_hi:
            if lo <= val <= hi:
                return name
        elif lo <= val < hi:
            return name
    return "[0.8,1]"


def _crop_name(crop_id: str | None) -> str:
    if not crop_id:
        return "未登记作物"
    return CROPS.get(crop_id, {}).get("name", crop_id)


def _pred_bucket(item: dict[str, Any]) -> tuple[str, str, str]:
    """Return (display_label, bucket_type, composite_key) separating healthy, rejected/OOD, and no-candidate."""
    crop = item.get("crop") or "unknown"
    if item.get("prediction_id") is None:
        return ("未预测", "no_prediction", f"{crop}::__no_prediction__")
    if item.get("ood_suspected") or item.get("pred_status") == "rejected":
        return ("拒识 / OOD", "rejected", f"{crop}::__rejected__")
    lbl = item.get("label")
    if not lbl:
        return ("无候选", "no_candidate", f"{crop}::__no_candidate__")
    if lbl == "健康":
        return ("健康", "healthy", f"{crop}::健康")
    return (lbl, "disease", f"{crop}::{lbl}")


def _extract_row_item(row: Any) -> dict[str, Any]:
    item = dict(row)
    payload = json.loads(item.pop("payload") or "{}")
    candidates = payload.get("disease_candidates") or []
    top = max(candidates, key=lambda c: c.get("confidence", -1), default={}) if candidates else {}

    pred_id = item["prediction_id"]
    rev_pred_id = item["review_prediction_id"]
    rev_action = item["review_action"]
    # A3.2: Valid review requires non-null latest prediction, matching prediction_id, and confirmed/corrected action
    review_current = bool(
        pred_id is not None
        and rev_pred_id is not None
        and rev_pred_id == pred_id
        and rev_action in ("confirmed", "corrected")
    )

    latest_rev_notif = item.pop("latest_review_notification_status", None)
    any_notif = item.pop("any_notification_status", None)
    # A3.4: Current-chain notified photo ONLY when notification belongs to the current valid review!
    current_notif = latest_rev_notif if review_current else None
    historical_notif = None
    if current_notif is None and any_notif is not None:
        historical_notif = any_notif

    task_type = item.get("pred_task_type") or payload.get("task_type") or "classify"
    if task_type not in ("classify", "detect", "segment"):
        task_type = "classify"

    conf = top.get("confidence")
    if conf is not None:
        try:
            conf = float(conf)
            if not math.isfinite(conf):
                conf = None
        except (TypeError, ValueError):
            conf = None

    crop_resolved = item["crop"] or item["registered_crop"]
    item.update(
        crop=crop_resolved,
        crop_name=_crop_name(crop_resolved),
        label=top.get("label"),
        disease_confidence=conf,
        score_bin=score_to_bin(conf) if pred_id is not None else None,
        crop_confidence=payload.get("confidence"),
        inference_ms=payload.get("inference_ms"),
        task_type=task_type,
        ood_suspected=bool(payload.get("ood_suspected")),
        pred_status=item.get("pred_status") or "",
        has_candidates=bool(candidates),
        candidates_count=len(candidates),
        detections_count=len(payload.get("detections") or []),
        needs_review=bool(
            item["review_reason"] and item["review_reason"] != "模型结果等待人工确认"
        ),
        review_current=review_current,
        effective_review_label=item["review_label"] if review_current else None,
        effective_review_crop=(item.get("review_crop") or crop_resolved)
        if review_current
        else None,
        notification_status=current_notif,
        current_notification_status=current_notif,
        historical_notification_status=historical_notif,
        business_scope="演示记录" if item.get("is_demo") else "真实记录",
    )
    disp_lbl, bucket_type, comp_key = _pred_bucket(item)
    item["pred_display_label"] = disp_lbl
    item["pred_bucket_type"] = bucket_type
    item["pred_composite_key"] = comp_key
    return item


@bp.get("/api/models/report")
def model_report():
    adapter = current_app.config.get("MODEL_ADAPTER")
    report = getattr(adapter, "report", None)
    if report is None:
        return jsonify(connected=adapter is not None, available=False, models={})
    audit = report.get("dataset_audit") or {}
    default_limitations = [
        "公开/离线整理数据集指标不直接等同于复杂田间无人机航拍现场精度。",
        "未知作物或模糊杂图将触发 OOD 拒识并转人工复核，正式用药须由植保人员确认。",
    ]
    return jsonify(
        connected=True,
        available=True,
        release=report.get("release", "fieldguardian-v2"),
        created_at=report.get("created_at", ""),
        device=report.get("device", "cpu"),
        image_size=report.get("image_size", 224),
        review_threshold=report.get("review_threshold", 0.72),
        calibration=report.get("calibration"),
        pipeline={k: v for k, v in (report.get("pipeline") or {}).items() if k != "records"},
        models=report.get("models") or {},
        evaluation_scope=report.get("evaluation_scope", "独立留出测试集评估（同源内容分组防泄漏）"),
        limitations=report.get("limitations") or default_limitations,
        dataset_audit={
            k: audit.get(k)
            for k in (
                "total_original",
                "readable",
                "groups",
                "conflicting_groups",
                "duplicate_members",
                "counts",
                "fingerprint_method",
            )
        },
    )


def _query_base_latest_rows(
    args: dict[str, str], *, apply_model_version: bool = True
) -> list[dict[str, Any]]:
    """Fetch authorized, non-deleted, uploaded-success rows joined with LATEST prediction & LATEST review."""
    from fieldguardian.app.web import scope_conditions

    terms, params = scope_conditions("t")
    terms += ["p.deleted_at IS NULL", "p.upload_status='success'"]

    crop_val = (args.get("crop") or "").strip()
    if crop_val:
        if crop_val not in CROPS:
            abort(400, description="作物筛选无效")
        terms.append("COALESCE(pr.crop, t.crop)=?")
        params.append(crop_val)

    field_val = (args.get("field_id") or "").strip()
    if field_val:
        if not field_val.isdigit() or int(field_val) < 1:
            abort(400, description="田块筛选无效")
        terms.append("t.field_id=?")
        params.append(int(field_val))

    for arg, op in (("from", ">="), ("to", "<=")):
        value = (args.get(arg) or "").strip()
        if value:
            try:
                date.fromisoformat(value)
            except ValueError:
                abort(400, description="日期筛选无效")
            terms.append(f"substr(p.created_at,1,10){op}?")
            params.append(value)

    if apply_model_version:
        mv_val = (args.get("model_version") or "").strip()
        if mv_val:
            # Strict latest-prediction filtering: never resurrects old predictions!
            terms.append("pr.model_version=?")
            params.append(mv_val)

    sql = (
        """WITH latest_pr AS (
               SELECT photo_id, MAX(id) AS max_id FROM predictions GROUP BY photo_id
           ),
           latest_rv AS (
               SELECT photo_id, MAX(id) AS max_id FROM reviews GROUP BY photo_id
           ),
           latest_nf AS (
               SELECT photo_id, MAX(id) AS max_id FROM notifications GROUP BY photo_id
           )
           SELECT p.id, p.filename, p.analysis_status, p.review_status, p.created_at,
                  p.review_reason, t.is_demo, t.channel, t.crop registered_crop, t.field_id,
                  COALESCE(f.name, z.name) field_name,
                  COALESCE(f.region, z.region) region,
                  COALESCE(f.latitude, z.latitude) latitude,
                  COALESCE(f.longitude, z.longitude) longitude,
                  pr.id prediction_id, pr.crop, pr.payload, pr.model_version,
                  pr.task_type pred_task_type, pr.status pred_status,
                  r.id review_id, r.action review_action, r.crop review_crop,
                  r.label review_label, r.prediction_id review_prediction_id, r.reviewer,
                  nc.status latest_review_notification_status,
                  na.status any_notification_status
           FROM photos p
           JOIN tasks t ON t.id=p.task_id
           LEFT JOIN fields f ON f.id=t.field_id
           LEFT JOIN sensor_zones z ON z.id=t.zone_id
           LEFT JOIN latest_pr lpr ON lpr.photo_id=p.id
           LEFT JOIN predictions pr ON pr.id=lpr.max_id
           LEFT JOIN latest_rv lrv ON lrv.photo_id=p.id
           LEFT JOIN reviews r ON r.id=lrv.max_id
           LEFT JOIN notifications nc ON nc.review_id=r.id
           LEFT JOIN latest_nf lnf ON lnf.photo_id=p.id
           LEFT JOIN notifications na ON na.id=lnf.max_id
           WHERE """
        + " AND ".join(terms)
        + " ORDER BY p.created_at, p.id"
    )
    rows = get_db().execute(sql, params).fetchall()
    return [_extract_row_item(r) for r in rows]


def _apply_post_filters(rows: list[dict[str, Any]], args: dict[str, str]) -> list[dict[str, Any]]:
    """Apply consistent label, ranking, matrix dual-dimension, score-bin, trend-day & heatmap drilldowns."""
    label_val = (args.get("label") or "").strip()
    rank_mode = (args.get("rank_mode") or "").strip()
    rank_crop = (args.get("rank_crop") or "").strip()
    rank_label = (args.get("rank_label") or "").strip()
    matrix_crop = (args.get("matrix_crop") or "").strip()
    matrix_pred = (args.get("matrix_pred") or "").strip()
    matrix_review = (args.get("matrix_review") or "").strip()
    score_bin = (args.get("score_bin") or "").strip()
    score_crop = (args.get("score_crop") or "").strip()
    score_task_type = (args.get("score_task_type") or "").strip()
    score_status = (args.get("score_status") or "").strip()
    drill_day = (args.get("drill_day") or "").strip()
    drill_field_name = (args.get("drill_field_name") or "").strip()
    drill_review_state = (args.get("review_state") or "").strip()

    if score_bin and score_bin not in VALID_SCORE_BINS:
        abort(400, description="分数区间筛选无效")
    if drill_day:
        try:
            date.fromisoformat(drill_day)
        except ValueError:
            abort(400, description="趋势日期筛选无效")

    output: list[dict[str, Any]] = []
    for item in rows:
        if label_val and item["label"] != label_val:
            continue

        if rank_label:
            if rank_crop and item["crop"] != rank_crop:
                continue
            if rank_mode in ("confirmed", "corrected"):
                if not item["review_current"] or item["review_action"] != rank_mode:
                    continue
                if item["effective_review_label"] != rank_label:
                    continue
            else:
                if item["prediction_id"] is None:
                    continue
                if item["pred_display_label"] != rank_label and item["label"] != rank_label:
                    continue

        if matrix_pred or matrix_review:
            # Dual-dimension matrix drilldown: requires current valid review (confirmed or corrected)
            if not item["review_current"]:
                continue
            if matrix_crop and item["crop"] != matrix_crop:
                continue
            if (
                matrix_pred
                and item["pred_display_label"] != matrix_pred
                and item["label"] != matrix_pred
            ):
                continue
            if matrix_review and item["effective_review_label"] != matrix_review:
                continue

        if score_bin:
            if item["prediction_id"] is None:
                continue
            if score_crop and item["crop"] != score_crop:
                continue
            if score_task_type and item["task_type"] != score_task_type:
                continue
            if item["score_bin"] != score_bin:
                continue
            if score_status == "confirmed" and not (
                item["review_current"] and item["review_action"] == "confirmed"
            ):
                continue
            if score_status == "corrected" and not (
                item["review_current"] and item["review_action"] == "corrected"
            ):
                continue
            if score_status == "unreviewed_current" and item["review_current"]:
                continue

        if drill_day and not str(item["created_at"]).startswith(drill_day):
            continue

        if drill_field_name:
            fname = item.get("field_name") or "未关联"
            if drill_field_name == "__unlinked__":
                if item.get("field_name"):
                    continue
            elif fname != drill_field_name:
                continue

        if drill_review_state == "unreviewed_current":
            if item["prediction_id"] is None or item["review_current"]:
                continue
        elif drill_review_state == "flagged" and (
            not item["needs_review"] or item["review_current"]
        ):
            continue

        output.append(item)
    return output


def business_rows(args_override: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Shared filter & latest-prediction query used by BOTH /api/ml/insights and /api/ml/insights/export."""
    args = args_override if args_override is not None else request.args
    base = _query_base_latest_rows(args, apply_model_version=True)
    return _apply_post_filters(base, args)


def _summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    predicted = sum(r["prediction_id"] is not None for r in rows)
    reviewed = sum(bool(r["review_current"]) for r in rows)
    confirmed = sum(bool(r["review_current"] and r["review_action"] == "confirmed") for r in rows)
    corrected = sum(bool(r["review_current"] and r["review_action"] == "corrected") for r in rows)
    notifications = sum(bool(r["current_notification_status"]) for r in rows)
    historical_notifications = sum(bool(r["historical_notification_status"]) for r in rows)
    flagged_pending = sum(
        bool(r["prediction_id"] is not None and r["needs_review"] and not r["review_current"])
        for r in rows
    )
    return {
        "total": total,
        "predicted": predicted,
        "reviewed": reviewed,
        "confirmed": confirmed,
        "corrected": corrected,
        "unreviewed_predicted": max(0, predicted - reviewed),
        "flagged_pending_review": flagged_pending,
        "review_coverage": round(reviewed / predicted, 4) if predicted > 0 else None,
        "notifications": notifications,
        "historical_notifications": historical_notifications,
    }


def _build_aggregations(rows: list[dict[str, Any]]) -> dict[str, Any]:
    pred_rows = [r for r in rows if r["prediction_id"] is not None]

    # 1. Disease Ranking (predicted / confirmed / corrected) — healthy, rejected, no-candidate separated!
    rank_counters: dict[str, collections.Counter] = {
        "predicted": collections.Counter(),
        "confirmed": collections.Counter(),
        "corrected": collections.Counter(),
    }
    rank_meta: dict[tuple[str, str], dict[str, Any]] = {}
    for r in pred_rows:
        crop = r["crop"] or "unknown"
        p_lbl = r["pred_display_label"]
        p_key = (crop, p_lbl)
        rank_counters["predicted"][p_key] += 1
        rank_meta[p_key] = {
            "crop": crop,
            "crop_name": r["crop_name"],
            "label": p_lbl,
            "bucket_type": r["pred_bucket_type"],
        }
        if r["review_current"] and r["effective_review_label"]:
            r_lbl = r["effective_review_label"]
            r_crop = r["effective_review_crop"] or crop
            rk = (r_crop, r_lbl)
            mode = r["review_action"]
            if mode in ("confirmed", "corrected"):
                rank_counters[mode][rk] += 1
                rank_meta[rk] = {
                    "crop": r_crop,
                    "crop_name": _crop_name(r_crop),
                    "label": r_lbl,
                    "bucket_type": "healthy" if r_lbl == "健康" else "disease",
                }

    ranking_out: dict[str, list[dict[str, Any]]] = {}
    for mode, counter in rank_counters.items():
        ranking_out[mode] = [
            {
                **rank_meta[k],
                "display_name": f"{rank_meta[k]['crop_name']} · {rank_meta[k]['label']}",
                "count": cnt,
            }
            for k, cnt in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))
        ]

    # 2. Prediction vs Effective Human Review Matrix (keyed by crop + label so cross-crop names never merge!)
    mat_counts: collections.Counter = collections.Counter()
    row_keys: set[tuple[str, str]] = set()
    col_keys: set[tuple[str, str]] = set()
    excluded = {
        "no_prediction": 0,
        "unreviewed": 0,
        "stale_review": 0,
        "uncertain_or_reshoot": 0,
    }
    included_count = 0
    for r in rows:
        if r["prediction_id"] is None:
            excluded["no_prediction"] += 1
            continue
        if r["review_current"] and r["effective_review_label"]:
            rk = (r["crop"] or "unknown", r["pred_display_label"])
            ck = (r["effective_review_crop"] or r["crop"] or "unknown", r["effective_review_label"])
            row_keys.add(rk)
            col_keys.add(ck)
            mat_counts[(rk, ck)] += 1
            included_count += 1
        elif r["review_action"] is None:
            excluded["unreviewed"] += 1
        elif r["review_action"] in ("uncertain", "reshoot"):
            excluded["uncertain_or_reshoot"] += 1
        else:
            excluded["stale_review"] += 1

    sorted_rows = sorted(row_keys)
    sorted_cols = sorted(col_keys)
    row_idx = {k: i for i, k in enumerate(sorted_rows)}
    col_idx = {k: i for i, k in enumerate(sorted_cols)}
    mat_cells = [
        {
            "y": row_idx[rk],
            "x": col_idx[ck],
            "pred_crop": rk[0],
            "pred_label": rk[1],
            "review_crop": ck[0],
            "review_label": ck[1],
            "count": cnt,
        }
        for (rk, ck), cnt in sorted(mat_counts.items())
    ]
    pred_review_matrix = {
        "rows": [
            {"crop": c, "crop_name": _crop_name(c), "label": lbl, "name": f"{_crop_name(c)}·{lbl}"}
            for c, lbl in sorted_rows
        ],
        "cols": [
            {"crop": c, "crop_name": _crop_name(c), "label": lbl, "name": f"{_crop_name(c)}·{lbl}"}
            for c, lbl in sorted_cols
        ],
        "cells": mat_cells,
        "included_count": included_count,
        "excluded_counts": excluded,
        "review_coverage": round(included_count / len(pred_rows), 4) if pred_rows else None,
    }

    # 3. Score vs Review Distribution (strictly separated by task_type AND crop!)
    bin_order = [b[0] for b in SCORE_BINS] + [MISSING_SCORE_BIN]
    score_groups: dict[tuple[str, str], dict[str, dict[str, int]]] = {}
    for r in pred_rows:
        tt = r["task_type"]
        crop = r["crop"] or "unknown"
        gkey = (tt, crop)
        if gkey not in score_groups:
            score_groups[gkey] = {
                bn: {"confirmed": 0, "corrected": 0, "unreviewed_current": 0} for bn in bin_order
            }
        bn = r["score_bin"] or MISSING_SCORE_BIN
        if r["review_current"] and r["review_action"] == "confirmed":
            score_groups[gkey][bn]["confirmed"] += 1
        elif r["review_current"] and r["review_action"] == "corrected":
            score_groups[gkey][bn]["corrected"] += 1
        else:
            score_groups[gkey][bn]["unreviewed_current"] += 1

    adapter = current_app.config.get("MODEL_ADAPTER")
    default_cls_thr = float(getattr(adapter, "review_threshold", 0.72) or 0.72)
    score_distribution = [
        {
            "task_type": tt,
            "crop": crop,
            "crop_name": _crop_name(crop),
            "threshold": 0.45 if tt == "detect" else default_cls_thr,
            "bins": bin_order,
            "confirmed": [buckets[bn]["confirmed"] for bn in bin_order],
            "corrected": [buckets[bn]["corrected"] for bn in bin_order],
            "unreviewed_current": [buckets[bn]["unreviewed_current"] for bn in bin_order],
            "total": sum(
                buckets[bn]["confirmed"]
                + buckets[bn]["corrected"]
                + buckets[bn]["unreviewed_current"]
                for bn in bin_order
            ),
        }
        for (tt, crop), buckets in sorted(score_groups.items())
    ]

    # 4. Pre-aggregated datasets for existing charts (blazing fast even for 10,000 rows!)
    days_set = sorted({str(r["created_at"])[:10] for r in rows})
    trend_by_crop: dict[str, list[int]] = {}
    day_crop_cnt: collections.Counter = collections.Counter()
    for r in pred_rows:
        day_crop_cnt[(str(r["created_at"])[:10], r["crop"] or "unknown")] += 1
    for cid in CROPS:
        trend_by_crop[cid] = [day_crop_cnt.get((d, cid), 0) for d in days_set]

    field_names = sorted({r["field_name"] or "未关联" for r in pred_rows})
    pred_labels = sorted({r["pred_display_label"] for r in pred_rows})
    fh_cnt: collections.Counter = collections.Counter(
        (r["field_name"] or "未关联", r["pred_display_label"]) for r in pred_rows
    )
    field_heat = {
        "fields": field_names,
        "labels": pred_labels,
        "cells": [
            [pred_labels.index(lbl), field_names.index(fn), cnt]
            for (fn, lbl), cnt in sorted(fh_cnt.items())
        ],
    }

    # Sunburst
    sunburst = []
    for cid, cdef in CROPS.items():
        c_cnt = collections.Counter(r["pred_display_label"] for r in pred_rows if r["crop"] == cid)
        if c_cnt:
            sunburst.append(
                {
                    "crop": cid,
                    "name": cdef["name"],
                    "children": [
                        {"name": lbl, "value": cnt, "crop": cid}
                        for lbl, cnt in sorted(c_cnt.items(), key=lambda x: (-x[1], x[0]))
                    ],
                }
            )

    # Calendar upload activity
    upload_calendar = sorted(collections.Counter(str(r["created_at"])[:10] for r in rows).items())

    # Geo bubbles (ONLY real finite coordinates — zero fabricated points!)
    geo_map: dict[Any, dict[str, Any]] = {}
    for r in rows:
        lat, lon = r.get("latitude"), r.get("longitude")
        if lat is None or lon is None:
            continue
        try:
            lat_f, lon_f = float(lat), float(lon)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
            continue
        key = r["field_id"] or r["field_name"]
        entry = geo_map.setdefault(
            key,
            {
                "name": r["field_name"] or "已定位田块",
                "field_id": r["field_id"],
                "lon": lon_f,
                "lat": lat_f,
                "count": 0,
            },
        )
        entry["count"] += 1

    # Boxplot quantiles per predicted label
    box_groups: dict[str, list[float]] = collections.defaultdict(list)
    for r in pred_rows:
        if r["disease_confidence"] is not None:
            box_groups[r["pred_display_label"]].append(r["disease_confidence"] * 100.0)

    def _quantiles(vals: list[float]) -> list[float]:
        s = sorted(vals)
        out_q = []
        for p in (0.0, 0.25, 0.5, 0.75, 1.0):
            at = (len(s) - 1) * p
            i = math.floor(at)
            val = s[i] + (s[min(i + 1, len(s) - 1)] - s[i]) * (at - i)
            out_q.append(round(val, 2))
        return out_q

    boxplot = [
        {"label": lbl, "stats": _quantiles(vals), "count": len(vals)}
        for lbl, vals in sorted(box_groups.items())
        if vals
    ]

    # Scatter sample (cap at 800 points for smooth canvas rendering on 10k rows)
    scatter_pts = []
    step = max(1, len(pred_rows) // 800)
    for r in pred_rows[::step]:
        ms = r.get("inference_ms")
        conf = r.get("disease_confidence")
        if ms is not None and conf is not None and float(ms) > 0:
            scatter_pts.append(
                {
                    "crop": r["crop"],
                    "crop_name": r["crop_name"],
                    "filename": r["filename"],
                    "photo_id": r["id"],
                    "ms": round(float(ms), 2),
                    "score_pct": round(float(conf) * 100.0, 1),
                }
            )

    # Sankey & notification funnel
    reviewed_rows = [r for r in pred_rows if r["review_current"]]
    notified_rows = [r for r in reviewed_rows if r["current_notification_status"]]
    notif_status_cnt = collections.Counter(r["current_notification_status"] for r in notified_rows)
    sankey = {
        "total": len(rows),
        "predicted": len(pred_rows),
        "unpredicted": len(rows) - len(pred_rows),
        "reviewed": len(reviewed_rows),
        "unreviewed": len(pred_rows) - len(reviewed_rows),
        "notified": len(notified_rows),
        "archived_no_notify": len(reviewed_rows) - len(notified_rows),
        "notify_by_status": dict(notif_status_cnt),
    }

    # Priority samples needing review (lowest confidence or flagged, up to 8 thumbnails for overview)
    priority_candidates = [r for r in pred_rows if not r["review_current"]]
    priority_candidates.sort(
        key=lambda r: (
            0 if r["needs_review"] else 1,
            r["disease_confidence"] if r["disease_confidence"] is not None else -1.0,
            -r["id"],
        )
    )
    priority_samples = [
        {
            "id": r["id"],
            "filename": r["filename"],
            "crop": r["crop"],
            "crop_name": r["crop_name"],
            "label": r["pred_display_label"],
            "disease_confidence": r["disease_confidence"],
            "field_name": r["field_name"] or "未关联",
            "review_reason": r["review_reason"] or "待人工复核",
            "is_demo": bool(r["is_demo"]),
        }
        for r in priority_candidates[:8]
    ]

    return {
        "disease_ranking": ranking_out,
        "prediction_review_matrix": pred_review_matrix,
        "score_distribution": score_distribution,
        "trend": {"days": days_set, "by_crop": trend_by_crop},
        "field_heat": field_heat,
        "sunburst": sunburst,
        "upload_calendar": upload_calendar,
        "field_geo": list(geo_map.values()),
        "boxplot": boxplot,
        "scatter": scatter_pts,
        "sankey": sankey,
        "priority_samples": priority_samples,
    }


@bp.get("/api/ml/insights")
def insights():
    # Compute available latest model versions in base scope (before model_version filter)
    base_no_mv = _query_base_latest_rows(request.args, apply_model_version=False)
    available_versions = sorted({r["model_version"] for r in base_no_mv if r.get("model_version")})

    mv_filter = (request.args.get("model_version") or "").strip()
    scoped_rows = (
        [r for r in base_no_mv if r.get("model_version") == mv_filter] if mv_filter else base_no_mv
    )
    rows = _apply_post_filters(scoped_rows, request.args)
    summary = _summarize_rows(rows)

    scope_val = (request.args.get("scope") or "real").strip()
    scope_split = None
    if scope_val == "all":
        scope_split = {
            "real": _summarize_rows([r for r in rows if not r.get("is_demo")]),
            "demo": _summarize_rows([r for r in rows if r.get("is_demo")]),
        }

    page = max(1, request.args.get("page", 1, type=int) or 1)
    page_size = min(200, max(1, request.args.get("page_size", 24, type=int) or 24))
    compact = (request.args.get("compact") or "0").lower() in ("1", "true", "yes")
    # Reverse chronological for browsing table
    ordered_for_page = list(reversed(rows))
    total_matched = len(ordered_for_page)
    pages = max(1, (total_matched + page_size - 1) // page_size)
    page = min(page, pages)
    start = (page - 1) * page_size
    paged_items = ordered_for_page[start : start + page_size]

    payload: dict[str, Any] = {
        "items": paged_items if compact else rows,
        "paged_items": paged_items,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total_matched,
            "pages": pages,
        },
        **summary,
        "scope": scope_val,
        "scope_split": scope_split,
        "available_model_versions": available_versions,
        "aggregations": _build_aggregations(rows),
        "timezone": "Asia/Shanghai",
        "date_rule": "按上传日期统计（Asia/Shanghai，起止日期含首尾）",
        "note": "每张照片仅统计最新模型输出；复核有效须关联最新预测且为确认或修正；分数不表示严重度；真实与演示记录按视图隔离。",
    }
    return jsonify(payload)


@bp.get("/api/ml/insights/export")
def export():
    rows = business_rows()
    stream = io.StringIO(newline="")
    columns = [
        "id",
        "business_scope",
        "created_at",
        "field_name",
        "crop",
        "model_version",
        "label",
        "disease_confidence",
        "review_action",
        "review_label",
        "review_current",
        "notification_status",
        "historical_notification_status",
        "filename",
        "crop_confidence",
        "inference_ms",
        "is_demo",
    ]
    writer = csv.writer(stream)
    writer.writerow(columns)
    for row in rows:
        out_row = []
        for k in columns:
            val = row.get(k)
            if k == "review_current":
                val = "是" if val else "否"
            s = "" if val is None else str(val)
            if s.startswith(("=", "+", "-", "@")):
                s = "'" + s
            out_row.append(s)
        writer.writerow(out_row)
    return Response(
        "\ufeff" + stream.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=fieldguardian-model-analysis.csv"},
    )
