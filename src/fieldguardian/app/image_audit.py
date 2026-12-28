"""Read image properties into a sidecar; never rewrite original images or labels."""

import io
import json
import sqlite3
import zipfile
from contextlib import ExitStack, closing
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

from fieldguardian.app.dataset import connect_catalog


def build_image_audit(source, catalog, output=None):
    source, catalog = Path(source).resolve(), Path(catalog).resolve()
    output = Path(output).resolve() if output else catalog.with_name("image-audit.sqlite3")
    if output == catalog or output.is_relative_to(source):
        raise ValueError("图片属性索引必须独立于原图和原标签索引")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".build.sqlite3")
    temporary.unlink(missing_ok=True)
    manifest = connect_catalog(catalog)
    if manifest is None:
        raise ValueError("请先建立数据集索引")
    checked_at = datetime.now(UTC).isoformat()
    report = {
        "checked_at": checked_at,
        "total": 0,
        "readable": 0,
        "unreadable": 0,
        "method": "Pillow verify + EXIF orientation; dimensions only, not a sharpness or diagnosis assessment",
    }
    try:
        with closing(sqlite3.connect(temporary)) as audit, ExitStack() as stack:
            audit.execute("""CREATE TABLE images(id TEXT PRIMARY KEY,bytes INTEGER,crc INTEGER,
              width INTEGER,height INTEGER,format TEXT,status TEXT NOT NULL,error TEXT)""")
            audit.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            archives = {}
            for row in manifest.execute(
                "SELECT id,container,member,bytes,crc FROM samples ORDER BY container,member"
            ):
                width = height = image_format = error = None
                try:
                    path = (source / (row["container"] or row["member"])).resolve()
                    if not path.is_relative_to(source):
                        raise ValueError("图片路径超出原始数据目录")
                    if row["bytes"] > 30 * 1024 * 1024:
                        raise ValueError("超过属性扫描单图30MB上限")
                    if row["container"]:
                        if path not in archives:
                            archives[path] = stack.enter_context(zipfile.ZipFile(path))
                        raw = archives[path].read(row["member"])
                    else:
                        raw = path.read_bytes()
                    with Image.open(io.BytesIO(raw)) as image:
                        image.verify()
                    with Image.open(io.BytesIO(raw)) as image:
                        width, height = image.size
                        if image.getexif().get(274) in (5, 6, 7, 8):
                            width, height = height, width
                        image_format = image.format
                    status = "readable"
                except (
                    OSError,
                    ValueError,
                    KeyError,
                    RuntimeError,
                    SyntaxError,
                    zipfile.BadZipFile,
                    Image.DecompressionBombError,
                ) as exc:
                    status, error = "unreadable", type(exc).__name__
                    width = height = image_format = None
                audit.execute(
                    "INSERT INTO images VALUES(?,?,?,?,?,?,?,?)",
                    (
                        row["id"],
                        row["bytes"],
                        row["crc"],
                        width,
                        height,
                        image_format,
                        status,
                        error,
                    ),
                )
                report["total"] += 1
                report[status] += 1
            audit.execute("INSERT INTO metadata VALUES(?,?)", ("report", json.dumps(report)))
            audit.commit()
        temporary.replace(output)
    finally:
        manifest.close()
    return report


def quality_summary(db, catalog, where, params, selected_total):
    path = Path(catalog).resolve().with_name("image-audit.sqlite3")
    if not path.exists():
        return {
            "available": False,
            "reason": "尚未建立图片属性索引",
            "selected_total": selected_total,
        }
    try:
        db.execute("ATTACH DATABASE ? AS image_audit", (path.as_uri() + "?mode=ro",))
        base = (
            " FROM samples s JOIN image_audit.images a ON a.id=s.id "
            "AND a.bytes=s.bytes AND a.crc IS s.crc" + where
        )
        status = {
            r["status"]: r["count"]
            for r in db.execute(
                "SELECT a.status,COUNT(*) count" + base + " GROUP BY a.status", params
            )
        }
        audited = sum(status.values())
        readable_base = base + (" AND " if where else " WHERE ") + "a.status='readable'"
        size_rows = [
            dict(r)
            for r in db.execute(
                "SELECT a.width,a.height,COUNT(*) count,ROUND(AVG(a.bytes)) mean_bytes"
                + readable_base
                + " GROUP BY a.width,a.height ORDER BY count DESC",
                params,
            )
        ]
        buckets = [
            dict(r)
            for r in db.execute(
                """SELECT CASE WHEN a.bytes<102400 THEN '<100KB'
          WHEN a.bytes<512000 THEN '100–500KB' WHEN a.bytes<1048576 THEN '500KB–1MB'
          WHEN a.bytes<5242880 THEN '1–5MB' ELSE '≥5MB' END name, COUNT(*) count"""
                + readable_base
                + " GROUP BY name",
                params,
            )
        ]
        small = db.execute(
            "SELECT COUNT(*)" + readable_base + " AND MIN(a.width,a.height)<224", params
        ).fetchone()[0]
        aspect = [
            dict(r)
            for r in db.execute(
                """SELECT CASE WHEN a.width*1.0/a.height>1.1 THEN '横向'
          WHEN a.width*1.0/a.height<0.9 THEN '纵向' ELSE '近方形' END name,COUNT(*) count"""
                + readable_base
                + " GROUP BY name",
                params,
            )
        ]
        report_row = db.execute(
            "SELECT value FROM image_audit.metadata WHERE key='report'"
        ).fetchone()
        return {
            "available": True,
            "selected_total": selected_total,
            "audited": audited,
            "unscanned": selected_total - audited,
            "readable": status.get("readable", 0),
            "unreadable": status.get("unreadable", 0),
            "small_short_edge": small,
            "dimensions": size_rows,
            "file_sizes": buckets,
            "aspect_ratios": aspect,
            "report": json.loads(report_row[0]) if report_row else {},
        }
    except sqlite3.DatabaseError:
        return {
            "available": False,
            "reason": "图片属性索引不可用，请重新扫描",
            "selected_total": selected_total,
        }
