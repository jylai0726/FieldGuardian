"""Enterprise Standard A4 PDF Prescription & Field Diagnosis Report Generator (ReportLab + Chinese TTF + QR)."""

from __future__ import annotations

import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import Blueprint, Response, abort, current_app, request
from PIL import Image as PILImage
from PIL import ImageDraw, ImageOps
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image as RLImage
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from fieldguardian.app.audit import record_audit
from fieldguardian.app.db import get_db

TZ = timezone(timedelta(hours=8))
_FONTS_READY = False
_FONT_REGULAR = "STSong-Light"
_FONT_BOLD = "STSong-Light"


def _ensure_chinese_fonts() -> tuple[str, str]:
    global _FONTS_READY, _FONT_REGULAR, _FONT_BOLD
    if _FONTS_READY:
        return _FONT_REGULAR, _FONT_BOLD

    win_fonts = Path(r"C:\Windows\Fonts")
    candidates = [
        (win_fonts / "Deng.ttf", win_fonts / "Dengb.ttf", None),
        (win_fonts / "msyh.ttc", win_fonts / "msyhbd.ttc", 0),
        (win_fonts / "simhei.ttf", win_fonts / "simhei.ttf", None),
    ]
    for reg_path, bold_path, sub_idx in candidates:
        if reg_path.is_file():
            try:
                if sub_idx is not None:
                    pdfmetrics.registerFont(TTFont("FG_CN", str(reg_path), subfontIndex=sub_idx))
                    b_path = bold_path if bold_path.is_file() else reg_path
                    pdfmetrics.registerFont(TTFont("FG_CN_B", str(b_path), subfontIndex=sub_idx))
                else:
                    pdfmetrics.registerFont(TTFont("FG_CN", str(reg_path)))
                    b_path = bold_path if bold_path.is_file() else reg_path
                    pdfmetrics.registerFont(TTFont("FG_CN_B", str(b_path)))
                _FONT_REGULAR, _FONT_BOLD = "FG_CN", "FG_CN_B"
                _FONTS_READY = True
                return _FONT_REGULAR, _FONT_BOLD
            except Exception:
                continue

    try:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        _FONT_REGULAR = _FONT_BOLD = "STSong-Light"
    except Exception:
        _FONT_REGULAR = _FONT_BOLD = "Helvetica"
    _FONTS_READY = True
    return _FONT_REGULAR, _FONT_BOLD


def _make_qr_image_stream(payload: str) -> io.BytesIO | None:
    try:
        vendor = Path(__file__).resolve().parents[3] / ".vendor"
        if vendor.is_dir() and str(vendor) not in sys.path:
            sys.path.insert(0, str(vendor))
        import qrcode

        qr = qrcode.QRCode(border=1, box_size=5)
        qr.add_data(payload)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#0f172a", back_color="white").convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        return buf
    except Exception:
        return None


def _annotated_photo_stream(photo_path: Path, detections: list[dict]) -> io.BytesIO | None:
    if not photo_path.is_file():
        return None
    try:
        with PILImage.open(photo_path) as raw:
            im = ImageOps.exif_transpose(raw).convert("RGB")
            im.thumbnail((900, 560))
            w, h = im.size
            draw = ImageDraw.Draw(im)
            for det in detections[:10]:
                box = det.get("bbox")
                if not box or len(box) != 4:
                    continue
                x1, y1 = int(box[0] * w), int(box[1] * h)
                x2, y2 = int(box[2] * w), int(box[3] * h)
                draw.rectangle([x1, y1, x2, y2], outline=(239, 68, 68), width=3)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=86)
            buf.seek(0)
            return buf
    except Exception:
        return None


