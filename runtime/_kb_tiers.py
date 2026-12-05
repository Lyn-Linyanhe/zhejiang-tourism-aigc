# -*- coding: utf-8 -*-
"""Recompute coverage_tier / fact_basis from the field contract (idempotent)."""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
NON_NARRATIVE = {"designation", "intangible_heritage_designation", "geography"}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    tiers = Counter()
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in d["entities"]:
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
        f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print("tiers", dict(tiers))


if __name__ == "__main__":
    main()
