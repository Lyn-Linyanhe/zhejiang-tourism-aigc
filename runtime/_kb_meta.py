# -*- coding: utf-8 -*-
"""Refresh _meta.json for the expanded corpus: version, schema contract, per-city counts."""
from __future__ import annotations

import json
import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
META = KB / "_meta.json"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    meta = json.loads(META.read_text(encoding="utf-8"))
    shutil.copy2(META, META.with_suffix(".json.bak-20261205"))

    cities = {}
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        ents = d["entities"]
        cities[d["city"]] = {
            "file": f.name,
            "entities": len(ents),
            "facts": sum(len(e.get("facts") or []) for e in ents),
            "fact_records": sum(len(e.get("fact_records") or []) for e in ents),
            "types_covered": sorted({e.get("type", "") for e in ents}),
            "entities_with_keywords_en": sum(bool(e.get("keywords_en")) for e in ents),
            "entities_with_sources": sum(bool(e.get("sources")) for e in ents),
            "tiers": dict(Counter(e.get("coverage_tier", "-") for e in ents)),
        }

    meta["version"] = "1.0.0"
    meta["schema_version"] = 2
    meta["cities"] = cities
    meta["field_contract"].update({
        "coverage_tier": "A=≥4 条叙事事实且有文化意义；B=2 条以上事实；C=仅 1 条名录事实。下游选材按此优先。",
        "fact_basis": "row=事实全部来自名录行（等级/位置等结构化字段）；narrative=含叙事事实。选材时应偏好 narrative。",
        "level_tier": "由 level 归一化出的等级：5A/4A/3A/2A/1A/国家级/省级/市级/世界遗产/名录/空。",
        "multi_city": "同名实体在多个城市出现（如越剧、东湖），为共享遗产，不合并；下游展示需带城市限定。",
        "sources": "实体级来源清单，由 fact_records 聚合出的 {title,url,publisher}，供注入块的“核对来源”行与台账使用。",
    })
    meta["quality_rules"] = list(dict.fromkeys((meta.get("quality_rules") or []) + [
        "每条 fact_record 的 evidence_quote 必须逐字出现在 source_url 页面（去空白后子串匹配）；退化为“实体名出现在来源中”的记录要写进 notes。",
        "名录行派生的事实（等级、所在区县）允许共用同一行原文，但 fact_type 只能是 designation/geography。",
        "keywords_en 必须是 2-4 个英文词并带地名，供素材检索；无英文条目的实体宁可留空，不要机翻。",
    ]))
    sources = meta.setdefault("data_sources", [])
    for item in [
        {"name": "浙江省文化和旅游厅 A 级旅游景区名录（截至2024年底）",
         "url": "https://ct.zj.gov.cn/art/2025/1/21/art_1229678763_5447295.html",
         "usage": "5A/4A/3A/2A/1A 景区全量，814 条（xlsx 附件解析）", "accessed": "2026-12-05"},
        {"name": "住房和城乡建设部 中国传统村落名录（1-6 批）",
         "url": "https://www.mohurd.gov.cn", "usage": "浙江 661 个中国传统村落（doc/docx 附件解析）", "accessed": "2026-12-05"},
        {"name": "浙江省住房和城乡建设厅 省级传统村落名单（第一批）",
         "url": "https://jst.zj.gov.cn", "usage": "402 条省级传统村落（xls 附件解析）", "accessed": "2026-12-05"},
        {"name": "浙江省人民政府 省级非物质文化遗产名录（1-6 批）",
         "url": "https://www.zj.gov.cn", "usage": "826 条省级非遗（通知页/PDF/民族文化资源库）", "accessed": "2026-12-05"},
    ]:
        if not any(s.get("url") == item["url"] for s in sources):
            sources.append(item)
    META.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    total_entities = sum(v["entities"] for v in cities.values())
    total_records = sum(v["fact_records"] for v in cities.values())
    print("version", meta["version"], "entities", total_entities, "records", total_records)
    print("cities", {k: (v["entities"], v["tiers"]) for k, v in cities.items()})


if __name__ == "__main__":
    main()
