"""保留数据原标签，不在资料核对前改名。"""

from fieldguardian.app.disease_profiles import PROFILES

CROPS = {
    "wheat": {
        "name": "小麦",
        "labels": [
            "白粉病",
            "秆锈病",
            "黑穗病",
            "黄斑叶枯病",
            "壳针孢叶枯病",
            "条锈病",
            "叶枯病",
            "叶锈病",
            "健康",
        ],
    },
    "corn": {"name": "玉米", "labels": ["北方叶枯病", "普通锈病", "尾孢叶斑病", "健康"]},
    "soybean": {
        "name": "大豆",
        "labels": ["耙点病", "猝死综合征", "黄化花叶病", "蛙眼病", "细菌性斑点病", "锈病", "健康"],
    },
}

SOURCE = {
    "title": "郑州市2026年小麦中后期主要病虫害发生趋势预测",
    "publisher": "郑州市农业农村局",
    "published_at": "2026-03-17",
    "checked_at": "2026-11-24",
    "url": "https://zzny.zhengzhou.gov.cn/dwybyf/9945581.jhtml",
}


def calendar_records():
    records = []
    for crop, definition in CROPS.items():
        for label in definition["labels"]:
            if label == "健康":
                continue
            verified = crop == "wheat" and label in ("条锈病", "白粉病", "叶锈病")
            records.append(
                {
                    "crop": crop,
                    "label": label,
                    "profile": PROFILES[crop][label],
                    "status": "已核对原文·历史资料" if verified else "待补充资料",
                    "region": "郑州" if verified else None,
                    "valid_year": 2026 if verified else None,
                    "window": "4月下旬至5月中旬" if verified else None,
                    "start": "2026-04-21" if verified else None,
                    "end": "2026-05-20" if verified else None,
                    "window_type": "历史发生盛期" if verified else None,
                    "growth_stage": None,
                    "source": SOURCE if verified else None,
                    "note": "旬仅用于日历检索，不代表逐日预测；只适用于郑州市2026年。未经农技审核，不作为生产处方。"
                    if verified
                    else "原始标签保留，河南适用地区、发生窗口及名称映射尚待核实。",
                }
            )
    return records
