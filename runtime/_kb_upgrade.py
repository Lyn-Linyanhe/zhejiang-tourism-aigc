# -*- coding: utf-8 -*-
"""Upgrade entity depth from cached Wikipedia texts.

Adds up to two extra verified facts per entity (quote sliced from the fetched
text, so it is verbatim by construction). Existing records are never removed.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
TEXTS = ROOT / "runtime/_kb_texts.json"
DAY = "2026-12-05"
LIC = "维基百科文本为 CC BY-SA 4.0；仅摘短事实并署名来源，商业使用需评估相同方式共享义务"
REU = "fact-only-cc-by-sa-attribution"
CUE = re.compile(r"(年|建于|始建于|位于|列入|列为|面积|海拔|被誉为|是中国|全国重点|省级|国家级|世界遗产|发源|得名)")


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def sentences(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"(?<=[。！？])", text) if p.strip()]


def pick(name: str, text: str, have: set, limit: int = 2) -> list[str]:
    core = re.sub(r"(景区|风景区|旅游区|度假区|旅游景区)$", "", name)
    out = []
    for s in sentences(text):
        if not (12 <= len(s) <= 160):
            continue
        if core not in s and name not in s:
            continue
        if not CUE.search(s):
            continue
        if norm(s)[:30] in have:
            continue
        out.append(s)
        if len(out) >= limit:
            break
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    texts = json.loads(TEXTS.read_text(encoding="utf-8")) if TEXTS.exists() else {}
    upgraded = 0
    added_facts = 0
    tiers = Counter()
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in d["entities"]:
            name = e["name"]
            variant = re.sub(r"(景区|风景区|旅游区|度假区|旅游景区)$", "", name)
            txt = texts.get(name) or texts.get(variant) or ""
            if not txt:
                continue
            have = {norm(r.get("evidence_quote", ""))[:30] for r in e.get("fact_records") or []}
            for s in pick(name, txt, have, 2):
                idx = len(e["fact_records"])
                e["fact_records"].append({
                    "text": s, "fact_index": idx,
                    "source_url": "https://zh.wikipedia.org/wiki/" + name.replace(" ", "_"),
                    "source_title": "维基百科：" + name,
                    "source_publisher": "维基百科", "source_id": "zhwiki-" + variant,
                    "evidence_quote": s, "fact_type": "reference",
                    "retrieved_at": DAY, "checked_at": DAY, "valid_until": None,
                    "license_status": LIC, "reuse_status": REU,
                })
                e["facts"].append(s)
                added_facts += 1
            if len(e["fact_records"]) >= 2:
                e["coverage_tier"] = "B"
            upgraded += 1
        (KB / f.name).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        tiers.update(e.get("coverage_tier", "-") for e in d["entities"])
    print("entities touched", upgraded, "facts added", added_facts)
    print("tiers", dict(tiers))


if __name__ == "__main__":
    main()
