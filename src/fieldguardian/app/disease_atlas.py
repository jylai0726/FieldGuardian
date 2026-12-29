"""Single-source-of-truth disease atlas, licensed image registry, 12-month matrix calendar & retraction audit (D1-D4)."""

from __future__ import annotations

import contextlib
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fieldguardian.app.catalog import CROPS
from fieldguardian.app.disease_profiles import CATALOG_VERSION, HEALTHY_COUNTS, PROFILES
from fieldguardian.common.paths import resolve_resource_root

logger = logging.getLogger(__name__)
TZ = timezone(timedelta(hours=8))
ATLAS_REVISION = "2026-12-29.2"

# Strict evidence-based metadata per disease/healthy entry (no fabricated pathogens or unverified aliases)
DISEASE_META: dict[tuple[str, str], dict[str, Any]] = {
    ("wheat", "白粉病"): {
        "canonical_name": "小麦白粉病",
        "pathogen_type": "真菌病害（Blumeria graminis）",
        "pathogen_status": "已核对一般参考",
        "mapping_status": "原标签明确对应",
        "aliases": [("小麦白粉病", "confirmed"), ("Powdery mildew", "confirmed")],
        "occurrence_conditions": "一般资料提示密植、偏高氮肥、田间郁蔽及较高湿度条件利于发展；河南本地气象阈值待核实。",
        "authority_control_ref": "郑州市动植物防疫检疫中心 2026-04-17 / 2026-05-12 技术指导提示：穗期结合一喷三防及补防补治，具体药剂与剂量须由当地植保机构或农艺师按登记标签确认。",
        "supported_models": ["wheat_disease_v2", "wheat_lesion_det_v1"],
    },
    ("wheat", "秆锈病"): {
        "canonical_name": "小麦秆锈病",
        "pathogen_type": "真菌病害（Puccinia graminis，生理小种图片不可判定）",
        "pathogen_status": "已核对一般参考",
        "mapping_status": "原标签明确对应",
        "aliases": [
            ("小麦秆锈病", "confirmed"),
            ("Stem rust", "confirmed"),
            ("黑锈病（旧称）", "candidate"),
        ],
        "occurrence_conditions": "一般参考在中后期检查茎秆与叶鞘；河南本地始发与流行气象阈值待补充官方原文。",
        "authority_control_ref": "暂无本轮已核实河南本地专项防治通告；正式防治请遵循当地农业农村部门最新植保指导。",
        "supported_models": ["wheat_disease_v2", "wheat_lesion_det_v1"],
    },
    ("wheat", "黑穗病"): {
        "canonical_name": "小麦黑穗病（原标签未分亚型）",
        "pathogen_type": "真菌病害（散黑穗病 / 腥黑穗病亚型待核实）",
        "pathogen_status": "亚型待核实",
        "mapping_status": "宽泛标签·亚型未确认",
        "aliases": [
            ("Wheat smut", "confirmed"),
            ("散黑穗病（鉴别示例）", "candidate"),
            ("腥黑穗病（鉴别示例）", "candidate"),
        ],
        "occurrence_conditions": "散黑穗病与腥黑穗病侵染时期不同（分别关联开花期与苗期），显症主要在抽穗至成熟期观察。",
        "authority_control_ref": "散黑穗与腥黑穗防控侧重不同（种子来源检查与播前规范处理），具体药剂须确认亚型后按登记标签执行。",
        "supported_models": ["wheat_disease_v2"],
    },
    ("wheat", "黄斑叶枯病"): {
        "canonical_name": "小麦黄斑叶枯病",
        "pathogen_type": "真菌病害（Pyrenophora tritici-repentis）",
        "pathogen_status": "已核对一般参考",
        "mapping_status": "按 tan_spot 文件名对应",
        "aliases": [("Tan spot", "confirmed"), ("黄斑病", "confirmed")],
        "occurrence_conditions": "一般资料提示湿润条件下叶斑易扩展；河南本地发生窗口与流行条件待补充官方原文。",
        "authority_control_ref": "暂无本轮已核实河南本地专项通告；正式防控请结合田间复核与当地植保指导。",
        "supported_models": ["wheat_disease_v2", "wheat_lesion_det_v1"],
    },
    ("wheat", "壳针孢叶枯病"): {
        "canonical_name": "小麦壳针孢叶枯病",
        "pathogen_type": "真菌病害（Zymoseptoria tritici / Septoria tritici）",
        "pathogen_status": "已核对一般参考",
        "mapping_status": "按 septoria 文件名对应",
        "aliases": [
            ("Septoria tritici blotch", "confirmed"),
            ("小麦叶枯病（壳针孢）", "candidate"),
        ],
        "occurrence_conditions": "一般资料提示下部叶至旗叶抽生期间在雨露湿润条件下需关注；河南本地发生期与阈值待核实。",
        "authority_control_ref": "暂无本轮已核实河南本地专项通告；正式防控请遵循当地植保站指导。",
        "supported_models": ["wheat_disease_v2", "wheat_lesion_det_v1"],
    },
    ("wheat", "条锈病"): {
        "canonical_name": "小麦条锈病",
        "pathogen_type": "真菌病害（Puccinia striiformis f. sp. tritici）",
        "pathogen_status": "已核对一般参考",
        "mapping_status": "原标签明确对应",
        "aliases": [
            ("小麦条锈病", "confirmed"),
            ("Stripe rust", "confirmed"),
            ("Yellow rust", "confirmed"),
            ("黄疸病（俗称）", "confirmed"),
        ],
        "occurrence_conditions": "郑州市动植物防疫检疫中心 2026-04-17 通报指出条锈病可随气流由南部向北部麦区扩散，4～5 月降水偏多利于蔓延。",
        "authority_control_ref": "郑州市动植物防疫检疫中心 2026-04-17 公开技术指导：坚持“带药侦察、发现一点控制一片、发现一片防治全田”，具体防治指标与登记药剂请核对原文并由农艺师确认。",
        "supported_models": ["wheat_disease_v2", "wheat_lesion_det_v1"],
    },
    ("wheat", "叶枯病"): {
        "canonical_name": "小麦叶枯病（原标签未明确病原）",
        "pathogen_type": "待核实（宽泛标签，未区分真菌或细菌病原）",
        "pathogen_status": "待核实",
        "mapping_status": "宽泛标签·病原未确认",
        "aliases": [("Leaf blight", "confirmed")],
        "occurrence_conditions": "因原始标签未明确病原类型，不建立统一发生条件或月份规则。",
        "authority_control_ref": "病原未明确前不可直接套用单一杀菌剂或细菌药剂方案，须先人工复核或专业检测确认病原。",
        "supported_models": ["wheat_disease_v2", "wheat_lesion_det_v1"],
    },
    ("wheat", "叶锈病"): {
        "canonical_name": "小麦叶锈病",
        "pathogen_type": "真菌病害（Puccinia triticina）",
        "pathogen_status": "已核对一般参考",
        "mapping_status": "原标签明确对应",
        "aliases": [
            ("小麦叶锈病", "confirmed"),
            ("Leaf rust", "confirmed"),
            ("Brown rust", "confirmed"),
        ],
        "occurrence_conditions": "一般资料在小麦中后期重点观察旗叶及下部叶；2026 年郑州趋势预报重点关注中牟县等区域。",
        "authority_control_ref": "郑州市动植物防疫检疫中心 2026-04-17 / 2026-05-12 技术指导提示穗期结合田间发生情况适时补防，具体方案由农艺师确认。",
        "supported_models": ["wheat_disease_v2", "wheat_lesion_det_v1"],
    },
    ("corn", "北方叶枯病"): {
        "canonical_name": "玉米北方叶枯病（玉米大斑病）",
        "pathogen_type": "真菌病害（Exserohilum turcicum / Setosphaeria turcica）",
        "pathogen_status": "已核对一般参考",
        "mapping_status": "按 NLB 文件名对应玉米大斑病",
        "aliases": [
            ("玉米大斑病", "confirmed"),
            ("Northern corn leaf blight", "confirmed"),
            ("NLB", "confirmed"),
        ],
        "occurrence_conditions": "一般资料提示叶面持续湿润时需加密观察下部至上部叶；河南夏玉米本地月份待官方原文补充。",
        "authority_control_ref": "暂无本轮已核实河南本地专项发生期原文；正式防治请遵循当地植保站指导，注意勿与玉米小斑病混同。",
        "supported_models": ["corn_disease_v2"],
    },
    ("corn", "普通锈病"): {
        "canonical_name": "玉米普通锈病",
        "pathogen_type": "真菌病害（Puccinia sorghi）",
        "pathogen_status": "已核对一般参考",
        "mapping_status": "原标签对应普通锈病（与南方锈病独立）",
        "aliases": [("玉米普通锈病", "confirmed"), ("Common rust of corn", "confirmed")],
        "occurrence_conditions": "一般资料结合品种抗性与田间湿度观察；注意与玉米南方锈病（Puccinia polysora）严格区分，不套用南方锈病预警月份。",
        "authority_control_ref": "郑州市 2026-07-17 / 08-24 文件针对的是玉米南方锈病，不能直接套用于普通锈病；正式防治请先区分锈病种类。",
        "supported_models": ["corn_disease_v2"],
    },
    ("corn", "尾孢叶斑病"): {
        "canonical_name": "玉米尾孢叶斑病（玉米灰斑病）",
        "pathogen_type": "真菌病害（Cercospora zeae-maydis）",
        "pathogen_status": "已核对一般参考",
        "mapping_status": "按 GLSp 文件名对应玉米灰斑病",
        "aliases": [
            ("玉米灰斑病", "confirmed"),
            ("Gray leaf spot", "confirmed"),
            ("GLSp", "confirmed"),
        ],
        "occurrence_conditions": "一般资料可在抽雄前于下部叶显现并随高湿扩展；河南本地发生窗口待官方原文核实。",
        "authority_control_ref": "暂无本轮已核实河南本地专项原文；正式防治请勿与弯孢霉叶斑病、小斑病混淆。",
        "supported_models": ["corn_disease_v2"],
    },
    ("soybean", "耙点病"): {
        "canonical_name": "大豆耙点病（候选：靶斑病）",
        "pathogen_type": "待核实（候选真菌：Corynespora cassiicola）",
        "pathogen_status": "候选待核实",
        "mapping_status": "候选映射·待原标注确认",
        "aliases": [("靶斑病（候选）", "candidate"), ("Target spot（候选）", "candidate")],
        "occurrence_conditions": "候选靶斑病一般资料关注下部冠层及高湿环境；正式映射与河南本地发生期均待核实。",
        "authority_control_ref": "标签映射与本地资料待核实，正式防控请由植保人员田间确诊后制定。",
        "supported_models": ["soybean_disease_v2"],
    },
    ("soybean", "猝死综合征"): {
        "canonical_name": "大豆猝死综合征 (SDS)",
        "pathogen_type": "真菌病害参考（Fusarium virguliforme 等，叶症不能单独确诊）",
        "pathogen_status": "叶症待根茎复核",
        "mapping_status": "按 SDS 文件名对应",
        "aliases": [("Sudden death syndrome", "confirmed"), ("SDS", "confirmed")],
        "occurrence_conditions": "一般资料根部侵染早于显症，开花结荚后叶症明显，须剖茎观察髓部与褐茎腐病鉴别；河南本地流行证据待核。",
        "authority_control_ref": "叶部照片不足以单独作为确诊与施药依据，须结合根茎剖检与当地植保专业意见。",
        "supported_models": ["soybean_disease_v2"],
    },
    ("soybean", "黄化花叶病"): {
        "canonical_name": "大豆黄化花叶病（候选·未确认病毒种类）",
        "pathogen_type": "待核实（Yellow M 候选病毒病，非已确认 SMV）",
        "pathogen_status": "待核实",
        "mapping_status": "候选映射·严禁等同 SMV",
        "aliases": [("Yellow mosaic（候选）", "candidate")],
        "occurrence_conditions": "未确认具体病毒种属前，不套用大豆花叶病毒（SMV）的传播媒介、区域与月份规则。",
        "authority_control_ref": "病原种类未确认前不生成病毒病媒介防治处方，建议补拍新老叶对照并咨询植保专家。",
        "supported_models": ["soybean_disease_v2"],
    },
    ("soybean", "蛙眼病"): {
        "canonical_name": "大豆蛙眼病（大豆灰斑病）",
        "pathogen_type": "真菌病害（Cercospora sojina）",
        "pathogen_status": "已核对一般参考",
        "mapping_status": "按 FLS 文件名对应大豆灰斑病",
        "aliases": [
            ("大豆灰斑病", "confirmed"),
            ("Frogeye leaf spot", "confirmed"),
            ("FLS", "confirmed"),
        ],
        "occurrence_conditions": "一般资料关注新叶显症及花荚期扩展；河南春夏大豆不同播期的准确月份待本地原文核实。",
        "authority_control_ref": "郑州市 2026-08-24 文件仅提及泛称“叶斑病”防治参考，未单列灰斑病实测发生期；正式用药请由农艺师确认。",
        "supported_models": ["soybean_disease_v2"],
    },
    ("soybean", "细菌性斑点病"): {
        "canonical_name": "大豆细菌性斑点病（候选：细菌性脓疱病）",
        "pathogen_type": "待核实（候选细菌：Xanthomonas axonopodis pv. glycines）",
        "pathogen_status": "候选待核实",
        "mapping_status": "候选映射·与 Bacterial blight 区分",
        "aliases": [
            ("细菌性脓疱病（候选）", "candidate"),
            ("Bacterial pustule（候选）", "candidate"),
        ],
        "occurrence_conditions": "候选细菌性脓疱病一般资料偏向温暖湿润条件，不同于 Bacterial blight 的偏凉湿条件；河南本地发生期待核实。",
        "authority_control_ref": "病名与病原尚待核实，勿直接套用其他细菌性叶病方案。",
        "supported_models": ["soybean_disease_v2"],
    },
    ("soybean", "锈病"): {
        "canonical_name": "大豆锈病（病原待核）",
        "pathogen_type": "真菌病害参考（Soybean rust，具体菌种待核）",
        "pathogen_status": "菌种待核实",
        "mapping_status": "原标签保留·菌种待核",
        "aliases": [("Soybean rust", "confirmed")],
        "occurrence_conditions": "一般资料多在开花后从下部叶背观察微小孢子堆；河南本地频度与传播路线待官方原文核实。",
        "authority_control_ref": "暂无本轮已核实河南本地发生原文；正式防控请结合叶背放大复核与当地植保指导。",
        "supported_models": ["soybean_disease_v2"],
    },
}

