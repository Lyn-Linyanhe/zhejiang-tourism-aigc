# -*- coding: utf-8 -*-
"""Collapse near-duplicate entities created by the bulk merge.

The expansion added hash-id copies of legacy entries under slightly different
names (掼牛 vs 嘉兴掼牛, 乌镇 vs 乌镇景区). Within a city, names are normalised
by stripping scenery suffixes and administrative prefixes; entities that end up
with the same key are merged into the richer one (tier, record count, keywords).

Also reports containment pairs (one name inside another) for manual review —
those are not merged automatically because 西湖 vs 西湖区 would be a mistake.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
CITIES = ["杭州", "宁波", "温州", "嘉兴", "湖州", "绍兴", "金华", "衢州", "舟山", "台州", "丽水"]
SUFFIX = re.compile(r"(景区|风景区|旅游区|度假区|旅游景区|旅游度假区|古镇|古村)$")
TIER_RANK = {"A": 3, "B": 2, "C": 1, "": 0, None: 0}


def key_of(name: str, city: str) -> str:
    n = name.strip()
    n = re.sub(rf"^浙江省", "", n)
    n = re.sub(rf"^{city}市?", "", n)
    n = SUFFIX.sub("", n)
    return n.strip()


def score(e: dict) -> tuple:
    return (TIER_RANK.get(e.get("coverage_tier"), 0), len(e.get("fact_records") or []),
            bool(e.get("keywords_en")), bool(e.get("imagery")), len(e.get("sources") or []))


def merge_into(keep: dict, drop: dict) -> None:
    seen = {(r.get("evidence_quote") or "").strip()[:40] for r in keep.get("fact_records") or []}
    for r in drop.get("fact_records") or []:
        q = (r.get("evidence_quote") or "").strip()[:40]
        if q and q in seen:
            continue
        r["fact_index"] = len(keep["fact_records"])
        keep["fact_records"].append(r)
        keep.setdefault("facts", []).append(r.get("text", ""))
        seen.add(q)
    for k in ("aliases", "keywords_en", "imagery", "scenario_tags"):
        vals = keep.setdefault(k, [])
        for v in drop.get(k) or []:
            if v and v not in vals:
                vals.append(v)
    if drop.get("name") and drop["name"] != keep["name"]:
        keep.setdefault("aliases", []).append(drop["name"])
    for s in drop.get("sources") or []:
        if s.get("url") and not any(x.get("url") == s["url"] for x in keep.setdefault("sources", [])):
            keep["sources"].append(s)
    if not keep.get("cultural_significance") and drop.get("cultural_significance"):
        keep["cultural_significance"] = drop["cultural_significance"]
    if not keep.get("micro_drama_hook") and drop.get("micro_drama_hook"):
        keep["micro_drama_hook"] = drop["micro_drama_hook"]
    if not keep.get("level") and drop.get("level"):
        keep["level"] = drop["level"]
    if not keep.get("level_tier") and drop.get("level_tier"):
        keep["level_tier"] = drop["level_tier"]
    if not keep.get("location") and drop.get("location"):
        keep["location"] = drop["location"]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry" in sys.argv
    total_removed = 0
    containment = []
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        city = d["city"]
        groups = defaultdict(list)
        for e in d["entities"]:
            groups[key_of(e["name"], city)].append(e)
        keepers, removed = [], 0
        for k, items in groups.items():
            if len(items) == 1:
                keepers.append(items[0])
                continue
            items.sort(key=score, reverse=True)
            keep = items[0]
            for drop in items[1:]:
                merge_into(keep, drop)
                removed += 1
            keepers.append(keep)
        # containment candidates (report only)
        names = [e["name"] for e in keepers]
        for a in names:
            for b in names:
                if a != b and len(a) > len(b) and b in a and a.startswith(b):
                    containment.append((city, a, b))
        if not dry:
            d["entities"] = keepers
            f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        total_removed += removed
        if removed:
            print(f"{city}: merged {removed} near-duplicates -> {len(keepers)}")
    print("removed", total_removed, "containment pairs", len(containment))
    for pair in containment[:10]:
        print("  ", pair)


if __name__ == "__main__":
    main()
