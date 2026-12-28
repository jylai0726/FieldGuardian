"""History-aware intelligent pesticide prescription engine with MOA anti-resistance rotation."""

import json
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))

# Standard agronomic reference catalog (FRAC/IRAC MOA groups) for closed-loop demonstration & decision support.
DEFAULT_PESTICIDES = [
    {
        "id": "pest_tebuconazole",
        "name": "戊唑醇悬浮剂 (430g/L)",
        "active_ingredient": "戊唑醇 (Tebuconazole)",
        "moa_group": "FRAC-3 (三唑类)",
        "target_crops": ["wheat", "corn", "soybean"],
        "target_labels": ["条锈病", "叶锈病", "秆锈病", "白粉病", "普通锈病", "锈病", "黑穗病"],
        "dosage_by_level": {
            "1": {"ml_per_mu": 10.0, "water_l_per_mu": 1.5},
            "2": {"ml_per_mu": 15.0, "water_l_per_mu": 2.0},
            "3": {"ml_per_mu": 20.0, "water_l_per_mu": 2.5},
            "4": {"ml_per_mu": 25.0, "water_l_per_mu": 3.0},
        },
        "max_temp_c": 30.0,
        "safety_interval_days": 21,
        "base_efficacy_score": 0.84,
        "verified_source": "参考植保三唑类推荐剂量（生产施药须由农技员复核）",
    },
    {
        "id": "pest_azoxystrobin",
        "name": "嘧菌酯悬浮剂 (250g/L)",
        "active_ingredient": "嘧菌酯 (Azoxystrobin)",
        "moa_group": "FRAC-11 (甲氧基丙烯酸酯类)",
        "target_crops": ["wheat", "corn", "soybean"],
        "target_labels": [
            "条锈病",
            "白粉病",
            "叶锈病",
            "叶枯病",
            "黄斑叶枯病",
            "壳针孢叶枯病",
            "北方叶枯病",
            "尾孢叶斑病",
            "蛙眼病",
            "耙点病",
        ],
        "dosage_by_level": {
            "1": {"ml_per_mu": 20.0, "water_l_per_mu": 1.5},
            "2": {"ml_per_mu": 30.0, "water_l_per_mu": 2.0},
            "3": {"ml_per_mu": 40.0, "water_l_per_mu": 2.5},
            "4": {"ml_per_mu": 50.0, "water_l_per_mu": 3.0},
        },
        "max_temp_c": 31.0,
        "safety_interval_days": 14,
        "base_efficacy_score": 0.82,
        "verified_source": "参考植保甲氧基丙烯酸酯类广谱轮换方案",
    },
    {
        "id": "pest_pyraclostrobin_flux",
        "name": "唑醚·氟酰胺悬浮剂 (复配)",
        "active_ingredient": "吡唑醚菌酯 + 氟唑菌酰胺",
        "moa_group": "FRAC-11+7 (复配 SDHI)",
        "target_crops": ["wheat", "corn", "soybean"],
        "target_labels": [
            "条锈病",
            "白粉病",
            "叶枯病",
            "黄斑叶枯病",
            "壳针孢叶枯病",
            "北方叶枯病",
            "普通锈病",
            "尾孢叶斑病",
            "锈病",
        ],
        "dosage_by_level": {
            "1": {"ml_per_mu": 15.0, "water_l_per_mu": 1.5},
            "2": {"ml_per_mu": 22.0, "water_l_per_mu": 2.0},
            "3": {"ml_per_mu": 30.0, "water_l_per_mu": 2.5},
            "4": {"ml_per_mu": 38.0, "water_l_per_mu": 3.0},
        },
        "max_temp_c": 32.0,
        "safety_interval_days": 14,
        "base_efficacy_score": 0.87,
        "verified_source": "参考重度病害复配方案（兼具治疗与持效保护）",
    },
    {
        "id": "pest_difenoconazole",
        "name": "苯醚甲环唑水分散粒剂 (10%)",
        "active_ingredient": "苯醚甲环唑 (Difenoconazole)",
        "moa_group": "FRAC-3 (三唑类)",
        "target_crops": ["corn", "wheat", "soybean"],
        "target_labels": ["北方叶枯病", "尾孢叶斑病", "叶枯病", "黄斑叶枯病", "蛙眼病", "耙点病"],
        "dosage_by_level": {
            "1": {"ml_per_mu": 18.0, "water_l_per_mu": 1.5},
            "2": {"ml_per_mu": 25.0, "water_l_per_mu": 2.0},
            "3": {"ml_per_mu": 35.0, "water_l_per_mu": 2.5},
            "4": {"ml_per_mu": 45.0, "water_l_per_mu": 3.0},
        },
        "max_temp_c": 30.0,
        "safety_interval_days": 14,
        "base_efficacy_score": 0.81,
        "verified_source": "参考叶斑与叶枯类病害常规方案",
    },
    {
        "id": "pest_kasugamycin",
        "name": "春雷霉素水剂 (2%)",
        "active_ingredient": "春雷霉素 (Kasugamycin)",
        "moa_group": "FRAC-24 (农用抗生素)",
        "target_crops": ["soybean", "wheat", "corn"],
        "target_labels": ["细菌性斑点病", "黄化花叶病", "猝死综合征"],
        "dosage_by_level": {
            "1": {"ml_per_mu": 60.0, "water_l_per_mu": 1.5},
            "2": {"ml_per_mu": 80.0, "water_l_per_mu": 2.0},
            "3": {"ml_per_mu": 100.0, "water_l_per_mu": 2.5},
            "4": {"ml_per_mu": 120.0, "water_l_per_mu": 3.0},
        },
        "max_temp_c": 32.0,
        "safety_interval_days": 7,
        "base_efficacy_score": 0.78,
        "verified_source": "参考细菌性病害防治方案",
    },
    {
        "id": "pest_chlorantraniliprole",
        "name": "氯虫苯甲酰胺悬浮剂 (200g/L)",
        "active_ingredient": "氯虫苯甲酰胺 (Chlorantraniliprole)",
        "moa_group": "IRAC-28 (双酰胺类杀虫剂)",
        "target_crops": ["wheat", "corn", "soybean", "rice"],
        "target_labels": ["虫害", "蚜虫", "玉米螟", "草地贪夜蛾", "粘虫", "未知异常"],
        "dosage_by_level": {
            "1": {"ml_per_mu": 8.0, "water_l_per_mu": 1.5},
            "2": {"ml_per_mu": 12.0, "water_l_per_mu": 2.0},
            "3": {"ml_per_mu": 16.0, "water_l_per_mu": 2.5},
            "4": {"ml_per_mu": 20.0, "water_l_per_mu": 3.0},
        },
        "max_temp_c": 32.0,
        "safety_interval_days": 14,
        "base_efficacy_score": 0.88,
        "verified_source": "参考鳞翅目及常见农田虫害防治方案",
    },
]