# 3 healthy controls (explicitly required by D1: 17 diseases + 3 healthy controls)
HEALTHY_PROFILES: dict[str, dict[str, Any]] = {
    "wheat": {
        "canonical_name": "小麦健康对照",
        "reference_name": "Healthy wheat (Triticum aestivum)",
        "affected_parts": "叶片、叶鞘、茎秆与穗部（健康对照）",
        "symptom_summary": "叶色均匀、无霉层、无锈病孢子堆、无坏死枯斑及异常菌瘿，用于与 8 类小麦病害对照排查。",
        "symptoms": [
            "叶片平展均匀呈正常绿色，叶脉清晰，无白色粉状霉层或黄橙/红褐色孢子堆。",
            "茎秆与叶鞘无表皮撕裂型大锈斑，穗部籽粒饱满无黑粉散落或菌瘿替代。",
        ],
        "lookalikes": "注意区分自然衰老黄叶、轻微缺素、灰尘/药液水痕与早期病斑，避免把健康叶片误判为病害。",
        "capture_tip": "在田间巡检时顺带拍摄同地块相邻健康植株整叶与叶背，作为复核时的颜色与长势参照。",
        "observation_stage": "全生育期对照使用；健康类别不建立病害日历发生规则。",
        "supported_models": ["wheat_disease_v2"],
    },
    "corn": {
        "canonical_name": "玉米健康对照",
        "reference_name": "Healthy corn / maize (Zea mays)",
        "affected_parts": "叶片、叶鞘与心叶（健康对照）",
        "symptom_summary": "叶片青绿舒展，无梭形大斑、无受叶脉限制的灰色矩形斑，叶面与叶背无砖红色锈斑孢子堆。",
        "symptoms": [
            "上中下部叶片叶色均匀，叶脉顺直，无灰褐梭形坏死斑或平行边缘矩形叶斑。",
            "叶片正反面无隆起破裂的铁锈色孢子堆。",
        ],
        "lookalikes": "与田间机械刮擦、虫咬、高温卷叶或轻微养分不均区分，拍摄时保留相邻叶片对比。",
        "capture_tip": "自然光下拍完整叶片与植株冠层，避免强逆光造成叶色失真。",
        "observation_stage": "全生育期对照使用；健康类别不建立病害日历发生规则。",
        "supported_models": ["corn_disease_v2"],
    },
    "soybean": {
        "canonical_name": "大豆健康对照",
        "reference_name": "Healthy soybean (Glycine max)",
        "affected_parts": "三出复叶、叶柄与整株（健康对照）",
        "symptom_summary": "三出复叶色泽均匀，无脉间黄化坏死、无同心轮纹或蛙眼状斑点，叶背无微小脓疱或孢子堆。",
        "symptoms": [
            "顶部嫩叶与中下部老叶色泽协调，无黄绿相间花叶斑驳或皱缩。",
            "叶面与叶背均无圆形灰心红边斑点、无穿孔褐斑及微小隆起孢子堆。",
        ],
        "lookalikes": "与缺钾叶缘黄化、药害或轻微虫食区分；对比嫩叶与老叶有助于识别健康对照。",
        "capture_tip": "配对拍摄三出复叶正面、背面及整株，便于与疑似病株同屏对照。",
        "observation_stage": "全生育期对照使用；健康类别不建立病害日历发生规则。",
        "supported_models": ["soybean_disease_v2"],
    },
}