def _esc(val) -> str:
    return (
        str(val if val is not None else "-")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _build_agent_pdf_summary(
    db, rx: dict, explicit_summary: str | None = None
) -> dict[str, object]:
    """Build structured AI agronomy copilot summary & safety checklist for embedding in A4 PDF reports."""
    zone_id = rx.get("zone_id")
    zone_name = rx.get("zone_name") or zone_id or "-"
    target = rx.get("primary_target") or "病虫害"
    sev_lvl = int(rx.get("severity_level") or 0)
    di_val = float(rx.get("disease_index") or 0.0)

    bullets: list[str] = []
    # Latest sensor weather / safety window check
    reading = db.execute(
        "SELECT air_temp_c, air_humidity_pct, wind_speed_ms, wind_gust_ms, rainfall_mm, recorded_at FROM sensor_readings WHERE zone_id=? ORDER BY id DESC LIMIT 1",
        (zone_id,),
    ).fetchone()
    if reading:
        wind = float(reading["wind_speed_ms"] or 0.0)
        rain = float(reading["rainfall_mm"] or 0.0)
        temp = float(reading["air_temp_c"] or 0.0)
        if wind > 5.0 or rain > 0.15 or temp > 32.0:
            bullets.append(
                f"气象安全拦截提示：当前监测区实测风速 {wind:.1f} m/s、降雨 {rain:.1f} mm、气温 {temp:.1f}℃，存在超限风险，建议待低风无雨窗口再执行无人机喷洒。"
            )
        else:
            bullets.append(
                f"气象适飞校核：最新传感风速 {wind:.1f} m/s、降雨 {rain:.1f} mm、气温 {temp:.1f}℃，满足植保无人机低空雾化喷洒物理安全窗口。"
            )

    # Disease severity & MoA rotation guidance
    if sev_lvl >= 3:
        bullets.append(
            f"病情处置优先级：{zone_name} 检出 {target}（{sev_lvl} 级 · DI {di_val:.1f}），属高风险扩散阶段，建议优先完成 {rx.get('pesticide_name') or '合规药剂'}（MoA {rx.get('moa_group') or '-'}）精准施药，并于 T+24h 与 T+7d 闭环复检。"
        )
    elif sev_lvl >= 1:
        bullets.append(
            f"病情精准控害：{zone_name} 当前 {target}（{sev_lvl} 级 · DI {di_val:.1f}），建议按处方稀释比 {rx.get('dilution_ratio') or '-'} 实施变量控害，并在下轮轮换不同 MoA 机理药剂延缓抗性。"
        )
    else:
        bullets.append(
            "当前地块处于 0 级健康或极低风险状态，禁止预防性盲目施药，保持常规巡检即可。"
        )

    # Pull latest AI Copilot session insight if present and no explicit override given
    copilot_note = (explicit_summary or "").strip()
    if not copilot_note:
        try:
            row_msg = db.execute(
                """SELECT content, created_at FROM agent_messages
                   WHERE role='assistant' AND (content LIKE ? OR content LIKE ?)
                   ORDER BY id DESC LIMIT 1""",
                (f"%{zone_name}%", f"%{target}%"),
            ).fetchone()
            if row_msg and row_msg["content"]:
                cleaned = " ".join(
                    ln.strip().lstrip("#-*0123456789. ").replace("**", "").replace("`", "")
                    for ln in str(row_msg["content"]).splitlines()
                    if ln.strip()
                )
                copilot_note = cleaned[:260] + ("…" if len(cleaned) > 260 else "")
        except Exception:
            copilot_note = ""

    return {
        "bullets": bullets,
        "copilot_note": copilot_note,
        "generated_at": datetime.now(TZ).strftime("%Y-%m-%d %H:%M"),
    }


def generate_prescription_pdf(
    db,
    rx_id: int,
    upload_dir: Path,
    *,
    agent_summary: str | None = None,
    include_agent_summary: bool = True,
) -> tuple[bytes, str]:
    """Generate a standardized A4 PDF agronomic diagnosis & prescription work order."""
    row = db.execute(
        """SELECT pr.*,
                  z.name AS zone_name, z.region AS zone_region, z.crop AS zone_crop,
                  z.growth_stage, z.latitude, z.longitude,
                  z.soil_type, z.soil_ph, z.soil_n_mgkg, z.soil_zn_mgkg, z.soil_b_mgkg, z.soil_fe_mgkg,
                  c.name AS pesticide_name, c.moa_group, c.base_efficacy_score,
                  c.measured_efficacy_score, c.efficacy_samples,
                  s.task_id, s.primary_target, s.disease_index, s.grade_label,
                  s.lesion_area_ratio, s.detection_count, s.overlay_json,
                  t.name AS task_name
           FROM prescriptions pr
           JOIN sensor_zones z ON z.id = pr.zone_id
           JOIN pesticide_catalog c ON c.id = pr.pesticide_id
           JOIN severity_reports s ON s.id = pr.severity_report_id
           LEFT JOIN tasks t ON t.id = s.task_id
           WHERE pr.id = ?""",
        (rx_id,),
    ).fetchone()
    if not row:
        raise KeyError("处方单不存在")

    rx = dict(row)
    basis = {}
    try:
        basis = json.loads(rx.get("decision_basis") or "{}")
    except Exception:
        basis = {}
    notes = basis.get("notes") or []

    # Locate representative field image + lesion boxes from the associated task
    photo_stream = None
    if rx.get("task_id"):
        p_row = db.execute(
            """SELECT p.storage_key, sr.overlay_json
               FROM photos p
               LEFT JOIN severity_reports sr ON sr.photo_id = p.id
               WHERE p.task_id = ? AND p.upload_status = 'success' AND p.deleted_at IS NULL
               ORDER BY p.id DESC LIMIT 1""",
            (rx["task_id"],),
        ).fetchone()
        if p_row and p_row["storage_key"]:
            dets = []
            try:
                dets = (json.loads(p_row["overlay_json"] or "{}")).get("detections") or []
            except Exception:
                dets = []
            photo_stream = _annotated_photo_stream(upload_dir / p_row["storage_key"], dets)

    font_reg, font_bold = _ensure_chinese_fonts()
    styles = getSampleStyleSheet()
    s_title = ParagraphStyle(
        "FGTitle",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=17,
        leading=22,
        textColor=colors.HexColor("#0f172a"),
    )
    s_sub = ParagraphStyle(
        "FGSub",
        parent=styles["Normal"],
        fontName=font_reg,
        fontSize=9.5,
        leading=14,
        textColor=colors.HexColor("#475569"),
    )
    s_h2 = ParagraphStyle(
        "FGH2",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=11.5,
        leading=16,
        textColor=colors.HexColor("#1e293b"),
        spaceBefore=8,
        spaceAfter=4,
    )
    s_body = ParagraphStyle(
        "FGBody",
        parent=styles["Normal"],
        fontName=font_reg,
        fontSize=9.2,
        leading=14,
        textColor=colors.HexColor("#1e293b"),
    )
    s_small = ParagraphStyle(
        "FGSmall",
        parent=styles["Normal"],
        fontName=font_reg,
        fontSize=8,
        leading=12,
        textColor=colors.HexColor("#64748b"),
    )

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"农田卫士植保处方单 #{rx_id}",
        author="FieldGuardian Enterprise",
    )

    doc_no = f"FG-RX-{datetime.now(TZ):%Y%m%d}-{rx_id:04d}"
    status_cn = (
        "已签发（可执行配药）" if rx.get("approval_status") == "approved" else "待农艺师审核签发"
    )
    crop_map = {"wheat": "小麦", "corn": "玉米", "soybean": "大豆"}
    crop_cn = crop_map.get(rx.get("zone_crop"), rx.get("zone_crop") or "-")

    story = []
    # Banner
    story.append(Paragraph("农田卫士 · 智慧植保诊断与精准配药处方单", s_title))
    story.append(
        Paragraph(
            f"单据编号：<b>{_esc(doc_no)}</b> &nbsp;|&nbsp; 签发状态：<b>{_esc(status_cn)}</b> &nbsp;|&nbsp; 生成时间：{_esc(rx.get('created_at'))}",
            s_sub,
        )
    )
    story.append(Spacer(1, 4 * mm))

    def _grid_table(rows, col_widths):
        t = Table(rows, colWidths=col_widths)
        t.setStyle(
            TableStyle(
                [
                    ("FONTNAME", (0, 0), (-1, -1), font_reg),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                    ("FONTNAME", (0, 0), (-1, 0), font_bold),
                    ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#0f172a")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        return t

    # Section 1: Zone & Soil Context
    story.append(Paragraph("一、监测区域与农田环境概况", s_h2))
    zone_rows = [
        ["监测区域", "地区与坐标 (WGS84)", "作物 / 生育期", "作业面积"],
        [
            Paragraph(_esc(rx.get("zone_name")), s_body),
            Paragraph(
                f"{_esc(rx.get('zone_region'))}<br/>({rx.get('latitude')}, {rx.get('longitude')})",
                s_body,
            ),
            Paragraph(f"{_esc(crop_cn)} / {_esc(rx.get('growth_stage'))}", s_body),
            Paragraph(f"{rx.get('area_mu')} 亩", s_body),
        ],
        ["土壤种类 / pH", "速效氮 N (mg/kg)", "有效锌 Zn / 硼 B (mg/kg)", "有效铁 Fe (mg/kg)"],
        [
            Paragraph(f"{_esc(rx.get('soil_type'))} (pH {rx.get('soil_ph')})", s_body),
            Paragraph(f"{rx.get('soil_n_mgkg')}", s_body),
            Paragraph(f"Zn {rx.get('soil_zn_mgkg')} / B {rx.get('soil_b_mgkg')}", s_body),
            Paragraph(f"{rx.get('soil_fe_mgkg')}", s_body),
        ],
    ]
    story.append(_grid_table(zone_rows, [46 * mm, 52 * mm, 44 * mm, 36 * mm]))
    story.append(Spacer(1, 3 * mm))

    # Section 2: AI Diagnosis & Severity DI
    story.append(Paragraph("二、AI 病虫害识别与病情指数 (DI) 分级", s_h2))
    area_pct = f"{float(rx.get('lesion_area_ratio') or 0) * 100:.1f}%"
    diag_rows = [
        ["关联任务", "主导病虫害", "综合严重度", "批次病情指数 DI", "病斑占比 / 检出数"],
        [
            Paragraph(_esc(rx.get("task_name") or f"任务 #{rx.get('task_id')}"), s_body),
            Paragraph(f"<b>{_esc(rx.get('primary_target'))}</b>", s_body),
            Paragraph(
                f"<b>{rx.get('severity_level')} 级 · {_esc(rx.get('grade_label'))}</b>", s_body
            ),
            Paragraph(f"<b>{float(rx.get('disease_index') or 0):.1f}</b>", s_body),
            Paragraph(f"{area_pct} / {rx.get('detection_count') or 0} 处", s_body),
        ],
    ]
    story.append(_grid_table(diag_rows, [52 * mm, 32 * mm, 32 * mm, 28 * mm, 34 * mm]))

    # Optional Section 3: Annotated Field Image
    if photo_stream is not None:
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("三、代表性田间影像与病斑定位快照", s_h2))
        rl_img = RLImage(photo_stream, width=96 * mm, height=60 * mm, kind="proportional")
        story.append(rl_img)

    # Section 4: Smart Prescription & Resistance Rotation
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph("四、精准配药方案与抗药性轮换依据", s_h2))
    eff_val = rx.get("measured_efficacy_score")
    eff_txt = (
        f"闭环实测 {float(eff_val) * 100:.1f}% ({rx.get('efficacy_samples') or 0}次)"
        if eff_val is not None
        else f"基准防效 {float(rx.get('base_efficacy_score') or 0) * 100:.0f}%"
    )
    rx_rows = [
        ["推荐药剂", "作用机理 (MOA)", "母液总量", "兑水总量", "稀释倍数 / 总药液"],
        [
            Paragraph(f"<b>{_esc(rx.get('pesticide_name'))}</b>", s_body),
            Paragraph(_esc(rx.get("moa_group")), s_body),
            Paragraph(f"<b>{rx.get('concentrate_ml')} mL</b>", s_body),
            Paragraph(f"<b>{rx.get('water_liters')} L</b>", s_body),
            Paragraph(
                f"{_esc(rx.get('dilution_ratio'))} / {rx.get('total_liquid_liters')} L", s_body
            ),
        ],
    ]
    story.append(_grid_table(rx_rows, [44 * mm, 34 * mm, 28 * mm, 28 * mm, 44 * mm]))
    story.append(Spacer(1, 2 * mm))
    story.append(Paragraph(f"药剂防效参考：{_esc(eff_txt)}", s_body))
    for idx, note in enumerate(notes[:6], start=1):
        story.append(Paragraph(f"  {idx}. {_esc(note)}", s_body))

    # Section 5: AI Agronomy Copilot Synthesis & Safety Review
    if include_agent_summary:
        agent_info = _build_agent_pdf_summary(db, rx, explicit_summary=agent_summary)
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("五、AI 农艺副驾驶综合研判与复检建议", s_h2))
        agent_lines = [
            f"<b>研判引擎</b>：FieldGuardian 双引擎农艺副驾驶（确定性安全红线 + 抗性轮换校核 · {_esc(agent_info['generated_at'])}）"
        ]
        for b in agent_info["bullets"]:
            agent_lines.append(f"• {_esc(b)}")
        if agent_info["copilot_note"]:
            agent_lines.append(f"<b>近期副驾驶会诊摘要</b>：{_esc(agent_info['copilot_note'])}")
        agent_box = Table([[Paragraph("<br/>".join(agent_lines), s_body)]], colWidths=[178 * mm])
        agent_box.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#10b981")),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ecfdf5")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(agent_box)

    # Section 6: Sign-off & 24h Verification QR Code
    story.append(Spacer(1, 5 * mm))
    qr_payload = json.dumps(
        {
            "doc": doc_no,
            "rx_id": rx_id,
            "zone": rx.get("zone_name"),
            "target": rx.get("primary_target"),
            "pesticide": rx.get("pesticide_name"),
            "status": rx.get("approval_status"),
        },
        ensure_ascii=False,
    )
    qr_stream = _make_qr_image_stream(qr_payload)
    sign_left = Paragraph(
        f"<b>签发与作业确认</b><br/>"
        f"审核农艺师：{_esc(rx.get('approved_by') or '________________')}<br/>"
        f"签发时间：{_esc(rx.get('approved_at') or '________________')}<br/>"
        f"配药 / 飞手复核签名：________________<br/>"
        f"24h 复检要求：喷洒完成后系统自动创建 T+24h 复检工单并回写防效台账。",
        s_body,
    )
    sign_right = (
        RLImage(qr_stream, width=28 * mm, height=28 * mm) if qr_stream else Paragraph("QR", s_small)
    )
    sign_table = Table([[sign_left, sign_right]], colWidths=[144 * mm, 34 * mm])
    sign_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (1, 0), (1, 0), "CENTER"),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#94a3b8")),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(sign_table)
    story.append(Spacer(1, 3 * mm))
    story.append(
        Paragraph(
            "安全提示：本处方单由农田卫士系统基于田间影像分析与历史防效台账辅助生成，正式田间施药前须由具备资质的植保人员核对药剂标签安全间隔期、现场风速与当地农业规范。",
            s_small,
        )
    )

    doc.build(story)
    return buf.getvalue(), f"{doc_no}.pdf"


def setup_pdf_reports(app) -> None:
    bp = Blueprint("pdf_reports", __name__)

    @bp.get("/api/prescriptions/<int:rx_id>/report.pdf")
    def prescription_report_pdf(rx_id: int):
        """Export a standardized A4 PDF agronomic diagnosis & prescription work order."""
        db = get_db()
        include_agent = request.args.get("include_agent", "1").strip().lower() not in (
            "0",
            "false",
            "no",
        )
        custom_summary = (request.args.get("agent_summary") or "").strip()[:480] or None
        try:
            pdf_bytes, filename = generate_prescription_pdf(
                db,
                rx_id,
                Path(current_app.config["UPLOAD_DIR"]),
                agent_summary=custom_summary,
                include_agent_summary=include_agent,
            )
        except KeyError:
            abort(404, description="处方单不存在")
        record_audit(
            "prescription.export_pdf",
            "prescription",
            rx_id,
            detail={"filename": filename, "include_agent": include_agent},
        )
        db.commit()
        disp = "attachment" if request.args.get("download") == "1" else "inline"
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={
                "Content-Disposition": f'{disp}; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    app.register_blueprint(bp)