def now_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def seed_pesticide_catalog(db):
    for p in DEFAULT_PESTICIDES:
        db.execute(
            """INSERT OR IGNORE INTO pesticide_catalog
            (id, name, active_ingredient, moa_group, target_crops, target_labels,
             dosage_by_level, max_temp_c, safety_interval_days, base_efficacy_score,
             measured_efficacy_score, efficacy_samples, verified_source, enabled)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, ?, 1)""",
            (
                p["id"],
                p["name"],
                p["active_ingredient"],
                p["moa_group"],
                json.dumps(p["target_crops"], ensure_ascii=False),
                json.dumps(p["target_labels"], ensure_ascii=False),
                json.dumps(p["dosage_by_level"], ensure_ascii=False),
                p["max_temp_c"],
                p["safety_interval_days"],
                p["base_efficacy_score"],
                p["verified_source"],
            ),
        )


def _smoothed_efficacy(row):
    base = float(row["base_efficacy_score"] or 0.80)
    samples = int(row["efficacy_samples"] or 0)
    measured = row["measured_efficacy_score"]
    if samples <= 0 or measured is None:
        return base, False
    # Bayesian smoothing: 3 prior pseudo-observations + real closed-loop measured observations
    return round((base * 3.0 + float(measured) * samples) / (3.0 + samples), 4), True