# All 6 official Zhengzhou references re-verified directly from original pages on 2026-12-29!
OFFICIAL_REFERENCES: list[dict[str, Any]] = [
    {
        "ref_id": "zzny-9945581",
        "title": "郑州市2026年小麦中后期主要病虫害发生趋势预测",
        "publisher": "郑州市农业农村局（来源：郑州市动植物防疫检疫中心）",
        "url": "https://zzny.zhengzhou.gov.cn/dwybyf/9945581.jhtml",
        "published_at": "2026-03-17",
        "evidence_excerpt": "小麦条锈病：发生盛期4月下旬至5月中旬；小麦白粉病：偏轻发生、局部中度，发生盛期4月下旬至5月中旬（预计35万亩）；小麦叶锈病：轻发生，重点区域中牟县，发生盛期4月下旬至5月中旬（预计10万亩）。",
        "supported_fields": [
            "wheat:条锈病",
            "wheat:白粉病",
            "wheat:叶锈病",
            "region:郑州",
            "year:2026",
            "event_type:official_forecast",
        ],
        "checked_at": "2026-12-29",
        "review_status": "已核对原文",
        "agronomist_reviewed": 0,
        "reviewer_note": "2026-12-29 重新打开原文核对；3月17日仅为发布日期，预报窗口仅落4—5月，不外推全省或他年。",
    },
    {
        "ref_id": "zzny-10004290",
        "title": "加强小麦条锈病监测 及时防治不容忽视",
        "publisher": "郑州市农业农村局（来源：郑州市动植物防疫检疫中心）",
        "url": "https://zzny.zhengzhou.gov.cn/nysc/10004290.jhtml",
        "published_at": "2026-04-17",
        "evidence_excerpt": "截至目前，小麦条锈病已在我省5市19区县（市）发生，主要分布在南阳、信阳、驻马店、平顶山、许昌，尤其是毗邻我市许昌市襄城县已查到发病中心。",
        "supported_fields": [
            "wheat:条锈病",
            "region:南阳/信阳/驻马店/平顶山/许昌",
            "year:2026",
            "event_type:official_survey",
        ],
        "checked_at": "2026-12-29",
        "review_status": "已核对原文",
        "agronomist_reviewed": 0,
        "reviewer_note": "严格区分省内部分地市与具体市县：该通报仅证明南阳、信阳、驻马店、平顶山、许昌5市发生，不证明郑州市已发生或河南全省全域发生。",
    },
    {
        "ref_id": "zzny-10026977",
        "title": "郑州市动植物防疫检疫中心开展小麦病虫害调查并进行小麦“一喷三防”技术指导",
        "publisher": "郑州市农业农村局（来源：郑州市动植物防疫检疫中心）",
        "url": "https://zzny.zhengzhou.gov.cn/dwybyf/10026977.jhtml",
        "published_at": "2026-04-30",
        "evidence_excerpt": "4月29日，郑州市动植物防疫检疫中心组织技术人员先后到管城区、新密市调查小麦病虫害发生情况……部分田块小麦纹枯病、茎基腐病病株较多，暂未发现小麦条锈病。",
        "supported_fields": [
            "wheat:条锈病",
            "region:郑州（管城区、新密市）",
            "year:2026",
            "survey_result:not_detected",
        ],
        "checked_at": "2026-12-29",
        "review_status": "已核对原文",
        "agronomist_reviewed": 0,
        "reviewer_note": "明确的“调查未发现”记录（仅限2026-04-29管城区、新密市调查范围），与4—5月趋势预报同月并存、互不覆盖。",
    },
    {
        "ref_id": "zzny-10042427",
        "title": "郑州市动植物防疫检疫中心开展小麦穗期病虫害防控技术指导",
        "publisher": "郑州市农业农村局（来源：郑州市动植物防疫检疫中心）",
        "url": "https://zzny.zhengzhou.gov.cn/dwybyf/10042427.jhtml",
        "published_at": "2026-05-12",
        "evidence_excerpt": "5月7日至9日，赴新郑市、新密市、巩义市、荥阳市等县（市）开展小麦穗期病虫害防控技术指导……群防群治区零星发生蚜虫、白粉病、叶锈病、赤霉病。",
        "supported_fields": [
            "wheat:白粉病",
            "wheat:叶锈病",
            "region:郑州（新郑/新密/巩义/荥阳）",
            "year:2026",
            "survey_result:detected",
        ],
        "checked_at": "2026-12-29",
        "review_status": "已核对原文",
        "agronomist_reviewed": 0,
        "reviewer_note": "明确田间调查发现记录（2026-05-07至05-09，4县市群防群治区零星发生白粉病、叶锈病），与9945581的5月预报同月并存。",
    },
    {
        "ref_id": "zzny-10160363",
        "title": "郑州市2026年秋作物主要病虫害发生趋势预报",
        "publisher": "郑州市农业农村局（来源：郑州市动植物防疫检疫中心）",
        "url": "https://zzny.zhengzhou.gov.cn/dwybyf/10160363.jhtml",
        "published_at": "2026-07-17",
        "evidence_excerpt": "预计玉米南方锈病有中度以上发生流行风险，发生盛期8月下旬至9月中旬（信阳光山县7月2日发现病叶）；弯孢霉叶斑病、玉米小斑病、褐斑病、穗腐病偏轻发生、局部中度。",
        "supported_fields": ["candidate_out_of_model_scope:corn_southern_rust"],
        "checked_at": "2026-12-29",
        "review_status": "已核对原文·不入模型17类日历",
        "agronomist_reviewed": 0,
        "reviewer_note": "关键边界：原文预报的是“玉米南方锈病”及小斑病/弯孢霉叶斑病，与本系统模型标签“玉米普通锈病 / 北方叶枯病（大斑病）/ 尾孢叶斑病（灰斑病）”不同，严禁跨病种挂接！",
    },
    {
        "ref_id": "zzny-10214592",
        "title": "秋作物后期病虫害科学防控安全用药技术措施",
        "publisher": "郑州市农业农村局（来源：郑州市动植物防疫检疫中心）",
        "url": "https://zzny.zhengzhou.gov.cn/dwybyf/10214592.jhtml",
        "published_at": "2026-08-24",
        "evidence_excerpt": "8月下旬至9月中旬是玉米南方锈病和穗期害虫防控关键期；大豆后期重点防治甜菜夜蛾、豆荚螟及叶斑病、霜霉病、根腐病等。",
        "supported_fields": ["control_guidance_only"],
        "checked_at": "2026-12-29",
        "review_status": "已核对原文·仅作防控参考",
        "agronomist_reviewed": 0,
        "reviewer_note": "区分防控关键期与实测发生期：本文为防控技术措施，玉米仅涉及南方锈病等、大豆仅泛称叶斑病，不转为17类模型的实测发生事件。",
    },
]

