# -*- coding: utf-8 -*-
"""Derive entity-level `sources` from fact_records.

The engine reads entity["sources"] in three places (stats, the injected
"核对来源" line, delivery ledger) but the bulk expansion only wrote
fact_records, so that field was empty everywhere. This rebuilds it as a
deduplicated list of {title, url, publisher} drawn from the records.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    filled = Counter()
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in d["entities"]:
            seen, sources = set(), []
            for r in e.get("fact_records") or []:
                url = (r.get("source_url") or "").strip()
                if not url or url in seen:
                    continue
                seen.add(url)
                title = (r.get("source_title") or r.get("source_publisher") or url).strip()
                sources.append({
                    "title": title[:80],
                    "url": url,
                    "publisher": (r.get("source_publisher") or "").strip()[:40],
                })
                if len(sources) >= 4:
                    break
            if sources:
                e["sources"] = sources
                filled[e["type"]] += 1
        f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print("entities with sources", sum(filled.values()), dict(filled))


if __name__ == "__main__":
    main()
