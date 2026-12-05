# -*- coding: utf-8 -*-
"""Audit the Jiangzhe tourism KB: structure, fact integrity, naming, coverage.

Read-only. Writes runtime/_kb_audit_report.json and prints a summary.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.parse
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
OUT = ROOT / "runtime/_kb_audit_report.json"

TYPES = {"scenic", "intangible", "cuisine", "festival", "legend", "person"}
CITIES = ["杭州", "宁波", "温州", "嘉兴", "湖州", "绍兴", "金华", "衢州", "舟山", "台州", "丽水"]
NOISE = re.compile(r"(编辑|參考|参考資料|参见|外部链接|ISBN|图集|目录|^\[|\]$)")
ADMIN = re.compile(r"^[一-龥]{1,14}(厅|局|委员会|管理处|办公室|集团|公司|研究院|协会|联合会)$")
SCENIC_SUFFIX = re.compile(r"(景区|风景区|旅游区|度假区|古镇|古村|旅游度假区)$")
LEVEL_OK = {"5A", "4A", "3A", "2A", "1A", "国家级", "省级", "世界遗产",
            "中国历史文化名镇", "中国历史文化名村", "中国传统村落", "省级传统村落", ""}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    files = sorted(f for f in KB.glob("*.json") if not f.name.startswith("_"))
    issues = defaultdict(list)
    ids = Counter()
    names = defaultdict(list)
    hosts = Counter()
    reuse = Counter()
    types = Counter()
    levels = Counter()
    facts_total = 0
    ents_total = 0
    tier = Counter()
    per_city = {}

    for f in files:
        d = json.loads(f.read_text(encoding="utf-8"))
        city = d["city"]
        ents = d["entities"]
        ents_total += len(ents)
        per_city[city] = {"entities": len(ents), "types": Counter()}
        for e in ents:
            eid, name, etype = e.get("id"), e.get("name", ""), e.get("type", "")
            ids[eid] += 1
            names[name].append(city)
            types[etype] += 1
            levels[e.get("level", "")] += 1
            tier[e.get("coverage_tier", "-")] += 1
            per_city[city]["types"][etype] += 1
            recs = e.get("fact_records") or []
            facts_total += len(recs)

            if etype not in TYPES:
                issues["bad_type"].append((city, name, etype))
            if not eid:
                issues["missing_id"].append((city, name))
            if not recs:
                issues["no_fact_records"].append((city, name))
            if not name or len(name) < 2:
                issues["bad_name"].append((city, name))
            if NOISE.search(name or ""):
                issues["noisy_name"].append((city, name))
            if len(name) > 18:
                issues["long_name"].append((city, name))
            # 名镇/名村（乌镇、西塘镇）本身就是有效实体，只有机构名才可疑。
            if ADMIN.match(name):
                issues["admin_unit_name"].append((city, name))
            if not e.get("level_tier") and e.get("level"):
                issues["tier_unparsed"].append((city, name, e.get("level")))
            for other in CITIES:
                if other != city and name.startswith(other) and len(name) > 3:
                    issues["cross_city_name"].append((city, name, other))
                    break
            for r in recs:
                q = (r.get("evidence_quote") or "")
                # 名录行弱证据（名称+申报地区）单独计数，不算“缺引文”。
                if r.get("quote_weak"):
                    issues["weak_designation"].append((city, name, q[:20]))
                elif len(q) < 8:
                    issues["short_quote"].append((city, name, q[:20]))
                if not r.get("source_url"):
                    issues["missing_source"].append((city, name))
                else:
                    hosts[urllib.parse.urlparse(r["source_url"]).netloc] += 1
                if not r.get("checked_at"):
                    issues["unchecked"].append((city, name))
                if not r.get("evidence_quote"):
                    issues["missing_quote"].append((city, name))
                reuse[r.get("reuse_status", "?")] += 1
                note = r.get("notes") or ""
                if "按实体名核对" in note:
                    issues["verified_by_name_only"].append((city, name))

    dup_ids = {k: v for k, v in ids.items() if v > 1}
    dup_names = {k: v for k, v in names.items() if len(v) > 1}

    report = {
        "entities": ents_total,
        "fact_records": facts_total,
        "types": dict(types),
        "levels": dict(levels),
        "tiers": dict(tier),
        "sources": dict(hosts.most_common(20)),
        "reuse_status": dict(reuse),
        "per_city": {k: {"entities": v["entities"], "types": dict(v["types"])} for k, v in per_city.items()},
        "duplicate_ids": dup_ids,
        "duplicate_names": {k: v for k, v in dup_names.items()},
        "issues": {k: v[:80] for k, v in issues.items()},
        "issue_counts": {k: len(v) for k, v in issues.items()},
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"entities {ents_total}  fact_records {facts_total}")
    print("tiers", dict(tier))
    print("types", dict(types))
    print("duplicate ids", len(dup_ids), "duplicate names(跨城同名)", len(dup_names))
    print("issue counts:")
    for k, n in sorted(report["issue_counts"].items(), key=lambda x: -x[1]):
        if n:
            print(f"  {k}: {n}")
    print("top sources", dict(hosts.most_common(6)))
    print("->", OUT)


if __name__ == "__main__":
    main()