# Verified calendar events strictly backed by the 4 directly matched official texts above
OFFICIAL_CALENDAR_EVENTS: list[dict[str, Any]] = [
    {
        "event_id": "evt-zz-2026-fc-wheat-stripe-rust",
        "disease_id": "wheat:条锈病",
        "region_scope": "郑州",
        "matched_regions": ["郑州"],
        "year": 2026,
        "event_type": "official_forecast",
        "survey_result": None,
        "start_date": "2026-04-21",
        "end_date": "2026-05-20",
        "months": [4, 5],
        "original_time_expr": "4月下旬至5月中旬（旬检索边界，非逐日预报）",
        "time_granularity": "dekad_range",
        "published_at": "2026-03-17",
        "reference_id": "zzny-9945581",
        "summary": "郑州市2026年小麦中后期趋势预测：若春季中后期气象条件适宜，条锈病在我市有发生流行风险，发生盛期4月下旬至5月中旬。",
    },
    {
        "event_id": "evt-zz-2026-fc-wheat-powdery-mildew",
        "disease_id": "wheat:白粉病",
        "region_scope": "郑州",
        "matched_regions": ["郑州"],
        "year": 2026,
        "event_type": "official_forecast",
        "survey_result": None,
        "start_date": "2026-04-21",
        "end_date": "2026-05-20",
        "months": [4, 5],
        "original_time_expr": "4月下旬至5月中旬（旬检索边界，非逐日预报）",
        "time_granularity": "dekad_range",
        "published_at": "2026-03-17",
        "reference_id": "zzny-9945581",
        "summary": "郑州市2026年趋势预测：小麦白粉病偏轻发生、局部中度（重点水肥好、密度大田块），发生盛期4月下旬至5月中旬，预计35万亩。",
    },
    {
        "event_id": "evt-zz-2026-fc-wheat-leaf-rust",
        "disease_id": "wheat:叶锈病",
        "region_scope": "郑州（重点：中牟县）",
        "matched_regions": ["郑州"],
        "year": 2026,
        "event_type": "official_forecast",
        "survey_result": None,
        "start_date": "2026-04-21",
        "end_date": "2026-05-20",
        "months": [4, 5],
        "original_time_expr": "4月下旬至5月中旬（旬检索边界，非逐日预报）",
        "time_granularity": "dekad_range",
        "published_at": "2026-03-17",
        "reference_id": "zzny-9945581",
        "summary": "郑州市2026年趋势预测：小麦叶锈病轻发生，重点发生区域为中牟县，发生盛期4月下旬至5月中旬，预计10万亩。",
    },
    {
        "event_id": "evt-hn-2026-sv-wheat-stripe-rust-5cities",
        "disease_id": "wheat:条锈病",
        "region_scope": "河南部分地市（南阳、信阳、驻马店、平顶山、许昌；含许昌襄城县发病中心）",
        "matched_regions": ["南阳", "信阳", "驻马店", "平顶山", "许昌"],
        "year": 2026,
        "event_type": "official_survey",
        "survey_result": "detected",
        "start_date": "2026-04-17",
        "end_date": "2026-04-17",
        "months": [4],
        "original_time_expr": "截至2026年4月17日通报",
        "time_granularity": "as_of_date",
        "published_at": "2026-04-17",
        "reference_id": "zzny-10004290",
        "summary": "河南省5市19区县（南阳、信阳、驻马店、平顶山、许昌）已发生小麦条锈病，许昌襄城县查到发病中心；该记录不代表郑州市已发生或全省全域发生。",
    },
    {
        "event_id": "evt-zz-2026-sv-wheat-stripe-rust-notdet-0429",
        "disease_id": "wheat:条锈病",
        "region_scope": "郑州（管城区、新密市调查点）",
        "matched_regions": ["郑州"],
        "year": 2026,
        "event_type": "official_survey",
        "survey_result": "not_detected",
        "start_date": "2026-04-29",
        "end_date": "2026-04-29",
        "months": [4],
        "original_time_expr": "2026年4月29日田间调查",
        "time_granularity": "exact_date",
        "published_at": "2026-04-30",
        "reference_id": "zzny-10026977",
        "summary": "4月29日管城区、新密市小麦田间调查：暂未发现小麦条锈病（调查未发现仅代表当次调查点，与4—5月流行风险预报并存，不代表全域零风险）。",
    },
    {
        "event_id": "evt-zz-2026-sv-wheat-powdery-0507",
        "disease_id": "wheat:白粉病",
        "region_scope": "郑州（新郑市、新密市、巩义市、荥阳市群防群治区）",
        "matched_regions": ["郑州"],
        "year": 2026,
        "event_type": "official_survey",
        "survey_result": "detected",
        "start_date": "2026-05-07",
        "end_date": "2026-05-09",
        "months": [5],
        "original_time_expr": "2026年5月7日至9日田间调查",
        "time_granularity": "date_range",
        "published_at": "2026-05-12",
        "reference_id": "zzny-10042427",
        "summary": "5月7日至9日新郑、新密、巩义、荥阳等县市调查：统防统治区防效显著，群防群治区零星发生小麦白粉病。",
    },
    {
        "event_id": "evt-zz-2026-sv-wheat-leaf-rust-0507",
        "disease_id": "wheat:叶锈病",
        "region_scope": "郑州（新郑市、新密市、巩义市、荥阳市群防群治区）",
        "matched_regions": ["郑州"],
        "year": 2026,
        "event_type": "official_survey",
        "survey_result": "detected",
        "start_date": "2026-05-07",
        "end_date": "2026-05-09",
        "months": [5],
        "original_time_expr": "2026年5月7日至9日田间调查",
        "time_granularity": "date_range",
        "published_at": "2026-05-12",
        "reference_id": "zzny-10042427",
        "summary": "5月7日至9日新郑、新密、巩义、荥阳等县市调查：群防群治区零星发生小麦叶锈病。",
    },
]

# Explicit 1-12 month verification audit checklist (D3.2)

# The investigation day and publication date differ. Preserve the survey footprint.
for survey_day, publication, site, article, headline, finding in (
    (
        "2025-03-12",
        "2025-04-23",
        "马蹬镇",
        "202504/t20250423_8728259.htm",
        "小麦重大病虫害发生动态及下阶段趋势预测",
        "马蹬镇单块麦田调查记录了四处小麦条锈病发病中心。",
    ),
    (
        "2026-12-04",
        "2026-12-15",
        "大石桥乡磨峪湾村",
        "202612/t20261215_8890676.htm",
        "冬繁区小麦条锈病见病偏早 各地应尽快加强查治",
        "磨峪湾村两块麦田共记录六个小麦条锈病发病中心。",
    ),
):
    survey_year = int(survey_day[:4])
    ref = f"agri-xichuan-{survey_day}"
    OFFICIAL_REFERENCES.append(
        {
            "ref_id": ref,
            "title": headline,
            "publisher": "中国农业农村信息网 · 病虫害测报处"
            + ("、病虫害防治处" if survey_year == 2025 else ""),
            "url": f"https://www.agri.cn/sc/zxjc/zwbch/{article}",
            "published_at": publication,
            "evidence_excerpt": f"{survey_day} 河南南阳淅川县 · {finding}",
            "supported_fields": [
                "wheat:条锈病",
                "region:南阳",
                f"year:{survey_year}",
                "event_type:official_survey",
            ],
            "checked_at": "2026-12-29",
            "review_status": "已核对原文",
            "agronomist_reviewed": 0,
            "reviewer_note": "仅代表淅川县调查田块，按调查日入历，不按文章发布日期推断其他月份。",
        }
    )
    OFFICIAL_CALENDAR_EVENTS.append(
        {
            "event_id": f"evt-xichuan-{survey_day}",
            "disease_id": "wheat:条锈病",
            "region_scope": f"南阳市淅川县{site}（调查田块）",
            "matched_regions": ["南阳", "淅川"],
            "year": survey_year,
            "event_type": "official_survey",
            "survey_result": "detected",
            "start_date": survey_day,
            "end_date": survey_day,
            "months": [int(survey_day[5:7])],
            "original_time_expr": survey_day,
            "time_granularity": "day",
            "published_at": publication,
            "reference_id": ref,
            "summary": finding,
        }
    )

MONTHLY_AUDIT_LOG: list[dict[str, Any]] = [
    {
        "month": 1,
        "agencies_checked": "郑州市农业农村局（zzny.zhengzhou.gov.cn）、河南省农业农村厅公开检索",
        "verified_events": 0,
        "status": "资料缺口",
        "note": "1月小麦越冬期，本轮未检索到对应17类模型病害的2026年河南官方月度发生或调查原文。",
    },
    {
        "month": 2,
        "agencies_checked": "郑州市农业农村局、河南省农业农村厅公开检索",
        "verified_events": 0,
        "status": "资料缺口",
        "note": "2月冬小麦返青初期，暂无已核实原文的17类病害月度发生事件。",
    },
    {
        "month": 3,
        "agencies_checked": "郑州市农业农村局（9945581.jhtml，2026-03-17发布）",
        "verified_events": 0,
        "status": "仅发布日·无3月发生窗口",
        "note": "3月17日发布小麦中后期趋势预测（条锈/白粉/叶锈盛期均在4月下旬至5月中旬），发布日不计为3月发生事件；文中纹枯病/茎基腐病不在17类模型标签内。",
    },
    {
        "month": 4,
        "agencies_checked": "郑州市农业农村局（9945581 / 10004290 / 10026977）",
        "verified_events": 5,
        "status": "已有已核实预报与调查",
        "note": "郑州条锈/白粉/叶锈4月下旬预报窗口 + 河南5市（南阳/信阳/驻马店/平顶山/许昌）条锈病通报 + 4月29日郑州管城/新密条锈病调查未发现。其余14类病害4月缺口。",
    },
    {
        "month": 5,
        "agencies_checked": "郑州市农业农村局（9945581 / 10042427）",
        "verified_events": 5,
        "status": "已有已核实预报与调查",
        "note": "郑州条锈/白粉/叶锈5月中旬预报窗口 + 5月7—9日郑州4县市白粉病、叶锈病零星发现调查。小麦秆锈/黑穗/黄斑/壳针孢/泛叶枯病5月待补官方原文。",
    },
    {
        "month": 6,
        "agencies_checked": "郑州市农业农村局、河南省农业农村厅公开检索",
        "verified_events": 0,
        "status": "资料缺口",
        "note": "6月小麦收获与夏玉米/夏大豆播种出苗期，暂无已核实17类模型病害官方发生原文。",
    },
    {
        "month": 7,
        "agencies_checked": "郑州市农业农村局（10160363.jhtml，2026-07-17发布）",
        "verified_events": 0,
        "status": "已核对·无匹配模型标签事件",
        "note": "7月17日秋作物趋势预报涉及玉米南方锈病（信阳光山7月2日初见）及小斑/弯孢叶斑，与模型玉米3类（大斑/普通锈/灰斑）及大豆6类均不对应，严禁错配。",
    },
    {
        "month": 8,
        "agencies_checked": "郑州市农业农村局（10160363 / 10214592）",
        "verified_events": 0,
        "status": "已核对·仅防控指导/模型外病种",
        "note": "8月秋作物预报与防控措施针对玉米南方锈病与大豆泛称叶斑病；玉米普通锈/大斑/灰斑与大豆6类精确标签均缺河南本地实测或预报原文。",
    },
    {
        "month": 9,
        "agencies_checked": "郑州市农业农村局（10160363 / 10214592）",
        "verified_events": 0,
        "status": "已核对·仅防控指导/模型外病种",
        "note": "同8月，玉米南方锈病（8月下旬至9月中旬）与模型玉米普通锈病保持独立，不写入9月普通锈病格子。",
    },
    {
        "month": 10,
        "agencies_checked": "郑州市农业农村局、河南省农业农村厅公开检索",
        "verified_events": 0,
        "status": "资料缺口",
        "note": "10月秋收与小麦秋播期，暂无已核实17类模型病害官方月度发生原文。",
    },
    {
        "month": 11,
        "agencies_checked": "郑州市农业农村局、河南省农业农村厅公开检索",
        "verified_events": 0,
        "status": "资料缺口",
        "note": "11月小麦苗期，暂无已核实17类模型病害官方月度发生原文。",
    },
    {
        "month": 12,
        "agencies_checked": "中国农业农村信息网 · 病虫害测报处",
        "verified_events": 1,
        "status": "田间调查",
        "note": "2026年12月4日南阳市淅川县大石桥乡磨峪湾村两块麦田查见条锈病，范围限该次调查。",
    },
]

