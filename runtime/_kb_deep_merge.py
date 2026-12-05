# -*- coding: utf-8 -*-
"""Merge agent-written A-level facts into the KB (strict quote verification).

Reads runtime/_kb_deep/*.json, checks every evidence_quote against its source
page, appends verified facts, and promotes entities to tier A when they reach
four verified facts plus a cultural_significance line.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
DEEP = ROOT / "runtime/_kb_deep"
sys.path.insert(0, str(ROOT / "runtime"))
import _kb_merge as ver  # noqa: E402


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


NON_NARRATIVE = {"designation", "intangible_heritage_designation", "geography"}


def recompute_tiers(entities) -> Counter:
    """按 field_contract 重算 coverage_tier / fact_basis，避免历史层级虚高。

    A = ≥4 条叙事事实 + 文化意义；B = ≥2 条事实；C = 1 条名录事实。
    """
    tiers = Counter()
    for e in entities:
        recs = e.get("fact_records") or []
        if not recs:
            continue
        narr = sum(1 for r in recs if r.get("fact_type") not in NON_NARRATIVE)
        if narr >= 4 and (e.get("cultural_significance") or "").strip():
            e["coverage_tier"] = "A"
        elif len(recs) >= 2:
            e["coverage_tier"] = "B"
        else:
            e["coverage_tier"] = "C"
        e["fact_basis"] = "narrative" if narr else "row"
        tiers[e["coverage_tier"]] += 1
    return tiers


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    by_id, holder = {}, {}
    for f in KB.glob("*.json"):
        if f.name.startswith("_"):
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in d["entities"]:
            by_id[e["id"]] = e
            holder[e["id"]] = f
    stats = Counter()
    for src in sorted(DEEP.glob("*.json")):
        rows = json.loads(src.read_text(encoding="utf-8"))
        for row in rows:
            e = by_id.get(row.get("id"))
            if not e:
                stats["unknown_id"] += 1
                continue
            have = {norm(r.get("evidence_quote", ""))[:40] for r in e.get("fact_records") or []}
            added = 0
            for r in row.get("fact_records") or []:
                q = norm(r.get("evidence_quote") or "")
                if len(q) < 8 or not r.get("source_url"):
                    stats["bad_record"] += 1
                    continue
                if q[:40] in have:
                    continue
                text = ver.page_text(r["source_url"])
                if not text or q not in text:
                    stats["quote_unverified"] += 1
                    continue
                r["fact_index"] = len(e["fact_records"])
                e["fact_records"].append(r)
                e.setdefault("facts", []).append(r.get("text", ""))
                have.add(q[:40])
                added += 1
                stats["verified"] += 1
            for key in ("cultural_significance", "keywords_en", "imagery", "best_season"):
                if row.get(key):
                    e[key] = row[key]
            if len(e["fact_records"]) >= 4 and e.get("cultural_significance"):
                e["coverage_tier"] = "A"
            e["fact_basis"] = "narrative" if any(
                (r.get("fact_type") not in ("designation", "geography")) for r in e["fact_records"]) else e.get("fact_basis")
            stats["entities_touched"] += 1
    tiers = recompute_tiers(by_id.values())
    for f in {v for v in holder.values()}:
        d = json.loads(f.read_text(encoding="utf-8"))
        d["entities"] = [by_id[e["id"]] for e in d["entities"]]
        f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(dict(stats))
    print("tiers", dict(tiers))


if __name__ == "__main__":
    main()
