# -*- coding: utf-8 -*-
"""Normalise KB fields after the bulk expansion.

- derive level_tier (5A/4A/3A/2A/1A/国家级/省级/市级/世界遗产/名录/空) from the
  free-text level, so downstream can filter without parsing descriptions
- drop fact_records whose quote is missing or too short to be evidence
- mark entities whose name exists in more than one city (shared heritage)
- rewrite facts[] from the surviving records
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"


def tier_of(level: str) -> str:
    s = level or ""
    m = re.search(r"(?<![0-9])([1-5])A", s.upper())
    if m:
        return m.group(1) + "A"
    if "世界遗产" in s or "世界文化遗产" in s or "世界自然遗产" in s:
        return "世界遗产"
    if "人类非遗" in s or "国家级" in s:
        return "国家级"
    if "省级" in s:
        return "省级"
    if "市级" in s or "市级非遗" in s:
        return "市级"
    if any(k in s for k in ("中国传统村落", "中国历史文化名", "全国重点文物", "名录")):
        return "名录"
    return ""


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    files = sorted(f for f in KB.glob("*.json") if not f.name.startswith("_"))
    names = defaultdict(list)
    data = {}
    for f in files:
        d = json.loads(f.read_text(encoding="utf-8"))
        data[f.name] = d
        for e in d["entities"]:
            names[e["name"]].append(d["city"])

    dropped = 0
    tiers = Counter()
    for fname, d in data.items():
        for e in d["entities"]:
            recs = []
            for r in e.get("fact_records") or []:
                q = (r.get("evidence_quote") or "").strip()
                weak_ok = bool(r.get("quote_weak")) and r.get("fact_type") in {
                    "designation", "intangible_heritage_designation", "geography"}
                if not q or not r.get("source_url") or (len(q) < 8 and not weak_ok):
                    dropped += 1
                    continue
                recs.append(r)
            e["fact_records"] = recs
            e["facts"] = [r["text"] for r in recs]
            e["level_tier"] = tier_of(e.get("level", ""))
            tiers[e["level_tier"]] += 1
            if len(names[e["name"]]) > 1:
                e["multi_city"] = True
        d["entities"] = [e for e in d["entities"] if e.get("fact_records")]
        (KB / fname).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print("dropped records", dropped)
    print("tiers", dict(tiers))
    print("entities left", sum(len(d["entities"]) for d in data.values()))


if __name__ == "__main__":
    main()