REGION_OPTIONS = [
    "all",
    "郑州",
    "洛阳",
    "许昌",
    "驻马店",
    "南阳",
    "淅川",
    "信阳",
    "平顶山",
    "周口",
    "商丘",
    "新乡",
]


def _now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _parse_json(raw: Any, fallback: Any) -> Any:
    if raw is None or raw == "":
        return fallback
    if not isinstance(raw, str):
        return raw
    with contextlib.suppress(TypeError, ValueError):
        return json.loads(raw)
    return fallback


def _load_atlas_image_manifest() -> list[dict[str, Any]]:
    path = resolve_resource_root() / "static" / "disease-atlas" / "manifest.json"
    if not path.is_file():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("images", [])
    except (OSError, ValueError) as exc:
        logger.warning("Failed to read disease-atlas manifest: %s", exc)
        return []


def sync_disease_atlas(db) -> dict[str, int]:
    """Idempotently populate disease_profiles, disease_aliases, disease_images, disease_references & disease_calendar_events."""
    stamp = _now_iso()
    profile_count = 0
    image_count = 0
    ref_count = 0
    event_count = 0

    # 1. Upsert official references (preserving any manual retraction state!)
    for ref in OFFICIAL_REFERENCES:
        db.execute(
            """INSERT INTO disease_references
               (ref_id, title, publisher, url, published_at, evidence_excerpt,
                supported_fields_json, checked_at, review_status, agronomist_reviewed,
                reviewer_note, revision, retracted)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
               ON CONFLICT(ref_id) DO UPDATE SET
                 title=excluded.title, publisher=excluded.publisher, url=excluded.url,
                 published_at=excluded.published_at, evidence_excerpt=excluded.evidence_excerpt,
                 supported_fields_json=excluded.supported_fields_json,
                 checked_at=excluded.checked_at, review_status=excluded.review_status,
                 agronomist_reviewed=excluded.agronomist_reviewed,
                 reviewer_note=excluded.reviewer_note, revision=excluded.revision""",
            (
                ref["ref_id"],
                ref["title"],
                ref["publisher"],
                ref["url"],
                ref["published_at"],
                ref["evidence_excerpt"],
                json.dumps(ref["supported_fields"], ensure_ascii=False),
                ref["checked_at"],
                ref["review_status"],
                int(ref.get("agronomist_reviewed", 0)),
                ref.get("reviewer_note", ""),
                ATLAS_REVISION,
            ),
        )
        ref_count += 1

    # Also upsert symptom references from PROFILES into disease_references for unified provenance
    for crop, entries in PROFILES.items():
        for label, item in entries.items():
            for idx, src in enumerate(item.get("sources") or [], 1):
                rid = f"sym-{crop}-{label}-{idx}"
                db.execute(
                    """INSERT INTO disease_references
                       (ref_id, title, publisher, url, published_at, evidence_excerpt,
                        supported_fields_json, checked_at, review_status, agronomist_reviewed,
                        reviewer_note, revision, retracted)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, 0)
                       ON CONFLICT(ref_id) DO UPDATE SET
                         title=excluded.title, publisher=excluded.publisher, url=excluded.url,
                         evidence_excerpt=excluded.evidence_excerpt, checked_at=excluded.checked_at,
                         review_status=excluded.review_status, revision=excluded.revision""",
                    (
                        rid,
                        src["title"],
                        src["publisher"],
                        src["url"],
                        None,
                        src["verification"],
                        json.dumps(
                            [f"{crop}:{label}", "general_symptoms_only"], ensure_ascii=False
                        ),
                        src.get("compiled_at"),
                        "已核对一般症状原文"
                        if "已读取原文" in src["verification"]
                        else "候选资料待核实",
                        "境外资料仅作一般外观与症状观察参考，不支持河南发生月份或发病概率。",
                        ATLAS_REVISION,
                    ),
                )

    # 2. Upsert 17 disease profiles + 3 healthy controls = 20 entries
    verified_event_dids = {e["disease_id"] for e in OFFICIAL_CALENDAR_EVENTS}
    for crop, defn in CROPS.items():
        for label in defn["labels"]:
            did = f"{crop}:{label}"
            if label == "健康":
                hp = HEALTHY_PROFILES[crop]
                db.execute(
                    """INSERT INTO disease_profiles
                       (disease_id, crop, raw_label, canonical_name, reference_name, is_healthy,
                        pathogen_type, pathogen_status, mapping_status, mapping_note,
                        model_supported, supported_model_ids_json, affected_parts, symptom_summary,
                        symptoms_json, occurrence_conditions, lookalikes, capture_tip,
                        observation_stage, authority_control_ref, sample_count,
                        henan_time_status, henan_time_summary, submission_json, data_status, revision)
                       VALUES (?, ?, ?, ?, ?, 1, '非病害（健康对照）', '不适用', '健康对照类',
                               '健康对照用于区分正常叶片与早期病害，不建立病害发生日历。',
                               1, ?, ?, ?, ?, '不适用（健康对照）', ?, ?, ?, '健康植株无需施药防治。',
                               ?, '不适用', '健康类别不建风险或发生月份规则。', '{}', '健康对照', ?)
                       ON CONFLICT(disease_id) DO UPDATE SET
                         canonical_name=excluded.canonical_name, reference_name=excluded.reference_name,
                         supported_model_ids_json=excluded.supported_model_ids_json,
                         affected_parts=excluded.affected_parts, symptom_summary=excluded.symptom_summary,
                         symptoms_json=excluded.symptoms_json, lookalikes=excluded.lookalikes,
                         capture_tip=excluded.capture_tip, observation_stage=excluded.observation_stage,
                         sample_count=excluded.sample_count, revision=excluded.revision""",
                    (
                        did,
                        crop,
                        label,
                        hp["canonical_name"],
                        hp["reference_name"],
                        json.dumps(hp["supported_models"], ensure_ascii=False),
                        hp["affected_parts"],
                        hp["symptom_summary"],
                        json.dumps(hp["symptoms"], ensure_ascii=False),
                        hp["lookalikes"],
                        hp["capture_tip"],
                        hp["observation_stage"],
                        HEALTHY_COUNTS.get(crop),
                        ATLAS_REVISION,
                    ),
                )
                profile_count += 1
                continue

            prof = PROFILES[crop][label]
            meta = DISEASE_META[(crop, label)]
            has_verified_time = did in verified_event_dids
            summary = prof["symptoms"][0] if prof.get("symptoms") else ""
            data_status = (
                "已有已核实地区时间资料" if has_verified_time else "一般症状已核对·河南时间待补充"
            )
            db.execute(
                """INSERT INTO disease_profiles
                   (disease_id, crop, raw_label, canonical_name, reference_name, is_healthy,
                    pathogen_type, pathogen_status, mapping_status, mapping_note,
                    model_supported, supported_model_ids_json, affected_parts, symptom_summary,
                    symptoms_json, occurrence_conditions, lookalikes, capture_tip,
                    observation_stage, authority_control_ref, sample_count,
                    henan_time_status, henan_time_summary, submission_json, data_status, revision)
                   VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(disease_id) DO UPDATE SET
                     canonical_name=excluded.canonical_name, reference_name=excluded.reference_name,
                     pathogen_type=excluded.pathogen_type, pathogen_status=excluded.pathogen_status,
                     mapping_status=excluded.mapping_status, mapping_note=excluded.mapping_note,
                     supported_model_ids_json=excluded.supported_model_ids_json,
                     affected_parts=excluded.affected_parts, symptom_summary=excluded.symptom_summary,
                     symptoms_json=excluded.symptoms_json,
                     occurrence_conditions=excluded.occurrence_conditions,
                     lookalikes=excluded.lookalikes, capture_tip=excluded.capture_tip,
                     observation_stage=excluded.observation_stage,
                     authority_control_ref=excluded.authority_control_ref,
                     sample_count=excluded.sample_count,
                     henan_time_status=excluded.henan_time_status,
                     henan_time_summary=excluded.henan_time_summary,
                     submission_json=excluded.submission_json,
                     data_status=excluded.data_status, revision=excluded.revision""",
                (
                    did,
                    crop,
                    label,
                    meta["canonical_name"],
                    prof["reference_name"],
                    meta["pathogen_type"],
                    meta["pathogen_status"],
                    meta["mapping_status"],
                    prof["mapping_note"],
                    json.dumps(meta["supported_models"], ensure_ascii=False),
                    prof["parts"],
                    summary,
                    json.dumps(prof["symptoms"], ensure_ascii=False),
                    meta["occurrence_conditions"],
                    prof["lookalikes"],
                    prof["capture_tip"],
                    prof["observation_stage"],
                    meta["authority_control_ref"],
                    prof["sample_count"],
                    "已有郑州/河南部分地市2026年原文" if has_verified_time else "待补充资料",
                    prof["henan_time"]["summary"],
                    json.dumps(
                        {
                            "submission": prof.get("submission"),
                            "henan_time": prof.get("henan_time"),
                            "sources": prof.get("sources"),
                        },
                        ensure_ascii=False,
                    ),
                    data_status,
                    ATLAS_REVISION,
                ),
            )
            profile_count += 1

            for idx, (alias_text, alias_type) in enumerate(meta.get("aliases") or [], 1):
                db.execute(
                    """INSERT INTO disease_aliases(id, disease_id, alias_text, alias_type, verification_status)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                         alias_text=excluded.alias_text, alias_type=excluded.alias_type,
                         verification_status=excluded.verification_status""",
                    (
                        f"alias-{crop}-{label}-{idx}",
                        did,
                        alias_text,
                        alias_type,
                        "已确认别名" if alias_type == "confirmed" else "候选名称·待核实",
                    ),
                )

    # 3. Upsert verified CC/PD disease images from static/disease-atlas/manifest.json
    for img in _load_atlas_image_manifest():
        if img.get("license_status") != "verified_redistributable" or not all(
            img.get(field) for field in ("author_or_org", "source_url", "license")
        ):
            db.execute(
                "UPDATE disease_images SET is_published=0 WHERE image_id=?", (img["image_id"],)
            )
            continue
        did = f"{img['crop']}:{img['label']}"
        db.execute(
            """INSERT INTO disease_images
               (image_id, disease_id, body_part, caption, alt_text, image_url, thumb_url,
                width, height, sha256, author_or_org, source_title, source_url,
                license, license_url, license_status, pathology_review_status, is_published, verified_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
               ON CONFLICT(image_id) DO UPDATE SET
                 body_part=excluded.body_part, caption=excluded.caption, alt_text=excluded.alt_text,
                 image_url=excluded.image_url, thumb_url=excluded.thumb_url,
                 width=excluded.width, height=excluded.height, sha256=excluded.sha256,
                 author_or_org=excluded.author_or_org, source_title=excluded.source_title,
                 source_url=excluded.source_url, license=excluded.license,
                 license_url=excluded.license_url, license_status=excluded.license_status,
                 pathology_review_status=excluded.pathology_review_status, verified_at=excluded.verified_at""",
            (
                img["image_id"],
                did,
                img.get("body_part", "叶片"),
                img.get("caption", ""),
                img.get("alt_text", ""),
                img["image_url"],
                img["thumb_url"],
                img.get("width"),
                img.get("height"),
                img.get("sha256", ""),
                img.get("author_or_org", ""),
                img.get("source_title", ""),
                img.get("source_url", ""),
                img.get("license", ""),
                img.get("license_url", ""),
                img["license_status"],
                img.get("pathology_review_status", "taxon_matched_pending_agronomist"),
                img.get("verified_at"),
            ),
        )
        image_count += 1

    # 4. Upsert verified official calendar events (preserving manual retraction flag!)
    for ev in OFFICIAL_CALENDAR_EVENTS:
        db.execute(
            """INSERT INTO disease_calendar_events
               (event_id, disease_id, region_scope, matched_regions_json, year, event_type,
                survey_result, start_date, end_date, months_json, original_time_expr,
                time_granularity, published_at, ingested_at, reference_id, summary,
                is_demo, status, retracted)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'verified', 0)
               ON CONFLICT(event_id) DO UPDATE SET
                 region_scope=excluded.region_scope,
                 matched_regions_json=excluded.matched_regions_json,
                 year=excluded.year, event_type=excluded.event_type,
                 survey_result=excluded.survey_result,
                 start_date=excluded.start_date, end_date=excluded.end_date,
                 months_json=excluded.months_json,
                 original_time_expr=excluded.original_time_expr,
                 time_granularity=excluded.time_granularity,
                 published_at=excluded.published_at, reference_id=excluded.reference_id,
                 summary=excluded.summary""",
            (
                ev["event_id"],
                ev["disease_id"],
                ev["region_scope"],
                json.dumps(ev["matched_regions"], ensure_ascii=False),
                int(ev["year"]),
                ev["event_type"],
                ev.get("survey_result"),
                ev.get("start_date"),
                ev.get("end_date"),
                json.dumps(ev["months"]),
                ev["original_time_expr"],
                ev["time_granularity"],
                ev.get("published_at"),
                stamp,
                ev.get("reference_id"),
                ev["summary"],
            ),
        )
        event_count += 1

    db.commit()
    return {
        "profiles": profile_count,
        "images": image_count,
        "references": ref_count,
        "events": event_count,
    }


