# -*- coding: utf-8 -*-
"""Lift tier-C entities to tier B using facts already inside their source row.

A row like 「千岛湖石林景区 | 杭州市 | 淳安县 | 4A」 supports three separate
statements: it is listed at 4A, it sits in 淳安县, and it belongs to 杭州市.
Each derived fact keeps the original row as evidence_quote, so nothing is
invented beyond what the source row states.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
DAY = "2026-12-05"
COUNTY = re.compile(r"^[\u4e00-\u9fa5]{2,8}(县|区|市|镇|乡)$")


def cells(quote: str) -> list[str]:
    return [c for c in re.split(r"[|\s]+", quote or "") if c]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    tiers = Counter()
    lifted = 0
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        city = d["city"]
        for e in d["entities"]:
            recs = e.get("fact_records") or []
            if len(recs) >= 2:
                tiers[e.get("coverage_tier", "-")] += 1
                continue
            if not recs:
                tiers["none"] += 1
                continue
            base = recs[0]
            q = base.get("evidence_quote") or ""
            cs = cells(q)
            name = e["name"]
            new = []
            # 行政位置：取行内第一个县/区级单元格
            loc = ""
            for c in cs:
                if c != city and COUNTY.match(c) and c not in (name,):
                    loc = c
                    break
            if loc and loc in q:
                txt = f"{name}位于{city}{loc}。"
                if txt not in e.get("facts", []):
                    new.append((txt, "geography", loc, "行政区位取自名录行"))
            # 等级/批次：行内出现等级词才写
            lvl = (e.get("level") or "").strip()
            key = (e.get("level_tier") or "").strip()
            if key and (key in q or any(key in c for c in cs)):
                txt = f"{name}的名录等级为{key}。"
                if txt not in e.get("facts", []):
                    new.append((txt, "designation", key, "等级取自名录行"))
            # 等级不在行内时不再凭 level 字段编一条“名录身份”：
            # 行文没写等级，引用它就成了无据事实（_kb_row_facts/_kb_reseed 负责有据补齐）。
            for text, ftype, token, note in new:
                idx = len(e["fact_records"])
                e["fact_records"].append({
                    "text": text, "fact_index": idx,
                    "source_url": base.get("source_url", ""),
                    "source_title": base.get("source_title", ""),
                    "source_publisher": base.get("source_publisher", ""),
                    "source_id": base.get("source_id", ""),
                    "evidence_quote": q, "fact_type": ftype,
                    "retrieved_at": base.get("retrieved_at", DAY),
                    "checked_at": DAY, "valid_until": None,
                    "license_status": base.get("license_status", ""),
                    "reuse_status": base.get("reuse_status", ""),
                    "notes": note,
                })
                e["facts"].append(text)
            if len(e["fact_records"]) >= 2:
                e["coverage_tier"] = "B"
                lifted += 1
            tiers[e.get("coverage_tier", "-")] += 1
        (KB / f.name).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print("lifted to B", lifted)
    print("tiers", dict(tiers))


if __name__ == "__main__":
    main()