def generate_prescription(db, severity_report_id, force_rotate_moa=None):
    report = db.execute(
        "SELECT * FROM severity_reports WHERE id=?", (severity_report_id,)
    ).fetchone()
    if not report:
        raise ValueError("严重度分级报告不存在")
    level = (
        int(report["manual_override_level"])
        if report["manual_override_level"] is not None
        else int(report["severity_level"])
    )
    target = report["primary_target"]
    if level <= 0 or target == "健康":
        raise ValueError("当前区域评估为健康（0级），无需生成配药处方")

    zone = db.execute("SELECT * FROM sensor_zones WHERE id=?", (report["zone_id"],)).fetchone()
    if not zone:
        raise ValueError("关联监测区域不存在")
    area_mu = float(zone["area_mu"] or 10.0)
    crop = zone["crop"]

    # Retrieve recent 30-day MOA usage in this zone for anti-resistance rotation
    since = (datetime.now(TZ) - timedelta(days=30)).isoformat(timespec="seconds")
    recent_moas = [
        r["moa_group"]
        for r in db.execute(
            """SELECT c.moa_group FROM prescriptions pr
            JOIN pesticide_catalog c ON c.id=pr.pesticide_id
            WHERE pr.zone_id=? AND pr.approval_status='approved' AND pr.created_at>=?
            ORDER BY pr.id DESC LIMIT 3""",
            (zone["id"], since),
        ).fetchall()
    ]
    if force_rotate_moa and force_rotate_moa not in recent_moas:
        recent_moas.append(force_rotate_moa)

    catalog = db.execute("SELECT * FROM pesticide_catalog WHERE enabled=1").fetchall()
    scored = []
    for item in catalog:
        crops = json.loads(item["target_crops"] or "[]")
        labels = json.loads(item["target_labels"] or "[]")
        label_match = target in labels
        crop_match = (not crop) or (crop in crops)
        if not label_match:
            continue
        eff_score, has_history = _smoothed_efficacy(item)
        rotated_penalty = 0.25 if item["moa_group"] in recent_moas else 0.0
        # For severe outbreaks (level 3-4), favor multi-MOA compound formulations slightly
        severity_bonus = 0.05 if (level >= 3 and "+" in item["moa_group"]) else 0.0
        crop_bonus = 0.05 if crop_match else -0.10
        final_score = round(eff_score + severity_bonus + crop_bonus - rotated_penalty, 4)
        scored.append(
            {
                "row": item,
                "final_score": final_score,
                "eff_score": eff_score,
                "has_history": has_history,
                "rotated_away": rotated_penalty > 0,
            }
        )

    # Fallback to broad-spectrum candidate if custom registered disease label isn't in default list
    if not scored and catalog:
        fallback = catalog[1] if len(catalog) > 1 else catalog[0]
        eff_score, has_history = _smoothed_efficacy(fallback)
        scored.append(
            {
                "row": fallback,
                "final_score": eff_score,
                "eff_score": eff_score,
                "has_history": has_history,
                "rotated_away": False,
            }
        )

    if not scored:
        raise ValueError("药剂知识库为空，请先配置药剂信息")

    scored.sort(key=lambda x: x["final_score"], reverse=True)
    best = scored[0]
    chosen = best["row"]
    dosage_map = json.loads(chosen["dosage_by_level"] or "{}")
    tier = (
        dosage_map.get(str(level))
        or dosage_map.get("2")
        or {"ml_per_mu": 20.0, "water_l_per_mu": 2.0}
    )

    concentrate_ml = round(float(tier["ml_per_mu"]) * area_mu, 1)
    water_liters = round(float(tier["water_l_per_mu"]) * area_mu, 2)
    ratio_n = max(10, round((water_liters * 1000.0) / max(concentrate_ml, 1.0)))
    dilution_ratio = f"1:{ratio_n}"
    total_liquid = round(water_liters + concentrate_ml / 1000.0, 2)

    notes = [
        f"严重度 {level} 级（{report['grade_label']}，DI={report['disease_index'] or level * 25}） × 作业面积 {area_mu} 亩",
        f"药剂机理 {chosen['moa_group']}，综合历史防效评分 {best['eff_score'] * 100:.1f}%"
        + (
            f"（含 {chosen['efficacy_samples']} 次本系统闭环实测反哺）"
            if best["has_history"]
            else "（先验植保基准）"
        ),
    ]
    if recent_moas:
        if best["rotated_away"]:
            notes.append(
                f"近30天已使用 {', '.join(set(recent_moas))}，暂无其他机理可选，建议人工关注抗药性"
            )
        else:
            notes.append(
                f"近30天本区使用过 {', '.join(set(recent_moas))}，已自动轮换至 {chosen['moa_group']} 延缓抗药性"
            )

    # Soil micronutrient co-application suggestion
    foliar_tips = []
    try:
        zn = float(zone["soil_zn_mgkg"] if zone["soil_zn_mgkg"] is not None else 1.35)
        b_val = float(zone["soil_b_mgkg"] if zone["soil_b_mgkg"] is not None else 0.65)
        fe = float(zone["soil_fe_mgkg"] if zone["soil_fe_mgkg"] is not None else 14.5)
        if zn < 1.0:
            foliar_tips.append(f"螯合锌叶面肥(土壤有效锌 {zn:.2f} mg/kg 偏低)")
        if b_val < 0.5:
            foliar_tips.append(f"流体硼叶面肥(土壤有效硼 {b_val:.2f} mg/kg 偏低)")
        if fe < 4.5:
            foliar_tips.append(f"螯合铁叶面肥(土壤有效铁 {fe:.1f} mg/kg 偏低)")
        if foliar_tips:
            notes.append(
                f"土壤微肥协同建议（{zone['soil_type']}）：喷药时可配伍 {' + '.join(foliar_tips)}，提升抗逆恢复力"
            )
    except (KeyError, IndexError, TypeError, ValueError):
        pass

    basis = {
        "primary_target": target,
        "severity_level": level,
        "disease_index": report["disease_index"],
        "pesticide_name": chosen["name"],
        "active_ingredient": chosen["active_ingredient"],
        "moa_group": chosen["moa_group"],
        "ml_per_mu": tier["ml_per_mu"],
        "water_l_per_mu": tier["water_l_per_mu"],
        "safety_interval_days": chosen["safety_interval_days"],
        "max_temp_c": chosen["max_temp_c"],
        "recent_moas_avoided": recent_moas,
        "alternatives": [
            {
                "pesticide_id": s["row"]["id"],
                "name": s["row"]["name"],
                "moa_group": s["row"]["moa_group"],
                "score": s["final_score"],
            }
            for s in scored[:3]
        ],
        "notes": notes,
        "disclaimer": "智能配比建议须经植保人员审核签发后方可下发自动配药系统。",
    }

    cur = db.execute(
        """INSERT INTO prescriptions
        (zone_id, severity_report_id, pesticide_id, severity_level, area_mu,
         concentrate_ml, water_liters, dilution_ratio, total_liquid_liters,
         decision_basis, approval_status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
        (
            zone["id"],
            report["id"],
            chosen["id"],
            level,
            area_mu,
            concentrate_ml,
            water_liters,
            dilution_ratio,
            total_liquid,
            json.dumps(basis, ensure_ascii=False),
            now_iso(),
        ),
    )
    return db.execute("SELECT * FROM prescriptions WHERE id=?", (cur.lastrowid,)).fetchone()


def approve_prescription(db, prescription_id, username):
    row = db.execute("SELECT * FROM prescriptions WHERE id=?", (prescription_id,)).fetchone()
    if not row:
        raise ValueError("配药处方不存在")
    if row["approval_status"] == "approved":
        return row
    db.execute(
        "UPDATE prescriptions SET approval_status='approved', approved_by=?, approved_at=? WHERE id=?",
        (username, now_iso(), prescription_id),
    )
    return db.execute("SELECT * FROM prescriptions WHERE id=?", (prescription_id,)).fetchone()