def _hydrate_profile(db, row) -> dict[str, Any]:
    d = dict(row)
    d["supported_models"] = _parse_json(d.pop("supported_model_ids_json"), [])
    d["symptoms"] = _parse_json(d.pop("symptoms_json"), [])
    sub_blob = _parse_json(d.pop("submission_json"), {})
    d["submission"] = sub_blob.get("submission")
    d["henan_time_clue"] = sub_blob.get("henan_time")
    d["symptom_sources"] = sub_blob.get("sources") or []
    d["is_healthy"] = bool(d["is_healthy"])
    d["model_supported"] = bool(d["model_supported"])
    d["crop_name"] = CROPS.get(d["crop"], {}).get("name", d["crop"])

    aliases = [
        dict(a)
        for a in db.execute(
            "SELECT id, alias_text, alias_type, verification_status FROM disease_aliases WHERE disease_id=? ORDER BY id",
            (d["disease_id"],),
        ).fetchall()
    ]
    images = [
        dict(im)
        for im in db.execute(
            """SELECT * FROM disease_images
               WHERE disease_id=? AND is_published=1 AND license_status='verified_redistributable'
               ORDER BY image_id""",
            (d["disease_id"],),
        ).fetchall()
    ]
    verified_events = [
        _hydrate_event(ev)
        for ev in db.execute(
            """SELECT e.*, r.title ref_title, r.publisher ref_publisher, r.url ref_url,
                      r.published_at ref_published_at, r.checked_at ref_checked_at,
                      r.review_status ref_review_status, r.agronomist_reviewed ref_agronomist_reviewed,
                      r.evidence_excerpt ref_excerpt
               FROM disease_calendar_events e
               LEFT JOIN disease_references r ON r.ref_id = e.reference_id
               WHERE e.disease_id=? AND e.retracted=0 AND COALESCE(r.retracted, 0)=0
                 AND e.is_demo=0 AND e.status='verified'
               ORDER BY e.year DESC, e.start_date ASC, e.event_id""",
            (d["disease_id"],),
        ).fetchall()
    ]
    d["aliases"] = aliases
    d["images"] = images
    references = sum(im["pathology_review_status"] == "candidate_reference_only" for im in images)
    d["reference_image_count"] = references
    d["verified_image_count"] = len(images) - references
    d["image_gap_target"] = 3
    d["image_gap_missing"] = max(0, 3 - d["verified_image_count"])
    d["image_status_label"] = (
        f"待补实拍图 · 仅有鉴别参考 {references} 张"
        if references and not d["verified_image_count"]
        else f"已核验授权实拍图 {d['verified_image_count']} 张"
        if images
        else "待补实拍图（暂无合规可分发图片）"
    )
    d["time_events"] = verified_events
    d["has_verified_time_evidence"] = len(verified_events) > 0
    return d


def _hydrate_event(row) -> dict[str, Any]:
    e = dict(row)
    e["matched_regions"] = _parse_json(e.pop("matched_regions_json", "[]"), [])
    e["months"] = _parse_json(e.pop("months_json", "[]"), [])
    e["is_demo"] = bool(e.get("is_demo"))
    e["retracted"] = bool(e.get("retracted"))
    return e


