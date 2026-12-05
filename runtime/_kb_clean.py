# -*- coding: utf-8 -*-
"""Clean agent-introduced record pollution before the tier pass.

- records with no quote / no source_url are unusable evidence -> drop
- narrative facts need a real quote (>=8 chars); a 5-char name cell cannot
  support a sentence about history -> drop those
- designation facts are evidenced by the list row itself, so a name+county
  quote is acceptable; mark it quote_weak and say so in notes
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
DESIGNATION = {"designation", "intangible_heritage_designation", "geography"}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry" in sys.argv
    stats = Counter()
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        kept_entities = []
        for e in d["entities"]:
            recs = []
            for r in e.get("fact_records") or []:
                q = (r.get("evidence_quote") or "").strip()
                if not q or not r.get("source_url"):
                    stats["drop_no_quote"] += 1
                    continue
                if len(q) < 8:
                    if r.get("fact_type") in DESIGNATION:
                        r["quote_weak"] = True
                        note = r.get("notes") or ""
                        if "名录行" not in note:
                            r["notes"] = (note + "；" if note else "") + "证据取自名录行（名称+申报地区），页面为对应批次名录"
                        stats["weak_designation"] += 1
                    else:
                        stats["drop_short_narrative"] += 1
                        continue
                recs.append(r)
            if not recs:
                stats["drop_empty_entity"] += 1
                continue
            for i, r in enumerate(recs):
                r["fact_index"] = i
            e["fact_records"] = recs
            e["facts"] = [r.get("text", "") for r in recs]
            kept_entities.append(e)
        if not dry:
            d["entities"] = kept_entities
            f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        stats["entities"] += len(kept_entities)
    print(dict(stats), "dry" if dry else "written")


if __name__ == "__main__":
    main()
