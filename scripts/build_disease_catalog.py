"""从同一档案字典生成静态兼容快照与可查阅文档。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from fieldguardian.app.catalog import CROPS, calendar_records  # noqa: E402
from fieldguardian.app.disease_atlas import (  # noqa: E402
    ATLAS_REVISION,
    HEALTHY_PROFILES,
    MONTHLY_AUDIT_LOG,
    OFFICIAL_CALENDAR_EVENTS,
    OFFICIAL_REFERENCES,
)
from fieldguardian.app.disease_profiles import CATALOG_VERSION, COMPILED_AT, HEALTHY_COUNTS  # noqa: E402


def build():
    records = calendar_records()
    atlas_img_manifest = ROOT / "static" / "disease-atlas" / "manifest.json"
    atlas_images = (
        json.loads(atlas_img_manifest.read_text(encoding="utf-8")).get("images", [])
        if atlas_img_manifest.is_file()
        else []
    )
    payload = {
        "schema_version": 2,
        "version": CATALOG_VERSION,
        "atlas_revision": ATLAS_REVISION,
        "compiled_at": COMPILED_AT,
        "healthy_counts": HEALTHY_COUNTS,
        "healthy_profiles": HEALTHY_PROFILES,
        "records": records,
        "official_references": OFFICIAL_REFERENCES,
        "calendar_events": OFFICIAL_CALENDAR_EVENTS,
        "monthly_audit_log": MONTHLY_AUDIT_LOG,
        "verified_images": atlas_images,
    }
    (ROOT / "static" / "disease-catalog.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# 农田卫士 · 数据集病害档案", "", f"资料版本：{CATALOG_VERSION}。整理日期：{COMPILED_AT}。", "",
             "数据集17类病害、3个健康类别，共14,971张图片。病害12,620张、健康2,351张。图片文件数未去重，不等于独立植株数或训练合格样本数；无独立虫害类别。", "",
             "## 分类清单", "", "| 作物 | 原始病害标签 | 图片数 |", "| --- | --- | ---: |"]
    for crop, definition in CROPS.items():
        for record in records:
            if record['crop'] == crop:
                lines.append(f"| {definition['name']} | {record['label']} | {record['profile']['sample_count']:,} |")
        lines.append(f"| {definition['name']} | 健康（非病害） | {HEALTHY_COUNTS[crop]:,} |")
    lines += ["", "## 资料边界与更正", "",
              "用户整理稿按每个病害保留参考标题与时间线索，没有原文链接的条目不记为已核对来源。生育期观察建议不生成河南月份规则。已核实的日历时间仍为郑州2026年条锈病、白粉病、叶锈病三项历史预报，不外推到全省或次年。", "",
              "- 北方叶枯病（NLB）参考名为玉米大斑病，不能改成小斑病、灰斑病、炭疽病。", "- Yellow M不能直接等同SMV，不自动套用种子/蚜虫传播和花叶病流行区结论。", "- Bacterial Pustule候选为细菌性脓疱病，不套用另一病名Bacterial blight的整套症状和偏凉湿条件。", "- 黑穗病亚型未确认；散黑穗与腥黑穗的侵染时段不合并成“播种期”。", "- 水渍状、有无菌液、触摸粉末和气味均不是单独确诊标准；SDS要补根茎及髓部鉴别。", "",
              "国外原文只支持一般症状参考，不能用于河南月份、概率、温度报警阈值或用药比例。原始训练标签及类别数不变。", ""]
    for crop, definition in CROPS.items():
        lines += [f"## {definition['name']}", ""]
        for record in records:
            if record['crop'] != crop:
                continue
            p = record['profile']
            lines += [f"### {record['label']}（{p['sample_count']:,}张）", "", f"参考名称：{p['reference_name']}。", "", p['mapping_note'], "",
                      f"**观察部位**：{p['parts']}。", "", "**症状档案**：", ""]
            lines.extend(f"- {symptom}" for symptom in p['symptoms'])
            lines += ["", f"**易混淆情况**：{p['lookalikes']}", "", f"**补拍要点**：{p['capture_tip']}", "",
                      f"**观察阶段（不作河南日期规则）**：{p['observation_stage']}", "", "**症状参考来源**：", ""]
            for source in p['sources']:
                lines.append(f"- [{source['title']}]({source['url']}) — {source['publisher']}。{source['verification']}。")
            lines += ["", f"**河南时间资料**：{p['henan_time']['summary']}", ""]
            if record['source']:
                s = record['source']
                lines += [f"已核实历史来源：[{s['title']}]({s['url']})，发布{s['published_at']}。仅{record['region']}{record['valid_year']}年，发生盛期{record['window']}。", ""]
            lines += [f"**用户提供线索（未作来源核验）**：{'；'.join(p['submission']['source_titles'])}。", "",
                      f"用户时间线索：{p['henan_time']['submitted_claim']}。未录入日历规则。", ""]
    (ROOT / "docs" / "disease-catalog.md").write_text("\n".join(lines), encoding="utf-8")
    sys.stdout.write(
        f"Generated {len(records)} disease profiles, snapshot version {CATALOG_VERSION}.\n"
    )


if __name__ == '__main__':
    build()