def list_disease_atlas(
    db, *, crop: str = "", query: str = "", include_healthy: bool = True
) -> dict[str, Any]:
    """Return full disease atlas (17 diseases + 3 healthy controls) with image coverage & gap stats."""
    clauses = []
    params: list[Any] = []
    if crop:
        clauses.append("crop=?")
        params.append(crop)
    if not include_healthy:
        clauses.append("is_healthy=0")
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = db.execute(
        f"SELECT * FROM disease_profiles{where} ORDER BY is_healthy ASC, CASE crop WHEN 'wheat' THEN 1 WHEN 'corn' THEN 2 WHEN 'soybean' THEN 3 ELSE 4 END, raw_label",
        params,
    ).fetchall()
    items = [_hydrate_profile(db, r) for r in rows]

    q = query.strip().lower()
    if q:
        filtered = []
        for it in items:
            haystack = " ".join(
                [
                    it["raw_label"],
                    it["canonical_name"],
                    it["reference_name"],
                    it["affected_parts"],
                    it["symptom_summary"],
                    it["pathogen_type"],
                    *[a["alias_text"] for a in it["aliases"]],
                    *it["symptoms"],
                ]
            ).lower()
            if q in haystack:
                filtered.append(it)
        items = filtered

    diseases = [x for x in items if not x["is_healthy"]]
    healthy = [x for x in items if x["is_healthy"]]
    image_gaps = [
        {
            "disease_id": x["disease_id"],
            "crop": x["crop"],
            "label": x["raw_label"],
            "is_healthy": x["is_healthy"],
            "verified_images": x["verified_image_count"],
            "target_min": 3,
            "missing": x["image_gap_missing"],
            "reason": (
                "原始标签病原或映射尚待确认，不强制配发未核实病原图片"
                if x["pathogen_status"] in ("待核实", "候选待核实")
                else (
                    "开源图库暂缺合规宿主实拍图，待现场补采"
                    if x["verified_image_count"] == 0
                    else "已有部分开源授权图，继续补充不同部位视角"
                )
            ),
        }
        for x in items
        if x["verified_image_count"] < 3
    ]
    return {
        "revision": ATLAS_REVISION,
        "catalog_version": CATALOG_VERSION,
        "total_diseases": len(diseases),
        "total_healthy": len(healthy),
        "total_reference_images": sum(x["reference_image_count"] for x in items),
        "total_verified_images": sum(x["verified_image_count"] for x in items),
        "diseases": diseases,
        "healthy_controls": healthy,
        "image_gaps": image_gaps,
    }


def get_disease_detail(db, disease_id: str) -> dict[str, Any] | None:
    row = db.execute("SELECT * FROM disease_profiles WHERE disease_id=?", (disease_id,)).fetchone()
    if not row:
        return None
    detail = _hydrate_profile(db, row)
    detail["review_history"] = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM disease_review_history WHERE target_id=? OR target_id IN (SELECT event_id FROM disease_calendar_events WHERE disease_id=?) ORDER BY id DESC LIMIT 30",
            (disease_id, disease_id),
        ).fetchall()
    ]
    return detail


def compare_diseases(db, disease_a: str, disease_b: str) -> dict[str, Any]:
    a = get_disease_detail(db, disease_a)
    b = get_disease_detail(db, disease_b)
    if not a or not b:
        raise ValueError("所选病害不存在，请重新选择对比项")
    return {
        "left": a,
        "right": b,
        "comparison_fields": [
            {
                "label": "规范名称与原标签",
                "left": f"{a['canonical_name']}（原：{a['raw_label']}）",
                "right": f"{b['canonical_name']}（原：{b['raw_label']}）",
            },
            {
                "label": "所属作物与病原类型",
                "left": f"{a['crop_name']} · {a['pathogen_type']}",
                "right": f"{b['crop_name']} · {b['pathogen_type']}",
            },
            {"label": "主要受害部位", "left": a["affected_parts"], "right": b["affected_parts"]},
            {
                "label": "病斑形态与排列要点",
                "left": "；".join(a["symptoms"]),
                "right": "；".join(b["symptoms"]),
            },
            {"label": "易混淆鉴别要点", "left": a["lookalikes"], "right": b["lookalikes"]},
            {"label": "现场补拍建议", "left": a["capture_tip"], "right": b["capture_tip"]},
            {
                "label": "已核实实拍图覆盖",
                "left": a["image_status_label"],
                "right": b["image_status_label"],
            },
        ],
    }


def _collect_local_verified_cases(
    db, *, year: int, region: str, crop: str, include_demo: bool
) -> list[dict[str, Any]]:
    """Collect local human-confirmed/corrected real cases (and optional demo cases) with verifiable region & capture date."""
    clauses = [
        "p.deleted_at IS NULL",
        "p.upload_status = 'success'",
        "r.action IN ('confirmed', 'corrected')",
        "r.prediction_id = (SELECT MAX(pr.id) FROM predictions pr WHERE pr.photo_id=p.id)",
        "r.crop IS NOT NULL",
        "r.label IS NOT NULL",
        "r.label != '健康'",
        "t.captured_at IS NOT NULL",
        "TRIM(t.captured_at) != ''",
        "COALESCE(NULLIF(TRIM(z.region), ''), NULLIF(TRIM(f.region), '')) IS NOT NULL",
        "substr(t.captured_at, 1, 4) = ?",
    ]
    params: list[Any] = [str(year)]
    if not include_demo:
        clauses.append("t.is_demo = 0")
    if crop:
        clauses.append("r.crop = ?")
        params.append(crop)

    sql = (
        """SELECT p.id photo_id, p.filename, t.captured_at, t.is_demo,
                  COALESCE(NULLIF(TRIM(z.region), ''), NULLIF(TRIM(f.region), '')) AS region_name,
                  COALESCE(z.name, f.name, '未关联田块') AS field_name,
                  r.id review_id, r.crop, r.label, r.action, r.reviewer, r.note, r.created_at reviewed_at
           FROM photos p
           JOIN tasks t ON t.id = p.task_id
           LEFT JOIN sensor_zones z ON z.id = t.zone_id
           LEFT JOIN fields f ON f.id = t.field_id
           JOIN reviews r ON r.id = (SELECT MAX(r2.id) FROM reviews r2 WHERE r2.photo_id = p.id)
           WHERE """
        + " AND ".join(clauses)
        + " ORDER BY t.captured_at DESC, p.id DESC"
    )
    out: list[dict[str, Any]] = []
    for row in db.execute(sql, params).fetchall():
        reg = row["region_name"]
        if region and region != "all" and region not in reg:
            continue
        cap = str(row["captured_at"])
        if len(cap) < 7 or not cap[5:7].isdigit():
            continue
        month = int(cap[5:7])
        if not 1 <= month <= 12:
            continue
        is_demo = bool(row["is_demo"])
        out.append(
            {
                "event_id": f"local-case-p{row['photo_id']}-r{row['review_id']}",
                "disease_id": f"{row['crop']}:{row['label']}",
                "region_scope": f"{reg}（{row['field_name']}）",
                "matched_regions": [reg],
                "year": year,
                "event_type": "demo" if is_demo else "local_verified_case",
                "survey_result": "detected",
                "start_date": cap[:10],
                "end_date": cap[:10],
                "months": [month],
                "original_time_expr": f"实采日期 {cap[:10]}（人工复核 #{row['review_id']}）",
                "time_granularity": "exact_date",
                "published_at": str(row["reviewed_at"])[:10],
                "ingested_at": row["reviewed_at"],
                "reference_id": None,
                "ref_title": f"本地人工核验照片 #{row['photo_id']} ({row['filename']})",
                "ref_publisher": f"人工复核：{row['reviewer']}（{row['action']}）",
                "ref_url": "",
                "ref_review_status": "演示记录" if is_demo else "本地人工复核确认",
                "ref_agronomist_reviewed": 0 if is_demo else 1,
                "summary": f"{'【演示视图】' if is_demo else ''}本地人工复核确认：{row['field_name']}（{reg}）发现 {row['label']}。备注：{row['note'] or '无'}",
                "photo_id": row["photo_id"],
                "photo_url": f"/api/photos/{row['photo_id']}/image",
                "is_demo": is_demo,
                "status": "demo" if is_demo else "verified",
                "retracted": False,
            }
        )
    return out


def _monthly_audit(year, events, references):
    """Compute totals after applying region, event type and retraction filters."""
    active = {r["ref_id"]: r["publisher"] for r in references}
    rows = []
    for month in range(1, 13):
        selected = [
            ev for ev in events if ev.get("reference_id") in active and month in ev["months"]
        ]
        rows.append(
            {
                "month": month,
                "verified_events": len(selected),
                "agencies_checked": "、".join(
                    sorted({active[ev["reference_id"]] for ev in selected})
                )
                or "当前筛选范围",
                "status": "有官方记录" if selected else "暂无已核实资料",
                "note": " / ".join(ev["summary"] for ev in selected)
                or f"{year} 年 {month} 月无匹配记录，无法据此判断风险。",
            }
        )
    return rows


def get_calendar_matrix(
    db,
    *,
    year: int = 2026,
    region: str = "all",
    crop: str = "",
    evidence_types: list[str] | None = None,
    include_demo: bool = False,
) -> dict[str, Any]:
    """Build 12-month × 17-disease matrix preserving coexisting event types and deduplicated annual totals."""
    allowed_types = set(
        evidence_types
        if evidence_types
        else ["official_forecast", "official_survey", "local_verified_case"]
    )
    if include_demo:
        allowed_types.add("demo")
    else:
        allowed_types.discard("demo")

    # 1. Rows: all 17 diseases (never healthy controls)
    p_clauses = ["is_healthy=0"]
    p_params: list[Any] = []
    if crop:
        p_clauses.append("crop=?")
        p_params.append(crop)
    disease_rows = db.execute(
        f"SELECT disease_id, crop, raw_label, canonical_name, pathogen_type, data_status FROM disease_profiles WHERE {' AND '.join(p_clauses)} ORDER BY CASE crop WHEN 'wheat' THEN 1 WHEN 'corn' THEN 2 WHEN 'soybean' THEN 3 ELSE 4 END, raw_label",
        p_params,
    ).fetchall()

    # 2. Fetch non-retracted official/stored events for exact year
    e_clauses = ["e.year=?", "e.retracted=0", "COALESCE(r.retracted, 0)=0", "e.status='verified'"]
    e_params: list[Any] = [int(year)]
    if not include_demo:
        e_clauses.append("e.is_demo=0")
    if crop:
        e_clauses.append("p.crop=?")
        e_params.append(crop)

    stored_events = [
        _hydrate_event(r)
        for r in db.execute(
            f"""SELECT e.*, p.crop, p.raw_label,
                       r.title ref_title, r.publisher ref_publisher, r.url ref_url,
                       r.published_at ref_published_at, r.checked_at ref_checked_at,
                       r.review_status ref_review_status, r.agronomist_reviewed ref_agronomist_reviewed,
                       r.evidence_excerpt ref_excerpt
                FROM disease_calendar_events e
                JOIN disease_profiles p ON p.disease_id = e.disease_id
                LEFT JOIN disease_references r ON r.ref_id = e.reference_id
                WHERE {" AND ".join(e_clauses)}
                ORDER BY e.start_date ASC, e.event_id""",
            e_params,
        ).fetchall()
    ]

    # Filter stored events by region (strictly matched_regions — NEVER inherit Zhengzhou into other cities!)
    matched_events: list[dict[str, Any]] = []
    for ev in stored_events:
        if ev["event_type"] not in allowed_types:
            continue
        if region and region != "all" and region not in ev["matched_regions"]:
            continue
        matched_events.append(ev)

    # 3. Append dynamic local human-verified cases (and optional demo cases)
    if "local_verified_case" in allowed_types or "demo" in allowed_types:
        local_cases = _collect_local_verified_cases(
            db, year=year, region=region, crop=crop, include_demo=include_demo
        )
        for lc in local_cases:
            if lc["event_type"] in allowed_types:
                matched_events.append(lc)

    # Index images by disease_id so month detail can show related verified images
    imgs_by_did: dict[str, list[dict[str, Any]]] = {}
    for im in db.execute(
        "SELECT image_id, disease_id, body_part, caption, thumb_url, image_url, license, author_or_org, source_url FROM disease_images WHERE is_published=1 AND license_status='verified_redistributable' AND pathology_review_status!='candidate_reference_only' ORDER BY image_id"
    ).fetchall():
        imgs_by_did.setdefault(im["disease_id"], []).append(dict(im))

    # Build matrix rows
    by_did_month: dict[tuple[str, int], list[dict[str, Any]]] = {}
    unique_event_ids: set[str] = set()
    event_ids_by_month: dict[int, set[str]] = {m: set() for m in range(1, 13)}
    for ev in matched_events:
        unique_event_ids.add(ev["event_id"])
        for m in ev["months"]:
            if 1 <= int(m) <= 12:
                by_did_month.setdefault((ev["disease_id"], int(m)), []).append(ev)
                event_ids_by_month[int(m)].add(ev["event_id"])

    matrix_rows = []
    for dr in disease_rows:
        did = dr["disease_id"]
        row_unique_ids: set[str] = set()
        cells = {}
        for m in range(1, 13):
            evts = by_did_month.get((did, m), [])
            for ev in evts:
                row_unique_ids.add(ev["event_id"])
            cells[str(m)] = {
                "month": m,
                "count": len(evts),
                "has_forecast": any(x["event_type"] == "official_forecast" for x in evts),
                "has_survey_detected": any(
                    x["event_type"] == "official_survey" and x.get("survey_result") == "detected"
                    for x in evts
                ),
                "has_survey_not_detected": any(
                    x["event_type"] == "official_survey"
                    and x.get("survey_result") == "not_detected"
                    for x in evts
                ),
                "has_local_case": any(x["event_type"] == "local_verified_case" for x in evts),
                "has_demo": any(x["is_demo"] for x in evts),
                "events": evts,
            }
        matrix_rows.append(
            {
                "disease_id": did,
                "crop": dr["crop"],
                "crop_name": CROPS.get(dr["crop"], {}).get("name", dr["crop"]),
                "raw_label": dr["raw_label"],
                "canonical_name": dr["canonical_name"],
                "pathogen_type": dr["pathogen_type"],
                "data_status": dr["data_status"],
                "annual_unique_event_count": len(row_unique_ids),
                "related_images": imgs_by_did.get(did, [])[:3],
                "cells": cells,
            }
        )

    all_refs = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM disease_references WHERE (ref_id LIKE 'zzny-%' OR ref_id LIKE 'agri-%') AND retracted=0 ORDER BY published_at ASC, ref_id"
        ).fetchall()
    ]
    for r in all_refs:
        r["supported_fields"] = _parse_json(r.pop("supported_fields_json"), [])
        r["agronomist_reviewed"] = bool(r["agronomist_reviewed"])

    return {
        "year": year,
        "region": region,
        "crop": crop,
        "include_demo": include_demo,
        "evidence_types": sorted(allowed_types),
        "region_options": REGION_OPTIONS,
        "annual_unique_event_count": len(unique_event_ids),
        "monthly_unique_counts": {str(m): len(s) for m, s in event_ids_by_month.items()},
        "rows": matrix_rows,
        "official_references": all_refs,
        "monthly_audit_log": _monthly_audit(year, matched_events, all_refs),
        "empty_cell_message": "暂无已核实资料，无法据此判断风险",
        "boundary_note": "同月多条记录并存，预报与调查互不覆盖；跨月事件按事件 ID 去重计入年度总数；模型适用月份与数据集补充情境月份严禁进入日历。",
    }


def set_event_retraction(
    db, event_id: str, *, retracted: bool, reviewer: str, note: str = ""
) -> dict[str, Any]:
    """Retract or restore a calendar event with immutable review history audit."""
    row = db.execute(
        "SELECT * FROM disease_calendar_events WHERE event_id=?", (event_id,)
    ).fetchone()
    if not row:
        raise ValueError("日历事件不存在")
    before = "retracted" if row["retracted"] else row["status"]
    after = "retracted" if retracted else "verified"
    db.execute(
        "UPDATE disease_calendar_events SET retracted=? WHERE event_id=?",
        (1 if retracted else 0, event_id),
    )
    db.execute(
        """INSERT INTO disease_review_history
           (target_type, target_id, action, status_before, status_after, reviewer, note, revision, created_at)
           VALUES ('calendar_event', ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            event_id,
            "retract" if retracted else "restore",
            before,
            after,
            reviewer,
            note or ("撤回资料并同步移出正式日历与 Agent 查询" if retracted else "恢复资料"),
            ATLAS_REVISION,
            _now_iso(),
        ),
    )
    db.commit()
    return {"event_id": event_id, "retracted": retracted, "status": after}


def set_reference_retraction(
    db, ref_id: str, *, retracted: bool, reviewer: str, note: str = ""
) -> dict[str, Any]:
    """Retract or restore a reference source, automatically cascading visibility in calendar & atlas."""
    row = db.execute("SELECT * FROM disease_references WHERE ref_id=?", (ref_id,)).fetchone()
    if not row:
        raise ValueError("资料来源不存在")
    before = "retracted" if row["retracted"] else row["review_status"]
    after = "retracted" if retracted else row["review_status"]
    db.execute(
        "UPDATE disease_references SET retracted=? WHERE ref_id=?",
        (1 if retracted else 0, ref_id),
    )
    db.execute(
        """INSERT INTO disease_review_history
           (target_type, target_id, action, status_before, status_after, reviewer, note, revision, created_at)
           VALUES ('reference', ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            ref_id,
            "retract" if retracted else "restore",
            before,
            after,
            reviewer,
            note or ("撤回来源并同步隐藏关联日历事件" if retracted else "恢复来源"),
            ATLAS_REVISION,
            _now_iso(),
        ),
    )
    db.commit()
    return {"ref_id": ref_id, "retracted": retracted}
